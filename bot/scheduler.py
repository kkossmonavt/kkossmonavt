import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot import database
from bot.models import Task

if TYPE_CHECKING:
    from telegram import Bot

log = logging.getLogger(__name__)
scheduler = AsyncIOScheduler(timezone="Europe/Moscow")


def start():
    if not scheduler.running:
        scheduler.start()


def schedule_task_reminders(task: Task, bot):
    for minutes_before in task.reminders:
        remind_at = task.start_time - timedelta(minutes=minutes_before)
        if remind_at <= datetime.now():
            continue
        job_id = f"reminder_{task.id}_{minutes_before}"
        scheduler.add_job(
            _send_reminder,
            trigger="date",
            run_date=remind_at,
            args=[bot, task.user_id, task.id, minutes_before],
            id=job_id,
            replace_existing=True,
        )

    # Job at exact start time
    if task.start_time > datetime.now():
        scheduler.add_job(
            _send_reminder,
            trigger="date",
            run_date=task.start_time,
            args=[bot, task.user_id, task.id, 0],
            id=f"reminder_{task.id}_0",
            replace_existing=True,
        )


def cancel_task_reminders(task_id: int):
    for job in scheduler.get_jobs():
        if job.id.startswith(f"reminder_{task_id}_"):
            job.remove()


async def restore_reminders(bot):
    tasks = await database.get_all_pending_tasks()
    for task in tasks:
        schedule_task_reminders(task, bot)
    log.info("Restored reminders for %d tasks", len(tasks))


async def _send_reminder(bot, user_id: int, task_id: int, minutes_before: int):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    task = await database.get_task_by_id(task_id, user_id)
    if not task or task.status != "pending":
        return

    if minutes_before == 0:
        prefix = "🔔 Сейчас:"
    elif minutes_before < 60:
        prefix = f"⏰ Через {minutes_before} мин:"
    else:
        hours = minutes_before // 60
        prefix = f"⏰ Через {hours} ч:"

    time_str = task.start_time.strftime("%H:%M")
    text = f"{prefix} <b>{task.title}</b> ({time_str})"
    if task.description:
        text += f"\n{task.description}"

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Выполнено", callback_data=f"done_{task_id}"),
            InlineKeyboardButton("⏩ +30 мин", callback_data=f"snooze_{task_id}_30"),
        ]
    ])

    try:
        await bot.send_message(user_id, text, parse_mode="HTML", reply_markup=keyboard)
    except Exception as e:
        log.error("Failed to send reminder to %d: %s", user_id, e)
