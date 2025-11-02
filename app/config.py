import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv  # optional
    load_dotenv()
except Exception:
    pass

@dataclass
class Settings:
    bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    bot_username: str = os.getenv("BOT_USERNAME", "").strip()  # without @
    db_path: str = os.getenv("DB_PATH", "bot.db")

    def validate(self):
        if not self.bot_token or \
           self.bot_token.startswith("<") or " " in self.bot_token:
            raise RuntimeError("Invalid TELEGRAM_BOT_TOKEN. Set it via env or .env (no angle brackets).")
        if not self.bot_username:
            raise RuntimeError("BOT_USERNAME is required (without @).")
        return self

settings = Settings().validate()