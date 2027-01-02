import os
import sys
import asyncio
import difflib

import discord
from discord.ext import commands
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Windows consoles may use a non-UTF8 code page; keep emoji/log output safe.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Logging setup: console + rotating file
log_dir = Path(__file__).resolve().parent
log_file = log_dir / "bot.log"
logger = logging.getLogger()
logger.setLevel(logging.DEBUG)
fmt = logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s")
ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
ch.setFormatter(fmt)
fh = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
fh.setLevel(logging.DEBUG)
fh.setFormatter(fmt)
logger.addHandler(ch)
logger.addHandler(fh)

# reduce overly noisy loggers if needed
logging.getLogger("discord").setLevel(logging.INFO)
logging.getLogger("asyncio").setLevel(logging.INFO)
from dotenv import load_dotenv


def load_token() -> str:
    load_dotenv()
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        print("ERROR: DISCORD_TOKEN is not set. Create a .env file (see .env.example).", file=sys.stderr)
        sys.exit(1)
    return token


PREFIX = "mit "


def _prefix(bot: commands.Bot, message: discord.Message):
    """Case-insensitive prefix: MIT / Mit / MiT / mit all work.

    Returns the prefix exactly as typed so the internal string matcher
    consumes it; command names themselves are matched case-insensitively
    because the Bot is created with case_insensitive=True. Mentions of the
    bot still work via when_mentioned_or.
    """
    content = message.content or ""
    if len(content) > len(PREFIX) and content[:len(PREFIX)].lower() == PREFIX:
        return content[:len(PREFIX)]
    return commands.when_mentioned_or(PREFIX)(bot, message)


def create_bot() -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True  # Enable reading message content for prefix commands
    intents.voice_states = True     # Enable voice state updates
    intents.guilds = True           # Enable guild events
    bot = commands.Bot(command_prefix=_prefix, case_insensitive=True, intents=intents)

    @bot.event
    async def on_ready():
        assert bot.user is not None
        logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id)
        logger.info("Bot is ready. Prefix: 'mit ' (any casing)")
        logger.info("Commands: %s", ", ".join(sorted(cmd.name for cmd in bot.commands)))
        logger.info("Cogs: %s", ", ".join(bot.cogs.keys()))

    @bot.event
    async def on_command_error(ctx: commands.Context, error: commands.CommandError):
        """Friendly, global command error handling."""
        original = getattr(error, "original", error)  # unwrap CommandInvokeError

        if isinstance(error, commands.CommandNotFound):
            known = [c.name for c in bot.commands]
            closest = difflib.get_close_matches(ctx.invoked_with or "", known, n=1)
            hint = f" Did you mean `{closest[0]}`?" if closest else ""
            message = f"❌ Unknown command `{ctx.invoked_with}`.{hint} Try `mit help`."
        elif isinstance(error, commands.MissingRequiredArgument):
            message = f"❌ Missing argument: `{error.param.name}`.\nUsage: `{ctx.clean_prefix}{ctx.command.signature}`"
        elif isinstance(error, commands.CommandOnCooldown):
            message = f"⏳ Slow down! Try again in **{error.retry_after:.1f}s**."
        elif isinstance(error, commands.CheckFailure):
            message = "🚫 You don't have permission to use that command."
        elif isinstance(error, (commands.UserInputError, commands.BadArgument)):
            message = f"❌ {original}"
        else:
            logger.exception("Unhandled error in command %s", ctx.command, exc_info=original)
            message = "💥 Something went wrong running that command. The error was logged."

        try:
            await ctx.send(message)
        except discord.HTTPException:
            pass

    return bot


def ensure_opus_available() -> bool:
    """Try to ensure the libopus library is available for voice.

    Returns True if an Opus implementation is loaded, False otherwise.
    """
    try:
        if discord.opus.is_loaded():
            logger.info("Opus library already loaded for voice")
            return True
    except Exception:
        # older/alternate builds may not expose is_loaded the same way
        pass

    candidates = [
        "libopus-0.dll",
        "libopus.dll",
        "opus.dll",
        "libopus-0",
        "opus",
    ]
    for cand in candidates:
        try:
            discord.opus.load_opus(cand)
            logger.info("Loaded Opus library from: %s", cand)
            return True
        except Exception:
            continue

    logger.warning("Opus audio library not found. Voice audio will be silent until Opus is installed.")
    logger.warning("On Windows, place a copy of libopus-0.dll on your PATH or into the venv Scripts folder.")
    logger.warning("You can also try: pip install opuslib  (may provide a Python wrapper but a DLL is still typically required)")
    return False


async def load_cogs(bot: commands.Bot) -> None:
    """Load all cogs (command modules)."""
    cog_modules = [
        "cogs.commands",
        "cogs.music",
        "cogs.fun",
        "cogs.ai",
        "cogs.google",
        "cogs.kiss",
        "cogs.rps",
    ]
    for mod_name in cog_modules:
        try:
            await bot.load_extension(mod_name)
            logger.info("Loaded cog %s", mod_name)
        except Exception:
            logger.exception("Failed to load cog %s", mod_name)


async def main() -> None:
    """Main function to run the bot"""
    token = load_token()
    bot = create_bot()
    
    # Load all cogs before starting the bot
    await load_cogs(bot)
    
    # Start the bot
    await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
