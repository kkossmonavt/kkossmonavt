import json
import os
import re
from datetime import datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

import anthropic

from bot.models import ParsedTask, Task

_client = anthropic.AsyncAnthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
_TIMEZONE = os.getenv("TIMEZONE", "Europe/Moscow")

_SYSTEM = """Ты умный ассистент-планировщик. Пользователь описывает задачу или напоминание на русском.
Твоя задача — разобрать её и вернуть ТОЛЬКО валидный JSON-объект.
НЕ добавляй markdown, НЕ добавляй текст до или после JSON, НЕ оборачивай в ```.
Первый символ ответа должен быть {{, последний }}.

Формат:
{{"title":"краткое название","description":"подробности или пустая строка","start_time":"YYYY-MM-DDTHH:MM:SS","end_time":"YYYY-MM-DDTHH:MM:SS или null","reminders":[60,15],"conflicts":[],"suggestion":null}}

Правила:
- Понимай разговорные фразы: "напомни", "не забудь", "съездить", "поехать", "встреча" и т.д.
- Если время не указано — предложи разумное (утро: 09:00, день: 13:00, вечер: 19:00)
- Для поездок и встреч: end_time = start_time + 1 час
- Для напоминаний типа "купи", "позвони": end_time = null
- reminders по умолчанию [60, 15]
- Проверяй существующие задачи на конфликты (пересечение времён)
- Текущее время: {now}

Существующие задачи:
{tasks}"""


def _extract_json(raw: str) -> Optional[dict]:
    raw = raw.strip()
    # Try to find JSON object anywhere in the text
    match = re.search(r'\{[\s\S]*\}', raw)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    # Last resort: direct parse
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


async def parse_task(user_text: str, existing_tasks: List[Task]) -> ParsedTask:
    tz = ZoneInfo(_TIMEZONE)
    now = datetime.now(tz).strftime("%Y-%m-%d %H:%M (%A, %d %B)")

    tasks_str = "\n".join(
        f"- [{t.id}] {t.title}: {t.start_time.strftime('%d.%m %H:%M')}"
        + (f"–{t.end_time.strftime('%H:%M')}" if t.end_time else "")
        for t in existing_tasks
    ) or "Нет задач"

    message = await _client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system=_SYSTEM.format(now=now, tasks=tasks_str),
        messages=[{"role": "user", "content": user_text}],
    )

    raw = message.content[0].text
    data = _extract_json(raw)

    if not data or "title" not in data or "start_time" not in data:
        raise ValueError(f"Не удалось извлечь JSON из ответа: {raw[:200]}")

    return ParsedTask(
        title=data["title"],
        description=data.get("description", ""),
        start_time=datetime.fromisoformat(data["start_time"]),
        end_time=datetime.fromisoformat(data["end_time"]) if data.get("end_time") else None,
        reminders=data.get("reminders", [60, 15]),
        conflicts=data.get("conflicts", []),
        suggestion=data.get("suggestion"),
    )
