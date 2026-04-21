import json
import os
import aiosqlite
from datetime import datetime
from typing import List, Optional

from bot.models import Task

DB_PATH = os.getenv("DATABASE_PATH", "./data/bot.db")


async def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                timezone TEXT DEFAULT 'Europe/Moscow',
                google_token TEXT,
                created_at TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                start_time TEXT NOT NULL,
                end_time TEXT,
                google_event_id TEXT,
                reminders_json TEXT DEFAULT '[60, 15]',
                status TEXT DEFAULT 'pending',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(telegram_id)
            )
        """)
        await db.commit()


async def ensure_user(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (telegram_id, created_at) VALUES (?, ?)",
            (telegram_id, datetime.now().isoformat()),
        )
        await db.commit()


async def save_task(task: Task) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO tasks (user_id, title, description, start_time, end_time,
               google_event_id, reminders_json, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task.user_id,
                task.title,
                task.description,
                task.start_time.isoformat(),
                task.end_time.isoformat() if task.end_time else None,
                task.google_event_id,
                json.dumps(task.reminders),
                task.status,
                task.created_at.isoformat(),
            ),
        )
        await db.commit()
        return cursor.lastrowid


async def get_tasks(user_id: int, from_dt: datetime, to_dt: datetime) -> List[Task]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """SELECT * FROM tasks WHERE user_id = ? AND start_time >= ? AND start_time <= ?
               AND status != 'cancelled' ORDER BY start_time""",
            (user_id, from_dt.isoformat(), to_dt.isoformat()),
        )
        rows = await cursor.fetchall()
        return [_row_to_task(r) for r in rows]


async def get_task_by_id(task_id: int, user_id: int) -> Optional[Task]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
        )
        row = await cursor.fetchone()
        return _row_to_task(row) if row else None


async def update_task_status(task_id: int, status: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
        await db.commit()


async def update_google_event_id(task_id: int, event_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE tasks SET google_event_id = ? WHERE id = ?", (event_id, task_id)
        )
        await db.commit()


async def get_all_pending_tasks() -> List[Task]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM tasks WHERE status = 'pending' AND start_time > ?",
            (datetime.now().isoformat(),),
        )
        rows = await cursor.fetchall()
        return [_row_to_task(r) for r in rows]


async def save_google_token(user_id: int, token_json: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET google_token = ? WHERE telegram_id = ?",
            (token_json, user_id),
        )
        await db.commit()


async def get_google_token(user_id: int) -> Optional[str]:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT google_token FROM users WHERE telegram_id = ?", (user_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None


def _row_to_task(row) -> Task:
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        description=row["description"] or "",
        start_time=datetime.fromisoformat(row["start_time"]),
        end_time=datetime.fromisoformat(row["end_time"]) if row["end_time"] else None,
        google_event_id=row["google_event_id"],
        reminders=json.loads(row["reminders_json"]),
        status=row["status"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )
