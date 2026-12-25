"""回调进度通知与文件上传单元测试。"""

import json
from pathlib import Path

import httpx
import pytest
import respx

from vomiter.callback import (
    CallbackError,
    CallbackProgressReporter,
    send_progress_notification,
    upload_subtitle_file,
)
from vomiter.config import Settings
from vomiter.models import PipelineStage, ProgressEvent


@respx.mock
def test_upload_subtitle_file_success(tmp_path: Path) -> None:
    subtitle_file = tmp_path / "subtitle.json"
    subtitle_file.write_text("[]", encoding="utf-8")

    route = respx.post("https://callback.example.com/upload").mock(
        return_value=httpx.Response(200, text="ok")
    )

    settings = Settings(callback_max_retries=2, callback_retry_backoff=0)
    result = upload_subtitle_file(
        callback_url="https://callback.example.com/upload",
        file_path=subtitle_file,
        settings=settings,
        headers={"Authorization": "Bearer token"},
    )

    assert route.called
    request = route.calls[0].request
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert request.headers["authorization"] == "Bearer token"
    assert result.status_code == 200
    assert result.response_text == "ok"


@respx.mock
def test_upload_subtitle_file_retry_on_5xx(tmp_path: Path) -> None:
    subtitle_file = tmp_path / "subtitle.json"
    subtitle_file.write_text("[]", encoding="utf-8")

    route = respx.post("https://callback.example.com/upload").mock(
        side_effect=[
            httpx.Response(502, text="bad gateway"),
            httpx.Response(201, text="created"),
        ]
    )

    settings = Settings(callback_max_retries=3, callback_retry_backoff=0)
    result = upload_subtitle_file(
        callback_url="https://callback.example.com/upload",
        file_path=subtitle_file,
        settings=settings,
    )

    assert route.call_count == 2
    assert result.status_code == 201


@respx.mock
def test_upload_subtitle_file_no_retry_on_4xx(tmp_path: Path) -> None:
    subtitle_file = tmp_path / "subtitle.json"
    subtitle_file.write_text("[]", encoding="utf-8")

    route = respx.post("https://callback.example.com/upload").mock(
        return_value=httpx.Response(401, text="unauthorized")
    )

    settings = Settings(callback_max_retries=3, callback_retry_backoff=0)
    with pytest.raises(CallbackError):
        upload_subtitle_file(
            callback_url="https://callback.example.com/upload",
            file_path=subtitle_file,
            settings=settings,
        )

    assert route.call_count == 1


@respx.mock
def test_send_progress_notification_json() -> None:
    route = respx.post("https://callback.example.com/hook").mock(
        return_value=httpx.Response(200, text="ok")
    )

    settings = Settings(callback_progress_timeout=5.0)
    event = ProgressEvent(
        stage=PipelineStage.TRANSCRIBING,
        progress=62.5,
        stage_progress=45.0,
        message="Transcribing audio (45.0%)",
        detail={"segment_count": 12},
    )
    ok = send_progress_notification(
        callback_url="https://callback.example.com/hook",
        event=event,
        settings=settings,
        headers={"Authorization": "Bearer token", "Content-Type": "text/plain"},
    )

    assert ok is True
    assert route.call_count == 1
    request = route.calls[0].request
    assert request.headers["content-type"].startswith("application/json")
    assert request.headers["authorization"] == "Bearer token"
    payload = json.loads(request.content.decode("utf-8"))
    assert payload == {
        "event": "progress",
        "stage": "transcribing",
        "status": "running",
        "progress": 62.5,
        "stage_progress": 45.0,
        "message": "Transcribing audio (45.0%)",
        "detail": {"segment_count": 12},
    }


@respx.mock
def test_send_progress_notification_failure_is_non_fatal() -> None:
    respx.post("https://callback.example.com/hook").mock(
        return_value=httpx.Response(500, text="server error")
    )

    settings = Settings(callback_progress_timeout=5.0)
    event = ProgressEvent(
        stage=PipelineStage.DOWNLOADING,
        progress=10.0,
        message="Downloading...",
    )
    ok = send_progress_notification(
        callback_url="https://callback.example.com/hook",
        event=event,
        settings=settings,
    )

    assert ok is False


@respx.mock
def test_progress_reporter_throttling_and_stage_change() -> None:
    route = respx.post("https://callback.example.com/hook").mock(
        return_value=httpx.Response(200, text="ok")
    )
    settings = Settings(callback_progress_interval=60.0)

    with CallbackProgressReporter(
        callback_url="https://callback.example.com/hook",
        settings=settings,
    ) as reporter:
        # 首次发送立即触发
        assert reporter.report(
            ProgressEvent(stage=PipelineStage.DOWNLOADING, progress=5.0)
        ) is True
        # 同阶段间隔内被节流跳过
        assert reporter.report(
            ProgressEvent(stage=PipelineStage.DOWNLOADING, progress=10.0)
        ) is False
        # 强制发送不受节流限制
        assert reporter.report(
            ProgressEvent(stage=PipelineStage.DOWNLOADING, progress=20.0),
            force=True,
        ) is True
        # 阶段切换立即触发
        assert reporter.report(
            ProgressEvent(stage=PipelineStage.CONVERTING, progress=20.0)
        ) is True
        # 终态立即触发
        assert reporter.report(
            ProgressEvent(
                stage=PipelineStage.COMPLETED,
                status="completed",
                progress=100.0,
            )
        ) is True

    assert route.call_count == 4
