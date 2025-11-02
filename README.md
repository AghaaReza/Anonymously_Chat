# MaskTalkBot


Anonymous 1:1 chat via persistent invite links. Built with python-telegram-bot v21, aiosqlite.


## Features
- **Persistent link per user** (share anytime): `https://t.me/<BOT_USERNAME>?start=ref_<token>`
- **Anonymous relay** via `copy_message` (no sender info leaked)
- **Nicknames** shown in system messages (not your Telegram handle)
- **Single active session per user**; `/end` to close


## Run locally


```bash
pip install -r requirements.txt