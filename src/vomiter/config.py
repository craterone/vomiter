"""全局配置管理模块。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_models_dir() -> Path:
    """获取默认模型缓存目录：优先指向项目根目录下的 models 目录。"""
    candidate_root = Path(__file__).resolve().parents[2]
    if (candidate_root / "pyproject.toml").is_file():
        return candidate_root / "models"
    return Path.cwd() / "models"


def _default_logs_dir() -> Path:
    """获取默认后台日志目录：优先指向项目根目录下的 logs 目录。"""
    candidate_root = Path(__file__).resolve().parents[2]
    if (candidate_root / "pyproject.toml").is_file():
        return candidate_root / "logs"
    return Path.cwd() / "logs"


class Settings(BaseSettings):
    """vomiter 运行时配置，支持通过 VOMITER_* 环境变量或 .env 文件覆盖。"""

    model_config = SettingsConfigDict(
        env_prefix="VOMITER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Whisper 模型与推理配置
    whisper_model: str = Field(default="medium", description="Whisper 模型名称")
    whisper_device: str = Field(default="cpu", description="推理设备，目前默认 cpu")
    whisper_compute_type: str = Field(default="int8", description="CTranslate2 计算精度")
    whisper_cpu_threads: int = Field(default=0, ge=0, description="CPU 线程数，0 表示自动")
    whisper_beam_size: int = Field(default=5, ge=1, description="Beam search 宽度")
    whisper_vad_filter: bool = Field(default=True, description="是否开启 VAD 静音过滤")
    whisper_download_root: Optional[Path] = Field(
        default_factory=_default_models_dir,
        description="模型缓存目录，默认存放在项目根目录的 models 目录",
    )

    # FFmpeg 可执行文件路径
    ffmpeg_bin: str = Field(default="ffmpeg", description="ffmpeg 命令或绝对路径")
    ffprobe_bin: str = Field(default="ffprobe", description="ffprobe 命令或绝对路径")

    # 下载配置
    download_timeout: float = Field(default=300.0, gt=0, description="普通下载超时时间（秒）")
    download_chunk_size: int = Field(
        default=1024 * 256,
        ge=1024,
        description="普通流式下载分块大小（字节）",
    )

    # 回调上传与进度通知配置
    callback_timeout: float = Field(default=30.0, gt=0, description="回调请求超时时间（秒）")
    callback_max_retries: int = Field(default=3, ge=1, description="回调失败最大重试次数")
    callback_retry_backoff: float = Field(
        default=1.5,
        ge=0,
        description="回调重试指数退避基数（秒）",
    )
    callback_field_name: str = Field(default="file", description="回调上传文件的表单字段名")
    callback_progress_timeout: float = Field(
        default=10.0,
        gt=0,
        description="进度回调请求超时时间（秒）",
    )
    callback_progress_interval: float = Field(
        default=2.0,
        ge=0,
        description="同阶段进度回调最小发送间隔（秒）",
    )

    # 后台运行配置
    background_log_dir: Path = Field(
        default_factory=_default_logs_dir,
        description="后台运行默认日志目录，默认存放在项目根目录的 logs 目录",
    )
