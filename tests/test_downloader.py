"""下载路由与 URL 识别单元测试。"""

from vomiter.downloader import is_yt_dlp_url, resolve_download_strategy
from vomiter.models import DownloadMode


def test_is_yt_dlp_url() -> None:
    assert is_yt_dlp_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_yt_dlp_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert is_yt_dlp_url("https://www.bilibili.com/video/BV1xx411c7mD") is True
    assert is_yt_dlp_url("https://b23.tv/abcdef") is True
    assert is_yt_dlp_url("https://cdn.example.com/media/sample.mp3") is False


def test_resolve_download_strategy() -> None:
    assert resolve_download_strategy("/tmp/local.wav") == "local"
    assert (
        resolve_download_strategy("https://www.youtube.com/watch?v=abc") == "yt-dlp"
    )
    assert (
        resolve_download_strategy("https://www.bilibili.com/video/BV123") == "yt-dlp"
    )
    assert (
        resolve_download_strategy("https://example.com/file.mp4") == "direct"
    )
    assert (
        resolve_download_strategy(
            "https://example.com/video",
            mode=DownloadMode.YT_DLP,
        )
        == "yt-dlp"
    )
    assert (
        resolve_download_strategy(
            "https://www.youtube.com/watch?v=abc",
            mode=DownloadMode.DIRECT,
        )
        == "direct"
    )
