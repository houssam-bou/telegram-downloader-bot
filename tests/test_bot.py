import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
import yt_dlp

import telegram_bot as bot


@pytest.mark.parametrize(
    "text, expected",
    [
        ("https://x.com/user/status/1", "https://x.com/user/status/1"),
        ("look: https://vm.tiktok.com/abc/ !", "https://vm.tiktok.com/abc/"),
        ("instagram.com/reel/abc", "https://instagram.com/reel/abc"),
        ("https://netflix.com/title/1", None),
        ("https://example.com/?u=tiktok.com", None),
        ("hello", None),
    ],
)
def test_find_social_url(text, expected):
    assert bot.find_social_url(text) == expected


def make_update(text=""):
    update = MagicMock()
    update.message.text = text
    update.message.reply_text = AsyncMock()
    update.message.reply_video = AsyncMock()
    return update


def test_large_video_is_not_uploaded(tmp_path, monkeypatch):
    video = tmp_path / "media.mp4"
    video.write_bytes(b"12345")
    monkeypatch.setattr(bot, "TELEGRAM_UPLOAD_LIMIT", 1)
    update = make_update()
    asyncio.run(bot.send_video(update, video))
    update.message.reply_video.assert_not_called()
    update.message.reply_text.assert_awaited_once()


def test_every_video_in_a_post_is_sent(monkeypatch):
    def fake_download(url, output_dir):
        paths = [f"{output_dir}/media_{n}.mp4" for n in (1, 2)]
        for path in paths:
            with open(path, "wb") as file:
                file.write(b"x")
        return paths

    monkeypatch.setattr(bot, "download_social_media", fake_download)
    update = make_update("https://x.com/user/status/1")
    asyncio.run(bot.handle_message(update, None))
    assert update.message.reply_video.await_count == 2


def test_download_error_gives_clear_message(monkeypatch):
    def fail(url, output_dir):
        raise yt_dlp.utils.DownloadError("private")

    monkeypatch.setattr(bot, "download_social_media", fail)
    update = make_update("https://x.com/user/status/1")
    asyncio.run(bot.handle_message(update, None))
    assert "couldn't download" in update.message.reply_text.await_args.args[0]
