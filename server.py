import os, logging
from aiohttp import web
from telegram import MenuButtonWebApp, WebAppInfo
from core import PORT, WEBAPP_URL
from api import api_candles, api_state, api_trade, api_close, api_auto, api_analyze

BASE = os.path.dirname(os.path.abspath(__file__))


def static(name):
    async def handler(request):
        return web.FileResponse(os.path.join(BASE, name), headers={"Cache-Control": "no-cache"})
    return handler


async def post_init(app):
    w = web.Application()
    w.add_routes([web.get("/", static("index.html")), web.get("/style.css", static("style.css")),
                  web.get("/app.js", static("app.js")), web.get("/health", lambda r: web.Response(text="ok")),
                  web.get("/api/candles", api_candles), web.get("/api/state", api_state),
                  web.post("/api/trade", api_trade), web.post("/api/close", api_close),
                  web.post("/api/auto", api_auto), web.post("/api/analyze", api_analyze)])
    runner = web.AppRunner(w)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    logging.info("Mini App serveri %s portda ishga tushdi", PORT)
    if WEBAPP_URL:
        await app.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="📊 Savdo", web_app=WebAppInfo(url=WEBAPP_URL)))
      
