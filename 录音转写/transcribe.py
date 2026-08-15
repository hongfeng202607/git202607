"""
transcribe.py — 用 faster-whisper 转写音频为文字
"""

import os

# 设置 HuggingFace 镜像（国内加速）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from faster_whisper import WhisperModel


def transcribe(audio_path, model_size="base", language="zh", device="auto", compute_type="auto"):
    """
    转写音频文件为文字
    
    参数:
        audio_path: WAV 文件路径
        model_size: 模型大小 (tiny/base/small/medium/large-v3)
        language: 语言代码 (zh=中文, en=英文, None=自动检测)
        device: 运行设备 (auto/cpu/cuda)
        compute_type: 计算精度 (auto/float16/int8_float16)
    """
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"音频文件不存在: {audio_path}")

    file_size = os.path.getsize(audio_path)
    print(f"=== 音频转写 ===")
    print(f"文件: {audio_path}")
    print(f"大小: {file_size / 1024:.1f} KB")
    print(f"模型: {model_size}")
    print(f"语言: {language or '自动检测'}")
    print(f"设备: {device}")
    print("-" * 40)
    print("加载模型中...")

    # 自动选择设备和精度
    if device == "auto":
        try:
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            device = "cpu"

    if compute_type == "auto":
        compute_type = "float16" if device == "cuda" else "int8"

    # 使用项目本地 models/ 目录下已下载的模型，避免联网下载
    _models_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
    _local_path = os.path.join(_models_dir, model_size)
    if os.path.isdir(_local_path):
        model = WhisperModel(_local_path, device=device, compute_type=compute_type)
    else:
        model = WhisperModel(model_size, device=device, compute_type=compute_type, download_root=_models_dir)

    print(f"  设备: {device}, 精度: {compute_type}")
    print("转写中...")

    segments, info = model.transcribe(audio_path, language=language, beam_size=5, vad_filter=False)

    print(f"  检测到的语言: {info.language} (概率: {info.language_probability:.2%})")
    print(f"  总时长: {info.duration:.1f}s")
    print()

    # 收集所有文本
    full_text = ""
    for segment in segments:
        timestamp = f"[{segment.start:.1f}s -> {segment.end:.1f}s]"
        print(f"  {timestamp} {segment.text.strip()}")
        full_text += segment.text.strip() + "\\n"

    print()
    print(f"转写完成 — 共 {len(full_text)} 字")

    # 保存转写文本
    txt_path = audio_path.rsplit(".", 1)[0] + "_transcript.txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(full_text.strip())
    print(f"转写文本已保存: {txt_path}")

    return full_text.strip(), txt_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="音频转写工具")
    parser.add_argument("audio", help="音频文件路径")
    parser.add_argument("--model", default="base", help="模型大小 (tiny/base/small/medium/large-v3)")
    parser.add_argument("--language", default="zh", help="语言代码 (zh/en/None)")
    parser.add_argument("--device", default="auto", help="运行设备 (auto/cpu/cuda)")
    args = parser.parse_args()
    transcribe(args.audio, model_size=args.model, language=args.language, device=args.device)
