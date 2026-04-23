import asyncio
import logging
import os

from dotenv import load_dotenv

load_dotenv()

from telegram.error import Conflict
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


async def _run(token: str):
    while True:
        app = (
            Application.builder()
            .token(token)
            .post_init(post_init)
            .build()
        )
        handlers.register(app)
        try:
            log.info("Starting polling...")
            async with app:
                await app.updater.start_polling(drop_pending_updates=True, allowed_updates=["message", "callback_query"])
                await app.start()
                # Run until interrupted
                await asyncio.Event().wait()
        except Conflict:
            log.warning("409 Conflict — another instance detected, retrying in 10s...")
            await asyncio.sleep(10)
        except (KeyboardInterrupt, SystemExit):
            log.info("Shutting down.")
            break
        except Exception as e:
            log.error("Unexpected error: %s — restarting in 5s", e)
            await asyncio.sleep(5)


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    asyncio.run(_run(token))


if __name__ == "__main__":
    main()
