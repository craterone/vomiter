# vomiter

基于 `yt-dlp`、`ffmpeg` 与 `faster-whisper` 的 Python 字幕生成命令行工具。

## 功能特性

1. **自动区分下载**：支持 YouTube、Bilibili（使用 `yt-dlp` 提取最佳音轨）以及普通 HTTP/HTTPS 直链下载，也支持直接传入本地媒体文件路径。
2. **自动格式转换**：通过 `ffprobe` 探测媒体格式，对 Whisper 无法直接输入的视频或非标准音频格式，使用 `ffmpeg` 转为 `16kHz` 单声道 WAV。
3. **Word-Level 字幕生成**：使用 `faster-whisper`（CPU `int8` 量化，默认 `medium` 模型）生成词级时间戳字幕，输出毫秒（ms）级 JSON，格式对齐 `1.json`。
4. **回调进度通知与文件上传**：支持传入 `--callback` 地址，运行期间向同一 URL 发送 `application/json` 进度通知（下载、转码、转录、上传、完成/失败），字幕生成完成后通过 `multipart/form-data` 自动上传 JSON 文件，并内置失败重试机制。
5. **后台运行**：支持通过 `-b` / `--background` 以独立子进程方式在后台执行任务，命令立即返回 PID 与日志路径，并通过 `--log-file` 自定义日志输出位置。

## 环境要求

- Python `3.10` ~ `3.13`（推荐 `3.11` 或 `3.12`）
- 系统已安装 `ffmpeg` 和 `ffprobe`

## 安装

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 使用示例

```bash
# 1. 下载 YouTube / Bilibili 视频并生成字幕
vomiter run "https://www.youtube.com/watch?v=xxxxxxxxxxx" -o subtitle.json

# 2. 下载普通直链媒体，生成字幕并上传到 callback 地址
vomiter run "https://example.com/audio.mp4" \
  -o subtitle.json \
  --callback "https://api.example.com/upload/subtitle" \
  --callback-field file \
  --callback-header "Authorization: Bearer YOUR_TOKEN"

# 3. 指定语言和模型
vomiter run "https://www.bilibili.com/video/BVxxxxxxxxxx" \
  -o subtitle.json \
  --model medium \
  --language zh

# 4. 后台运行（立即返回 PID 与日志路径，可选自定义 --log-file）
vomiter run "https://example.com/audio.mp4" \
  -o subtitle.json \
  --callback "https://api.example.com/upload/subtitle" \
  --background \
  --log-file ./logs/job.log
```

## 常用参数

| 参数 | 说明 | 默认值 |
| --- | --- | --- |
| `SOURCE` | 媒体 URL（YouTube / Bilibili / 普通直链）或本地文件路径 | 必填 |
| `-o, --output` | 输出字幕 JSON 文件路径 | `subtitle.json` |
| `-c, --callback` | 回调 URL（运行期推送 JSON 进度，完成后以 `multipart/form-data` 上传文件） | 无 |
| `--callback-field` | 上传文件时的表单字段名 | `file` |
| `--callback-header` | 回调请求头（`Key: Value`，可多次传入） | 无 |
| `--callback-progress/--no-callback-progress` | 是否在配置 `--callback` 时推送 JSON 进度通知 | `true` |
| `--callback-progress-interval` | 同阶段进度通知最小发送间隔（秒） | `2.0` |
| `-m, --model` | Whisper 模型名（`tiny`/`base`/`small`/`medium`/`large-v3` 等） | `medium` |
| `-l, --language` | 语言代码（如 `zh`、`en`），留空则自动检测 | 自动 |
| `--download-mode` | 下载策略：`auto` / `yt-dlp` / `direct` | `auto` |
| `--cookies` | 传给 `yt-dlp` 的 cookies 文件路径 | 无 |
| `--force-convert` | 强制通过 `ffmpeg` 转换为 16kHz 单声道 WAV | `false` |
| `--keep-temp` | 保留临时下载和转码文件 | `false` |
| `-b, --background` | 以后台独立子进程方式运行任务，命令立即返回 | `false` |
| `--log-file` | 后台运行时的日志输出路径（仅在 `--background` 时生效） | 自动生成 |

## 测试

```bash
pytest
```
