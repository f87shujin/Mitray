"""Kiss feature: composites an animated GIF over a user's avatar.

`mit kiss @user [gif-url]` downloads the target's avatar and a GIF (argument,
message attachment, or the built-in heart), then renders a loop where the GIF
swoops in and out repeatedly, "aggressively kissing" the avatar, with little
heart bursts on every smooch. Output is sent back as an animated GIF.

The compositing itself lives in :func:`compose_kiss_gif`, which is pure
Pillow (no Discord objects) so it can be unit-tested on its own.
"""

import asyncio
import io
import logging
import math
import random
import functools
import ssl
from pathlib import Path

import aiohttp
import discord
from discord.ext import commands
from PIL import Image, ImageDraw

log = logging.getLogger("mitray.kiss")

# Pillow-version-safe constants (Image.Resampling landed in Pillow 9.1 and
# Image.Dither may be absent on older installs — both used to crash the
# render and surface as an opaque "something went wrong").
_RESAMPLE = getattr(Image, "Resampling", Image)
_DITHER_NONE = getattr(getattr(Image, "Dither", None), "NONE", 0)

ASSETS = Path(__file__).resolve().parent.parent / "assets"
DEFAULT_OVERLAY = ASSETS / "kiss_heart.png"
# Folder you can drop your own kiss GIF(s) into on the server. The first
# image file found here becomes the default overlay for `mit kiss @user`
# (no URL needed). Falls back to the built-in heart when the folder is empty.
DEFAULT_GIF_DIR = ASSETS / "kiss_gifs"

BOT_UA = "MitrayBot/2.0 (https://github.com/f87shujin/Mitray)"
MAX_OVERLAY_BYTES = 10 * 1024 * 1024
MAX_GIF_BYTES = 7_500_000  # stay under Discord's 8 MB upload limit
ALLOWED_EXTENSIONS = {".gif", ".webp", ".png", ".jpg", ".jpeg"}

FLAVORS = [
    "*aggressive kissing noises*",
    "*smack smack smack*",
    "*mlem mlem mlem*",
    "🌪️💋 incoming!",
    "* kisses with full commitment *",
    "no personal space left unvisited",
]


class KissError(commands.UserInputError):
    """Friendly, user-facing error for the kiss command."""


# ---------------------------------------------------------------------------
# pure compositing (no discord imports) - testable on its own
# ---------------------------------------------------------------------------

