# 会议录音纪要 (Meeting Minutes Recorder)

基于 Hermes Agent + faster-whisper + LLM 的本地实时录音会议纪要工具。

## 架构

```
麦克风录音 → faster-whisper 转写 → LLM 生成结构化纪要
```

## 依赖

- `faster-whisper` — 本地语音转文字 (Whisper 模型)
- `sounddevice` — 麦克风录音
- `numpy` / `scipy` — 音频处理
- `openai` — 调用 LLM API (Hermes 的 provider)

## 快速使用

### 1. 全流程：录音 → 转写 → 纪要

```bash
# 录制 5 分钟会议，自动转写并生成纪要
python meeting_pipeline.py --duration 300

# 手动停止录音（按 Ctrl+C），自动处理
python meeting_pipeline.py
```

### 2. 分步使用

```bash
# 仅录音
python record.py --duration 300

# 仅转写已有音频
python meeting_pipeline.py --transcribe-only recordings/meeting_20250101_120000.wav

# 仅生成纪要（已有转写文本）
python meeting_pipeline.py --summarize-only recordings/meeting_20250101_120000_transcript.txt
```

### 3. 查看音频设备

```bash
python record.py --list
```

## 配置

### 转写模型选择
- `tiny`: 最快，最轻量 (~75MB) — 适合实时
- `base`: 推荐，速度和质量平衡 (~150MB)
- `small`: 更准确但稍慢 (~500MB)
- `medium`: 高精度 (~1.5GB)
- `large-v3`: 最高精度 (~3GB)

模型会在首次使用时自动下载。

### LLM 配置
默认使用 Hermes 的 provider (DeepSeek v4)，也可切换：

```bash
# 使用 OpenAI
python meeting_pipeline.py --api-url https://api.openai.com/v1 --api-model gpt-4o --api-key sk-xxx

# 使用本地 Ollama
python meeting_pipeline.py --api-url http://localhost:11434/v1 --api-model qwen2:7b
```

## 输出文件

```
recordings/
├── meeting_20250101_120000.wav          # 原始录音
├── meeting_20250101_120000_transcript.txt  # 转写文本
└── meeting_20250101_120000_纪要.md       # 结构化会议纪要
```
