import asyncio
import logging
import os
import re
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from urllib.parse import urlparse

import requests
import spotipy
import yt_dlp
from dotenv import load_dotenv
from spotipy.oauth2 import SpotifyClientCredentials
from telegram import Update
from telegram.error import BadRequest
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Configuration (set these in the hosting platform's Env tab or in a local .env file)
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "").strip()
try:
    DOWNLOAD_TIMEOUT = int(os.getenv("DOWNLOAD_TIMEOUT", "900"))
except ValueError:
    DOWNLOAD_TIMEOUT = 900

TELEGRAM_UPLOAD_LIMIT = 50 * 1024 * 1024  # 50 MB max for any file a bot uploads

SPOTIFY_URL_RE = re.compile(
    r"(?:https?://(?:open\.)?spotify\.com/(?:(?:intl-)?[a-z]{2}/)?|spotify:)"
    r"(track|album|playlist)[/:]([A-Za-z0-9]{22})",
    re.IGNORECASE,
)
SOCIAL_DOMAINS = ("tiktok.com", "instagram.com", "x.com", "twitter.com")

MAX_CONCURRENT_DOWNLOADS = 3
download_slots = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)

_spotify_client = None


def find_social_url(text):
    """Return the first link in text that points to a supported site, or None."""
    for word in text.split():
        candidate = word.strip("<>()[]\"'.,!?")
        if "://" not in candidate:
            candidate = f"https://{candidate}"
        try:
            parsed = urlparse(candidate)
            host = parsed.hostname or ""
        except ValueError:
            continue
        if parsed.scheme in ("http", "https") and any(
            host == domain or host.endswith(f".{domain}") for domain in SOCIAL_DOMAINS
        ):
            return candidate
    return None


def get_spotify_client():
    """Create the Spotipy client lazily, only when credentials are configured."""
    global _spotify_client
    if _spotify_client is None:
        auth = SpotifyClientCredentials(
            client_id=SPOTIFY_CLIENT_ID,
            client_secret=SPOTIFY_CLIENT_SECRET,
        )
        _spotify_client = spotipy.Spotify(auth_manager=auth)
    return _spotify_client


