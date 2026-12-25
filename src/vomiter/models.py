"""核心数据模型定义。"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field


class DownloadMode(str, Enum):
    """媒体下载策略。"""

    AUTO = "auto"
    YT_DLP = "yt-dlp"
    DIRECT = "direct"


class PipelineStage(str, Enum):
    """流水线执行阶段。"""

    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    TRANSCRIBING = "transcribing"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    FAILED = "failed"


class ProgressEvent(BaseModel):
    """回调进度通知负载（application/json）。"""

    event: str = Field(default="progress", description="事件类型，固定为 progress")
    stage: PipelineStage = Field(..., description="当前执行阶段")
    status: str = Field(default="running", description="任务状态：running / completed / failed")
    progress: float = Field(..., ge=0.0, le=100.0, description="整体进度百分比（0-100）")
    stage_progress: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="当前阶段进度百分比（0-100）",
    )
    message: str = Field(default="", description="当前阶段状态描述")
    detail: Optional[dict[str, Any]] = Field(default=None, description="附加进度明细")


class SubtitleToken(BaseModel):
    """词级时间戳单元，字段与 1.json 保持一致。"""

    end: int = Field(..., ge=0, description="结束时间（毫秒）")
    start: int = Field(..., ge=0, description="开始时间（毫秒）")
    text: str = Field(..., description="词或标点文本")


class SubtitleSegment(BaseModel):
    """字幕分段单元，字段与 1.json 保持一致。"""

    end: int = Field(..., ge=0, description="分段结束时间（毫秒）")
    sequence: int = Field(..., ge=0, description="从 0 开始的分段序号")
    start: int = Field(..., ge=0, description="分段开始时间（毫秒）")
    text: str = Field(..., description="当前分段完整文本")
    tokens: list[SubtitleToken] = Field(default_factory=list, description="词级时间戳列表")
    type: str = Field(default="Speech", description="片段类型，默认 Speech")


class DownloadResult(BaseModel):
    """媒体下载结果。"""

    file_path: Path = Field(..., description="媒体文件本地路径")
    source_type: str = Field(..., description="来源类型：local / yt-dlp / direct")
    is_temporary: bool = Field(default=True, description="是否为临时下载文件")


class ConvertResult(BaseModel):
    """音频格式探测与转换结果。"""

    audio_path: Path = Field(..., description="可供 Whisper 读取的音频文件路径")
    converted: bool = Field(..., description="是否经过 ffmpeg 转码")


class CallbackResult(BaseModel):
    """回调上传结果。"""

    url: str = Field(..., description="回调目标地址")
    status_code: int = Field(..., description="HTTP 响应状态码")
    response_text: str = Field(default="", description="响应文本摘要")


class PipelineResult(BaseModel):
    """完整字幕生成流水线执行结果。"""

    source: str = Field(..., description="原始输入 URL 或本地路径")
    output_path: Path = Field(..., description="生成的字幕 JSON 文件路径")
    segment_count: int = Field(..., ge=0, description="生成的字幕分段数")
    detected_language: Optional[str] = Field(default=None, description="识别到的语言代码")
    converted: bool = Field(default=False, description="是否触发了 ffmpeg 转码")
    callback: Optional[CallbackResult] = Field(default=None, description="回调上传结果")


class BackgroundJobResult(BaseModel):
    """后台任务启动结果。"""

    pid: int = Field(..., gt=0, description="后台子进程 PID")
    output_path: Path = Field(..., description="预计输出的字幕 JSON 文件路径")
    log_path: Path = Field(..., description="后台任务日志文件路径")
    command: list[str] = Field(default_factory=list, description="实际执行的子进程命令")
