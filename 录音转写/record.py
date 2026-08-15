"""
record.py — 从麦克风录制音频，保存为 WAV 文件
"""

import sounddevice as sd
import numpy as np
import wave
import time
import os
import sys
from datetime import datetime

# 强制标准输出/错误流使用 UTF-8，避免 Windows 控制台中文乱码
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def list_devices():
    """列出可用的音频输入设备"""
    devices = sd.query_devices()
    print("可用的音频设备:")
    print("-" * 60)
    for i, dev in enumerate(devices):
        if dev["max_input_channels"] > 0:
            print(f"  [{i}] {dev["name"]} — {dev["max_input_channels"]}ch, {dev["default_samplerate"]:.0f}Hz")
    return devices


def record_audio(duration=None, samplerate=16000, device=None, output_dir="recordings"):
    os.makedirs(output_dir, exist_ok=True)
    print(f"采样率: {samplerate}Hz")
    if device is not None:
        print(f"使用设备: [{device}] {sd.query_devices(device)["name"]}")

    if duration:
        print(f"录制时长: {duration} 秒，录音中...")
        audio = sd.rec(int(duration * samplerate), samplerate=samplerate, channels=1, dtype="float32", device=device)
        sd.wait()
        print("录音完成")
    else:
        print("实时录音模式 — 按 Ctrl+C 停止录音")
        buffer = []
        try:
            with sd.InputStream(samplerate=samplerate, channels=1, dtype="float32", device=device, blocksize=int(samplerate * 0.5)) as stream:
                print("开始录音...")
                start_time = time.time()
                while True:
                    chunk, _ = stream.read(int(samplerate * 0.5))
                    buffer.append(chunk.copy())
                    elapsed = time.time() - start_time
                    print(f"\r  已录制: {elapsed:.0f}s", end="", flush=True)
        except KeyboardInterrupt:
            print("\n")
        audio = np.concatenate(buffer) if buffer else np.array([], dtype="float32")
        elapsed = len(audio) / samplerate
        print(f"录音结束 — 共 {elapsed:.1f} 秒")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"meeting_{timestamp}.wav"
    filepath = os.path.join(output_dir, filename)
    audio_int16 = (audio * 32767).astype(np.int16)
    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(samplerate)
        wf.writeframes(audio_int16.tobytes())
    print(f"保存文件: {filepath}")
    print(f"文件大小: {os.path.getsize(filepath) / 1024:.1f} KB")
    return filepath


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="录音工具")
    parser.add_argument("--duration", type=int, default=None, help="录制时长(秒)")
    parser.add_argument("--device", type=int, default=None, help="音频设备ID")
    parser.add_argument("--samplerate", type=int, default=16000, help="采样率")
    parser.add_argument("--output", type=str, default="recordings", help="输出目录")
    parser.add_argument("--list", action="store_true", help="列出音频设备")
    args = parser.parse_args()
    if args.list:
        list_devices()
    else:
        record_audio(duration=args.duration, samplerate=args.samplerate, device=args.device, output_dir=args.output)
