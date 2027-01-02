"""Rock–Paper–Scissors against Mitray — a visual, button-driven game.

`mit rps` opens a panel with three buttons (Rock / Paper / Scissors). Click one
to play a round; the panel flips to the result and the bot posts an animation
rendered on the fly with Pillow — no external GIF assets needed. If nobody
clicks within ROUND_TIMEOUT seconds the round is cancelled automatically.

`mit rps rock|paper|scissors` (aliases r / p / s) still plays instantly.
Each user's wins/losses/draws are kept in memory and persisted to
cogs/rps_scores.json (same pattern as the fun cog's points file).
`mit rpsstats` inspects the records.
"""

import io
import json
import logging
import os
import random
from pathlib import Path

import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger("mitray.rps")

SCORES_FILE = Path(__file__).parent / "rps_scores.json"

MOVES = ("rock", "paper", "scissors")
ALIASES = {"r": "rock", "p": "paper", "s": "scissors"}
BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
MOVE_LABEL = {"rock": "Rock", "paper": "Paper", "scissors": "Scissors"}
RESULT_TEXT = {
    "win": ("🎉 You win!", (46, 204, 113)),
    "loss": ("😈 The bot wins!", (231, 76, 60)),
    "draw": ("🤝 It's a draw!", (241, 196, 15)),
}

ROUND_TIMEOUT = 60  # seconds before an unclaimed round is cancelled


def decide(user_move: str, bot_move: str) -> str:
    """Return "win" | "loss" | "draw" from the player's perspective."""
    if user_move == bot_move:
        return "draw"
    return "win" if BEATS[user_move] == bot_move else "loss"


# ---------------------------------------------------------------------------
# pure rendering (no discord objects) - testable on its own
# ---------------------------------------------------------------------------

