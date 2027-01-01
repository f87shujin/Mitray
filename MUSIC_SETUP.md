# 🎵 Music Setup

## Overview

The music cog streams audio from **YouTube** (via `yt-dlp`) into voice channels,
and can enqueue **Spotify playlists** by resolving each track back to a YouTube
match. Playback requires `ffmpeg` on your PATH.

## 🔑 Required Credentials

Add these to your `.env` file:

```env
# Spotify (optional — only needed for `mit spotify <playlist-url>`)
SPOTIFY_CLIENT_ID=your_spotify_client_id_here
SPOTIFY_CLIENT_SECRET=your_spotify_client_secret_here
```

### Spotify API
1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Create a new app
3. Copy `Client ID` and `Client Secret`

## 🎮 Commands

- **`mit play <query>`** — search YouTube and play (adds to queue)
- **`mit spotify <playlist-url>`** — enqueue every track of a public Spotify playlist
- **`mit next`** — skip to the next queued track
- **`mit loop`** / **`mit unloop`** — repeat the current track forever / once
- **`mit stop`** — stop playback and clear the queue
- **`mit join`** / **`mit leave`** — make the bot join/leave your voice channel

While a track is playing the bot posts a control panel with ⏭️ Skip and ⏹️ Stop
buttons (works for whoever triggered playback).

## 🚀 How Playback Works

1. `mit play` runs a `yt-dlp` search in a background thread.
2. The chosen stream URL is extracted (audio-only best format).
3. The URL is handed to discord.py's voice client, which pipes it through
   `ffmpeg` and encodes Opus in real time.
4. When a track finishes, the next queued track starts automatically.

## 🔧 Troubleshooting

- **"ffmpeg not found"** — install ffmpeg and make sure it's on your PATH
  (Windows: `winget install ffmpeg` or download from ffmpeg.org).
- **YouTube errors / 403s** — update `yt-dlp` (`pip install -U yt-dlp`);
  YouTube changes frequently and older yt-dlp versions break.
- **Spotify command fails** — check `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET`
  and that the playlist is public.
- **No audio but no errors** — check that the bot has *Speak* and *Connect*
  permissions in your voice channel.# autoupdate test
