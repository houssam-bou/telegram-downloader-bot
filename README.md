# Telegram Media Downloader Bot

This bot lets you download TikTok and Instagram videos and Spotify tracks/albums/playlists (as MP3) directly from Telegram.

## ✅ Features
- Download TikTok & Instagram videos
- Download Spotify songs, albums, playlists in MP3
- No watermark, no ads

## 🚀 How to use
1. Clone this repo
2. Install requirements: `pip install -r requirements.txt`
3. Set the environment variables (in the hosting platform's **Env** tab, or in a local `.env` file):

| Variable | Required | Description |
| --- | --- | --- |
| `BOT_TOKEN` | Yes | Token from [@BotFather](https://t.me/BotFather) |
| `SPOTIFY_CLIENT_ID` | Optional (recommended) | Client ID from your Spotify app at [developer.spotify.com](https://developer.spotify.com/dashboard) — mark as secret |
| `SPOTIFY_CLIENT_SECRET` | Optional (recommended) | Client secret from the same Spotify app — mark as secret |
| `FFMPEG_PATH` | Optional | Path to the `ffmpeg` executable if it is not on `PATH` |
| `DOWNLOAD_TIMEOUT` | Optional | spotdl timeout in seconds (default `900`) |

The bot starts with only `BOT_TOKEN`. Without Spotify credentials it still downloads Spotify links via spotdl and uses Spotify's public oEmbed endpoint for cover art/titles; adding `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` enables full Spotify Web API metadata and more reliable spotdl authentication.

4. Run with `python telegram_bot.py`

## 🔧 Tools used
- Python 3
- spotipy
- spotdl
- yt-dlp
- requests
- python-telegram-bot
