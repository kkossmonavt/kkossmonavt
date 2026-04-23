import logging
from aiohttp import web

from bot import calendar_api, database

log = logging.getLogger(__name__)
_bot = None


def set_bot(bot):
    global _bot
    _bot = bot


async def _handle_callback(request: web.Request) -> web.Response:
    code = request.query.get("code")
    state = request.query.get("state")  # user_id as string

    if not code or not state:
        return web.Response(text="Неверный запрос.", status=400)

    try:
        user_id = int(state)
        token_json = await calendar_api.exchange_code(code)
        await database.save_google_token(user_id, token_json)

        if _bot:
            await _bot.send_message(
                user_id,
                "✅ Google Календарь успешно подключён!\n"
                "Теперь все задачи будут автоматически добавляться в твой календарь.",
            )

        return web.Response(
            text="<html><body style='font-family:sans-serif;text-align:center;margin-top:80px'>"
                 "<h2>✅ Google Календарь подключён!</h2>"
                 "<p>Можешь закрыть эту страницу и вернуться в Telegram.</p>"
                 "</body></html>",
            content_type="text/html",
        )
    except Exception as e:
        log.error("OAuth callback error: %s", e)
        return web.Response(text="Ошибка авторизации. Попробуй ещё раз через /connect_google.", status=500)


async def start_oauth_server(port: int = 80):
    app = web.Application()
    app.router.add_get("/oauth/callback", _handle_callback)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("OAuth callback server started on port %d", port)
    return runner
