"""General commands for Mitray: clean, hello, ping and the booru image search (r34).

The r34 search is fuzzy and forgiving. It normalises the way people actually
type tags — joining multi-word names with "_" ("erza scarlet" -> "erza_scarlet"),
stripping parenthetical qualifiers ("erza_scarlet_(fairy_tail)" -> "erza_scarlet")
and splitting merged compound words ("fairytail" -> "fairy_tail") — then retries
with `*tag*` wildcard containment, and falls back to Gelbooru when API
credentials are configured.
"""

import asyncio
import json
import os
import random
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands
from dotenv import load_dotenv

ASSETS = Path(__file__).resolve().parent.parent / "assets"

BOT_UA = "MitrayBot/2.0 (https://github.com/f87shujin/Mitray)"

DANBOORU_URL = "https://danbooru.donmai.us/posts.json"
GELBOORU_URL = "https://gelbooru.com/index.php"

MAX_RESULTS = 10
RATING_COLORS = {"e": 0xE74C3C, "q": 0xF39C12, "s": 0x27AE60, "g": 0x27AE60}


class SearchError(Exception):
    """Raised when an image source fails or returns an unusable response."""


async def _get_json(session: aiohttp.ClientSession, url: str, params: dict):
    async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=25)) as resp:
        if resp.status == 429:
            raise SearchError("That site is rate-limiting right now — try again in a minute.")
        text = await resp.text()
        if resp.status != 200:
            # Danbooru reports useful reasons in its JSON error body
            detail = ""
            try:
                err = json.loads(text)
                detail = f" ({err.get('message') or err.get('error')})"
            except Exception:
                pass
            raise SearchError(f"{url.split('/')[2]} returned status {resp.status}.{detail}")
        try:
            return json.loads(text)
        except Exception:
            raise SearchError("Received an invalid response from the site.")


async def danbooru_search(session: aiohttp.ClientSession, tags: list[str], limit: int,
                          wildcard: bool = False) -> list[dict]:
    """Fetch posts from Danbooru.

    Constraints for logged-out API users (from Danbooru's own cheatsheet):
      * at most **2 search terms** per query — metatags count too,
      * `*` is the wildcard character (`*tag*` = tags containing "tag");
        `~` is a disjunctive (OR) operator, *not* a wildcard,
      * `order:random` is expensive and frequently times out for anonymous
        users, so we fetch the newest posts and let the caller shuffle.

    With `wildcard=True` every tag is wrapped in `*...*`, which is what lets
    the command return results even when the exact tag name is unknown.
    """
    tags = [t for t in tags if t][:2]  # hard 2-term limit for anonymous users
    processed = [f"*{t}*" for t in tags] if wildcard else list(tags)
    params = {"tags": " ".join(processed), "limit": str(limit)}
    data = await _get_json(session, DANBOORU_URL, params)
    if not isinstance(data, list):
        raise SearchError("Danbooru returned an unexpected response.")
    return [p for p in data if p.get("file_url")]


async def gelbooru_search(session: aiohttp.ClientSession, tags: list[str], limit: int,
                          api_key: str, user_id: str) -> list[dict]:
    """Fetch random posts from Gelbooru (requires API key + user id)."""
    params = {
        "page": "dapi", "s": "post", "q": "index",
        "tags": "+".join(tags) + "+sort:random",
        "limit": str(limit), "json": "1",
        "api_key": api_key, "user_id": user_id,
    }
    async with session.get(GELBOORU_URL, params=params,
                           timeout=aiohttp.ClientTimeout(total=25)) as resp:
        if resp.status == 401:
            raise SearchError(
                "Gelbooru rejected the configured API key/user id — they look expired. "
                "Refresh GELBOORU_API_KEY / GELBOORU_USER_ID in .env (Danbooru works without any key).")
        if resp.status != 200:
            raise SearchError(f"Gelbooru returned status {resp.status}.")
        try:
            data = await resp.json(content_type=None)
        except Exception:
            raise SearchError("Received an invalid response from Gelbooru.")
    posts = data.get("post") if isinstance(data, dict) else None
    if posts is None:
        return []
    if isinstance(posts, dict):  # single result comes back as an object
        posts = [posts]
    return [p for p in posts if p.get("file_url")]


