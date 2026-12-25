"""媒体格式检测与 ffmpeg 音频转码模块。"""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from vomiter.config import Settings
from vomiter.models import ConvertResult

logger = logging.getLogger(__name__)

# Whisper（PyAV / faster-whisper）可直接稳定读取的纯音频扩展名与编码集合
DIRECT_AUDIO_EXTENSIONS: set[str] = {
    ".wav",
    ".mp3",
    ".flac",
    ".m4a",
    ".ogg",
    ".opus",
    ".aac",
}

DIRECT_AUDIO_CODECS: set[str] = {
    "pcm_s16le",
    "pcm_s24le",
    "pcm_f32le",
    "mp3",
    "flac",
    "aac",
    "vorbis",
    "opus",
}


class ConversionError(RuntimeError):
    """媒体探测或 ffmpeg 转换失败异常。"""


@dataclass(frozen=True)
class MediaProbeInfo:
    """ffprobe 媒体探测结果摘要。"""

    has_audio: bool
    has_video: bool
    audio_codec: Optional[str]
    format_name: Optional[str]


def probe_media(input_path: Path, settings: Settings) -> Optional[MediaProbeInfo]:
    """调用 ffprobe 探测媒体流信息；若探测失败返回 None，交由后续转码兜底。"""
    cmd = [
        settings.ffprobe_bin,
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(input_path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(completed.stdout or "{}")
    except FileNotFoundError as exc:
        raise ConversionError(
            f"ffprobe binary not found: {settings.ffprobe_bin}. Please install ffmpeg."
        ) from exc
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        logger.warning("ffprobe failed for %s: %s", input_path, exc)
        return None

    streams = payload.get("streams") or []
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    video_streams = [s for s in streams if s.get("codec_type") == "video"]

    # 忽略音频封面图片流（如 mp3/m4a 内嵌的 attached_pic）
    real_video_streams = [
        s for s in video_streams if not (s.get("disposition") or {}).get("attached_pic")
    ]

    first_audio_codec = audio_streams[0].get("codec_name") if audio_streams else None
    format_name = (payload.get("format") or {}).get("format_name")

    return MediaProbeInfo(
        has_audio=bool(audio_streams),
        has_video=bool(real_video_streams),
        audio_codec=first_audio_codec,
        format_name=format_name,
    )


def needs_conversion(
    input_path: Path,
    probe_info: Optional[MediaProbeInfo],
    force_convert: bool = False,
) -> bool:
    """判断媒体文件是否需要通过 ffmpeg 转换为 16kHz 单声道 WAV。"""
    if force_convert:
        return True

    if probe_info is None:
        return True

    if not probe_info.has_audio:
        raise ConversionError(f"No audio stream found in media file: {input_path}")

    if probe_info.has_video:
        return True

    suffix = input_path.suffix.lower()
    if suffix not in DIRECT_AUDIO_EXTENSIONS:
        return True

    if probe_info.audio_codec not in DIRECT_AUDIO_CODECS:
        return True

    return False


def convert_to_whisper_wav(
    input_path: Path,
    output_path: Path,
    settings: Settings,
) -> Path:
    """调用 ffmpeg 将输入媒体转换为 Whisper 推荐的 16kHz 单声道 16-bit PCM WAV。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        settings.ffmpeg_bin,
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(output_path),
    ]
    logger.info("Converting media with ffmpeg: %s -> %s", input_path, output_path)
    try:
        subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise ConversionError(
            f"ffmpeg binary not found: {settings.ffmpeg_bin}. Please install ffmpeg."
        ) from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        raise ConversionError(f"ffmpeg conversion failed: {stderr}") from exc

    if not output_path.exists() or output_path.stat().st_size == 0:
        raise ConversionError(f"ffmpeg produced empty output file: {output_path}")

    return output_path


def ensure_whisper_audio(
    input_path: Path,
    work_dir: Path,
    settings: Settings,
    force_convert: bool = False,
) -> ConvertResult:
    """确保媒体文件可直接输入给 Whisper；若不兼容则自动使用 ffmpeg 转码。"""
    probe_info = probe_media(input_path, settings=settings)
    if not needs_conversion(input_path, probe_info=probe_info, force_convert=force_convert):
        logger.info("Media file is already Whisper-compatible, skipping conversion: %s", input_path)
        return ConvertResult(audio_path=input_path, converted=False)

    converted_path = work_dir / f"{input_path.stem}_16k.wav"
    convert_to_whisper_wav(
        input_path=input_path,
        output_path=converted_path,
        settings=settings,
    )
    return ConvertResult(audio_path=converted_path, converted=True)
