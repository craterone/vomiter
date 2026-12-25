"""回调模块：向同一个 callback URL 发送 JSON 进度通知与 multipart/form-data 字幕文件上传。"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Mapping, Optional

import httpx

from vomiter.config import Settings
from vomiter.models import CallbackResult, PipelineStage, ProgressEvent

logger = logging.getLogger(__name__)


class CallbackError(RuntimeError):
    """回调文件上传失败异常。"""


def _sanitize_headers(headers: Optional[Mapping[str, str]]) -> dict[str, str]:
    """复制自定义请求头并移除 Content-Type，交由 httpx 自动按 JSON 或 multipart 设置。"""
    if not headers:
        return {}
    return {
        key: value
        for key, value in headers.items()
        if key.lower() != "content-type"
    }


def send_progress_notification(
    callback_url: str,
    event: ProgressEvent,
    settings: Settings,
    headers: Optional[Mapping[str, str]] = None,
    client: Optional[httpx.Client] = None,
) -> bool:
    """向 callback URL 发送 application/json 进度通知；失败仅记录警告，不中断主流程。"""
    request_headers = _sanitize_headers(headers)
    payload = event.model_dump(mode="json", exclude_none=True)

    try:
        if client is not None:
            response = client.post(callback_url, headers=request_headers, json=payload)
        else:
            with httpx.Client(
                timeout=settings.callback_progress_timeout,
                follow_redirects=True,
            ) as temp_client:
                response = temp_client.post(
                    callback_url,
                    headers=request_headers,
                    json=payload,
                )

        if response.is_success:
            logger.debug(
                "Progress callback succeeded: stage=%s progress=%.1f%% (HTTP %d)",
                event.stage.value,
                event.progress,
                response.status_code,
            )
            return True

        logger.warning(
            "Progress callback returned HTTP %d for stage=%s progress=%.1f%%: %s",
            response.status_code,
            event.stage.value,
            event.progress,
            response.text[:200],
        )
        return False
    except httpx.HTTPError as exc:
        logger.warning(
            "Progress callback failed for stage=%s progress=%.1f%%: %s",
            event.stage.value,
            event.progress,
            exc,
        )
        return False


class CallbackProgressReporter:
    """带节流与连接复用的 JSON 进度回调上报器。"""

    def __init__(
        self,
        callback_url: str,
        settings: Settings,
        headers: Optional[Mapping[str, str]] = None,
        min_interval: Optional[float] = None,
    ) -> None:
        self._callback_url = callback_url
        self._settings = settings
        self._headers = _sanitize_headers(headers)
        self._min_interval = (
            settings.callback_progress_interval
            if min_interval is None
            else max(0.0, min_interval)
        )
        self._last_sent_at: Optional[float] = None
        self._last_stage: Optional[PipelineStage] = None
        self._client: Optional[httpx.Client] = None

    def __enter__(self) -> CallbackProgressReporter:
        self._client = httpx.Client(
            timeout=self._settings.callback_progress_timeout,
            follow_redirects=True,
        )
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def close(self) -> None:
        """关闭内部复用的 HTTP 客户端。"""
        if self._client is not None:
            self._client.close()
            self._client = None

    def report(self, event: ProgressEvent, force: bool = False) -> bool:
        """按节流策略发送进度事件；阶段切换、终态或 force=True 时立即发送。"""
        now = time.monotonic()
        stage_changed = self._last_stage != event.stage
        is_terminal = event.status != "running" or event.stage in {
            PipelineStage.COMPLETED,
            PipelineStage.FAILED,
        }

        if not (force or stage_changed or is_terminal):
            if (
                self._last_sent_at is not None
                and (now - self._last_sent_at) < self._min_interval
            ):
                return False

        self._last_sent_at = now
        self._last_stage = event.stage
        return send_progress_notification(
            callback_url=self._callback_url,
            event=event,
            settings=self._settings,
            headers=self._headers,
            client=self._client,
        )


def upload_subtitle_file(
    callback_url: str,
    file_path: Path,
    settings: Settings,
    field_name: Optional[str] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> CallbackResult:
    """以 multipart/form-data 文件形式上传字幕 JSON 至回调地址，支持失败自动重试。"""
    if not file_path.is_file():
        raise CallbackError(f"Subtitle file does not exist: {file_path}")

    form_field = field_name or settings.callback_field_name
    request_headers = _sanitize_headers(headers)
    file_bytes = file_path.read_bytes()

    last_error: Optional[Exception] = None
    max_attempts = settings.callback_max_retries

    with httpx.Client(timeout=settings.callback_timeout, follow_redirects=True) as client:
        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(
                    "Uploading subtitle file %s to %s (attempt %d/%d)",
                    file_path.name,
                    callback_url,
                    attempt,
                    max_attempts,
                )
                response = client.post(
                    callback_url,
                    headers=request_headers,
                    files={
                        form_field: (
                            file_path.name,
                            file_bytes,
                            "application/json",
                        )
                    },
                )

                if response.is_success:
                    logger.info(
                        "Callback upload succeeded with HTTP %d",
                        response.status_code,
                    )
                    return CallbackResult(
                        url=callback_url,
                        status_code=response.status_code,
                        response_text=response.text[:500],
                    )

                # 4xx 视为客户端或鉴权错误，直接失败不重试；5xx 进行重试
                if 400 <= response.status_code < 500:
                    raise CallbackError(
                        f"Callback upload rejected with HTTP {response.status_code}: "
                        f"{response.text[:300]}"
                    )

                last_error = CallbackError(
                    f"Callback server returned HTTP {response.status_code}: "
                    f"{response.text[:300]}"
                )
            except CallbackError:
                raise
            except httpx.HTTPError as exc:
                last_error = exc

            if attempt < max_attempts:
                sleep_seconds = settings.callback_retry_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Callback upload attempt %d failed (%s); retrying in %.1fs",
                    attempt,
                    last_error,
                    sleep_seconds,
                )
                time.sleep(sleep_seconds)

    raise CallbackError(
        f"Callback upload failed after {max_attempts} attempts to {callback_url}: {last_error}"
    ) from last_error
