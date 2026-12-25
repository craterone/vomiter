"""媒体文件下载模块：根据 URL 自动区分 yt-dlp（YouTube/Bilibili）与普通直链下载。"""

from __future__ import annotations

import logging
import mimetypes
import re
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

import httpx
import yt_dlp

from vomiter.config import Settings
from vomiter.models import DownloadMode, DownloadResult

logger = logging.getLogger(__name__)

# 需要通过 yt-dlp 下载的平台域名集合
YT_DLP_DOMAINS: tuple[str, ...] = (
    "youtube.com",
    "youtu.be",
    "bilibili.com",
    "b23.tv",
)


class DownloadError(RuntimeError):
    """媒体下载失败异常。"""


def is_http_url(source: str) -> bool:
    """判断输入字符串是否为 HTTP/HTTPS URL。"""
    parsed = urlparse(source.strip())
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def is_yt_dlp_url(url: str) -> bool:
    """判断 URL 是否属于 YouTube 或 Bilibili 等应使用 yt-dlp 的平台。"""
    parsed = urlparse(url.strip())
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return False
    return any(
        hostname == domain or hostname.endswith(f".{domain}")
        for domain in YT_DLP_DOMAINS
    )


def resolve_download_strategy(source: str, mode: DownloadMode = DownloadMode.AUTO) -> str:
    """解析最终使用的下载策略：local / yt-dlp / direct。"""
    if not is_http_url(source):
        return "local"

    if mode == DownloadMode.YT_DLP:
        return "yt-dlp"
    if mode == DownloadMode.DIRECT:
        return "direct"

    return "yt-dlp" if is_yt_dlp_url(source) else "direct"


def _extract_filename_from_disposition(content_disposition: Optional[str]) -> Optional[str]:
    """从 Content-Disposition 响应头中提取文件名。"""
    if not content_disposition:
        return None

    # 优先解析 RFC 5987 filename*=UTF-8''...
    match_ext = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", content_disposition, re.IGNORECASE)
    if match_ext:
        return Path(unquote(match_ext.group(1).strip().strip('"'))).name

    match_basic = re.search(r'filename\s*=\s*"?([^";]+)"?', content_disposition, re.IGNORECASE)
    if match_basic:
        return Path(unquote(match_basic.group(1).strip())).name

    return None


def _guess_extension(url: str, content_disposition: Optional[str], content_type: Optional[str]) -> str:
    """结合响应头与 URL 推断下载文件的扩展名。"""
    disposition_name = _extract_filename_from_disposition(content_disposition)
    if disposition_name:
        suffix = Path(disposition_name).suffix
        if suffix:
            return suffix.lower()

    url_path = unquote(urlparse(url).path)
    url_suffix = Path(url_path).suffix
    if url_suffix and len(url_suffix) <= 10:
        return url_suffix.lower()

    if content_type:
        mime = content_type.split(";")[0].strip().lower()
        guessed = mimetypes.guess_extension(mime)
        if guessed:
            return guessed

    return ".bin"


def download_with_yt_dlp(
    url: str,
    work_dir: Path,
    cookies_file: Optional[Path] = None,
) -> Path:
    """使用 yt-dlp 下载最佳音轨。"""
    work_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(work_dir / "source.%(ext)s")

    ydl_opts: dict = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
    }
    if cookies_file is not None:
        ydl_opts["cookiefile"] = str(cookies_file)

    logger.info("Downloading media with yt-dlp: %s", url)
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                raise DownloadError(f"yt-dlp returned empty info for URL: {url}")

            # 处理播放列表或单个条目
            if "entries" in info and info["entries"]:
                info = info["entries"][0]

            expected_path = Path(ydl.prepare_filename(info))
            if expected_path.exists():
                return expected_path

            # 兜底检查 requested_downloads 或目录内生成的 source.* 文件
            requested = info.get("requested_downloads") or []
            for item in requested:
                filepath = item.get("filepath")
                if filepath and Path(filepath).exists():
                    return Path(filepath)
    except DownloadError:
        raise
    except Exception as exc:
        raise DownloadError(f"yt-dlp failed for {url}: {exc}") from exc

    candidates = sorted(work_dir.glob("source.*"))
    if candidates:
        return candidates[0]

    raise DownloadError(f"yt-dlp completed but output file was not found in {work_dir}")


def download_direct(
    url: str,
    work_dir: Path,
    settings: Settings,
) -> Path:
    """使用 HTTP 流式下载普通直链媒体文件。"""
    work_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Downloading media via direct HTTP: %s", url)

    try:
        with httpx.Client(
            follow_redirects=True,
            timeout=settings.download_timeout,
        ) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                ext = _guess_extension(
                    url=str(response.url),
                    content_disposition=response.headers.get("content-disposition"),
                    content_type=response.headers.get("content-type"),
                )
                target_path = work_dir / f"source{ext}"
                with target_path.open("wb") as file_obj:
                    for chunk in response.iter_bytes(chunk_size=settings.download_chunk_size):
                        if chunk:
                            file_obj.write(chunk)
                return target_path
    except httpx.HTTPError as exc:
        raise DownloadError(f"Direct HTTP download failed for {url}: {exc}") from exc


def download_media(
    source: str,
    work_dir: Path,
    settings: Settings,
    mode: DownloadMode = DownloadMode.AUTO,
    cookies_file: Optional[Path] = None,
) -> DownloadResult:
    """统一下载入口：自动识别本地文件、yt-dlp 平台或普通 HTTP 直链。"""
    strategy = resolve_download_strategy(source, mode=mode)

    if strategy == "local":
        local_path = Path(source).expanduser().resolve()
        if not local_path.is_file():
            raise DownloadError(f"Local media file does not exist: {local_path}")
        return DownloadResult(
            file_path=local_path,
            source_type="local",
            is_temporary=False,
        )

    if strategy == "yt-dlp":
        downloaded_path = download_with_yt_dlp(
            url=source,
            work_dir=work_dir,
            cookies_file=cookies_file,
        )
        return DownloadResult(
            file_path=downloaded_path,
            source_type="yt-dlp",
            is_temporary=True,
        )

    downloaded_path = download_direct(
        url=source,
        work_dir=work_dir,
        settings=settings,
    )
    return DownloadResult(
        file_path=downloaded_path,
        source_type="direct",
        is_temporary=True,
    )
