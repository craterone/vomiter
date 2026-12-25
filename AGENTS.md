# AGENTS.md

本文件为在本仓库中协作的 AI Agent 与开发者提供项目说明与工作规范。

## 工作流与修改约束

- **本地修改原则**：执行本地修改任务时，**只修改代码，不运行测试**（不要主动执行 `pytest` 或其它测试命令，除非用户明确要求运行测试）。
- **语言与命名规范**：
  - 所有回复、说明、注释、文档使用简体中文。
  - 代码中的标识符保持英文，不使用拼音。
  - 错误信息、日志内容允许使用英文。
- **改动最小化**：修改前先阅读相关模块与已有测试，保持与现有风格和数据结构一致，避免引入无关改动。

## 项目概述

`vomiter` 是基于 `yt-dlp`、`ffmpeg` / `ffprobe` 与 `faster-whisper` 的 Python 命令行工具，用于完成媒体下载、按需音频转码、词级（word-level）字幕 JSON 生成以及回调进度通知与文件上传。

- Python 版本要求：`>=3.10,<3.14`
- 包管理与构建：`hatchling`（`src` 布局，见 `pyproject.toml`）
- CLI 入口：`vomiter = "vomiter.cli:app"`（基于 `typer`）

## 目录结构与模块职责

```text
.
├── pyproject.toml            # 项目依赖、构建配置与 pytest 配置
├── .env.example              # 环境变量配置示例（VOMITER_*）
├── README.md                 # 用户使用说明
├── src/vomiter/
│   ├── __init__.py           # 包导出
│   ├── __main__.py           # python -m vomiter 入口
│   ├── cli.py                # Typer CLI 参数解析与入口命令（run）
│   ├── config.py             # 基于 pydantic-settings 的运行时配置（Settings）
│   ├── models.py             # Pydantic 数据模型与枚举（DownloadMode/PipelineStage/ProgressEvent 等）
│   ├── downloader.py         # 媒体下载（local / yt-dlp / direct 策略区分与进度回调）
│   ├── converter.py          # ffprobe 媒体探测与 ffmpeg 16kHz 单声道 WAV 转码
│   ├── transcriber.py        # faster-whisper（CPU int8）转录与词级 JSON 输出
│   ├── callback.py           # 同一 callback URL 的 JSON 进度通知（节流）与 multipart 文件上传（重试）
│   └── pipeline.py           # 端到端流水线编排与整体进度映射
└── tests/
    ├── test_downloader.py    # 下载策略与下载逻辑测试
    ├── test_converter.py     # 探测与转码逻辑测试
    ├── test_transcriber.py   # 词级分段与标点拆分逻辑测试
    ├── test_callback.py      # 进度通知与文件上传回调测试
    └── test_pipeline.py      # 端到端流水线编排测试
```

## 核心流水线（`pipeline.py`）

`run_pipeline` 按顺序编排以下阶段，并将各阶段进度映射到整体 `0-100` 区间：

1. **下载（`downloading`，0% ~ 20%）**：调用 `download_media`，自动识别本地路径、YouTube/Bilibili（`yt-dlp`）与普通 HTTP/HTTPS 直链（`direct`）。
2. **格式探测与转码（`converting`，20% ~ 30%）**：调用 `ensure_whisper_audio`，通过 `ffprobe` 探测流信息；非纯音频或不支持编码时使用 `ffmpeg` 转为 16kHz 单声道 WAV。
3. **转录（`transcribing`，30% ~ 95%）**：调用 `transcribe_audio` 与 `write_subtitles_json`，输出毫秒级时间戳 JSON（分段含 `start`、`end`、`sequence`、`text`、`tokens`、`type`）。
4. **回调上传（`uploading`，95% ~ 100%）**：若配置了 `callback_url`，通过 `upload_subtitle_file` 以 `multipart/form-data` 上传生成的 JSON 文件（内置指数退避重试）。
5. **收尾与清理**：发送 `completed` 或 `failed` 状态事件，并根据 `keep_temp` 决定是否清理临时目录。

> 进度通知通过 `CallbackProgressReporter` 向同一个 `callback_url` 发送 `application/json`；通知失败仅记录警告，不中断主流程。

## 配置约定

- 配置集中在 `src/vomiter/config.py` 的 `Settings` 中，环境变量前缀为 `VOMITER_`，支持从 `.env` 加载。
- 新增配置项时，应同步更新 `Settings` 字段、`.env.example`（如有必要）以及 CLI 参数（若需命令行覆盖）。

## 编码约定

- 模块顶部使用 `from __future__ import annotations`，保持完整的类型注解。
- 数据结构优先使用 `pydantic.BaseModel` / `Enum`（集中在 `models.py`），内部轻量结构可使用 `@dataclass(frozen=True)`。
- 各子模块定义各自的领域异常（`DownloadError`、`ConversionError`、`TranscriptionError`、`CallbackError`），均继承自 `RuntimeError`。
- 同步更新测试文件代码以匹配接口变更（但遵循顶部约束：本地修改时不主动运行测试）。
