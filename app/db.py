import aiosqlite
from .config import settings

# Non-async helper returning an async context manager

def db():
    return aiosqlite.connect(settings.db_path)

CREATE_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS users(
  user_id   INTEGER PRIMARY KEY,
  token     TEXT NOT NULL UNIQUE,
  nickname  TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions(
  user_a    INTEGER NOT NULL,
  user_b    INTEGER NOT NULL,
  active    INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  ended_at   TEXT,
  PRIMARY KEY(user_a, user_b)
);
"""

async def init_db():
    async with db() as conn:
        await conn.executescript(CREATE_SQL)
        await conn.commit()