def _load_font(size: int):
    """Best-effort TTF lookup with a safe fallback."""
    for name in ("arial.ttf", "segoeui.ttf", "calibri.ttf"):
        path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                pass
    try:
        return ImageFont.truetype("arial.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _draw_move(draw: ImageDraw.ImageDraw, move: str, cx: int, cy: int, r: int,
               dim: bool = False):
    """Draw a simple rock/paper/scissors icon centered at (cx, cy)."""
    if dim:
        base, edge = (64, 68, 84), (48, 52, 66)
    else:
        base, edge = (222, 226, 236), (120, 126, 142)

    if move == "rock":
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=base, outline=edge,
                     width=max(2, r // 10))
        for dx in (-0.5, 0.0, 0.5):
            draw.ellipse([cx + dx * r - r * 0.24, cy - r * 0.8,
                          cx + dx * r + r * 0.24, cy - r * 0.32],
                         fill=edge if dim else (168, 174, 188))
    elif move == "paper":
        box = [cx - int(r * 0.9), cy - r, cx + int(r * 0.9), cy + r]
        width = max(2, r // 10)
        if hasattr(draw, "rounded_rectangle"):  # Pillow >= 8.2
            draw.rounded_rectangle(box, radius=max(3, r // 7), fill=base,
                                   outline=edge, width=width)
        else:
            draw.rectangle(box, fill=base, outline=edge, width=width)
        for fy in (-0.35, 0.0, 0.35):
            draw.line([cx - r * 0.55, cy + fy * r, cx + r * 0.55, cy + fy * r],
                      fill=edge, width=2)
    else:  # scissors: crossed blades + handles
        w = max(3, r // 7)
        draw.line([cx - r * 0.75, cy - r * 0.85, cx + r * 0.45, cy + r * 0.35],
                  fill=base, width=w)
        draw.line([cx + r * 0.75, cy - r * 0.85, cx - r * 0.45, cy + r * 0.35],
                  fill=base, width=w)
        hw = max(2, r // 11)
        draw.ellipse([cx - r * 0.72, cy + r * 0.3, cx - r * 0.28, cy + r * 0.85],
                     outline=base, width=hw)
        draw.ellipse([cx + r * 0.28, cy + r * 0.3, cx + r * 0.72, cy + r * 0.85],
                     outline=base, width=hw)


def render_rps_gif(user_move: str, bot_move: str, outcome: str, width: int = 440) -> bytes:
    """Render the shake → countdown → reveal animation and return GIF bytes."""
    W = width
    H = int(width * 0.55)

    big = _load_font(max(16, W // 20))
    mid = _load_font(max(13, W // 28))
    small = _load_font(max(11, W // 36))

    top, bottom = (18, 20, 34), (40, 24, 56)
    strip = Image.new("RGB", (1, H))
    px = strip.load()
    for y in range(H):
        t = y / max(1, H - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    bg = strip.resize((W, H))

    def text_at(d, text, cx, y, font, fill=(255, 255, 255)):
        bbox = d.textbbox((0, 0), text, font=font)
        d.text((cx - (bbox[2] - bbox[0]) // 2, y), text, font=font, fill=fill)

    frames: list[tuple[Image.Image, int]] = []

    # phase 1: the shake — a ghost move flickers behind the question mark
    for i in range(6):
        img = bg.copy()
        d = ImageDraw.Draw(img)
        _draw_move(d, MOVES[i % len(MOVES)], W // 2, int(H * 0.52), W // 9, dim=True)
        text_at(d, "?", W // 2, int(H * 0.52) - W // 14, big)
        text_at(d, "Rock… Paper… Scissors…?", W // 2, 12, mid, (206, 210, 224))
        frames.append((img, 170))

    # phase 2: countdown
    for n in ("3", "2", "1"):
        img = bg.copy()
        d = ImageDraw.Draw(img)
        text_at(d, n, W // 2, int(H * 0.3), big)
        text_at(d, "get ready…", W // 2, 12, mid, (206, 210, 224))
        frames.append((img, 230))

    # phase 3: reveal — your throw vs the bot's throw
    img = bg.copy()
    d = ImageDraw.Draw(img)
    r = W // 8
    mid_y = int(H * 0.44)
    left_x, right_x = int(W * 0.27), int(W * 0.73)
    _draw_move(d, user_move, left_x, mid_y, r)
    _draw_move(d, bot_move, right_x, mid_y, r)
    text_at(d, "YOU", left_x, mid_y + r + 10, small, (206, 210, 224))
    text_at(d, "BOT", right_x, mid_y + r + 10, small, (206, 210, 224))
    text_at(d, "VS", W // 2, mid_y - getattr(small, "size", 12), small, (150, 155, 170))
    label, color = RESULT_TEXT[outcome]
    banner_h = 36
    d.rectangle([0, H - banner_h, W, H], fill=color)
    bbox = d.textbbox((0, 0), label, font=mid)
    text_at(d, label, W // 2, H - banner_h + (banner_h - (bbox[3] - bbox[1])) // 2 - bbox[1], mid)
    frames.append((img, 1400))

    buf = io.BytesIO()
    imgs = [f for f, _ in frames]
    durations = [d for _, d in frames]
    imgs[0].save(buf, format="GIF", save_all=True, append_images=imgs[1:],
                 duration=durations, loop=0)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Discord UI: the move-selection panel
# ---------------------------------------------------------------------------

class RPSView(discord.ui.View):
    """The Rock / Paper / Scissors panel shown by `mit rps`.

    Only the player who ran the command can click; anyone else gets an
    ephemeral notice. If nobody clicks within ROUND_TIMEOUT the round is
    cancelled and the panel is updated to say so.
    """

    def __init__(self, cog: "RPS", ctx: commands.Context):
        super().__init__(timeout=ROUND_TIMEOUT)
        self.cog = cog
        self.ctx = ctx
        self.player_id = ctx.author.id
        self.message: discord.Message | None = None  # set after sending

    async def _resolve(self, interaction: discord.Interaction, move: str):
        try:
            player = interaction.user
            if player.id != self.player_id:
                await interaction.response.send_message(
                    f"Only {self.ctx.author.display_name} is playing this round.",
                    ephemeral=True)
                return
            self.stop()
            await self.cog._play_round(interaction, move)
        except Exception:
            # Never let an exception swallow the response — the client would
            # otherwise show "application did not respond in time".
            log.exception("rps: panel click failed")
            await self._safe_notice(interaction)

    async def _safe_notice(self, interaction: discord.Interaction,
                          text: str = "⚠️ Couldn't play that round — run `mit rps` to try again."):
        """Send a notice through whichever channel still accepts it, so the
        client always receives a response (no 3-second timeout)."""
        for send in (interaction.response.send_message, interaction.followup.send):
            try:
                await send(text, ephemeral=True)
                return
            except Exception:
                continue

    @discord.ui.button(label="Rock", emoji="✊", style=discord.ButtonStyle.blurple)
    async def rock(self, interaction: discord.Interaction,
                   button: discord.ui.Button):
        await self._resolve(interaction, "rock")

    @discord.ui.button(label="Paper", emoji="📄", style=discord.ButtonStyle.blurple)
    async def paper(self, interaction: discord.Interaction,
                    button: discord.ui.Button):
        await self._resolve(interaction, "paper")

    @discord.ui.button(label="Scissors", emoji="✂️", style=discord.ButtonStyle.blurple)
    async def scissors(self, interaction: discord.Interaction,
                       button: discord.ui.Button):
        await self._resolve(interaction, "scissors")

    async def on_timeout(self):
        """Nobody picked a move in time -> cancel the round gracefully."""
        if self.message is None:
            return
        try:
            await self.message.edit(
                embed=discord.Embed(
                    title="⏱️ Round cancelled",
                    description=(f"No move was picked within {ROUND_TIMEOUT}s — "
                                 "the game ended. Run `mit rps` to try again."),
                    color=0xF39C12),
                view=None)
        except discord.HTTPException:
            pass


# ---------------------------------------------------------------------------
# Discord cog
# ---------------------------------------------------------------------------

class RPS(commands.Cog):
    """Rock-paper-scissors against the bot: button panel + persistent score."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.scores: dict[int, dict[str, int]] = {}
        self._load_scores()

    def _load_scores(self):
        """Load records from the JSON file (string keys -> int user ids)."""
        try:
            if SCORES_FILE.exists():
                data = json.loads(SCORES_FILE.read_text(encoding="utf-8"))
                self.scores = {int(k): v for k, v in data.items()}
        except Exception as err:
            log.warning("Could not load RPS scores: %s", err)
            self.scores = {}

    def _save_scores(self):
        """Persist records (int keys -> strings for JSON)."""
        try:
            data = {str(k): v for k, v in self.scores.items()}
            SCORES_FILE.write_text(json.dumps(data), encoding="utf-8")
        except Exception as err:
            log.warning("Could not save RPS scores: %s", err)

    def _record(self, user_id: int, outcome: str) -> dict:
        rec = self.scores.setdefault(user_id, {"wins": 0, "losses": 0, "draws": 0})
        rec[{"win": "wins", "loss": "losses", "draw": "draws"}[outcome]] += 1
        return rec

    async def _play_round(self, source, move: str):
        """Resolve one round and post the animated result.

        `source` is either a commands.Context (instant play) or a button
        Interaction (panel play). For the panel path the interaction is
        acknowledged *before* the animation is rendered, so a slow render can
        never trigger Discord's 3-second "did not respond" timeout.
        """
        if isinstance(source, discord.Interaction):
            player = source.user
        else:
            player = source.author
        player_id = getattr(player, "id", 0)

        bot_move = random.choice(list(MOVES))
        outcome = decide(move, bot_move)
        rec = self._record(player_id, outcome)
        self._save_scores()

        title, color = RESULT_TEXT[outcome]
        embed = discord.Embed(
            title=f"🎮 Rock Paper Scissors — {title}",
            description=(f"You threw **{MOVE_LABEL[move]}**, "
                         f"the bot threw **{MOVE_LABEL[bot_move]}**."),
            color=discord.Color.from_rgb(*color))
        embed.add_field(name="Your record",
                        value=f"W:{rec['wins']} · L:{rec['losses']} · D:{rec['draws']}",
                        inline=False)

        if isinstance(source, discord.Interaction):  # button panel
            # Acknowledge + flip the panel first (fast), then render the GIF.
            try:
                await source.response.edit_message(embed=embed, view=None)
            except Exception:
                log.exception("rps: could not update the panel")
                try:
                    await source.response.send_message(embed=embed)
                except Exception:
                    log.exception("rps: could not send the result")
            gif_bytes = await self._render(move, bot_move, outcome)
            if gif_bytes:
                try:
                    await source.followup.send(
                        file=discord.File(io.BytesIO(gif_bytes), filename="rps.gif"))
                except Exception:
                    log.exception("rps: could not send the animation")
        else:  # plain command context (instant play)
            gif_bytes = await self._render(move, bot_move, outcome)
            if gif_bytes:
                await source.send(embed=embed,
                                 file=discord.File(io.BytesIO(gif_bytes),
                                                  filename="rps.gif"))
            else:
                await source.send(embed=embed)

    async def _render(self, move: str, bot_move: str, outcome: str):
        """Render the round animation off the event loop; None on failure."""
        try:
            return await self.bot.loop.run_in_executor(
                None, render_rps_gif, move, bot_move, outcome)
        except Exception:
            log.exception("rps animation failed")
            return None

    @commands.command(name="rps", aliases=["rockpaperscissors", "rpsgame"])
    @commands.cooldown(rate=1, per=2.5, type=commands.BucketType.user)
    async def rps(self, ctx: commands.Context, choice: str = None):
        """Play rock-paper-scissors against the bot.

        Usage: mit rps            -> opens the button panel (click a move)
               mit rps rock       -> instant round (aliases: r / p / s)
        The panel cancels itself after 60 seconds with no choice.
        Your record is saved between sessions.
        """
        if choice is None:
            embed = discord.Embed(
                title="✊📄✂️ Rock Paper Scissors",
                description=("Choose your move — the bot picks randomly.\n"
                             f"*No choice within {ROUND_TIMEOUT}s cancels the round.*"),
                color=0x5865F2)
            view = RPSView(self, ctx)
            message = await ctx.send(embed=embed, view=view)
            view.message = message
            return

        choice = ALIASES.get(choice.lower(), choice.lower())
        if choice not in MOVES:
            await ctx.send(embed=discord.Embed(
                title="❌ Bad move",
                description="Pick **rock**, **paper** or **scissors** (or `r` / `p` / `s`), "
                            "or run `mit rps` and click a button.",
                color=0xE74C3C))
            return

        await self._play_round(ctx, choice)

    @commands.command(name="rpsstats", aliases=["rpscore", "rpsscore"])
    async def rpsstats(self, ctx: commands.Context, member: discord.Member = None):
        """Show your (or someone's) rock-paper-scissors record.

        Usage: mit rpsstats [user]
        """
        target = member or ctx.author
        rec = self.scores.get(target.id, {"wins": 0, "losses": 0, "draws": 0})
        total = rec["wins"] + rec["losses"] + rec["draws"]
        rate = f"{100 * rec['wins'] / total:.0f}%" if total else "—"
        await ctx.send(embed=discord.Embed(
            title=f"✊📄✂️ {target.display_name}'s record",
            description=(f"{target.mention} played **{total}** round(s).\n"
                         f"Wins: **{rec['wins']}** · Losses: **{rec['losses']}** · "
                         f"Draws: **{rec['draws']}**\n"
                         f"Win rate: **{rate}**"),
            color=0x5865F2))


async def setup(bot: commands.Bot):
    await bot.add_cog(RPS(bot))