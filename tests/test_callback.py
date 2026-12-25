"""回调文件上传单元测试。"""

from pathlib import Path

import httpx
import pytest
import respx

from vomiter.callback import CallbackError, upload_subtitle_file
from vomiter.config import Settings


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
