# app/services.py
from typing import Optional, Tuple, Any
import logging
import os

from app import repo

logger = logging.getLogger(__name__)

# Environment fallback for building deep-links when no Bot object is present
BOT_USERNAME = os.getenv("BOT_USERNAME")  # e.g., "MaskTalkBot" (no @)

import os
ALLOW_SELF_TEST = os.getenv("ALLOW_SELF_TEST", "0") in ("1", "true", "True")


# -----------------------------------------------------------------------------
# Display header (nickname) for all relayed messages
# -----------------------------------------------------------------------------

HEADER_TAG = "<b>From:</b> "

def _sender_header(sender_user_id: int) -> str:
    nickname = repo.get_user_public_name(sender_user_id)
    return f"{HEADER_TAG}{nickname}"

def _cap_telegram_caption(s: str) -> str:
    return (s or "")[:1024]


# -----------------------------------------------------------------------------
# Nickname + invite-link helpers
# -----------------------------------------------------------------------------

async def save_nickname(user_id: int, nickname: str) -> bool:
    return repo.set_nickname(user_id, nickname)

def _build_deeplink(bot_username: str, token: str) -> str:
    bot_username = bot_username.lstrip("@")
    return f"https://t.me/{bot_username}?start={token}"

def _build_deeplink_from_env(token: str) -> str:
    if BOT_USERNAME:
        return f"https://t.me/{BOT_USERNAME.lstrip('@')}?start={token}"
    return token  # last-resort fallback

async def get_persistent_invite_link(bot, user_id: int) -> str:
    token = repo.get_or_create_invite_token(user_id)
    bot_username = getattr(bot, "username", None)
    if bot_username:
        return _build_deeplink(bot_username, token)
    try:
        me = await bot.get_me()
        if me and getattr(me, "username", None):
            return _build_deeplink(me.username, token)
    except Exception:
        pass
    return _build_deeplink_from_env(token)


# -----------------------------------------------------------------------------
# Backward-compatibility shim for old signatures
# -----------------------------------------------------------------------------

async def ensure_user_and_link(*args) -> Optional[Any]:
    """
    Supported legacy shapes:
      1) ensure_user_and_link(user_id: int) -> returns a deep-link (string)
      2) ensure_user_and_link(tg_user, chat_id: int) -> returns internal user_id
      3) ensure_user_and_link(bot, tg_user, chat_id: int) -> returns internal user_id
    """
    # 1) Return a deep-link (this fixes your "raw number" in the welcome message)
    if len(args) == 1 and isinstance(args[0], int):
        user_id = args[0]
        token = repo.get_or_create_invite_token(user_id)
        return _build_deeplink_from_env(token)

    # 2) Upsert by tg_user
    if len(args) == 2:
        tg_user, chat_id = args
        return _upsert_user_by_tg(tg_user, chat_id) or getattr(tg_user, "id", None)

    # 3) Upsert by tg_user (bot unused here)
    if len(args) >= 3:
        _, tg_user, chat_id = args[:3]
        return _upsert_user_by_tg(tg_user, chat_id) or getattr(tg_user, "id", None)

    logger.error("ensure_user_and_link called with unsupported args: %r", args)
    return None


def _upsert_user_by_tg(tg_user, chat_id: Optional[int]) -> Optional[int]:
    tg_id = getattr(tg_user, "id", None)
    if tg_id is None:
        return None

    tg_username = getattr(tg_user, "username", None)
    first_name = getattr(tg_user, "first_name", None)
    last_name = getattr(tg_user, "last_name", None)

    try:
        existing = repo.fetch_one("SELECT id FROM users WHERE tg_id = ?", (tg_id,))
        if existing:
            try:
                repo.execute(
                    """
                    UPDATE users
                       SET tg_username = ?,
                           first_name  = ?,
                           last_name   = ?,
                           chat_id     = COALESCE(?, chat_id)
                     WHERE tg_id = ?
                    """,
                    (tg_username, first_name, last_name, chat_id, tg_id),
                )
            except Exception:
                repo.execute(
                    """
                    UPDATE users
                       SET tg_username = ?,
                           first_name  = ?,
                           last_name   = ?
                     WHERE tg_id = ?
                    """,
                    (tg_username, first_name, last_name, tg_id),
                )
        else:
            try:
                repo.execute(
                    """
                    INSERT INTO users (tg_id, tg_username, first_name, last_name, chat_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (tg_id, tg_username, first_name, last_name, chat_id),
                )
            except Exception:
                repo.execute(
                    """
                    INSERT INTO users (tg_id, tg_username, first_name, last_name)
                    VALUES (?, ?, ?, ?)
                    """,
                    (tg_id, tg_username, first_name, last_name),
                )
        row = repo.fetch_one("SELECT id FROM users WHERE tg_id = ?", (tg_id,))
        return int(row["id"]) if row and "id" in row else None
    except Exception:
        return None


# -----------------------------------------------------------------------------
# Real token-based pairing (used by /start <token>)
# -----------------------------------------------------------------------------

async def connect_with_token(bot, tg_user, token: str) -> Tuple[bool, str, Any]:
    caller_id = _upsert_user_by_tg(tg_user, getattr(getattr(bot, "chat", None), "id", None)) or getattr(tg_user, "id", None)
    if caller_id is None:
        return False, "Could not identify you.", None

    # ✅ pass allow_self flag
    ok, msg, partner_id = repo.connect_by_token(caller_id, token, allow_self=ALLOW_SELF_TEST)
    if not ok:
        return False, msg, None

    partner_chat_id = repo.get_user_chat_id(partner_id) if partner_id else None
    data = {"partner_id": partner_id, "partner_chat_id": partner_chat_id}
    return True, msg, data


# -----------------------------------------------------------------------------
# Outbound relay helpers (prepend nickname header)
# -----------------------------------------------------------------------------

async def send_text_to_recipient(bot, recipient_chat_id: int, text: str, sender_user_id: int):
    header = _sender_header(sender_user_id)
    body = text or ""
    await bot.send_message(
        chat_id=recipient_chat_id,
        text=f"{header}\n\n{body}",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )

async def send_photo_to_recipient(bot, recipient_chat_id: int, file_id: str, caption: Optional[str], sender_user_id: int):
    header = _sender_header(sender_user_id)
    caption_out = _cap_telegram_caption(f"{header}\n\n{caption or ''}")
    await bot.send_photo(chat_id=recipient_chat_id, photo=file_id, caption=caption_out, parse_mode="HTML")

async def send_document_to_recipient(bot, recipient_chat_id: int, file_id: str, caption: Optional[str], sender_user_id: int):
    header = _sender_header(sender_user_id)
    caption_out = _cap_telegram_caption(f"{header}\n\n{caption or ''}")
    await bot.send_document(chat_id=recipient_chat_id, document=file_id, caption=caption_out, parse_mode="HTML")

async def send_voice_to_recipient(bot, recipient_chat_id: int, file_id: str, caption: Optional[str], sender_user_id: int):
    header = _sender_header(sender_user_id)
    caption_out = _cap_telegram_caption(f"{header}\n\n{caption or ''}")
    await bot.send_voice(chat_id=recipient_chat_id, voice=file_id, caption=caption_out, parse_mode="HTML")

async def send_video_to_recipient(bot, recipient_chat_id: int, file_id: str, caption: Optional[str], sender_user_id: int):
    header = _sender_header(sender_user_id)
    caption_out = _cap_telegram_caption(f"{header}\n\n{caption or ''}")
    await bot.send_video(chat_id=recipient_chat_id, video=file_id, caption=caption_out, parse_mode="HTML")
