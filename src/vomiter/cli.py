"""vomiter CLI 命令行入口。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import typer

from vomiter.background import launch_background_job
from vomiter.config import Settings
from vomiter.models import DownloadMode
from vomiter.pipeline import run_pipeline

app = typer.Typer(
    name="vomiter",
    help="基于 yt-dlp、ffmpeg 和 faster-whisper 的字幕生成命令行工具。",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """基于 yt-dlp、ffmpeg 和 faster-whisper 的字幕生成命令行工具。"""


def _configure_logging(verbose: bool) -> None:
    """初始化日志级别与输出格式。"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _parse_headers(raw_headers: list[str]) -> dict[str, str]:
    """解析形如 'Key: Value' 的回调请求头参数列表。"""
    headers: dict[str, str] = {}
    for item in raw_headers:
        if ":" not in item:
            raise typer.BadParameter(
                f"Invalid header format '{item}'. Expected 'Key: Value'."
            )
        key, value = item.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            raise typer.BadParameter(f"Header name cannot be empty in '{item}'.")
        headers[key] = value
    return headers


@app.command("run")
def run_command(
    source: str = typer.Argument(
        ...,
        help="媒体 URL（YouTube / Bilibili / 普通直链）或本地文件路径。",
    ),
    output: Path = typer.Option(
        Path("subtitle.json"),
        "--output",
        "-o",
        help="输出字幕 JSON 文件路径。",
    ),
    callback: Optional[str] = typer.Option(
        None,
        "--callback",
        "-c",
        help="回调 URL：运行期间推送 JSON 进度通知，完成后以 multipart/form-data 上传字幕文件。",
    ),
    callback_field: Optional[str] = typer.Option(
        None,
        "--callback-field",
        help="回调上传文件时的表单字段名（默认 file）。",
    ),
    callback_header: list[str] = typer.Option(
        [],
        "--callback-header",
        help="回调自定义请求头（格式 'Key: Value'，可多次传入）。",
    ),
    callback_progress: bool = typer.Option(
        True,
        "--callback-progress/--no-callback-progress",
        help="配置 --callback 时是否推送 JSON 进度通知（默认开启）。",
    ),
    callback_progress_interval: Optional[float] = typer.Option(
        None,
        "--callback-progress-interval",
        min=0.0,
        help="同阶段进度回调最小发送间隔（秒，默认 2.0）。",
    ),
    model: Optional[str] = typer.Option(
        None,
        "--model",
        "-m",
        help="Whisper 模型名称（默认 medium）。",
    ),
    language: Optional[str] = typer.Option(
        None,
        "--language",
        "-l",
        help="指定语言代码（如 en、zh），留空则自动识别。",
    ),
    download_mode: DownloadMode = typer.Option(
        DownloadMode.AUTO,
        "--download-mode",
        help="下载模式：auto（自动识别）/ yt-dlp / direct。",
    ),
    cookies: Optional[Path] = typer.Option(
        None,
        "--cookies",
        help="传递给 yt-dlp 的 cookies.txt 文件路径。",
    ),
    force_convert: bool = typer.Option(
        False,
        "--force-convert",
        help="强制使用 ffmpeg 转换为 16kHz 单声道 WAV。",
    ),
    cpu_threads: Optional[int] = typer.Option(
        None,
        "--cpu-threads",
        min=0,
        help="Whisper CPU 线程数（0 表示自动）。",
    ),
    beam_size: Optional[int] = typer.Option(
        None,
        "--beam-size",
        min=1,
        help="Whisper 解码 beam size（默认 5）。",
    ),
    vad_filter: Optional[bool] = typer.Option(
        None,
        "--vad-filter/--no-vad-filter",
        help="是否启用 VAD 静音过滤（默认开启）。",
    ),
    keep_temp: bool = typer.Option(
        False,
        "--keep-temp",
        help="保留临时下载和转码目录以便排查。",
    ),
    background: bool = typer.Option(
        False,
        "--background",
        "-b",
        help="以后台独立子进程方式运行任务，命令立即返回。",
    ),
    log_file: Optional[Path] = typer.Option(
        None,
        "--log-file",
        help="后台运行时的日志输出文件路径（仅在 --background 时生效，默认自动生成）。",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="打印详细调试日志。",
    ),
) -> None:
    """下载媒体、按需转码、生成 word-level 字幕 JSON，并可选上传至 callback 地址。"""
    headers = _parse_headers(callback_header)

    settings = Settings()
    if cpu_threads is not None:
        settings.whisper_cpu_threads = cpu_threads
    if beam_size is not None:
        settings.whisper_beam_size = beam_size
    if vad_filter is not None:
        settings.whisper_vad_filter = vad_filter
    if callback_progress_interval is not None:
        settings.callback_progress_interval = callback_progress_interval

    if background:
        try:
            job = launch_background_job(
                source=source,
                output_path=output,
                settings=settings,
                log_file=log_file,
                callback_url=callback,
                callback_field=callback_field,
                callback_headers=callback_header or None,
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
        except Exception as exc:
            typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from exc

        typer.secho(f"后台任务已启动 (PID: {job.pid})", fg=typer.colors.GREEN)
        typer.echo(f"输出文件: {job.output_path}")
        typer.echo(f"日志文件: {job.log_path}")
        return

    _configure_logging(verbose=verbose)

    try:
        result = run_pipeline(
            source=source,
            output_path=output,
            settings=settings,
            callback_url=callback,
            callback_field_name=callback_field,
            callback_headers=headers or None,
            model_name=model,
            language=language,
            download_mode=download_mode,
            cookies_file=cookies,
            force_convert=force_convert,
            keep_temp=keep_temp,
            notify_progress=callback_progress,
        )
    except Exception as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.secho(f"字幕生成完成: {result.output_path}", fg=typer.colors.GREEN)
    typer.echo(
        f"分段数: {result.segment_count} | "
        f"识别语言: {result.detected_language or 'unknown'} | "
        f"已转码: {'是' if result.converted else '否'}"
    )
    if result.callback is not None:
        typer.secho(
            f"回调上传成功: {result.callback.url} (HTTP {result.callback.status_code})",
            fg=typer.colors.CYAN,
        )


if __name__ == "__main__":
    app()