def _gradient(size: int) -> Image.Image:
    top, bottom = (24, 10, 44), (74, 20, 62)
    strip = Image.new("RGB", (1, size))
    px = strip.load()
    for y in range(size):
        t = y / max(1, size - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((size, size))


def _heart_sprite(size: int) -> Image.Image:
    ss = 4
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = size * ss * 0.2
    cx, cy = size * ss / 2, size * ss / 2 - size * ss * 0.06
    d.ellipse([cx - 2 * r, cy - 2 * r, cx, cy], fill=(255, 90, 120, 255))
    d.ellipse([cx, cy - 2 * r, cx + 2 * r, cy], fill=(255, 90, 120, 255))
    d.polygon([(cx - 2 * r, cy - r * 0.4), (cx + 2 * r, cy - r * 0.4), (cx, cy + 2.1 * r)],
              fill=(255, 90, 120, 255))
    return img.resize((size, size), Image.LANCZOS)


def _circle_avatar(avatar: Image.Image, diameter: int) -> Image.Image:
    """Crop an image into a circle with a soft white ring."""
    ss = 4
    avatar = avatar.convert("RGBA").resize((diameter, diameter), Image.LANCZOS)
    mask = Image.new("L", (diameter * ss, diameter * ss), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, diameter * ss - 1, diameter * ss - 1], fill=255)
    mask = mask.resize((diameter, diameter), Image.LANCZOS)
    avatar.putalpha(mask)

    ring = Image.new("RGBA", (diameter + 16, diameter + 16), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse([2, 2, diameter + 13, diameter + 13],
                                 outline=(255, 255, 255, 235), width=6)
    ring.alpha_composite(avatar, (8, 8))
    return ring


def _overlay_frames(overlay: Image.Image, max_width: int, max_frames: int = 12) -> list[Image.Image]:
    """Extract (and shrink) the animation frames of the overlay image."""
    frames: list[Image.Image] = []
    n = getattr(overlay, "n_frames", 1)
    if n > 1:
        idxs = [round(i * (n - 1) / (max_frames - 1)) for i in range(max_frames)] \
            if n > max_frames else list(range(n))
        for i in dict.fromkeys(idxs):
            overlay.seek(i)
            frames.append(overlay.convert("RGBA"))
    else:
        frames.append(overlay.convert("RGBA"))

    scaled = []
    for f in frames:
        w = max_width
        h = max(1, round(f.height * w / f.width))
        scaled.append(f.resize((w, h), Image.LANCZOS))
    return scaled


def compose_kiss_gif(avatar_bytes: bytes, overlay_bytes: bytes, size: int = 512) -> bytes:
    """Render the kiss animation and return GIF bytes.

    The avatar sits in the middle; the overlay GIF flies in from the right,
    pecks the avatar three times (with heart bursts), pulls back, repeats,
    then rests on the avatar while hearts float away.
    """
    rng = random.Random()

    canvas_size = size
    avatar_d = int(canvas_size * 0.58)
    cx, cy = canvas_size // 2, int(canvas_size * 0.52)

    base = _gradient(canvas_size).convert("RGBA")
    avatar = _circle_avatar(Image.open(io.BytesIO(avatar_bytes)), avatar_d)
    avatar_x, avatar_y = cx - avatar.width // 2, cy - avatar.height // 2
    contact = (cx + int(avatar_d * 0.34), cy + int(avatar_d * 0.16))

    overlay = _overlay_frames(Image.open(io.BytesIO(overlay_bytes)),
                              max_width=int(canvas_size * 0.33))
    heart = _heart_sprite(int(canvas_size * 0.09))

    # --- build the motion timeline -------------------------------------
    start = (canvas_size + 140, cy + 70)
    back = (canvas_size - 20, cy + 80)
    steps: list[dict] = []

    def lerp(a, b, t):
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    # aggressive swoop-in
    for i in range(7):
        t = ((i + 1) / 7) ** 3
        steps.append({"pos": lerp(start, contact, t), "scale": 0.72 + 0.30 * t,
                      "rot": math.sin(i * 1.3) * 5, "burst": i == 6})
    # three peck cycles: smooch, pull back, repeat
    for _ in range(3):
        for sc, ro in ((1.20, -7), (1.02, 6), (1.16, -4)):
            steps.append({"pos": contact, "scale": sc, "rot": ro, "burst": sc == 1.20})
        for i in range(5):
            t = 1 - (1 - (i + 1) / 5) ** 3
            steps.append({"pos": lerp(contact, back, t), "scale": 1.16 - 0.34 * t,
                          "rot": math.cos(i) * 4, "burst": False})
    # finale: rest on the avatar, hearts float away
    for i in range(6):
        steps.append({"pos": contact, "scale": 1.14 + 0.03 * math.sin(i), "rot": -3,
                      "burst": i == 0})

    # --- render frames ---------------------------------------------------
    particles: list[dict] = []
    frames: list[Image.Image] = []

    for step_i, step in enumerate(steps):
        frame = base.copy()

        # avatar
        frame.alpha_composite(avatar, (avatar_x, avatar_y))

        # overlay GIF frame (cycled so the overlay keeps moving on its own)
        f = overlay[step_i % len(overlay)]
        w = max(1, int(f.width * step["scale"]))
        h = max(1, int(f.height * step["scale"]))
        f = f.resize((w, h), Image.LANCZOS)
        if step["rot"]:
            f = f.rotate(step["rot"], expand=True, resample=_RESAMPLE.BICUBIC)
        px = int(step["pos"][0] - f.width / 2)
        py = int(step["pos"][1] - f.height / 2)
        frame.alpha_composite(f, (px, py))

        # hearts
        if step["burst"]:
            for _ in range(6):
                particles.append({
                    "x": contact[0] + rng.uniform(-14, 14),
                    "y": contact[1] + rng.uniform(-10, 10),
                    "vx": rng.uniform(-2.2, 2.2),
                    "vy": rng.uniform(-4.5, -1.5),
                    "age": 0,
                    "life": rng.randint(5, 9),
                    "scale": rng.uniform(0.5, 1.1),
                })
        alive = []
        for p in particles:
            p["age"] += 1
            if p["age"] > p["life"]:
                continue
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] -= 0.25  # float upward
            alpha = max(0.0, 1 - p["age"] / p["life"])
            hs = max(4, int(heart.width * p["scale"]))
            sprite = heart.resize((hs, hs), Image.LANCZOS)
            a = sprite.getchannel("A").point(lambda v: int(v * alpha))
            sprite.putalpha(a)
            frame.alpha_composite(sprite, (int(p["x"] - hs / 2), int(p["y"] - hs / 2)))
            alive.append(p)
        particles = alive

        frames.append(frame.convert("RGB").quantize(colors=128, dither=_DITHER_NONE))

    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:],
                   duration=60, loop=0, disposal=2)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Discord cog
