"""基于 faster-whisper 的 CPU word-level 字幕生成模块。"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from faster_whisper import WhisperModel

from vomiter.config import Settings
from vomiter.models import SubtitleSegment, SubtitleToken

logger = logging.getLogger(__name__)

TranscribeProgressCallback = Callable[[float, Optional[dict[str, Any]]], None]

# 匹配末尾独立标点符号（中英文常见句末/停顿标点）
_TRAILING_PUNCT_RE = re.compile(r"^(.*?)([.,?!;:。，？！；：]+)$")


class TranscriptionError(RuntimeError):
    """字幕生成失败异常。"""


def seconds_to_ms(seconds: float) -> int:
    """将秒级浮点时间戳转换为非负整数毫秒。"""
    return max(0, int(round(seconds * 1000)))


def split_word_to_tokens(word_text: str, start_ms: int, end_ms: int) -> list[SubtitleToken]:
    """将单个 Whisper word 转换为对齐 1.json 风格的 token 列表（分离尾部标点）。"""
    if not word_text:
        return []

    end_ms = max(start_ms, end_ms)
    stripped_right = word_text.rstrip()
    match = _TRAILING_PUNCT_RE.match(stripped_right)

    # 仅当标点前存在有效正文时才拆分为正文 token + 标点 token
    if match and match.group(1).strip():
        body_text = match.group(1)
        punct_text = match.group(2)
        return [
            SubtitleToken(start=start_ms, end=end_ms, text=body_text),
            SubtitleToken(start=end_ms, end=end_ms, text=punct_text),
        ]

    return [SubtitleToken(start=start_ms, end=end_ms, text=word_text)]


def build_subtitle_segments(
    raw_segments: Iterable[object],
    duration: Optional[float] = None,
    on_progress: Optional[TranscribeProgressCallback] = None,
) -> list[SubtitleSegment]:
    """将 faster-whisper 输出的 segments 转换为对齐 1.json 的字幕分段列表。"""
    results: list[SubtitleSegment] = []

    for sequence, segment in enumerate(raw_segments):
        seg_start_sec = float(getattr(segment, "start", 0.0) or 0.0)
        seg_end_sec = float(getattr(segment, "end", 0.0) or 0.0)
        seg_start_ms = seconds_to_ms(seg_start_sec)
        seg_end_ms = max(seg_start_ms, seconds_to_ms(seg_end_sec))
        seg_text = getattr(segment, "text", "") or ""
        raw_words = getattr(segment, "words", None) or []

        tokens: list[SubtitleToken] = []
        for word in raw_words:
            word_text = getattr(word, "word", "") or ""
            word_start_ms = seconds_to_ms(getattr(word, "start", 0.0))
            word_end_ms = max(word_start_ms, seconds_to_ms(getattr(word, "end", 0.0)))
            tokens.extend(split_word_to_tokens(word_text, word_start_ms, word_end_ms))

        # 兜底：若某些分段未返回 words，则保留整段作为一个 token
        if not tokens and seg_text:
            tokens.append(
                SubtitleToken(start=seg_start_ms, end=seg_end_ms, text=seg_text)
            )

        results.append(
            SubtitleSegment(
                end=seg_end_ms,
                sequence=sequence,
                start=seg_start_ms,
                text=seg_text,
                tokens=tokens,
                type="Speech",
            )
        )

        if on_progress is not None and duration is not None and duration > 0:
            percent = min(100.0, max(0.0, (seg_end_sec / duration) * 100.0))
            on_progress(
                percent,
                {
                    "segment_count": sequence + 1,
                    "audio_position": round(seg_end_sec, 2),
                    "audio_duration": round(duration, 2),
                },
            )

    return results


def transcribe_audio(
    audio_path: Path,
    settings: Settings,
    model_name: Optional[str] = None,
    language: Optional[str] = None,
    on_progress: Optional[TranscribeProgressCallback] = None,
    on_model_ready: Optional[Callable[[], None]] = None,
) -> tuple[list[SubtitleSegment], Optional[str]]:
    """使用 faster-whisper（CPU int8）生成 word-level 字幕分段与检测到的语言。"""
    selected_model = model_name or settings.whisper_model
    logger.info(
        "Loading faster-whisper model=%s device=%s compute_type=%s",
        selected_model,
        settings.whisper_device,
        settings.whisper_compute_type,
    )

    try:
        download_root: Optional[str] = None
        if settings.whisper_download_root is not None:
            resolved_root = settings.whisper_download_root.expanduser().resolve()
            resolved_root.mkdir(parents=True, exist_ok=True)
            download_root = str(resolved_root)

        model = WhisperModel(
            model_size_or_path=selected_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            cpu_threads=settings.whisper_cpu_threads,
            download_root=download_root,
        )

        if on_model_ready is not None:
            on_model_ready()

        logger.info("Transcribing audio file: %s", audio_path)
        segments_iter, info = model.transcribe(
            str(audio_path),
            language=language,
            beam_size=settings.whisper_beam_size,
            word_timestamps=True,
            vad_filter=settings.whisper_vad_filter,
        )
        duration = getattr(info, "duration", None)
        segments = build_subtitle_segments(
            segments_iter,
            duration=float(duration) if duration is not None else None,
            on_progress=on_progress,
        )
        detected_language = getattr(info, "language", language)
        return segments, detected_language
    except Exception as exc:
        raise TranscriptionError(f"Whisper transcription failed: {exc}") from exc


def write_subtitles_json(segments: list[SubtitleSegment], output_path: Path) -> Path:
    """将字幕分段列表序列化为 JSON 文件，格式与 1.json 对齐。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [segment.model_dump() for segment in segments]
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Saved subtitle JSON (%d segments) to %s", len(segments), output_path)
    return output_path
