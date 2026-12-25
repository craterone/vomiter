"""流水线端到端进度通知与文件回调集成测试。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import pytest
import respx

from vomiter.config import Settings
from vomiter.models import ConvertResult, DownloadResult, SubtitleSegment, SubtitleToken
from vomiter.pipeline import run_pipeline


@respx.mock
def test_pipeline_sends_json_progress_and_multipart_file_to_same_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audio_file = tmp_path / "sample.wav"
    audio_file.write_bytes(b"RIFFfakewav")
    output_file = tmp_path / "subtitle.json"
    callback_url = "https://callback.example.com/jobs/123"

    route = respx.post(callback_url).mock(return_value=httpx.Response(200, text="ok"))

    def fake_download_media(
        source: str,
        work_dir: Path,
        settings: Settings,
        mode: Any = None,
        cookies_file: Optional[Path] = None,
        on_progress: Optional[Callable[[float, Optional[dict[str, Any]]], None]] = None,
    ) -> DownloadResult:
        if on_progress is not None:
            on_progress(50.0, {"downloaded_bytes": 50, "total_bytes": 100})
            on_progress(100.0, {"downloaded_bytes": 100, "total_bytes": 100})
        return DownloadResult(file_path=audio_file, source_type="direct", is_temporary=False)

    def fake_ensure_whisper_audio(
        input_path: Path,
        work_dir: Path,
        settings: Settings,
        force_convert: bool = False,
    ) -> ConvertResult:
        return ConvertResult(audio_path=input_path, converted=False)

    def fake_transcribe_audio(
        audio_path: Path,
        settings: Settings,
        model_name: Optional[str] = None,
        language: Optional[str] = None,
        on_progress: Optional[Callable[[float, Optional[dict[str, Any]]], None]] = None,
        on_model_ready: Optional[Callable[[], None]] = None,
    ) -> tuple[list[SubtitleSegment], Optional[str]]:
        if on_model_ready is not None:
            on_model_ready()
        if on_progress is not None:
            on_progress(50.0, {"segment_count": 1, "audio_position": 5.0, "audio_duration": 10.0})
            on_progress(100.0, {"segment_count": 2, "audio_position": 10.0, "audio_duration": 10.0})
        segments = [
            SubtitleSegment(
                end=1000,
                sequence=0,
                start=0,
                text="Hello",
                tokens=[SubtitleToken(start=0, end=1000, text="Hello")],
            )
        ]
        return segments, "en"

    monkeypatch.setattr("vomiter.pipeline.download_media", fake_download_media)
    monkeypatch.setattr("vomiter.pipeline.ensure_whisper_audio", fake_ensure_whisper_audio)
    monkeypatch.setattr("vomiter.pipeline.transcribe_audio", fake_transcribe_audio)

    settings = Settings(callback_progress_interval=0.0, callback_retry_backoff=0.0)
    result = run_pipeline(
        source="https://example.com/sample.wav",
        output_path=output_file,
        settings=settings,
        callback_url=callback_url,
        callback_headers={"Authorization": "Bearer secret"},
    )

    assert result.segment_count == 1
    assert result.callback is not None
    assert result.callback.status_code == 200

    json_events: list[dict[str, Any]] = []
    multipart_requests = []
    for call in route.calls:
        content_type = call.request.headers["content-type"]
        assert call.request.headers["authorization"] == "Bearer secret"
        if content_type.startswith("application/json"):
            json_events.append(json.loads(call.request.content.decode("utf-8")))
        elif content_type.startswith("multipart/form-data"):
            multipart_requests.append(call.request)
        else:
            pytest.fail(f"Unexpected Content-Type: {content_type}")

    # 同一个 callback URL 同时收到了 JSON 进度通知与 multipart/form-data 文件上传
    assert len(multipart_requests) == 1
    assert b'name="file"; filename="subtitle.json"' in multipart_requests[0].content

    stages = [item["stage"] for item in json_events]
    assert stages[0] == "downloading"
    assert "converting" in stages
    assert "transcribing" in stages
    assert "uploading" in stages
    assert stages[-1] == "completed"
    assert json_events[-1]["progress"] == 100.0
    assert json_events[-1]["status"] == "completed"


@respx.mock
def test_pipeline_sends_failed_progress_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://callback.example.com/jobs/fail"
    route = respx.post(callback_url).mock(return_value=httpx.Response(200, text="ok"))

    def fake_download_media(*args: Any, **kwargs: Any) -> DownloadResult:
        raise RuntimeError("boom download")

    monkeypatch.setattr("vomiter.pipeline.download_media", fake_download_media)

    settings = Settings(callback_progress_interval=0.0)
    with pytest.raises(RuntimeError, match="boom download"):
        run_pipeline(
            source="https://example.com/bad.mp4",
            output_path=tmp_path / "subtitle.json",
            settings=settings,
            callback_url=callback_url,
        )

    json_events = [
        json.loads(call.request.content.decode("utf-8"))
        for call in route.calls
        if call.request.headers["content-type"].startswith("application/json")
    ]
    assert json_events[-1]["stage"] == "failed"
    assert json_events[-1]["status"] == "failed"
    assert "boom download" in json_events[-1]["message"]