def get_spotify_track_info(track_id):
    """Return title / performer / cover URL for a track ID.

    Uses the official Spotify Web API when credentials are set, and falls back to
    Spotify's public oEmbed endpoint otherwise (no authentication required).
    """
    if SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET:
        try:
            track = get_spotify_client().track(track_id)
            images = (track.get("album") or {}).get("images") or []
            artists = track.get("artists") or []
            return {
                "title": track.get("name") or "Spotify track",
                "performer": artists[0].get("name") if artists else None,
                "image_url": images[0]["url"] if images else None,
            }
        except Exception as exc:
            logger.warning("Spotify Web API lookup failed for %s: %s", track_id, exc)

    try:
        response = requests.get(
            "https://open.spotify.com/oembed",
            params={"url": f"https://open.spotify.com/track/{track_id}"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()
        return {
            "title": data.get("title") or "Spotify track",
            "performer": None,
            "image_url": data.get("thumbnail_url"),
        }
    except Exception as exc:
        logger.warning("Spotify oEmbed lookup failed for %s: %s", track_id, exc)
        return {"title": "Spotify track", "performer": None, "image_url": None}


def download_spotify_mp3s(spotify_url, output_dir):
    """Download a Spotify track/album/playlist to MP3s named by Spotify track ID."""
    cmd = [
        sys.executable, "-m", "spotdl", "download",
        spotify_url,
        "--format", "mp3",
        "--output", os.path.join(output_dir, "{track-id}.{output-ext}"),
    ]
    if FFMPEG_PATH:
        cmd.extend(["--ffmpeg", FFMPEG_PATH])
    if SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET:
        cmd.extend(["--client-id", SPOTIFY_CLIENT_ID, "--client-secret", SPOTIFY_CLIENT_SECRET])

    try:
        process = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=DOWNLOAD_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.error("spotdl timed out after %ss for %s", DOWNLOAD_TIMEOUT, spotify_url)
        return find_mp3s(output_dir)

    logger.info("spotdl exit=%s for %s", process.returncode, spotify_url)
    if process.stdout:
        logger.debug("spotdl stdout: %s", process.stdout[-4000:])
    if process.stderr:
        logger.warning("spotdl stderr: %s", process.stderr[-4000:])
    # Keep whatever finished, even if some tracks of a playlist failed.
    return find_mp3s(output_dir)


def find_mp3s(output_dir):
    return {
        path.stem: str(path)
        for path in Path(output_dir).glob("*.mp3")
        if path.is_file()
    }


def download_image(url):
    try:
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        return response.content
    except Exception as exc:
        logger.warning("Image download error: %s", exc)
        return None


def download_social_media(url, output_dir):
    """Download a post's videos into output_dir and return their file paths."""
    ydl_opts = {
        "format": "best[ext=mp4]/bv*+ba/best",
        # Numbered names so that posts with several videos don't overwrite each other.
        "outtmpl": os.path.join(output_dir, "media_%(autonumber)s.%(ext)s"),
        "socket_timeout": 30,
        "quiet": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=True)

    return sorted(path for path in Path(output_dir).iterdir() if path.is_file())


async def send_audio(update: Update, file_path, info):
    size = os.path.getsize(file_path)
    if size > TELEGRAM_UPLOAD_LIMIT:
        logger.warning("Skipping %s (%s bytes): exceeds Telegram's 50 MB limit", file_path, size)
        await update.message.reply_text(
            f"⚠️ The file is {size // (1024 * 1024)} MB, over Telegram's 50 MB limit."
        )
        return False

    cover = None
    if info.get("image_url"):
        cover = await asyncio.to_thread(download_image, info["image_url"])

    title = (info.get("title") or "Spotify track")[:64]
    performer = (info.get("performer") or "")[:64]
    caption = f"🎵 {title}"
    if performer:
        caption += f"\n👤 {performer}"

    kwargs = {"audio": open(file_path, "rb"), "title": title, "caption": caption[:1024]}
    if performer:
        kwargs["performer"] = performer
    if cover:
        kwargs["thumbnail"] = cover

    try:
        await update.message.reply_audio(**kwargs)
    finally:
        kwargs["audio"].close()
    return True


async def send_video(update: Update, file_path):
    size = os.path.getsize(file_path)
    if size > TELEGRAM_UPLOAD_LIMIT:
        await update.message.reply_text(
            f"⚠️ The video is {size // (1024 * 1024)} MB, over Telegram's 50 MB limit."
        )
        return

    try:
        with open(file_path, "rb") as video:
            await update.message.reply_video(video=video)
    except BadRequest:
        with open(file_path, "rb") as document:
            await update.message.reply_document(document=document)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Send me a link and I'll download it for you:\n"
        "• TikTok, Instagram or X videos\n"
        "• Spotify tracks, albums or playlists (as MP3)\n\n"
        "Files must be 50 MB or smaller."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    spotify_match = SPOTIFY_URL_RE.search(text)
    social_url = find_social_url(text)

    if not spotify_match and not social_url:
        await update.message.reply_text("❗ Please send a valid Spotify, TikTok, Instagram or X link.")
        return

    try:
        if spotify_match:
            kind, track_or_list_id = spotify_match.group(1).lower(), spotify_match.group(2)
            spotify_url = f"https://open.spotify.com/{kind}/{track_or_list_id}"
            await update.message.reply_text("⏳ Downloading, please wait...")

            with tempfile.TemporaryDirectory(prefix="tg-dl-") as temp_dir:
                async with download_slots:
                    files = await asyncio.to_thread(download_spotify_mp3s, spotify_url, temp_dir)
                if not files:
                    await update.message.reply_text(
                        "❌ I couldn't download the audio files. "
                        "Please try again later."
                    )
                    return

                sent = 0
                for track_id, file_path in files.items():
                    info = await asyncio.to_thread(get_spotify_track_info, track_id)
                    sent += await send_audio(update, file_path, info)

            await update.message.reply_text(f"✅ Sent {sent} of {len(files)} songs.")
            return

        await update.message.reply_text("📥 Downloading the video...")
        with tempfile.TemporaryDirectory(prefix="tg-dl-") as temp_dir:
            async with download_slots:
                files = await asyncio.to_thread(download_social_media, social_url, temp_dir)
            if not files:
                await update.message.reply_text("❌ I couldn't download the video.")
                return

            for file_path in files:
                await send_video(update, file_path)

    except yt_dlp.utils.DownloadError as exc:
        logger.warning("Download failed: %s", exc)
        await update.message.reply_text(
            "❌ I couldn't download this post. It may be private, age-restricted, "
            "removed, or contain no video."
        )
    except Exception as exc:
        logger.error("Error while handling message: %s\n%s", exc, traceback.format_exc())
        await update.message.reply_text("⚠️ Something went wrong. Please try again later.")


def main():
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN is not set. Add it in the Env tab and restart.")
        raise SystemExit(1)

    if not (SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET):
        logger.warning(
            "SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET are not set - starting without them. "
            "Spotify downloads will still work via spotdl, but metadata uses the public "
            "oEmbed fallback. For full metadata, add both as secret variables in the "
            "Env tab from https://developer.spotify.com/dashboard"
        )

    app = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .media_write_timeout(300)
        .concurrent_updates(True)
        .build()
    )
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, handle_message
    ))
    app.run_polling()


if __name__ == "__main__":
    main()