class BotCommands(commands.Cog):
    """Main commands for the Mitray Discord bot"""

    def __init__(self, bot):
        self.bot = bot
        # Load environment variables for API keys
        load_dotenv()

    # ------------------------------------------------------------------ fun

    @commands.command(name="clean", aliases=["purge", "clear"])
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True)
    async def clean(self, ctx: commands.Context, count: int):
        """Delete the previous `count` messages in this channel, with a sweep GIF."""
        if not 1 <= count <= 100:
            await ctx.send(embed=discord.Embed(
                title="❌ Bad range",
                description="Please pick a number between 1 and 100.",
                color=0xE74C3C))
            return

        gif_path = ASSETS / "clean_sweep.gif"
        if gif_path.exists():
            await ctx.send(file=discord.File(gif_path, filename="clean.gif"))
            await asyncio.sleep(1.2)
        # purge removes the command message, the GIF message and `count` older ones
        await ctx.channel.purge(limit=count + 2)

    @commands.command(name="hello")
    async def hello(self, ctx: commands.Context):
        """Responds with a greeting."""
        embed = discord.Embed(
            title="Hello! 👋",
            description=f"I'm **Mitray**. Try `mit help` to see everything I can do.",
            color=0x5865F2)
        embed.set_thumbnail(url=ctx.me.display_avatar.url)
        await ctx.send(embed=embed)

    @commands.command(name="ping")
    async def ping(self, ctx: commands.Context):
        """Check whether the bot is responsive."""
        ms = round(self.bot.latency * 1000)
        color = 0x27AE60 if ms < 150 else (0xF39C12 if ms < 300 else 0xE74C3C)
        await ctx.send(embed=discord.Embed(
            title="🏓 Pong!",
            description=f"Gateway latency: **{ms} ms**",
            color=color))

    # ----------------------------------------------------------------- r34

    @staticmethod
    def _compound_splits(word: str, max_tries: int = 4) -> list[str]:
        """Guess underscore insertions for merged words like "fairytail".

        Danbooru tags are snake_case, so a typed compound like "fairytail"
        never matches the real tag "fairy_tail". Trying split points closest
        to the middle first recovers it ("fair_ytail" misses, "fairy_tail"
        hits). Both halves must be at least 3 characters long.
        """
        n = len(word)
        positions = sorted(range(3, n - 2), key=lambda i: abs(i - n / 2))
        return [f"{word[:i]}_{word[i:]}" for i in positions[:max_tries]]

    @staticmethod
    def _exact_candidates(tags: list[str]) -> list[list[str]]:
        """Ordered, deduplicated exact-tag queries to try for typed tags.

        Covers the ways people actually type character names:
          * the tags as typed          -> "fairy tail"
          * spaces joined with "_"     -> "erza scarlet" -> "erza_scarlet"
          * qualifiers stripped        -> "erza_scarlet_(fairy_tail)" -> "erza_scarlet"
          * compound words split       -> "fairytail" -> "fairy_tail"
        """
        queries: list[list[str]] = []
        seen: set[tuple[str, ...]] = set()

        def add(query: list[str]):
            query = [t for t in query if t]
            if not query:
                return
            key = tuple(query)
            if key not in seen:
                seen.add(key)
                queries.append(query)

        base = tags[:2]
        add(base)
        if len(tags) >= 2:
            add(["_".join(tags[:2])])
        add([t.split("(")[0].strip("_") for t in base])
        if len(base) == 1 and "_" not in base[0] and len(base[0]) >= 6:
            for split in BotCommands._compound_splits(base[0]):
                add([split])
        return queries

    async def _search(self, session, tags, count, api_key, user_id):
        """Try Danbooru with progressively looser matching, then Gelbooru.

        Candidate queries, in order (each costs one request, with a short
        pause between attempts to stay polite):
          1. exact-tag variants of the typed tags (see _exact_candidates:
             as typed, underscore-joined, qualifier-stripped, compound-split)
          2. the same variants wrapped in `*...*` — fuzzy containment
          3. first tag with its last character dropped, wrapped in `*` —
             catches trailing typos ("touhoo" -> "*touho*" finds touhou)
          4. first tag only, fuzzy — last resort when a second tag poisons
             the combined query

        Returns (posts, source_name, fuzzy_used). Raises SearchError when
        every attempt failed technically.
        """
        limit = max(15, count * 3)
        last_error: SearchError | None = None

        exact = BotCommands._exact_candidates(tags)
        candidates: list[tuple[list[str], bool]] = [(q, False) for q in exact]
        candidates += [(q, True) for q in exact[:3]]
        if tags and len(tags[0]) > 4:
            candidates.append(([tags[0][:-1]], True))
        if tags:
            candidates.append(([tags[0]], True))

        # dedupe while preserving order, and cap the number of attempts
        seen: set = set()
        ordered: list[tuple[list[str], bool]] = []
        for cand in candidates:
            key = (tuple(cand[0]), cand[1])
            if key not in seen:
                seen.add(key)
                ordered.append(cand)
        ordered = ordered[:8]

        for i, (query_tags, wildcard) in enumerate(ordered):
            if i:
                await asyncio.sleep(0.8)
            try:
                posts = await danbooru_search(session, query_tags, limit, wildcard=wildcard)
            except SearchError as err:
                last_error = err
                continue
            if posts:
                return posts, "Danbooru", wildcard

        if api_key and user_id:
            posts = await gelbooru_search(session, tags, limit, api_key, user_id)
            return posts, "Gelbooru", False

        if last_error:
            raise last_error
        return [], None, False

    @commands.command(name="r34", aliases=["booru", "imgsearch"])
    async def r34(self, ctx: commands.Context, *args):
        """Search booru image boards by tags and send random results.

        Usage: mit r34 tag1 tag2 ... [n]
        Examples: mit r34 cat 5 | mit r34 erza scarlet | mit r34 fairytail

        Tags do not need to be exact. The search normalises how you type them
        (spaces become underscores, "fairytail" finds "fairy_tail", trailing
        typos are forgiven) and retries with partial (*tag*) matching.
        Danbooru allows up to 2 tags per search for anonymous users.
        """
        if not args:
            await ctx.send(embed=discord.Embed(
                title="❌ Usage",
                description="`mit r34 tag1 tag2 ... [n]`\n"
                            f"*Example:* `mit r34 cat 5` (up to {MAX_RESULTS} results)",
                color=0xE74C3C))
            return

        note = ""
        if args[-1].isdigit():
            *tags, num_str = args
            count = int(num_str)
            if count < 1:
                await ctx.send(embed=discord.Embed(
                    title="❌ Bad count", description="Need at least 1 result.", color=0xE74C3C))
                return
            if count > MAX_RESULTS:
                count = MAX_RESULTS
                note = f"*(capped at {MAX_RESULTS} results per request)*"
        else:
            tags = list(args)
            count = 1

        tags = [t.lower().strip() for t in tags if t.strip()]
        if not tags:
            await ctx.send(embed=discord.Embed(
                title="❌ No tags", description="Give me at least one tag to search for.",
                color=0xE74C3C))
            return
        if len(tags) > 2:
            tags = tags[:2]
            note = (note + " " if note else "") + \
                "*(Danbooru allows 2 tags per anonymous search — used the first two)*"

        api_key = os.getenv("GELBOORU_API_KEY")
        user_id = os.getenv("GELBOORU_USER_ID")

        loading = await ctx.send(embed=discord.Embed(
            title="🎲 Searching…",
            description=f"Tags: `{' '.join(tags)}` — looking for **{count}** random result(s).",
            color=0x5865F2))

        async with aiohttp.ClientSession(headers={"User-Agent": BOT_UA}) as session:
            try:
                posts, source, wildcard = await self._search(session, tags, count, api_key, user_id)
            except SearchError as err:
                await loading.edit(embed=discord.Embed(
                    title="❌ Search failed", description=str(err), color=0xE74C3C))
                return
            except Exception:
                await loading.edit(embed=discord.Embed(
                    title="❌ Search failed",
                    description="Something went wrong while talking to the image board.",
                    color=0xE74C3C))
                return

        if not posts:
            await loading.edit(embed=discord.Embed(
                title="😕 No results",
                description=f"Nothing found for `{' '.join(tags)}` — even with fuzzy "
                            f"partial matching.\nTry different or fewer tags.",
                color=0xF39C12))
            return

        selected = random.sample(posts, min(count, len(posts)))

        # summary
        summary = discord.Embed(
            title="🎲 Booru search",
            description=f"Tags: `{' '.join(tags)}` — **{len(selected)}** random result(s) "
                        f"from **{source}**.{note}",
            color=0x5865F2)
        if wildcard:
            summary.description += "\nℹ️ No exact tag match, so partial (`*tag*`) matching was used."
        if not getattr(ctx.channel, "is_nsfw", lambda: False)() and any(
                p.get("rating") == "e" for p in selected):
            summary.description += "\n⚠️ Some results are explicit — consider an NSFW channel."
        summary.set_footer(text=f"via {source}")
        await loading.edit(embed=summary)

        for i, post in enumerate(selected, 1):
            rating = (post.get("rating") or "?").lower()
            embed = discord.Embed(color=RATING_COLORS.get(rating, 0x5865F2))
            embed.set_image(url=post["file_url"])
            embed.set_footer(
                text=f"{i}/{len(selected)} • post {post.get('id', '?')} • "
                     f"rating {rating.upper()} • {post.get('tag_count', '?')} tags • via {source}")
            await ctx.send(embed=embed)


async def setup(bot):
    """Async setup function to add the cog to the bot."""
    await bot.add_cog(BotCommands(bot))