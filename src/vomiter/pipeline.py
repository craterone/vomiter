"""字幕生成完整流水线编排：下载 -> 格式转换 -> Whisper 转录 -> 文件回调 -> 清理。"""

from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path
from typing import Mapping, Optional

from vomiter.callback import upload_subtitle_file
from vomiter.config import Settings
from vomiter.converter import ensure_whisper_audio
from vomiter.downloader import download_media
from vomiter.models import CallbackResult, DownloadMode, PipelineResult
from vomiter.transcriber import transcribe_audio, write_subtitles_json

logger = logging.getLogger(__name__)


def run_pipeline(
    source: str,
    output_path: Path,
    settings: Optional[Settings] = None,
    callback_url: Optional[str] = None,
    callback_field_name: Optional[str] = None,
    callback_headers: Optional[Mapping[str, str]] = None,
    model_name: Optional[str] = None,
    language: Optional[str] = None,
    download_mode: DownloadMode = DownloadMode.AUTO,
    cookies_file: Optional[Path] = None,
    force_convert: bool = False,
    keep_temp: bool = False,
) -> PipelineResult:
    """执行端到端字幕生成任务。"""
    active_settings = settings or Settings()
    work_dir = Path(tempfile.mkdtemp(prefix="vomiter_"))
    logger.info("Created temporary workspace: %s", work_dir)

    try:
        # 1. 下载媒体文件（自动区分 yt-dlp / 普通直链 / 本地文件）
        download_result = download_media(
            source=source,
            work_dir=work_dir,
            settings=active_settings,
            mode=download_mode,
            cookies_file=cookies_file,
        )

        # 2. 探测媒体格式，如 Whisper 无法直接输入则使用 ffmpeg 转换
        convert_result = ensure_whisper_audio(
            input_path=download_result.file_path,
            work_dir=work_dir,
            settings=active_settings,
            force_convert=force_convert,
        )

        # 3. 使用 faster-whisper（CPU int8）生成 word-level 字幕并写入 JSON
        segments, detected_language = transcribe_audio(
            audio_path=convert_result.audio_path,
            settings=active_settings,
            model_name=model_name,
            language=language,
        )
        saved_path = write_subtitles_json(
            segments=segments,
            output_path=output_path.expanduser().resolve(),
        )

        # 4. 如传入 callback_url，则以文件形式上传字幕 JSON
        callback_result: Optional[CallbackResult] = None
        if callback_url:
            callback_result = upload_subtitle_file(
                callback_url=callback_url,
                file_path=saved_path,
                settings=active_settings,
                field_name=callback_field_name,
                headers=callback_headers,
            )

        return PipelineResult(
            source=source,
            output_path=saved_path,
            segment_count=len(segments),
            detected_language=detected_language,
            converted=convert_result.converted,
            callback=callback_result,
        )
    finally:
        if keep_temp:
            logger.info("Keeping temporary workspace as requested: %s", work_dir)
        else:
            shutil.rmtree(work_dir, ignore_errors=True)
            logger.debug("Cleaned up temporary workspace: %s", work_dir)
