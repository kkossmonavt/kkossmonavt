import logging
from datetime import datetime, timedelta
from typing import Dict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from bot import ai, calendar_api, database, scheduler, voice
from bot.models import ParsedTask, Task

log = logging.getLogger(__name__)

# Holds unconfirmed parsed tasks per user: user_id -> ParsedTask
_pending: Dict[int, ParsedTask] = {}


# ── /start ──────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await database.ensure_user(update.effective_user.id)
    text = (
        "👋 Привет! Я твой умный помощник-напоминалка.\n\n"
        "Просто напиши или надиктуй задачу:\n"
        "  • «Встреча с Артёмом в среду в 15:00»\n"
        "  • «Напомни купить молоко сегодня вечером»\n"
        "  • «Созвон с командой завтра в 11, 1.5 часа»\n\n"
        "Я разберу всё сам, проверю конфликты и поставлю напоминания.\n\n"
        "<b>Команды:</b>\n"
        "/today — задачи на сегодня\n"
        "/tasks — задачи на 7 дней\n"
        "/connect_google — подключить Google Календарь\n"
    )
    await update.message.reply_text(text, parse_mode="HTML")


# ── /today и /tasks ──────────────────────────────────────────────────────────

async def cmd_today(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    now = datetime.now()
    tasks = await database.get_tasks(user_id, now.replace(hour=0, minute=0), now.replace(hour=23, minute=59))
    await _send_task_list(update, tasks, "Сегодня")


async def cmd_tasks(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    now = datetime.now()
    tasks = await database.get_tasks(user_id, now, now + timedelta(days=7))
    await _send_task_list(update, tasks, "Ближайшие 7 дней")


async def _send_task_list(update: Update, tasks, title: str):
    if not tasks:
        await update.message.reply_text(f"📭 {title}: задач нет.")
        return

    lines = [f"<b>📋 {title}:</b>"]
    for t in tasks:
        time_str = t.start_time.strftime("%d.%m %H:%M")
        status_icon = "✅" if t.status == "done" else "🔲"
        lines.append(f"{status_icon} [{t.id}] {time_str} — {t.title}")
        if t.description:
            lines.append(f"   <i>{t.description}</i>")

    lines.append("\nЧтобы отметить выполненным: /done_<id>")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


# ── /done_<id> и /delete_<id> ────────────────────────────────────────────────

async def cmd_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("Укажи ID: /done 5")
        return
    task_id = int(ctx.args[0])
    user_id = update.effective_user.id
    task = await database.get_task_by_id(task_id, user_id)
    if not task:
        await update.message.reply_text("Задача не найдена.")
        return
    await database.update_task_status(task_id, "done")
    scheduler.cancel_task_reminders(task_id)
    await update.message.reply_text(f"✅ «{task.title}» выполнено!")


async def cmd_delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("Укажи ID: /delete 5")
        return
    task_id = int(ctx.args[0])
    user_id = update.effective_user.id
    task = await database.get_task_by_id(task_id, user_id)
    if not task:
        await update.message.reply_text("Задача не найдена.")
        return
    await database.update_task_status(task_id, "cancelled")
    scheduler.cancel_task_reminders(task_id)
    if task.google_event_id:
        token = await database.get_google_token(user_id)
        if token:
            try:
                await calendar_api.delete_event(task.google_event_id, token)
            except Exception as e:
                log.warning("Failed to delete Google event: %s", e)
    await update.message.reply_text(f"🗑 «{task.title}» удалено.")


# ── /connect_google ──────────────────────────────────────────────────────────

async def cmd_connect_google(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not calendar_api.is_configured():
        await update.message.reply_text(
            "⚙️ Google Calendar пока не настроен.\n"
            "Добавь GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET в .env файл."
        )
        return
    user_id = update.effective_user.id
    auth_url = calendar_api.get_auth_url(state=str(user_id))
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Авторизоваться", url=auth_url)]])
    await update.message.reply_text(
        "Нажми кнопку, войди в Google и разреши доступ к календарю:",
        reply_markup=keyboard,
    )


# ── Текстовые сообщения (новая задача) ───────────────────────────────────────

async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()
    await _process_task_input(update, ctx, user_id, text)


async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text("🎙 Транскрибирую...")
    await ctx.bot.send_chat_action(user_id, ChatAction.TYPING)

    voice_file = await update.message.voice.get_file()
    audio_bytes = await voice_file.download_as_bytearray()

    try:
        text = await voice.transcribe(bytes(audio_bytes))
    except Exception as e:
        log.error("Transcription error: %s", e)
        await update.message.reply_text("❌ Не удалось распознать голос. Попробуй ещё раз.")
        return

    await update.message.reply_text(f"🗣 Распознано: «{text}»")
    await _process_task_input(update, ctx, user_id, text)


async def _process_task_input(update: Update, ctx, user_id: int, text: str):
    await ctx.bot.send_chat_action(user_id, ChatAction.TYPING)

    now = datetime.now()
    existing = await database.get_tasks(user_id, now, now + timedelta(days=30))

    try:
        parsed = await ai.parse_task(text, existing)
    except Exception as e:
        log.error("AI parse error: %s", e)
        await update.message.reply_text("❌ Не удалось разобрать задачу. Попробуй сформулировать иначе.")
        return

    _pending[user_id] = parsed
    await update.message.reply_text(
        _format_confirmation(parsed),
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(bool(parsed.suggestion)),
    )


def _format_confirmation(p: ParsedTask) -> str:
    lines = [f"📝 <b>{p.title}</b>"]
    if p.description:
        lines.append(f"<i>{p.description}</i>")
    lines.append(f"\n🗓 {p.start_time.strftime('%d %B, %A')}")
    lines.append(f"🕐 {p.start_time.strftime('%H:%M')}" + (f" – {p.end_time.strftime('%H:%M')}" if p.end_time else ""))
    if p.reminders:
        remind_parts = []
        for m in sorted(p.reminders):
            if m == 0:
                remind_parts.append("в момент")
            elif m < 60:
                remind_parts.append(f"за {m} мин")
            else:
                remind_parts.append(f"за {m // 60} ч")
        lines.append(f"🔔 Напоминания: {', '.join(remind_parts)}")
    if p.conflicts:
        lines.append("\n⚠️ <b>Конфликты:</b>")
        for c in p.conflicts:
            lines.append(f"  • {c}")
    if p.suggestion:
        lines.append(f"\n💡 {p.suggestion}")
    lines.append("\nСоздать задачу?")
    return "\n".join(lines)


def _confirm_keyboard(has_suggestion: bool) -> InlineKeyboardMarkup:
    row1 = [InlineKeyboardButton("✅ Создать", callback_data="confirm_create")]
    row2 = [InlineKeyboardButton("❌ Отмена", callback_data="confirm_cancel")]
    if has_suggestion:
        row1.append(InlineKeyboardButton("🔄 Предложенное время", callback_data="confirm_suggestion"))
    return InlineKeyboardMarkup([row1, row2])


# ── Callback-кнопки ──────────────────────────────────────────────────────────

async def handle_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "confirm_create":
        await _create_task_from_pending(query, ctx, user_id)

    elif data == "confirm_suggestion":
        parsed = _pending.get(user_id)
        if not parsed or not parsed.suggestion:
            await query.edit_message_text("Нет предложения для изменения.")
            return
        # Ask Claude to apply the suggestion
        try:
            updated = await ai.parse_task(parsed.suggestion, [])
            updated.title = parsed.title
            updated.description = parsed.description
            updated.reminders = parsed.reminders
            _pending[user_id] = updated
        except Exception:
            pass
        await query.edit_message_text(
            _format_confirmation(_pending[user_id]),
            parse_mode="HTML",
            reply_markup=_confirm_keyboard(False),
        )

    elif data == "confirm_cancel":
        _pending.pop(user_id, None)
        await query.edit_message_text("❌ Отменено.")

    elif data.startswith("done_"):
        task_id = int(data.split("_")[1])
        task = await database.get_task_by_id(task_id, user_id)
        if task:
            await database.update_task_status(task_id, "done")
            scheduler.cancel_task_reminders(task_id)
            await query.edit_message_text(f"✅ «{task.title}» выполнено!")

    elif data.startswith("snooze_"):
        _, task_id_str, minutes_str = data.split("_")
        task_id = int(task_id_str)
        minutes = int(minutes_str)
        task = await database.get_task_by_id(task_id, user_id)
        if task:
            scheduler.cancel_task_reminders(task_id)
            new_start = datetime.now() + timedelta(minutes=minutes)
            # Update in DB via a small helper approach: create new snooze task entry
            snooze_task = Task(
                id=task_id,
                user_id=user_id,
                title=task.title,
                description=task.description,
                start_time=new_start,
                end_time=None,
                reminders=[0],
                status="pending",
            )
            scheduler.schedule_task_reminders(snooze_task, ctx.bot)
            await query.edit_message_text(
                f"⏩ «{task.title}» перенесено на {new_start.strftime('%H:%M')}"
            )


async def _create_task_from_pending(query, ctx, user_id: int):
    parsed = _pending.pop(user_id, None)
    if not parsed:
        await query.edit_message_text("Задача уже создана или отменена.")
        return

    task = Task(
        user_id=user_id,
        title=parsed.title,
        description=parsed.description,
        start_time=parsed.start_time,
        end_time=parsed.end_time,
        reminders=parsed.reminders,
    )
    task_id = await database.save_task(task)
    task.id = task_id

    # Try Google Calendar
    token = await database.get_google_token(user_id)
    if token and calendar_api.is_configured():
        try:
            event_id = await calendar_api.create_event(task, token)
            if event_id:
                await database.update_google_event_id(task_id, event_id)
        except Exception as e:
            log.warning("Google Calendar error: %s", e)

    scheduler.schedule_task_reminders(task, ctx.bot)

    cal_note = " + Google Календарь 📅" if token and calendar_api.is_configured() else ""
    await query.edit_message_text(
        f"✅ Задача создана{cal_note}!\n\n"
        f"<b>{task.title}</b> — {task.start_time.strftime('%d.%m %H:%M')}\n"
        f"ID: {task_id} (для удаления: /delete {task_id})",
        parse_mode="HTML",
    )


# ── Регистрация хендлеров ─────────────────────────────────────────────────────

def register(app):
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("tasks", cmd_tasks))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(CommandHandler("connect_google", cmd_connect_google))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    app.add_handler(CallbackQueryHandler(handle_callback))
