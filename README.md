# Mitray 🤖

A multi-purpose Discord bot: image search (with fuzzy booru lookup), an
animated **kiss** feature, music playback, AI chat, Google image search, and
server fun commands.

**Command prefix:** `mit ` (with a trailing space, e.g. `mit ping`). The prefix
and command names are **case-insensitive** — `MIT ping`, `Mit PING`, `miT Ping`
all work, and @-mentions work too.

## 🚀 Quick start

1. **Create the bot application** in the
   [Discord Developer Portal](https://discord.com/developers/applications):
   - Enable **Message Content Intent** (Bot → Privileged Gateway Intents).
   - Invite it with the `bot` + `applications.commands`-style scopes; it needs
     *Send Messages*, *Embed Links*, *Attach Files*, *Manage Messages* (for
     `mit clean`), and *Connect*/*Speak* for music.

2. **Configure environment:**
   ```bash
   copy .env.example .env    # Windows  (cp .env.example .env on Linux/macOS)
   ```
   Fill in at least `DISCORD_TOKEN`. Everything else is optional — see the
   comments in `.env.example`.

3. **Install dependencies** (Python 3.10+; ffmpeg must be on PATH for music):
   ```bash
   pip install -r requirements.txt
   ```

4. **Run:**
   ```bash
   python main.py
   ```

> 🔐 **Security note:** an old DeepSeek API key was hardcoded in `cogs/ai.py`
> and committed to this public repo. It has been removed; if you ever used
> that key, rotate it in the DeepSeek console — treat it as leaked.

## 📖 Commands

| Command | Aliases | What it does |
|---|---|---|
| `mit r34 <tags> [n]` | `booru`, `imgsearch` | Booru image search (Danbooru). **Forgiving search:** `erza scarlet` → `erza_scarlet`, `fairytail` → `fairy_tail`, parenthetical qualifiers are stripped and typos are auto-retried with wildcard matching. Optional result count, capped at 10. |
| `mit rps` | `rockpaperscissors`, `rpsgame` | Opens a button panel — click **Rock / Paper / Scissors** to play a round (animated reveal; if no choice is made within 60 s the round is cancelled). `mit rps rock` (or `r`/`p`/`s`) plays instantly. Your record persists across restarts. |
| `mit rpsstats` | `rpscore`, `rpsscore` | Show your (or someone's) RPS wins/losses/draws and win rate. |
| `mit ship [@a] [@b]` | `shipp`, `love` | Ship two users (or a random partner) with a stable compatibility percentage and a ship name. |
| `mit poll "Question \| opt1 \| opt2"` | `polls` | Reaction poll — vote with the number emojis. |
| `mit kiss [@user] [gif-url]` | `smooch`, `mlem` | Renders an animated GIF where the overlay swoops in and aggressively pecks the target's avatar, with heart bursts. Pass a GIF URL or attach a GIF to the message; no target = kiss yourself. |
| `mit img <query>` | — | Google image search. |
| `mit gif <query>` | — | Google animated GIF search. |
| `mit play <query>` | — | Play a YouTube track (queues). |
| `mit spotify <playlist-url>` | — | Enqueue all tracks of a public Spotify playlist. |
| `mit next` / `mit loop` / `mit unloop` / `mit stop` | — | Playback controls. |
| `mit join` / `mit leave` | — | Bot joins/leaves your voice channel. |
| `mit clean <1-100>` | `purge`, `clear` | Bulk-delete messages (with a sweep animation 😉). |
| `mit ping` | — | Show websocket latency. |
| `mit hello` | — | Say hi. |
| `mit show this guy the meeting` | — | The classic. |
| `mit rr` | `rs`, `roulette` | Russian roulette (bot's own brand of chaos). |
| `mit points` / `mit leaderboard` | `lb` | Server points and leaderboard. |
| `mit aistatus` | — | Show whether AI chat is configured. |

Unknown commands get a "did you mean …?" suggestion.

## 🧩 Cogs

| File | Contents |
|---|---|
| `cogs/commands.py` | clean, hello, ping, r34 (fuzzy booru search) |
| `cogs/kiss.py` | kiss feature + the GIF compositor |
| `cogs/google.py` | img/gif via Google Custom Search |
| `cogs/music.py` | YouTube/Spotify voice playback |
| `cogs/ai.py` | DeepSeek-powered channel chat |
| `cogs/fun.py` | show, rr, points, leaderboard, ship, poll |
| `cogs/rps.py` | rock-paper-scissors: generated animations + persistent score |

## 🛠️ Assets

`assets/` contains generated media (sweep GIF, meeting GIF, kiss heart PNG).
They can be regenerated with:

```bash
python tools/make_assets.py
```

## 🔧 Troubleshooting

- **Bot doesn't respond** — check the prefix (`mit `, note the space; casing
  doesn't matter) and that Message Content Intent is enabled.
- **`mit r34` finds nothing** — the bot already normalises how you type tags
  (spaces become underscores, compound words like `fairytail` are split into
  `fairy_tail`, `(qualifier)` parts are stripped) and retries with fuzzy
  wildcard matching before giving up; try fewer or simpler tags.
- **`mit kiss` can't fetch a GIF** — pass the *direct* link to the image file
  (not a web page URL), or attach the GIF to the message instead.
- **Music fails** — see [MUSIC_SETUP.md](MUSIC_SETUP.md) (ffmpeg + yt-dlp).
- **Logs** — `bot.log` (rotating, 2 MB × 3 files).