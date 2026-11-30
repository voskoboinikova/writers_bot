import os
import sys
from html import escape
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Load bot-specific configuration first, then fall back to shared project config.
load_dotenv(PROJECT_ROOT / ".env.bot")
load_dotenv(PROJECT_ROOT / ".env")

from metadata_lib import MetadataConfig, MetadataGenerator, derive_title

METADATA_GENERATOR = MetadataGenerator(MetadataConfig.from_env(PROJECT_ROOT))

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ALLOWED_USER_IDS_RAW = os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "")


def parse_allowed_user_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for chunk in raw.split(","):
        item = chunk.strip()
        if not item:
            continue
        try:
            ids.add(int(item))
        except ValueError:
            print(f"Warning: invalid TELEGRAM_ALLOWED_USER_IDS value ignored: '{item}'")
    return ids


ALLOWED_USER_IDS = parse_allowed_user_ids(TELEGRAM_ALLOWED_USER_IDS_RAW)


def format_reply(seo_title: str, seo_description: str, tags: list[str]) -> str:
    pretty_tags = ", ".join(tags) if tags else "(none)"
    return (
        "<b>Generated metadata</b>\n\n"
        f"<b>SEO Title:</b> {escape(seo_title)}\n"
        f"<b>SEO Description:</b> {escape(seo_description)}\n"
        f"<b>Tags:</b> {escape(pretty_tags)}"
    )


def is_allowed(update: Update) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


async def deny_if_not_allowed(update: Update) -> bool:
    if is_allowed(update):
        return False
    if update.message:
        await update.message.reply_text("Access denied for this bot.")
    return True


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    if await deny_if_not_allowed(update):
        return

    user_id = update.effective_user.id if update.effective_user else "unknown"

    await update.message.reply_text(
        "Send me a post text, and I will generate:\n"
        "- SEO Title\n"
        "- SEO Description\n"
        "- Tags\n\n"
        "Nothing will be published to WordPress.\n\n"
        f"Your Telegram user ID: {user_id}",
    )


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    if await deny_if_not_allowed(update):
        return

    await update.message.reply_text(
        "Usage:\n"
        "1. Paste your post text into chat\n"
        "2. Wait for generated metadata\n\n"
        "Commands:\n"
        "/start\n"
        "/help"
    )


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    if await deny_if_not_allowed(update):
        return

    text = update.message.text.strip()
    if not text:
        await update.message.reply_text("Received empty text. Please send post text.")
        return

    await update.message.reply_text("Processing...", disable_notification=True)

    title = derive_title(text)
    seo_title, seo_description = METADATA_GENERATOR.generate_seo(title, text)
    tags = METADATA_GENERATOR.generate_tags(text)

    reply = format_reply(seo_title, seo_description, tags)
    await update.message.reply_text(reply, parse_mode=ParseMode.HTML)


def main() -> None:
    token_present = bool(TELEGRAM_BOT_TOKEN)
    token_len = len(TELEGRAM_BOT_TOKEN)
    print(f"Startup env check: TELEGRAM_BOT_TOKEN present={token_present}, length={token_len}")

    if not TELEGRAM_BOT_TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN in .env.bot (or fallback .env)")

    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start_handler))
    application.add_handler(CommandHandler("help", help_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    if ALLOWED_USER_IDS:
        print(f"Telegram metadata bot whitelist enabled for user IDs: {sorted(ALLOWED_USER_IDS)}")
    else:
        print("Telegram metadata bot whitelist disabled (all users allowed)")
    print("Telegram metadata bot is running (long polling)...")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
