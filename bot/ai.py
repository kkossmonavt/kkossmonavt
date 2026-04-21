import json
import os
import re
from datetime import datetime
from typing import List
from zoneinfo import ZoneInfo

import anthropic

from bot.models import ParsedTask, Task

_client = anthropic.AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
_TIMEZONE = os.getenv("TIMEZONE", "Europe/Moscow")

_SYSTEM = """Ты умный ассистент-планировщик. Пользователь описывает задачу или напоминание на русском.
Твоя задача — разобрать её и вернуть ТОЛЬКО валидный JSON (без markdown, без пояснений).

Формат ответа:
{
  "title": "краткое название",
  "description": "подробности (пустая строка если нет)",
  "start_time": "YYYY-MM-DDTHH:MM:SS",
  "end_time": "YYYY-MM-DDTHH:MM:SS или null",
  "reminders": [60, 15],
  "conflicts": ["описание конфликта если есть"],
  "suggestion": "предложение альтернативного времени или null"
}

Правила:
- Если время не указано точно — предложи разумное (утро: 09:00, день: 13:00, вечер: 19:00)
- Если длительность не указана — для встреч ставь 1 час, для напоминаний end_time = null
- reminders по умолчанию [60, 15] (за 60 и 15 минут)
- Для срочных задач добавь [0] в reminders
- Проверь существующие задачи на конфликты (пересечение времён)
- Если есть конфликт — укажи в conflicts и предложи альтернативу в suggestion
- Текущее время: {now}

Существующие задачи пользователя:
{tasks}"""


async def parse_task(user_text: str, existing_tasks: List[Task]) -> ParsedTask:
    tz = ZoneInfo(_TIMEZONE)
    now = datetime.now(tz).strftime("%Y-%m-%d %H:%M (%A)")

    if existing_tasks:
        tasks_str = "\n".join(
            f"- [{t.id}] {t.title}: {t.start_time.strftime('%d.%m %H:%M')}"
            + (f"–{t.end_time.strftime('%H:%M')}" if t.end_time else "")
            for t in existing_tasks
        )
    else:
        tasks_str = "Нет задач"

    message = await _client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system=_SYSTEM.format(now=now, tasks=tasks_str),
        messages=[{"role": "user", "content": user_text}],
    )

    raw = message.content[0].text.strip()
    # Strip markdown code blocks if Claude wrapped the JSON
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    data = json.loads(raw)

    return ParsedTask(
        title=data["title"],
        description=data.get("description", ""),
        start_time=datetime.fromisoformat(data["start_time"]),
        end_time=datetime.fromisoformat(data["end_time"]) if data.get("end_time") else None,
        reminders=data.get("reminders", [60, 15]),
        conflicts=data.get("conflicts", []),
        suggestion=data.get("suggestion"),
    )