# ---------------------------------------------------------------------------

async def resolve_target(ctx: commands.Context, value: str):
    """Resolve a mention/ID/username to a Member, falling back to a plain User."""
    try:
        return await commands.MemberConverter().convert(ctx, value)
    except commands.BadArgument:
        try:
            return await commands.UserConverter().convert(ctx, value)
        except commands.BadArgument:
            raise KissError(f"I couldn't find a user called `{value}`.")


class Kiss(commands.Cog):
    """Kiss commands: animate a GIF over someone's avatar."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _download(self, url: str, what: str = "GIF") -> bytes:
        """Download with a browser User-Agent, retries, and an SSL fallback.

        Many GIF hosts reject generic bot User-Agents or serve an HTML page
        for page URLs instead of the image itself — both used to surface as
        an opaque "failed to retrieve gif".

        If strict TLS verification fails — common behind proxies or antivirus
        software that intercept HTTPS and report a certificate hostname
        mismatch — the request is retried once with verification relaxed so
        the asset still downloads.
        """
        headers = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
            "Accept": "image/*,*/*;q=0.8",
        }
        last_err: Exception | str | None = None
        for lenient in (False, True):
            connector = None
            if lenient:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                connector = aiohttp.TCPConnector(ssl=ctx)
            async with aiohttp.ClientSession(
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=20),
                    connector=connector) as session:
                for _ in range(2):
                    try:
                        async with session.get(url, max_redirects=4) as resp:
                            if resp.status != 200:
                                last_err = f"status {resp.status}"
                                continue
                            ctype = (resp.headers.get("Content-Type") or "").lower()
                            if ctype.startswith(("text/html", "text/plain")):
                                raise KissError(
                                    "That URL is a web page, not the image itself — "
                                    "use the direct link to the file.")
                            data = await resp.read()
                            if len(data) > MAX_OVERLAY_BYTES:
                                raise KissError(f"That {what} is too large (max 10 MB).")
                            return data
                    except KissError:
                        raise
                    except (aiohttp.ClientConnectorError, ssl.SSLError) as err:
                        # TLS / certificate problem — retry with verification off.
                        last_err = err
                        break
                    except Exception as err:
                        last_err = err
                        await asyncio.sleep(1.0)
        raise KissError(f"Could not download that {what} ({last_err}).")

    def _server_default_overlay(self) -> bytes | None:
        """Read the first image file the user placed in assets/kiss_gifs/."""
        if not DEFAULT_GIF_DIR.is_dir():
            return None
        for path in sorted(DEFAULT_GIF_DIR.iterdir()):
            if path.suffix.lower() in ALLOWED_EXTENSIONS and path.is_file():
                try:
                    return path.read_bytes()
                except OSError:
                    continue
        return None

    async def _fetch_overlay(self, ctx: commands.Context, url: str | None) -> bytes:
        """Get overlay bytes from: explicit URL > message attachment >
        server default (assets/kiss_gifs/) > built-in heart."""
        if url:
            if not url.lower().startswith(("http://", "https://")):
                raise KissError("That GIF URL doesn't look valid (needs http(s)://).")
            data = await self._download(url)
        else:
            attachment = next(
                (a for a in ctx.message.attachments
                 if Path(a.filename or "").suffix.lower() in ALLOWED_EXTENSIONS
                 or (a.content_type or "").startswith("image/")),
                None)
            if attachment is None:
                # no GIF supplied -> use a server-side default, else the heart
                local = self._server_default_overlay()
                if local is not None:
                    return local
                return DEFAULT_OVERLAY.read_bytes()
            if attachment.size > MAX_OVERLAY_BYTES:
                raise KissError("That attachment is too large (max 10 MB).")
            data = await attachment.read()

        try:
            Image.open(io.BytesIO(data)).verify()
        except Exception:
            raise KissError("That URL/attachment isn't a readable image or GIF.")
        return data

    async def _fetch_avatar(self, member) -> bytes:
        asset = getattr(member, "display_avatar", None)
        if asset is None:
            raise KissError("Couldn't fetch that user's avatar.")
        # Fetch through our own downloader (with the SSL fallback) instead of
        # Asset.read(), which uses the bot's strictly-verified session and
        # fails on machines behind a certificate-intercepting proxy.
        return await self._download(asset.replace(size=512, format="png").url,
                                    what="avatar")

    @commands.command(name="kiss", aliases=["smooch", "mlem"])
    @commands.cooldown(rate=1, per=6.0, type=commands.BucketType.user)
    async def kiss(self, ctx: commands.Context,
                   target: str | None = None, gif: str | None = None):
        """Kiss someone with an animated GIF.

        Usage: mit kiss [@user] [gif-url]
        You can also attach a GIF to the command message instead of a URL.
        Without a target you kiss yourself (self-care 💅).
        """
        # `mit kiss <url>` (no target) -> treat the first argument as the GIF
        if target and gif is None and target.lower().startswith(("http://", "https://")):
            target, gif = None, target

        member = await resolve_target(ctx, target) if target else None
        target = member or ctx.author
        loading = await ctx.send(embed=discord.Embed(
            title="💋 Composing…",
            description=f"Rendering an aggressive kiss for {target.mention}…",
            color=0xE75C9E))

        try:
            overlay_bytes = await self._fetch_overlay(ctx, gif)
            avatar_bytes = await self._fetch_avatar(target)
            loop = ctx.bot.loop
            gif_bytes = await loop.run_in_executor(
                None, functools.partial(compose_kiss_gif, avatar_bytes, overlay_bytes))
            if len(gif_bytes) > MAX_GIF_BYTES:
                gif_bytes = await loop.run_in_executor(
                    None, functools.partial(compose_kiss_gif, avatar_bytes, overlay_bytes, 384))
        except KissError as err:
            await loading.edit(embed=discord.Embed(title="❌ Kiss failed",
                                                   description=str(err), color=0xE74C3C))
            return
        except Exception as err:
            log.exception("kiss command failed")
            await loading.edit(embed=discord.Embed(
                title="❌ Kiss failed",
                description=(f"Something went wrong while rendering the GIF.\n"
                             f"`{type(err).__name__}: {str(err)[:160]}`"),
                color=0xE74C3C))
            return

        who = "yourself" if target.id == ctx.author.id else target.display_name
        caption = f"💋 **{ctx.author.display_name}** kisses **{who}**! {random.choice(FLAVORS)}"
        await ctx.send(content=caption,
                       file=discord.File(io.BytesIO(gif_bytes), filename="kiss.gif"))
        await loading.delete()


async def setup(bot: commands.Bot):
    await bot.add_cog(Kiss(bot))