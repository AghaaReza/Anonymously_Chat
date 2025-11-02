# app/repo.py
import sqlite3
import secrets
import string
from typing import Optional, Dict, Any, Iterable, List, Tuple

DB_PATH = "app/data.db"  # change if needed


# -----------------------------------------------------------------------------
# DB helpers
# -----------------------------------------------------------------------------

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_one(query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(query, params)
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def fetch_all(query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(query, params)
        rows = cur.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def execute(query: str, params: tuple = ()) -> None:
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(query, params)
        conn.commit()
    finally:
        conn.close()


# -----------------------------------------------------------------------------
# Schema bootstrap (idempotent)
# -----------------------------------------------------------------------------

def ensure_schema():
    conn = get_db_connection()
    try:
        cur = conn.cursor()

        # users table
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id        INTEGER UNIQUE,
                tg_username  TEXT,
                first_name   TEXT,
                last_name    TEXT,
                chat_id      INTEGER,
                nickname     TEXT,
                invite_token TEXT
            )
            """
        )
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg_id ON users(tg_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_invite_token ON users(invite_token)")

        # invites (fallback if you don't use users.invite_token)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS invites (
                user_id INTEGER PRIMARY KEY,
                token   TEXT UNIQUE
            )
            """
        )

        # links (active connections, including loopback for self-test)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS links (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_a_id  INTEGER NOT NULL,
                user_b_id  INTEGER NOT NULL,
                status     TEXT NOT NULL DEFAULT 'active',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_links_users ON links(user_a_id, user_b_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_links_status ON links(status)")

        conn.commit()
    finally:
        conn.close()


# Make sure schema exists as soon as the module is imported
ensure_schema()


# -----------------------------------------------------------------------------
# Introspection helpers
# -----------------------------------------------------------------------------

def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    return cur.fetchone() is not None


def _columns(conn: sqlite3.Connection, table: str) -> List[str]:
    cur = conn.cursor()
    try:
        cur.execute(f"PRAGMA table_info({table})")
        return [r[1] for r in cur.fetchall()]
    except sqlite3.OperationalError:
        return []


def _first_present(cols: Iterable[str], candidates: Iterable[str]) -> Optional[str]:
    s = set(c.lower() for c in cols)
    for c in candidates:
        if c.lower() in s:
            return c
    return None


# -----------------------------------------------------------------------------
# Users / names / chat ids
# -----------------------------------------------------------------------------

def get_user_public_name(user_id: int) -> str:
    row = fetch_one(
        "SELECT nickname, tg_username, first_name, last_name FROM users WHERE id = ?",
        (user_id,),
    )
    if not row:
        return f"User {user_id}"

    nickname = (row.get("nickname") or "").strip()
    if nickname:
        return nickname

    username = (row.get("tg_username") or "").strip()
    if username:
        return f"@{username}"

    first = (row.get("first_name") or "").strip()
    last = (row.get("last_name") or "").strip()
    if first or last:
        return f"{first} {last}".strip()

    return f"User {user_id}"


def set_nickname(user_id: int, nickname: str) -> bool:
    try:
        execute("UPDATE users SET nickname = ? WHERE id = ?", (nickname.strip(), user_id))
        return True
    except Exception:
        return False


def get_user_chat_id(user_id: int) -> Optional[int]:
    row = fetch_one("SELECT chat_id FROM users WHERE id = ?", (user_id,))
    if row and row.get("chat_id") is not None:
        return int(row["chat_id"])
    return None


# -----------------------------------------------------------------------------
# Invite tokens (users.invite_token preferred; invites table fallback)
# -----------------------------------------------------------------------------

def _random_token(n: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def get_or_create_invite_token(user_id: int) -> str:
    # prefer users.invite_token
    row = fetch_one("SELECT invite_token FROM users WHERE id = ?", (user_id,))
    if row and row.get("invite_token"):
        return row["invite_token"]
    token = _random_token()
    execute("UPDATE users SET invite_token = ? WHERE id = ?", (token, user_id))
    # also mirror into invites for older flows (harmless if table unused)
    execute("INSERT OR REPLACE INTO invites (user_id, token) VALUES (?, ?)", (user_id, token))
    return token


def get_user_id_by_token(token: str) -> Optional[int]:
    row = fetch_one("SELECT id FROM users WHERE invite_token = ?", (token,))
    if row and row.get("id") is not None:
        return int(row["id"])
    # fallback table
    row = fetch_one("SELECT user_id FROM invites WHERE token = ?", (token,))
    if row and row.get("user_id") is not None:
        return int(row["user_id"])
    return None


# -----------------------------------------------------------------------------
# Links (active partner lookup, create/close)
# -----------------------------------------------------------------------------

def deactivate_links_for_user(user_id: int) -> None:
    execute(
        "UPDATE links SET status = 'closed', updated_at = CURRENT_TIMESTAMP "
        "WHERE status = 'active' AND (user_a_id = ? OR user_b_id = ?)",
        (user_id, user_id),
    )


def create_active_link(user_a_id: int, user_b_id: int) -> None:
    deactivate_links_for_user(user_a_id)
    deactivate_links_for_user(user_b_id)
    execute(
        "INSERT INTO links (user_a_id, user_b_id, status) VALUES (?, ?, 'active')",
        (user_a_id, user_b_id),
    )


def get_active_partner_sync(user_id: int) -> Optional[int]:
    """
    Return the partner user_id for an active link, or None.
    Supports loopback (self-test) where user_a_id == user_b_id == user_id.
    """
    row = fetch_one(
        "SELECT user_a_id, user_b_id FROM links "
        "WHERE status = 'active' AND (user_a_id = ? OR user_b_id = ?) "
        "ORDER BY updated_at DESC, created_at DESC LIMIT 1",
        (user_id, user_id),
    )
    if not row:
        return None
    a = int(row["user_a_id"])
    b = int(row["user_b_id"])
    # loopback (self-test): partner is self
    if a == b == user_id:
        return user_id
    return b if a == user_id else a


# ⚠️ async wrapper so `await get_active_partner(...)` works without changing handlers.py
async def get_active_partner(user_id: int) -> Optional[int]:
    return get_active_partner_sync(user_id)


# -----------------------------------------------------------------------------
# Token-based connect (supports self-test)
# -----------------------------------------------------------------------------

def connect_by_token(caller_user_id: int, token: str, allow_self: bool = False) -> Tuple[bool, str, Optional[int]]:
    if not token:
        return False, "Invalid or empty token.", None

    owner_id = get_user_id_by_token(token)
    if not owner_id:
        return False, "This invite link is invalid or expired.", None

    if owner_id == caller_user_id:
        if not allow_self:
            return False, "You can't use your own invite link.", None
        # loopback connection (self-test)
        create_active_link(caller_user_id, caller_user_id)
        return True, "Self-test mode: you're connected to yourself.", caller_user_id

    # busy checks
    if get_active_partner_sync(owner_id) is not None:
        return False, "The inviter is currently in another chat.", None
    if get_active_partner_sync(caller_user_id) is not None:
        return False, "You are already in a chat.", None

    create_active_link(owner_id, caller_user_id)
    return True, "You're connected!", owner_id
