#!/usr/bin/env python
"""
meeting_pipeline.py — 会议录音纪要全流程
一键录制 → 转写 → 生成结构化会议纪要
"""

import os

# 设置 HuggingFace 镜像（国内加速）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
import sys
from datetime import datetime

# 添加项目目录到路径
project_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_dir)

from record import record_audio, list_devices
from transcribe import transcribe
from summarize import summarize


def run_pipeline(duration=None, model_size="base", language="zh", device="auto", 
                 output_dir=None, api_url=None, api_model=None, api_key=None):
    """运行完整流水线：录音 → 转写 → 纪要"""
    
    if output_dir is None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = os.path.join(project_dir, "recordings", f"meeting_{ts}")
    
    os.makedirs(output_dir, exist_ok=True)
    
    print("=" * 50)
    print("  会议录音纪要全流程")
    print("=" * 50)
    print()
    
    # Step 1: 录音
    print("【Step 1/3】录音")
    print("-" * 30)
    audio_path = record_audio(duration=duration, output_dir=output_dir)
    print()
    
    # Step 2: 转写
    print("【Step 2/3】语音转写")
    print("-" * 30)
    transcript, txt_path = transcribe(audio_path, model_size=model_size, language=language, device=device)
    print()
    
    # Step 3: 生成纪要
    print("【Step 3/3】生成会议纪要")
    print("-" * 30)
    summary, md_path = summarize(transcript, base_url=api_url, model=api_model, api_key=api_key, output_dir=output_dir)
    print()
    
    print("=" * 50)
    print("  全流程完成!")
    print(f"  音频: {audio_path}")
    print(f"  转写: {txt_path}")
    print(f"  纪要: {md_path}")
    print("=" * 50)
    
    return {
        "audio": audio_path,
        "transcript": txt_path,
        "summary": md_path
    }


def main():
    import argparse
    parser = argparse.ArgumentParser(description="会议录音纪要全流程工具")
    parser.add_argument("--duration", type=int, default=None, help="录制时长(秒)，不指定则手动按 Ctrl+C 停止")
    parser.add_argument("--model", default="base", help="Whisper 模型大小 (tiny/base/small/medium/large-v3)")
    parser.add_argument("--language", default="zh", help="语言代码")
    parser.add_argument("--device", default="auto", help="转写设备 (auto/cpu/cuda)")
    parser.add_argument("--output", default=None, help="输出目录")
    parser.add_argument("--api-url", default=None, help="LLM API 地址")
    parser.add_argument("--api-model", default=None, help="LLM 模型名称")
    parser.add_argument("--api-key", default=None, help="LLM API Key")
    parser.add_argument("--list-devices", action="store_true", help="仅列出音频设备")
    parser.add_argument("--transcribe-only", default=None, help="仅转写已有音频文件，不录音")
    parser.add_argument("--summarize-only", default=None, help="仅为已有转写文本生成纪要，不录音不转写")
    
    args = parser.parse_args()
    
    if args.list_devices:
        list_devices()
        return
    
    if args.transcribe_only:
        transcribe(args.transcribe_only, model_size=args.model, language=args.language, device=args.device)
        return
    
    if args.summarize_only:
        summarize(args.summarize_only, base_url=args.api_url, model=args.api_model, api_key=args.api_key)
        return
    
    run_pipeline(
        duration=args.duration,
        model_size=args.model,
        language=args.language,
        device=args.device,
        output_dir=args.output,
        api_url=args.api_url,
        api_model=args.api_model,
        api_key=args.api_key,
    )


if __name__ == "__main__":
    main()
