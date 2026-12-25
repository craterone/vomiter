"""字幕生成完整流水线编排：下载 -> 格式转换 -> Whisper 转录 -> 文件回调 -> 清理。"""

from __future__ import annotations

import logging
import shutil
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from vomiter.callback import CallbackProgressReporter, upload_subtitle_file
from vomiter.config import Settings
from vomiter.converter import ensure_whisper_audio
from vomiter.downloader import download_media
from vomiter.models import (
    CallbackResult,
    DownloadMode,
    PipelineResult,
    PipelineStage,
    ProgressEvent,
)
from vomiter.transcriber import transcribe_audio, write_subtitles_json

logger = logging.getLogger(__name__)

# 各阶段在整体进度（0-100）中所占区间
_DOWNLOAD_START = 0.0
_DOWNLOAD_END = 20.0
_CONVERT_START = 20.0
_CONVERT_END = 30.0
_TRANSCRIBE_MODEL_START = 30.0
_TRANSCRIBE_START = 35.0
_TRANSCRIBE_END = 95.0
_UPLOAD_START = 95.0


def _scale_progress(start: float, end: float, stage_percent: float) -> float:
    """将阶段内百分比（0-100）映射到整体进度区间。"""
    clamped = min(100.0, max(0.0, stage_percent))
    return round(start + (end - start) * (clamped / 100.0), 2)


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
    notify_progress: bool = True,
    progress_callback: Optional[Callable[[ProgressEvent], None]] = None,
) -> PipelineResult:
    """执行端到端字幕生成任务，并在配置 callback_url 时向同一地址推送 JSON 进度与上传字幕文件。"""
    active_settings = settings or Settings()
    work_dir = Path(tempfile.mkdtemp(prefix="vomiter_"))
    logger.info("Created temporary workspace: %s", work_dir)

    reporter_ctx = (
        CallbackProgressReporter(
            callback_url=callback_url,
            settings=active_settings,
            headers=callback_headers,
        )
        if callback_url and notify_progress
        else nullcontext(None)
    )

    last_progress = 0.0

    try:
        with reporter_ctx as reporter:
            def _emit_progress(
                stage: PipelineStage,
                progress: float,
                message: str,
                *,
                status: str = "running",
                stage_progress: Optional[float] = None,
                detail: Optional[dict[str, Any]] = None,
                force: bool = False,
            ) -> None:
                nonlocal last_progress
                clamped_progress = round(min(100.0, max(0.0, progress)), 2)
                last_progress = clamped_progress
                event = ProgressEvent(
                    stage=stage,
                    status=status,
                    progress=clamped_progress,
                    stage_progress=(
                        round(min(100.0, max(0.0, stage_progress)), 2)
                        if stage_progress is not None
                        else None
                    ),
                    message=message,
                    detail=detail,
                )
                if reporter is not None:
                    reporter.report(event, force=force)
                if progress_callback is not None:
                    progress_callback(event)

            try:
                # 1. 下载媒体文件（自动区分 yt-dlp / 普通直链 / 本地文件）
                _emit_progress(
                    PipelineStage.DOWNLOADING,
                    _DOWNLOAD_START,
                    "Downloading media...",
                    stage_progress=0.0,
                    force=True,
                )

                def _on_download_progress(
                    stage_pct: float,
                    detail: Optional[dict[str, Any]],
                ) -> None:
                    _emit_progress(
                        PipelineStage.DOWNLOADING,
                        _scale_progress(_DOWNLOAD_START, _DOWNLOAD_END, stage_pct),
                        f"Downloading media ({stage_pct:.1f}%)",
                        stage_progress=stage_pct,
                        detail=detail,
                    )

                download_result = download_media(
                    source=source,
                    work_dir=work_dir,
                    settings=active_settings,
                    mode=download_mode,
                    cookies_file=cookies_file,
                    on_progress=_on_download_progress,
                )
                _emit_progress(
                    PipelineStage.DOWNLOADING,
                    _DOWNLOAD_END,
                    "Media ready",
                    stage_progress=100.0,
                    detail={"source_type": download_result.source_type},
                    force=True,
                )

                # 2. 探测媒体格式，如 Whisper 无法直接输入则使用 ffmpeg 转换
                _emit_progress(
                    PipelineStage.CONVERTING,
                    _CONVERT_START,
                    "Inspecting and converting audio if needed...",
                    stage_progress=0.0,
                    force=True,
                )
                convert_result = ensure_whisper_audio(
                    input_path=download_result.file_path,
                    work_dir=work_dir,
                    settings=active_settings,
                    force_convert=force_convert,
                )
                _emit_progress(
                    PipelineStage.CONVERTING,
                    _CONVERT_END,
                    (
                        "Audio converted to 16kHz WAV"
                        if convert_result.converted
                        else "Audio already compatible, skipped conversion"
                    ),
                    stage_progress=100.0,
                    detail={"converted": convert_result.converted},
                    force=True,
                )

                # 3. 使用 faster-whisper（CPU int8）生成 word-level 字幕并写入 JSON
                _emit_progress(
                    PipelineStage.TRANSCRIBING,
                    _TRANSCRIBE_MODEL_START,
                    "Loading Whisper model...",
                    stage_progress=0.0,
                    force=True,
                )

                def _on_model_ready() -> None:
                    _emit_progress(
                        PipelineStage.TRANSCRIBING,
                        _TRANSCRIBE_START,
                        "Transcribing audio...",
                        stage_progress=0.0,
                        force=True,
                    )

                def _on_transcribe_progress(
                    stage_pct: float,
                    detail: Optional[dict[str, Any]],
                ) -> None:
                    _emit_progress(
                        PipelineStage.TRANSCRIBING,
                        _scale_progress(_TRANSCRIBE_START, _TRANSCRIBE_END, stage_pct),
                        f"Transcribing audio ({stage_pct:.1f}%)",
                        stage_progress=stage_pct,
                        detail=detail,
                    )

                segments, detected_language = transcribe_audio(
                    audio_path=convert_result.audio_path,
                    settings=active_settings,
                    model_name=model_name,
                    language=language,
                    on_progress=_on_transcribe_progress,
                    on_model_ready=_on_model_ready,
                )
                saved_path = write_subtitles_json(
                    segments=segments,
                    output_path=output_path.expanduser().resolve(),
                )
                _emit_progress(
                    PipelineStage.TRANSCRIBING,
                    _TRANSCRIBE_END,
                    "Transcription completed",
                    stage_progress=100.0,
                    detail={
                        "segment_count": len(segments),
                        "detected_language": detected_language,
                    },
                    force=True,
                )

                # 4. 如传入 callback_url，则以 multipart/form-data 文件形式上传字幕 JSON
                callback_result: Optional[CallbackResult] = None
                if callback_url:
                    _emit_progress(
                        PipelineStage.UPLOADING,
                        _UPLOAD_START,
                        "Uploading subtitle file...",
                        stage_progress=0.0,
                        force=True,
                    )
                    callback_result = upload_subtitle_file(
                        callback_url=callback_url,
                        file_path=saved_path,
                        settings=active_settings,
                        field_name=callback_field_name,
                        headers=callback_headers,
                    )

                _emit_progress(
                    PipelineStage.COMPLETED,
                    100.0,
                    "Subtitle generation completed",
                    status="completed",
                    stage_progress=100.0,
                    detail={
                        "segment_count": len(segments),
                        "detected_language": detected_language,
                    },
                    force=True,
                )

                return PipelineResult(
                    source=source,
                    output_path=saved_path,
                    segment_count=len(segments),
                    detected_language=detected_language,
                    converted=convert_result.converted,
                    callback=callback_result,
                )
            except Exception as exc:
                _emit_progress(
                    PipelineStage.FAILED,
                    last_progress,
                    str(exc),
                    status="failed",
                    detail={"error": str(exc)},
                    force=True,
                )
                raise
    finally:
        if keep_temp:
            logger.info("Keeping temporary workspace as requested: %s", work_dir)
        else:
            shutil.rmtree(work_dir, ignore_errors=True)
            logger.debug("Cleaned up temporary workspace: %s", work_dir)
