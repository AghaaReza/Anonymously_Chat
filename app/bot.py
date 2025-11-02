import asyncio
from telegram.ext import Application
from .config import settings
from .db import init_db
from .handlers import register


async def run():
    await init_db()
    app = Application.builder().token(settings.bot_token).build()
    register(app)
    print("MaskTalkBot started. Press Ctrl+C to stop.")
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except (KeyboardInterrupt, SystemExit):
        print("MaskTalkBot stopped.")
