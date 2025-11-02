from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes, CommandHandler, MessageHandler, filters

from .services import (
    ensure_user_and_link,
    send_text_to_recipient,
    send_photo_to_recipient,
    send_document_to_recipient,
    send_voice_to_recipient,
    send_video_to_recipient,
)

from .repo import get_active_partner

WELCOME = (
    "Hey! I’m MaskTalkBot — your anonymous bridge.\n\n"
    "• Your invite link is persistent — share it anytime.\n"
    "• When someone taps it, I’ll connect you both anonymously (if you’re free).\n"
    "• Use /end to close the chat.\n\n"
    "Before we begin, pick a nickname (shown only inside the anonymous chat).\n"
    "Send me your nickname now or use /nick <name>."
)

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    user_id = update.effective_user.id

    # Deep-link parsing
    args = context.args or []
    if args and args[0].startswith("ref_"):
        token = args[0][4:]
        ok, owner_id, reason = await connect_with_token(user_id, token)
        if not ok:
            if reason == "invalid":
                await update.message.reply_text("That invite link is invalid.")
            elif reason == "self":
                await update.message.reply_text("That’s your own link 🙂 Send it to someone else to connect.")
            else:  # busy
                await update.message.reply_text("Either you or the inviter is currently busy. Try again later.")
            return
        # Announce connection with nicknames
        owner_name = await get_display_name(owner_id)
        joiner_name = await get_display_name(user_id)
        await context.bot.send_message(owner_id, f"🔗 Connected anonymously to **{joiner_name}**. Say hi!", parse_mode="Markdown")
        await update.message.reply_text(f"🔗 Connected anonymously to **{owner_name}**. Say hi!", parse_mode="Markdown")
        return

    # No deep link → ensure user, give persistent link, ask nickname
    link = await ensure_user_and_link(user_id)
    await update.message.reply_text(f"{WELCOME}\n\nYour invite link (persistent):\n{link}")

async def cmd_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    user_id = update.effective_user.id
    link = await ensure_user_and_link(user_id)
    await update.message.reply_text(f"Your invite link (persistent):\n{link}")

async def cmd_end(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    user_id = update.effective_user.id
    ended = await terminate(user_id)
    if not ended:
        await update.message.reply_text("You’re not in an active chat.")
        return
    a, b = ended
    other = b if user_id == a else a
    await update.message.reply_text("Chat ended. You can share your link again to start a new one.")
    try:
        await context.bot.send_message(other, "The other person ended the chat. Share your link to start a new chat.")
    except Exception:
        pass

async def cmd_nick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    user_id = update.effective_user.id
    # nickname may be in args or ask to send as next message
    name = ' '.join(context.args) if context.args else None
    if not name:
        await update.message.reply_text("Send me your nickname (max 20 chars).")
        context.user_data["awaiting_nick"] = True
        return
    saved = await save_nickname(user_id, name)
    await update.message.reply_text(f"Got it. Your nickname is now **{saved}**.", parse_mode="Markdown")

async def maybe_capture_nick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """If user previously asked to set nickname, capture this text message."""
    if context.user_data.get("awaiting_nick") and update.message and update.message.text:
        context.user_data["awaiting_nick"] = False
        saved = await save_nickname(update.effective_user.id, update.message.text)
        await update.message.reply_text(f"Nice! I’ll show your nickname as **{saved}** inside chats.", parse_mode="Markdown")
        return True
    return False

async def relay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    user_id = update.effective_user.id

    # If this message is intended as a nickname, capture it first
    if await maybe_capture_nick(update, context):
        return

    partner_id = await get_active_partner(user_id)
    if not partner_id:
        if update.message and update.message.text and update.message.text.startswith("/"):
            return
        await update.message.reply_text("You’re not connected to anyone yet. Share your link with someone to connect.")
        return

    try:
        await context.bot.copy_message(
            chat_id=partner_id,
            from_chat_id=update.effective_chat.id,
            message_id=update.message.message_id,
        )
    except Exception:
        await terminate(user_id)
        await update.message.reply_text("Couldn’t deliver the message; the chat has been closed.")

# Factory to register handlers on the Application

def register(app):
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("link", cmd_link))
    app.add_handler(CommandHandler("end", cmd_end))
    app.add_handler(CommandHandler("nick", cmd_nick))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, relay))


from .services import ensure_user_and_link, get_persistent_invite_link, connect_with_token, save_nickname

async def cmd_start(update, context):
    user = update.effective_user
    chat_id = update.effective_chat.id

    # ensure we have this user stored with chat_id
    _ = await ensure_user_and_link(context.bot, user, chat_id)

    # If user clicked a deep-link (/start <token>)
    if context.args:
        token = context.args[0]
        ok, msg, data = await connect_with_token(context.bot, user, token)
        if not ok:
            await update.message.reply_text(msg)
            return

        await update.message.reply_text("✅ Connected! Send your first message.")
        # Optionally notify the partner if we know their chat_id
        partner_chat_id = (data or {}).get("partner_chat_id")
        if partner_chat_id:
            await context.bot.send_message(chat_id=partner_chat_id, text="✅ You’re connected! Say hi.")
        return

    # No token: show their persistent link
    link = await get_persistent_invite_link(context.bot, user.id)
    await update.message.reply_text(
        "Hey! I’m MaskTalkBot — your anonymous bridge.\n\n"
        "• Your invite link is persistent — share it anytime.\n"
        "• When someone taps it, I’ll connect you both anonymously (if you’re free).\n"
        "• Use /end to close the chat.\n\n"
        "Before we begin, pick a nickname (shown only inside the anonymous chat).\n"
        "Send me your nickname now or use /nick <name>.\n\n"
        f"Your invite link (persistent):\n{link}"
    )