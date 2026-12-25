"""后台运行模块：以独立守护子进程方式启动 vomiter 任务并重定向日志。"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from vomiter.config import Settings
from vomiter.models import BackgroundJobResult, DownloadMode


class BackgroundError(RuntimeError):
    """后台任务启动异常。"""


def resolve_background_log_path(
    settings: Settings,
    log_file: Optional[Path] = None,
) -> Path:
    """解析后台日志文件路径：优先使用用户指定路径，否则在默认日志目录下生成唯一文件名。"""
    if log_file is not None:
        return log_file.expanduser().resolve()

    log_dir = settings.background_log_dir.expanduser().resolve()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    return log_dir / f"vomiter_{timestamp}_{suffix}.log"


def build_background_command(
    source: str,
    output_path: Path,
    *,
    callback_url: Optional[str] = None,
    callback_field: Optional[str] = None,
    callback_headers: Optional[Sequence[str]] = None,
    callback_progress: bool = True,
    callback_progress_interval: Optional[float] = None,
    model: Optional[str] = None,
    language: Optional[str] = None,
    download_mode: DownloadMode = DownloadMode.AUTO,
    cookies: Optional[Path] = None,
    force_convert: bool = False,
    cpu_threads: Optional[int] = None,
    beam_size: Optional[int] = None,
    vad_filter: Optional[bool] = None,
    keep_temp: bool = False,
    verbose: bool = False,
    python_executable: Optional[str] = None,
) -> list[str]:
    """根据结构化参数构造后台子进程 CLI 命令（不含 --background）。"""
    cmd: list[str] = [
        python_executable or sys.executable,
        "-m",
        "vomiter",
        "run",
        "--output",
        str(output_path.expanduser().resolve()),
        "--download-mode",
        download_mode.value,
    ]

    if callback_url is not None:
        cmd.extend(["--callback", callback_url])
    if callback_field is not None:
        cmd.extend(["--callback-field", callback_field])
    if callback_headers:
        for header in callback_headers:
            cmd.extend(["--callback-header", header])
    if not callback_progress:
        cmd.append("--no-callback-progress")
    if callback_progress_interval is not None:
        cmd.extend(["--callback-progress-interval", str(callback_progress_interval)])
    if model is not None:
        cmd.extend(["--model", model])
    if language is not None:
        cmd.extend(["--language", language])
    if cookies is not None:
        cmd.extend(["--cookies", str(cookies.expanduser().resolve())])
    if force_convert:
        cmd.append("--force-convert")
    if cpu_threads is not None:
        cmd.extend(["--cpu-threads", str(cpu_threads)])
    if beam_size is not None:
        cmd.extend(["--beam-size", str(beam_size)])
    if vad_filter is True:
        cmd.append("--vad-filter")
    elif vad_filter is False:
        cmd.append("--no-vad-filter")
    if keep_temp:
        cmd.append("--keep-temp")
    if verbose:
        cmd.append("--verbose")

    cmd.extend(["--", source])
    return cmd


def launch_background_job(
    source: str,
    output_path: Path,
    *,
    settings: Optional[Settings] = None,
    log_file: Optional[Path] = None,
    callback_url: Optional[str] = None,
    callback_field: Optional[str] = None,
    callback_headers: Optional[Sequence[str]] = None,
    callback_progress: bool = True,
    callback_progress_interval: Optional[float] = None,
    model: Optional[str] = None,
    language: Optional[str] = None,
    download_mode: DownloadMode = DownloadMode.AUTO,
    cookies: Optional[Path] = None,
    force_convert: bool = False,
    cpu_threads: Optional[int] = None,
    beam_size: Optional[int] = None,
    vad_filter: Optional[bool] = None,
    keep_temp: bool = False,
    verbose: bool = False,
    cwd: Optional[Path] = None,
) -> BackgroundJobResult:
    """以脱离当前终端会话的独立子进程方式启动任务，并将输出重定向到日志文件。"""
    active_settings = settings or Settings()
    resolved_output = output_path.expanduser().resolve()
    resolved_log = resolve_background_log_path(active_settings, log_file=log_file)

    cmd = build_background_command(
        source=source,
        output_path=resolved_output,
        callback_url=callback_url,
        callback_field=callback_field,
        callback_headers=callback_headers,
        callback_progress=callback_progress,
        callback_progress_interval=callback_progress_interval,
        model=model,
        language=language,
        download_mode=download_mode,
        cookies=cookies,
        force_convert=force_convert,
        cpu_threads=cpu_threads,
        beam_size=beam_size,
        vad_filter=vad_filter,
        keep_temp=keep_temp,
        verbose=verbose,
    )

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    popen_kwargs: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
        "close_fds": True,
        "env": env,
        "cwd": str(cwd or Path.cwd()),
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    try:
        resolved_log.parent.mkdir(parents=True, exist_ok=True)
        with resolved_log.open("a", encoding="utf-8") as log_fp:
            process = subprocess.Popen(
                cmd,
                stdout=log_fp,
                **popen_kwargs,
            )
    except OSError as exc:
        raise BackgroundError(f"Failed to launch background process: {exc}") from exc

    return BackgroundJobResult(
        pid=process.pid,
        output_path=resolved_output,
        log_path=resolved_log,
        command=cmd,
    )
