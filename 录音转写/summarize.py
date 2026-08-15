"""
summarize.py — 将转写文本通过 LLM 生成结构化会议纪要
支持 OpenAI 兼容 API (可直接用 Hermes 的 provider)
"""

import os

# 设置 HuggingFace 镜像（国内加速）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import json
import re
from datetime import datetime
from openai import OpenAI


def _meeting_time_from_file(file_path: str) -> datetime:
    """根据转写文件反推对应音频文件，解析真实会议开始时间。"""
    audio_path = re.sub(r"_transcript\.txt$", "", file_path)
    base = os.path.basename(audio_path)
    m = re.search(r"(\d{8})[_\-]?(\d{6})", base)
    if m:
        try:
            return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except Exception:
            pass
    for cand in (audio_path, file_path):
        try:
            return datetime.fromtimestamp(os.path.getmtime(cand))
        except Exception:
            pass
    return datetime.now()


# 默认从环境变量读取，或直接修改这里
# 自动从 Hermes 配置读取
_HERMES_CONFIG_PATH = os.path.expanduser("~/.hermes/config.yaml")
DEFAULT_BASE_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "deepseek-v4-flash"
DEFAULT_API_KEY = ""

# 尝试从 Hermes 配置读取 API Key
try:
    if os.path.exists(_HERMES_CONFIG_PATH):
        with open(_HERMES_CONFIG_PATH, "r", encoding="utf-8") as _f:
            for _line in _f:
                _line = _line.rstrip()
                if _line.startswith("    api_key:"):
                    DEFAULT_API_KEY = _line.split(":", 1)[1].strip()
                    break
except Exception:
    pass

# 如果没读到，回退到环境变量
if not DEFAULT_API_KEY:
    DEFAULT_API_KEY = os.environ.get("CUSTOM_API_KEY", "")


MEETING_PROMPT = """你是一个专业的会议纪要助手。请根据以下会议录音转写文本，生成结构化的会议纪要。

## 输出格式要求（Markdown）：

# 会议纪要

## 基本信息
- **会议时间**: {meeting_time}
- **参会人员**: （根据内容推断或留空）
- **记录人**: AI 助手

## 会议摘要
（用 2-3 句话概括本次会议的核心内容）

## 讨论要点
1. **要点一**
   - 详细说明
   - 相关讨论
2. **要点二**
   - 详细说明
   - 相关讨论

## 决议事项
- （会议中达成的决定）

## 待办事项
| 事项 | 负责人 | 截止日期 |
|------|--------|---------|
| ... | ... | ... |

## 备注
（其他需要记录的信息）

---

转写文本如下：
"""


def summarize(transcript, base_url=None, model=None, api_key=None, output_dir="."):
    """
    用 LLM 生成会议纪要
    
    参数:
        transcript: 转写文本或转写文件路径
        base_url: API 地址
        model: 模型名称
        api_key: API Key
        output_dir: 输出目录
    """
    # 读取转写文本
    if os.path.isfile(transcript):
        with open(transcript, "r", encoding="utf-8") as f:
            text = f.read()
        source_file = transcript
    else:
        text = transcript
        source_file = None

    base_url = base_url or DEFAULT_BASE_URL
    model = model or DEFAULT_MODEL
    api_key = api_key or DEFAULT_API_KEY

    print(f"=== 生成会议纪要 ===")
    print(f"模型: {model}")
    print(f"API: {base_url}")
    print(f"转写字数: {len(text)}")
    print("-" * 40)

    # 检查文本长度，如果太长就截断（保留最后的部分作为最新讨论）
    max_chars = 60000
    if len(text) > max_chars:
        print(f"文本过长，截取前 {max_chars} 字")
        text = text[:max_chars]

    # 计算真实会议时间（CLI 场景从音频文件推导），强制注入，避免「会议时间」不准
    if source_file:
        mt_str = _meeting_time_from_file(source_file).strftime("%Y-%m-%d %H:%M:%S")
    else:
        mt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    prompt = MEETING_PROMPT
    if "{meeting_time}" in prompt:
        prompt = prompt.replace("{meeting_time}", mt_str)
    else:
        prompt = prompt + f"\n\n【系统提示】本会议真实开始时间：{mt_str}，请在「会议时间」字段严格使用。"

    client = OpenAI(base_url=base_url, api_key=api_key)

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "你是一个专业的会议纪要助手，擅长从录音转写文本中提取关键信息并生成结构化纪要。"},
            {"role": "user", "content": prompt + text}
        ],
        temperature=0.3,
        max_tokens=4096,
    )

    summary = response.choices[0].message.content
    print("会议纪要生成完成")

    # 保存
    if source_file:
        base = source_file.rsplit("_transcript", 1)[0] if "_transcript" in source_file else source_file.rsplit(".", 1)[0]
        output_path = base + "_纪要.md"
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = os.path.join(output_dir, f"meeting_summary_{ts}.md")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print(f"会议纪要已保存: {output_path}")

    return summary, output_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="会议纪要生成工具")
    parser.add_argument("transcript", help="转写文本文件路径")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="API 地址")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="模型名称")
    parser.add_argument("--api-key", default=DEFAULT_API_KEY, help="API Key")
    args = parser.parse_args()
    summarize(args.transcript, base_url=args.base_url, model=args.model, api_key=args.api_key)
