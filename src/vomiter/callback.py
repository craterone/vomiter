"""字幕文件回调上传模块（multipart/form-data）。"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Mapping, Optional

import httpx

from vomiter.config import Settings
from vomiter.models import CallbackResult

logger = logging.getLogger(__name__)


class CallbackError(RuntimeError):
    """回调文件上传失败异常。"""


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
    request_headers = dict(headers) if headers else {}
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
