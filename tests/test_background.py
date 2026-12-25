"""后台运行模块与 CLI --background 参数单元测试。"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vomiter.background import (
    BackgroundError,
    build_background_command,
    launch_background_job,
    resolve_background_log_path,
)
from vomiter.cli import app
from vomiter.config import Settings
from vomiter.models import BackgroundJobResult, DownloadMode

runner = CliRunner()


def test_resolve_background_log_path_uses_explicit_file(tmp_path: Path) -> None:
    settings = Settings(background_log_dir=tmp_path / "default_logs")
    custom_log = tmp_path / "custom" / "job.log"

    resolved = resolve_background_log_path(settings, log_file=custom_log)
    assert resolved == custom_log.resolve()


def test_resolve_background_log_path_generates_unique_file_in_log_dir(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    settings = Settings(background_log_dir=log_dir)

    first = resolve_background_log_path(settings)
    second = resolve_background_log_path(settings)

    assert first.parent == log_dir.resolve()
    assert first.name.startswith("vomiter_")
    assert first.suffix == ".log"
    assert first != second


def test_build_background_command_forwards_options(tmp_path: Path) -> None:
    output_file = tmp_path / "out.json"
    cookies_file = tmp_path / "cookies.txt"

    cmd = build_background_command(
        source="https://example.com/media.mp4",
        output_path=output_file,
        callback_url="https://callback.example.com/hook",
        callback_field="subtitle",
        callback_headers=["Authorization: Bearer token", "X-Env: prod"],
        callback_progress=False,
        callback_progress_interval=1.5,
        model="small",
        language="zh",
        download_mode=DownloadMode.DIRECT,
        cookies=cookies_file,
        force_convert=True,
        cpu_threads=4,
        beam_size=3,
        vad_filter=False,
        keep_temp=True,
        verbose=True,
        python_executable="/usr/bin/python3",
    )

    assert cmd[:4] == ["/usr/bin/python3", "-m", "vomiter", "run"]
    assert "--background" not in cmd
    assert "-b" not in cmd
    assert "--log-file" not in cmd
    assert "--output" in cmd
    assert str(output_file.resolve()) in cmd
    assert "--callback" in cmd
    assert "https://callback.example.com/hook" in cmd
    assert "--callback-field" in cmd
    assert "subtitle" in cmd
    assert cmd.count("--callback-header") == 2
    assert "--no-callback-progress" in cmd
    assert "--callback-progress-interval" in cmd
    assert "1.5" in cmd
    assert "--model" in cmd
    assert "small" in cmd
    assert "--language" in cmd
    assert "zh" in cmd
    assert "--download-mode" in cmd
    assert "direct" in cmd
    assert "--cookies" in cmd
    assert str(cookies_file.resolve()) in cmd
    assert "--force-convert" in cmd
    assert "--cpu-threads" in cmd
    assert "4" in cmd
    assert "--beam-size" in cmd
    assert "3" in cmd
    assert "--no-vad-filter" in cmd
    assert "--keep-temp" in cmd
    assert "--verbose" in cmd
    assert cmd[-2:] == ["--", "https://example.com/media.mp4"]


def test_launch_background_job_spawns_detached_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class DummyProcess:
        pid = 43210

    def fake_popen(cmd: list[str], **kwargs: Any) -> DummyProcess:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return DummyProcess()

    monkeypatch.setattr("vomiter.background.subprocess.Popen", fake_popen)

    log_file = tmp_path / "nested" / "task.log"
    output_file = tmp_path / "subtitle.json"
    settings = Settings(background_log_dir=tmp_path / "logs")

    job = launch_background_job(
        source="https://example.com/audio.mp3",
        output_path=output_file,
        settings=settings,
        log_file=log_file,
        cwd=tmp_path,
    )

    assert job.pid == 43210
    assert job.output_path == output_file.resolve()
    assert job.log_path == log_file.resolve()
    assert log_file.exists()
    assert captured["cmd"][-1] == "https://example.com/audio.mp3"
    assert captured["kwargs"]["stdin"] == subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] == subprocess.STDOUT
    assert captured["kwargs"]["close_fds"] is True
    assert captured["kwargs"]["cwd"] == str(tmp_path)
    assert captured["kwargs"]["env"]["PYTHONUNBUFFERED"] == "1"


def test_launch_background_job_wraps_os_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_popen(*args: Any, **kwargs: Any) -> Any:
        raise OSError("spawn failed")

    monkeypatch.setattr("vomiter.background.subprocess.Popen", failing_popen)

    with pytest.raises(BackgroundError, match="spawn failed"):
        launch_background_job(
            source="https://example.com/audio.mp3",
            output_path=tmp_path / "subtitle.json",
            settings=Settings(background_log_dir=tmp_path / "logs"),
        )


def test_cli_run_background_launches_job_without_running_pipeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_file = tmp_path / "subtitle.json"
    log_file = tmp_path / "run.log"
    called: dict[str, Any] = {}

    def fake_launch_background_job(**kwargs: Any) -> BackgroundJobResult:
        called.update(kwargs)
        return BackgroundJobResult(
            pid=9876,
            output_path=output_file.resolve(),
            log_path=log_file.resolve(),
            command=["python", "-m", "vomiter", "run"],
        )

    def fail_run_pipeline(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("run_pipeline should not be invoked in background mode")

    monkeypatch.setattr("vomiter.cli.launch_background_job", fake_launch_background_job)
    monkeypatch.setattr("vomiter.cli.run_pipeline", fail_run_pipeline)

    result = runner.invoke(
        app,
        [
            "run",
            "https://example.com/video.mp4",
            "-o",
            str(output_file),
            "--background",
            "--log-file",
            str(log_file),
            "--model",
            "small",
        ],
    )

    assert result.exit_code == 0
    assert "9876" in result.stdout
    assert str(output_file.resolve()) in result.stdout
    assert str(log_file.resolve()) in result.stdout
    assert called["source"] == "https://example.com/video.mp4"
    assert called["model"] == "small"
    assert called["log_file"] == log_file


def test_cli_run_background_validates_headers_before_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_launch(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("launch_background_job should not be called on invalid headers")

    monkeypatch.setattr("vomiter.cli.launch_background_job", fail_launch)

    result = runner.invoke(
        app,
        [
            "run",
            "https://example.com/video.mp4",
            "--background",
            "--callback-header",
            "InvalidHeaderWithoutColon",
        ],
    )

    assert result.exit_code != 0
