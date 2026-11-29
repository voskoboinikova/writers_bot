# Telegram Metadata Bot

This folder contains a Telegram bot that generates metadata from pasted text.

The bot uses shared metadata generation code from `metadata_lib/` in the project root.

Output:
- SEO Title
- SEO Description
- Tags


## Setup

Fresh clone quickstart:

1. Install dependencies from project root:

```bash
uv sync
```

2. Create your local bot env file:

```bash
cp .env.bot.example .env.bot
```

3. Edit `.env.bot` and set at least `TELEGRAM_BOT_TOKEN`.

4. Choose one LLM option in `.env.bot`:
- Local Ollama: keep `LLM_API_BASE=http://localhost:11434/v1` and run `ollama serve`.
- Hosted provider: set your provider `LLM_API_KEY`, `LLM_API_BASE`, and `LLM_MODEL`.

Ollama command note:
- Use `ollama serve`.
- Keep it running in a separate terminal while the bot is running.

5. Run the bot:

```bash
uv run python telegram_metadata_bot/bot.py
```

Detailed variables:

1. In `.env.bot` (project root), set:

```dotenv
TELEGRAM_BOT_TOKEN=your_bot_token
# Optional whitelist (comma-separated Telegram user IDs)
# TELEGRAM_ALLOWED_USER_IDS=123456789,987654321
```

2. Ensure LLM settings are configured in `.env.bot` (Ollama or hosted provider).

Note: for the bot, `.env` is not required. The bot loads `.env.bot` first and only uses `.env` as an optional fallback for backward compatibility.

## Run

From project root:

```bash
uv run python telegram_metadata_bot/bot.py
```

If you use local Ollama, start it first in another terminal:

```bash
ollama serve
```

## Minimal files for a standalone bot repo

If you split this into a separate repository, keep these paths together:

- `telegram_metadata_bot/`
- `metadata_lib/`
- `prompts/`
- `pyproject.toml`
- `.env.bot.example`

Then create your local `.env.bot` and run the bot from repository root.

## Telegram usage

- Send `/start` to see basic instructions and your Telegram user ID.
- Paste any text message.
- Bot replies with generated metadata.

## Notes

- Bot works only while process is running.
- For public availability, deploy as a worker process (Render/Railway/etc.).
