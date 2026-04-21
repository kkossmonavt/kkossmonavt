import asyncio
import logging
import os

from dotenv import load_dotenv

load_dotenv()

from telegram.ext import Application

from bot import database, handlers, scheduler

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger(__name__)


async def post_init(app: Application):
    await database.init_db()
    scheduler.start()
    await scheduler.restore_reminders(app.bot)
    log.info("Bot started")


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")

    app = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .build()
    )

    handlers.register(app)

    log.info("Starting polling...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
