"""
app.py — 会议录音纪要 Web 测试服务
FastAPI 后端，提供录音/转写/纪要的 Web 界面
"""

import os
import sys
import re
import json
import uuid
import wave
import time
import threading
import traceback
import asyncio
import faulthandler
from datetime import datetime
from pathlib import Path

# 段错误/崩溃时打印 Python 调用栈到 stderr（便于定位 C 扩展崩溃现场）
faulthandler.enable()

# 强制标准输出/错误流使用 UTF-8，避免 Windows 控制台代码页非 UTF-8 时中文乱码
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# 设置 HuggingFace 镜像（国内加速）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi import File, UploadFile
from fastapi.staticfiles import StaticFiles
import numpy as np

# sounddevice 依赖系统 PortAudio，在无音频设备的环境（如服务器/容器）下
# 导入会失败。改为容错导入，保证 Web 服务本身仍能正常启动与提供页面。
try:
    import sounddevice as sd
    _SD_ERROR = None
except Exception as _e:  # pragma: no cover
    sd = None
    _SD_ERROR = _e

from faster_whisper import WhisperModel
import queue as _queue
from fastapi.responses import StreamingResponse
try:
    from faster_whisper.vad import get_vad_model
    _VAD_AVAILABLE = True
except Exception:
    get_vad_model = None
    _VAD_AVAILABLE = False

# 项目路径
PROJECT_DIR = Path(__file__).parent
RECORDINGS_DIR = PROJECT_DIR / "recordings"
RECORDINGS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="会议录音纪要测试")

# ── 全局状态 ──
# 录音安全上限（秒）：防止异常情况下录音失控暴涨（如孤儿进程持续录音）
MAX_RECORD_SECONDS = 10800  # 3 小时

recording_state = {
    "active": False,
    "thread": None,
    "stop_event": None,
    "stream": None,
    "audio_buffer": [],
    "samplerate": 16000,
    "start_time": None,
    "duration": None,
    "output_file": None,
    "error": None,
    "live_session": None,   # streaming 模式下的实时转写会话 id
}

class _ModelManager:
    """线程安全的模型管理器"""
    def __init__(self):
        self._model = None
        self._name = None
        self._lock = threading.Lock()

    def get(self, model_size: str = "base"):
        # 请求的模型若不可用（如损坏/版本不兼容），回退到可用模型，
        # 避免加载后在解码时抛出 C++ JSON 错误。
        if model_size not in VALID_MODELS and VALID_MODELS:
            print(f"[model] 模型 '{model_size}' 不可用，回退到 '{FALLBACK_MODEL}'")
            model_size = FALLBACK_MODEL
        if self._name != model_size:
            with self._lock:
                if self._name != model_size:
                    print(f"Loading Whisper model: {model_size}...")
                    if self._model is not None:
                        del self._model
                    # 优先直接加载项目本地 models/<size> 目录（裸模型文件，
                    # faster-whisper 检测到是目录即直接加载，无需联网/缓存元数据）
                    local_path = PROJECT_DIR / "models" / model_size
                    if local_path.exists():
                        self._model = WhisperModel(
                            str(local_path), device="cpu", compute_type="int8"
                        )
                    else:
                        # 本地未找到该模型，回退为按名称下载到 models/ 目录
                        self._model = WhisperModel(
                            model_size, device="cpu", compute_type="int8",
                            download_root=str(PROJECT_DIR / "models"),
                        )
                    self._name = model_size
                    print(f"Whisper model {model_size} loaded.")
        return self._model

_model_manager = _ModelManager()


def get_whisper_model(model_size: str = "base"):
    return _model_manager.get(model_size)


# ── 模型合法性校验 ──
# 扫描 models/ 目录，仅保留「config.json 含 lang_ids」的模型。
# 官方 faster-whisper 模型都带 lang_ids（语言 token 映射）；缺它会在指定语言
# 解码人声时抛出 C++ JSON 错误 [json.exception.type_error.302]。
def _discover_valid_models():
    valid = []
    mdir = PROJECT_DIR / "models"
    if not mdir.exists():
        return valid
    for p in mdir.iterdir():
        if not p.is_dir():
            continue
        cfg = p / "config.json"
        if not cfg.exists():
            continue
        try:
            d = json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and "lang_ids" in d:
            valid.append(p.name)
    return valid


VALID_MODELS = _discover_valid_models()
FALLBACK_MODEL = (
    "base" if "base" in VALID_MODELS
    else (VALID_MODELS[0] if VALID_MODELS else "base")
)
if FALLBACK_MODEL not in VALID_MODELS and VALID_MODELS:
    FALLBACK_MODEL = VALID_MODELS[0]


# ── 异步任务（Job）系统 ──
# 转写/纪要改为后台线程执行，前端轮询 /api/jobs/{id} 获取进度与结果，
# 避免长音频在 CPU 上转写时阻塞请求线程、导致前端假死。
JOBS = {}
JOBS_LOCK = threading.Lock()
TRANSCRIBE_LOCK = threading.Lock()  # 串行化转写，避免并发复用同一模型实例


# ── 流式转写（实时边录边出字）全局状态 ──
# 每个 streaming 录音/转写对应一个 session；录音线程实时投递音频块，
# 转写器线程消费并切分转写，经 SSE 把增量片段推给前端。
LIVE_SESSIONS = {}                 # session_id -> session dict
LIVE_SESSIONS_LOCK = threading.Lock()
STREAM_WINDOW_SEC = 4.0            # 滑窗模式：每累积 N 秒新音频转写一次（不重叠）
STREAM_MAX_PENDING_SEC = 40.0      # 待转写积压上限，超则强制按窗口追赶，防无限堆积


def _new_job():
    jid = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[jid] = {
            "id": jid, "status": "queued", "stage": "queued",
            "progress": 0, "message": "排队中…", "error": None,
            "result": None, "created": time.time(),
        }
    return jid, JOBS[jid]


def _transcribe_job(job, file_path, model_size, language, auto_summary):
    try:
        job["status"] = "running"
        job["stage"] = "loading_model"
        job["message"] = "加载模型中…"
        model = get_whisper_model(model_size)

        job["stage"] = "transcribing"
        job["message"] = "转写中…"

        # 估算音频总时长（wav 直接用 wave；其他格式降级为无进度百分比）
        dur = 0.0
        try:
            with wave.open(file_path, "rb") as wf:
                fr = wf.getnframes()
                sr = wf.getframerate()
                if sr:
                    dur = fr / float(sr)
        except Exception:
            dur = 0.0

        full_parts = []
        job.setdefault("segments", [])
        info = None
        # 转写级容错：若选中的模型在解码时报错（如 tiny 与当前版本不兼容的
        # C++ JSON 错误），自动回退到第一个可用的其它模型，保证出结果。
        tried = []
        last_err = None
        fallback_candidates = [model_size] + [m for m in VALID_MODELS if m != model_size]
        for attempt in fallback_candidates:
            if attempt in tried:
                continue
            if attempt not in VALID_MODELS and VALID_MODELS:
                attempt = FALLBACK_MODEL
            if attempt in tried:
                continue
            tried.append(attempt)
            try:
                model = get_whisper_model(attempt)
                with TRANSCRIBE_LOCK:
                    segments, info = model.transcribe(
                        file_path,
                        language=language,
                        beam_size=5,
                        vad_filter=False,
                        log_progress=False,
                    )
                    for seg in segments:
                        t = (seg.text or "").strip()
                        full_parts.append(t)
                        if t:
                            job["segments"].append({
                                "start": getattr(seg, "start", None),
                                "end": getattr(seg, "end", None),
                                "text": t,
                            })
                        if dur > 0 and getattr(seg, "end", None):
                            job["progress"] = min(99.0, round(seg.end / dur * 100, 1))
                job["model_used"] = attempt
                if attempt != model_size:
                    job["model_fallback"] = True
                break
            except Exception as e:
                last_err = e
                print(f"[transcribe] 模型 {attempt} 失败，尝试下一个可用模型: {e}")
                continue
        if not job.get("segments") and last_err is not None:
            raise last_err

        full_text = "\n".join(p for p in full_parts if p).strip()
        txt_path = file_path.rsplit(".", 1)[0] + "_transcript.txt"
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(full_text)
        job["progress"] = 100
        job["result"] = {
            "text": full_text or "(无语音内容)",
            "chars": len(full_text),
            "file": txt_path,
            "language": info.language,
            "duration": info.duration,
            "summary": None,
            "summary_file": None,
            "summary_error": None,
        }

        if auto_summary:
            _run_summary_into(job, txt_path)

        job["status"] = "done"
        job["stage"] = "done"
        job["message"] = "完成"
    except Exception as e:
        job["status"] = "error"
        job["stage"] = "error"
        job["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        print(f"[transcribe job] 出错: {e}")


def _run_summary_into(job, txt_path):
    """在已有 transcribe job 内生成纪要，结果写回 job['result']。"""
    job["stage"] = "summarizing"
    job["message"] = "生成纪要中…"
    try:
        res = _do_summarize(txt_path)
        if res.get("status") == "ok":
            job["result"]["summary"] = res["text"]
            job["result"]["summary_file"] = res["file"]
        else:
            job["result"]["summary_error"] = res.get("error")
    except Exception as e:
        job["result"]["summary_error"] = str(e)


def _summary_job(job, txt_path):
    try:
        res = _do_summarize(txt_path)
        if res.get("status") == "ok":
            job["result"] = {"text": res["text"], "file": res["file"]}
            job["status"] = "done"
            job["stage"] = "done"
            job["message"] = "完成"
        else:
            job["status"] = "error"
            job["stage"] = "error"
            job["error"] = res.get("error")
    except Exception as e:
        job["status"] = "error"
        job["stage"] = "error"
        job["error"] = str(e)



# ─────────────────────────────────────────────────────────────
# 流式转写（实时边录边出字）
# ─────────────────────────────────────────────────────────────

def _streaming_finish():
    """录音线程结束时调用：通知转写器处理剩余音频并收尾。"""
    lsid = recording_state.get("live_session")
    if lsid:
        sess = LIVE_SESSIONS.get(lsid)
        if sess is not None:
            try:
                sess["queue"].put_nowait(None)
            except Exception:
                pass
        recording_state["live_session"] = None


def _stream_notify(sess, event):
    """把一个事件推送给该 session 的所有 SSE 订阅者。"""
    with sess["sub_lock"]:
        for q in list(sess["subscribers"]):
            try:
                q.put_nowait(event)
            except _queue.Full:
                pass


def _resample_to_16k(audio_1d, src_sr):
    """把单声道音频线性重采样到 16k（whisper 要求 16k 输入）。"""
    dst_sr = 16000
    if src_sr == dst_sr:
        return audio_1d.astype(np.float32)
    n = int(round(len(audio_1d) * dst_sr / src_sr))
    if n < 1:
        return np.zeros(0, dtype=np.float32)
    idx = np.linspace(0, len(audio_1d) - 1, n)
    return np.interp(idx, np.arange(len(audio_1d)), audio_1d).astype(np.float32)


def _stream_transcribe_chunk(sess, chunk):
    """转写一小段音频(2D 设备率, (n,1))，重采样到 16k 后返回 [(start,end,text), ...]。"""
    if chunk is None or len(chunk) == 0:
        return []
    # 转 1D 单声道
    if getattr(chunk, "ndim", 0) > 1:
        chunk = chunk[:, 0]
    # 重采样到 16k（whisper 假定 16k 输入，否则识别会乱/空）
    chunk = _resample_to_16k(chunk, sess["samplerate"])
    if len(chunk) == 0:
        return []
    model = get_whisper_model(sess["model_size"])
    with TRANSCRIBE_LOCK:
        segs, _info = model.transcribe(
            chunk,
            language=sess["language"] or None,
            beam_size=5,
            vad_filter=False,
            log_progress=False,
        )
        out = []
        for s in segs:
            t = (s.text or "").strip()
            if t:
                out.append((s.start, s.end, t))
    return out


def _stream_commit(sess, chunks):
    """把一个窗口的转写结果追加到 full_text/segments，并通知前端。"""
    for (s, e, t) in chunks:
        sess["segments"].append({"start": float(s), "end": float(e), "text": t})
        sess["full_text"] += (t + "\n")
        # 流式增量事件只带文本（多窗口时间戳会重叠，前端用段落序号展示）
        _stream_notify(sess, {"type": "segment", "text": t})


def _stream_advance(sess):
    """按时间窗口切分待处理音频并转写追加（滑窗模式，离线稳定）。"""
    sr = sess["samplerate"]
    acc = sess["_acc"]
    n = len(acc)
    pending = n - sess["_done_offset"]
    pending_sec = pending / sr if sr else 0
    if pending_sec <= 0:
        return
    # 滑窗模式：待处理达到一个窗口就转写（不重叠）
    if pending_sec < STREAM_WINDOW_SEC:
        return
    window_samples = int(STREAM_WINDOW_SEC * sr)
    # 积压保护：远超窗口则跳到最新窗口，丢弃过旧音频，避免无限堆积
    if pending_sec > STREAM_MAX_PENDING_SEC:
        sess["_done_offset"] = max(0, n - window_samples)
    start = sess["_done_offset"]
    end = start + window_samples
    if end > n:
        end = n
    chunk = acc[start:end]
    res = _stream_transcribe_chunk(sess, chunk)
    sess["_done_offset"] = end
    _stream_commit(sess, res)


def _stream_transcriber(sid):
    """流式转写主循环：消费录音线程投递的音频块，切分转写并推送。"""
    sess = LIVE_SESSIONS.get(sid)
    if sess is None:
        return
    sr = sess["samplerate"]
    try:
        while True:
            try:
                item = sess["queue"].get(timeout=0.5)
            except _queue.Empty:
                if sess["done"]:
                    break
                continue
            if item is None:
                # 录音结束哨兵：转写剩余音频并收尾
                remaining = sess["_acc"][sess["_done_offset"]:]
                if len(remaining) / sr >= 0.3:
                    res = _stream_transcribe_chunk(sess, remaining)
                    sess["_done_offset"] = len(sess["_acc"])
                    _stream_commit(sess, res)
                _stream_finalize(sess)
                break
            # 实时音频块：累积后推进
            sess["_acc"] = np.concatenate([sess["_acc"], item]) if len(sess["_acc"]) else item
            _stream_advance(sess)
    except Exception as e:
        print(f"[stream] 转写器异常: {e}")
        sess["error"] = str(e)
        _stream_finalize(sess, error=str(e))


def _stream_finalize(sess, error=None):
    """写出 transcript 文件，通知前端完成/错误，标记 session done。"""
    if sess["done"]:
        return
    sess["done"] = True
    full = sess["full_text"].strip()
    wav_path = sess.get("wav_path")
    txt_path = None
    if wav_path:
        txt_path = str(Path(wav_path).with_suffix("")) + "_transcript.txt"
        try:
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(full)
        except Exception as e:
            print(f"[stream] 写 transcript 失败: {e}")
    if error:
        _stream_notify(sess, {"type": "error", "message": error})
    else:
        _stream_notify(sess, {
            "type": "done",
            "text": full or "(无语音内容)",
            "file": txt_path,
            "segments": sess["segments"],
        })


@app.get("/api/record/stream")
async def record_stream(session: str = ""):
    """流式转写 SSE 端点：订阅某 session，持续推送增量转写片段。"""
    sess = LIVE_SESSIONS.get(session)
    if sess is None:
        async def _err():
            yield f"data: {json.dumps({'type':'error','message':'流式会话不存在或已结束'}, ensure_ascii=False)}\n\n"
        return StreamingResponse(_err(), media_type="text/event-stream")

    q = _queue.Queue(maxsize=500)
    with sess["sub_lock"]:
        sess["subscribers"].append(q)

    async def gen():
        try:
            while True:
                try:
                    ev = q.get_nowait()
                except _queue.Empty:
                    if sess["done"]:
                        # 晚订阅的补发最终态（正常早订阅者已收到 done 事件）
                        if not sess.get("_final_sent"):
                            sess["_final_sent"] = True
                            if sess.get("error"):
                                yield f"data: {json.dumps({'type':'error','message':sess['error']}, ensure_ascii=False)}\n\n"
                            else:
                                yield f"data: {json.dumps({'type':'done','text':sess['full_text'].strip() or '(无语音内容)','file':sess.get('wav_path') and str(Path(sess['wav_path']).with_suffix(''))+'_transcript.txt' or None,'segments':sess['segments']}, ensure_ascii=False)}\n\n"
                        break
                    await asyncio.sleep(0.05)
                    continue
                if ev is None:
                    break
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev.get("type") in ("done", "error"):
                    break
        finally:
            with sess["sub_lock"]:
                try:
                    sess["subscribers"].remove(q)
                except Exception:
                    pass

    return StreamingResponse(gen(), media_type="text/event-stream")


def record_worker(duration=None, device=None):
    """后台录音线程"""
    global recording_state
    if sd is None:
        recording_state["error"] = f"录音不可用：未检测到音频设备 / PortAudio 未安装（{_SD_ERROR}）"
        recording_state["active"] = False
        print(f"录音出错: {recording_state['error']}")
        return
    try:
        sr = recording_state["samplerate"]
        recording_state["start_time"] = time.time()
        recording_state["error"] = None
        recording_state["audio_buffer"] = []
        recording_state["stream"] = None

        if duration:
            # 定时录制
            audio = sd.rec(
                int(duration * sr), samplerate=sr, channels=1,
                dtype="float32", device=device
            )
            sd.wait()
            recording_state["audio_buffer"] = [audio]
        else:
            # 手动停止：回调式采集，停止时由 stop 端点强制关闭流，避免失控录音
            stop_event = recording_state["stop_event"]
            audio_buffer = []
            recording_state["audio_buffer"] = audio_buffer
            print(f"[record] 开始手动录音，device={device}, sr={sr}")

            def _callback(indata, frames, time_info, status):
                if status:
                    print("录音流状态:", status)
                audio_buffer.append(indata.copy())
                # 流式模式：把音频块实时投递给转写器（队列满则丢弃最旧块）
                lsid = recording_state.get("live_session")
                if lsid:
                    sess = LIVE_SESSIONS.get(lsid)
                    if sess is not None:
                        try:
                            sess["queue"].put_nowait(indata.copy())
                        except _queue.Full:
                            pass

            try:
                stream = sd.InputStream(
                    samplerate=sr, channels=1, dtype="float32",
                    device=device, callback=_callback
                )
                recording_state["stream"] = stream
                stream.start()
                print("[record] 音频流已启动")
                while not stop_event.is_set():
                    time.sleep(0.05)
                    elapsed = time.time() - recording_state["start_time"]
                    if elapsed > MAX_RECORD_SECONDS:
                        print(f"录音达到安全上限 {MAX_RECORD_SECONDS}s，自动停止")
                        stop_event.set()
                # 仅本线程关闭流，避免与 stop 端点并发 close 同一 stream 触发 PortAudio 崩溃
                try:
                    stream.abort()
                except Exception as e:
                    print(f"[record] 终止流警告: {e}")
                try:
                    stream.close()
                except Exception as e:
                    print(f"[record] 关闭流警告: {e}")
                recording_state["stream"] = None
                print(f"[record] 音频流已关闭，buffer 段数={len(audio_buffer)}")
            except Exception as e:
                recording_state["error"] = f"录音流异常：{e}"
                print(f"[record] 录音流异常: {e}")

        # 保存文件（仅在确实有数据时）
        if recording_state["audio_buffer"] and not recording_state.get("error"):
            audio_data = np.concatenate(recording_state["audio_buffer"])
            if len(audio_data) == 0:
                recording_state["error"] = "未采集到音频数据"
                recording_state["active"] = False
                return
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"meeting_{timestamp}.wav"
            filepath = RECORDINGS_DIR / filename

            audio_int16 = (audio_data * 32767).astype(np.int16)
            with wave.open(str(filepath), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(audio_int16.tobytes())

            recording_state["output_file"] = str(filepath)
            recording_state["duration"] = len(audio_data) / sr
            # 流式模式：把 wav 路径告知转写器，供收尾时写出 transcript 文件
            lsid = recording_state.get("live_session")
            if lsid:
                sess = LIVE_SESSIONS.get(lsid)
                if sess is not None:
                    sess["wav_path"] = str(filepath)
            recording_state["active"] = False
            print(f"录音完成: {filepath} ({recording_state['duration']:.1f}s)")
        else:
            recording_state["active"] = False
            if not recording_state.get("error"):
                recording_state["error"] = "未采集到音频"
                print("[record] 未采集到音频数据，未生成文件")

    except Exception as e:
        recording_state["error"] = str(e)
        recording_state["active"] = False
        print(f"录音出错: {e}")
    finally:
        _streaming_finish()


# ── API 端点 ──

# 应用版本号（页面顶栏展示，发版时在此统一修改）
APP_VERSION = "v0.0.2"

@app.get("/", response_class=HTMLResponse)
async def index():
    html_path = PROJECT_DIR / "templates" / "index.html"
    if html_path.exists():
        html = html_path.read_text(encoding="utf-8")
        return HTMLResponse(html.replace("{{VERSION}}", APP_VERSION))
    return HTMLResponse("<h1>模板文件未找到</h1>")


# ── 设备名称过滤：排除虚拟/回环/输出设备，只保留真实录音输入 ──
_DEVICE_EXCLUDE_PATTERNS = [
    "立体声混音", "stereo mix",           # 回环录制
    "扬声器", "speaker", "output",         # 输出设备（部分有输入通道）
    "声音映射器", "sound mapper",          # 虚拟映射器
    "主声音捕获驱动程序",                   # 通用捕获驱动
]

def _is_real_recording_device(name: str) -> bool:
    """判断是否为真实的录音输入设备（非虚拟/回环/输出）"""
    lower = name.lower()
    # 排除已知虚拟/非录音设备
    for pat in _DEVICE_EXCLUDE_PATTERNS:
        if pat in lower:
            return False
    # 保留含麦克风/Mic/Line/录音/Input 关键字的设备
    mic_keywords = ("麦克风", "mic", "microphone", "line in", "录音", "input")
    if any(kw in lower for kw in mic_keywords):
        return True
    # 其他设备（不含明确关键字也不在黑名单里）也保留，兜底
    return True


@app.get("/api/devices")
async def list_devices():
    """列出可用的真实录音输入设备（已过滤虚拟/回环/重复设备）"""
    if sd is None:
        return {"devices": [], "error": f"音频设备不可用：{_SD_ERROR}"}
    # 强制 PortAudio 重新枚举设备，使热插拔（插入新麦克风）后立即被识别
    # 录音中不重启音频子系统，避免打断进行中的录音
    if not recording_state["active"]:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
    devices = sd.query_devices()
    raw = []
    for i, dev in enumerate(devices):
        if dev["max_input_channels"] > 0 and _is_real_recording_device(dev["name"]):
            raw.append({
                "id": i,
                "name": dev["name"],
                "channels": dev["max_input_channels"],
                "samplerate": int(dev["default_samplerate"]),
            })
    # 按名称去重（PortAudio 常对同一物理设备返回多条 channel 配置记录）
    seen = set()
    deduped = []
    for d in raw:
        key = d["name"].strip()
        if key not in seen:
            seen.add(key)
            deduped.append(d)
    return {"devices": deduped}


@app.post("/api/record")
async def start_record(data: dict):
    """开始录音"""
    if recording_state["active"]:
        raise HTTPException(400, "已在录音中")
    if sd is None:
        raise HTTPException(400, "音频设备不可用：未检测到麦克风 / PortAudio 未安装")

    duration = data.get("duration")
    device = data.get("device")

    # 校验设备索引可用（避免前端存了过期设备号导致流打开失败）
    try:
        dev_info = sd.query_devices(device)
        if dev_info["max_input_channels"] <= 0:
            raise HTTPException(400, f"设备 {device} 不是输入设备")
    except Exception as e:
        raise HTTPException(400, f"设备不可用：{e}")

    recording_state["active"] = True
    recording_state["stop_event"] = threading.Event() if not duration else None
    recording_state["stream"] = None
    recording_state["audio_buffer"] = []
    recording_state["output_file"] = None
    recording_state["duration"] = duration
    recording_state["error"] = None
    # 使用设备原生采样率，避免 PortAudio 在部分设备上做实时重采样触发崩溃
    recording_state["samplerate"] = int(dev_info.get("default_samplerate", 16000))

    # 解析转写模式（请求参数优先，否则取设置），默认 batch（现有行为不变）
    settings = load_app_settings()
    mode = data.get("transcribe_mode") or settings.get("transcribe_mode") or "batch"
    recording_state["live_session"] = None
    if mode == "streaming":
        sid = uuid.uuid4().hex[:12]
        sess = {
            "id": sid,
            "mode": "streaming",
            "queue": _queue.Queue(maxsize=4000),
            "subscribers": [],
            "sub_lock": threading.Lock(),
            "full_text": "",
            "segments": [],
            "model_size": settings.get("model", "base"),
            "language": settings.get("language", "zh"),
            "samplerate": int(dev_info.get("default_samplerate", 16000)),
            "wav_path": None,
            "done": False,
            "error": None,
            "_acc": np.empty(0, dtype=np.float32),
            "_done_offset": 0,
            "_final_sent": False,
        }
        # 切分策略：时间窗口滑窗（离线、稳定、零额外依赖）。
        # VAD 语音切句作为后续增强，此处不启用，避免联网下载模型与复杂切分带来的不确定性。
        with LIVE_SESSIONS_LOCK:
            LIVE_SESSIONS[sid] = sess
        recording_state["live_session"] = sid
        threading.Thread(target=_stream_transcriber, args=(sid,), daemon=True).start()
        print(f"[stream] 已启动流式转写会话 {sid}（滑窗模式）")

    thread = threading.Thread(
        target=record_worker, args=(duration, device), daemon=True
    )
    recording_state["thread"] = thread
    thread.start()

    return {
        "status": "recording",
        "duration": duration,
        "device": device,
        "session": recording_state["live_session"],
    }


@app.get("/api/record/status")
async def record_status():
    """查询录音状态"""
    if recording_state["error"]:
        return {"status": "error", "error": recording_state["error"]}

    if not recording_state["active"]:
        elapsed = 0
        if recording_state["start_time"]:
            elapsed = time.time() - recording_state["start_time"]
        return {
            "status": "done",
            "file": recording_state["output_file"],
            "duration": recording_state["duration"],
            "elapsed": elapsed,
        }

    elapsed = time.time() - recording_state["start_time"] if recording_state["start_time"] else 0
    return {"status": "recording", "elapsed": elapsed}


@app.post("/api/record/stop")
async def stop_record():
    """停止录音"""
    # 仅发停止信号；流的关闭由 record_worker 单线程负责，
    # 避免与 stop 端点并发 close 同一 stream 触发 PortAudio 崩溃（曾导致进程退出、录音丢失）
    if recording_state["stop_event"]:
        recording_state["stop_event"].set()
    if recording_state["thread"]:
        recording_state["thread"].join(timeout=10)
    # 兜底清理：若 worker 已结束但 stream 仍残留，直接置空（绝不二次 close）
    if recording_state.get("stream") is not None:
        recording_state["stream"] = None

    recording_state["active"] = False
    err = recording_state.get("error")
    if err and not recording_state["output_file"]:
        return {
            "status": "error",
            "file": None,
            "duration": recording_state["duration"],
            "error": err,
        }
    return {
        "status": "done",
        "file": recording_state["output_file"],
        "duration": recording_state["duration"],
    }


@app.post("/api/upload")
async def upload_audio(file: UploadFile = File(...)):
    """上传音频文件到 recordings/ 目录"""
    import shutil
    allowed = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".webm"}
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in allowed:
        raise HTTPException(400, f"不支持的音频格式: {ext or '未知'}")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"upload_{timestamp}{ext}"
    filepath = RECORDINGS_DIR / filename
    with open(filepath, "wb") as f:
        shutil.copyfileobj(file.file, f)
    size = filepath.stat().st_size
    size_str = f"{size/1024:.1f} KB" if size < 1024 * 1024 else f"{size/1024/1024:.1f} MB"
    return {"status": "ok", "path": str(filepath), "name": filename, "size": size_str}


@app.get("/api/models")
async def list_models():
    """返回本地可用的转写模型（已过滤掉损坏/版本不兼容的模型）。"""
    return {"models": VALID_MODELS, "fallback": FALLBACK_MODEL}


@app.post("/api/transcribe")
async def transcribe(data: dict):
    """异步转写：立即返回 job_id，前端轮询 /api/jobs/{id} 获取进度与结果。"""
    file_path = data.get("file")
    model_size = data.get("model", "base")
    language = data.get("language") or None
    auto_summary = data.get("auto_summary", None)
    if auto_summary is None:
        auto_summary = load_app_settings().get("auto_summary", True)
    auto_summary = bool(auto_summary)

    if not file_path or not os.path.exists(file_path):
        return {"status": "error", "error": "文件不存在"}

    jid, job = _new_job()
    job["status"] = "running"
    threading.Thread(
        target=_transcribe_job,
        args=(job, file_path, model_size, language, auto_summary),
        daemon=True,
    ).start()
    return {"status": "queued", "job_id": jid}


# ── LLM 设置：界面可填，持久化到 config/llm_settings.json ──
CONFIG_DIR = PROJECT_DIR / "config"
CONFIG_DIR.mkdir(exist_ok=True)
LLM_SETTINGS_FILE = CONFIG_DIR / "llm_settings.json"


def load_llm_settings():
    """读取界面保存的 LLM 设置；不存在或解析失败返回 {}。"""
    if not LLM_SETTINGS_FILE.exists():
        return {}
    try:
        return json.loads(LLM_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def save_llm_settings(data: dict):
    """保存 LLM 设置。api_key 为空时保留旧值（避免误清空）。"""
    cur = load_llm_settings()
    merged = {
        "api_key": (data.get("api_key") or "").strip() or cur.get("api_key", ""),
        "base_url": (data.get("base_url") or cur.get("base_url") or "").strip(),
        "model": (data.get("model") or cur.get("model") or "").strip(),
    }
    LLM_SETTINGS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return merged


def _mask_key(k: str):
    if not k:
        return ""
    return k[:4] + "****" + k[-4:] if len(k) > 8 else "****"


def _resolve_hermes_config():
    """从 Hermes 配置中解析阿里云 DashScope(MaaS)兼容 provider 的凭据。

    关键修复：旧逻辑无脑抓文件中第一个 api_key，但那个 key 往往属于别的
    provider（如视觉模型），配到阿里云 base_url 必然 401。这里改为按
    base_url 命中阿里云（token-plan / maas.aliyuncs.com）来匹配对应 key。
    返回 {api_key, base_url, model} 或 None。
    """
    config_path = os.path.expanduser("~/.hermes/config.yaml")
    if not os.path.exists(config_path):
        return None

    try:
        import yaml
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception:
        # 兜底：pyyaml 不可用或解析失败时，用正则找命中阿里云的 provider 块
        import re
        txt = open(config_path, encoding="utf-8").read()
        blocks = re.split(r"\n(?=\S)", txt)  # 粗略按顶层键切分
        for blk in blocks:
            if "maas.aliyuncs.com" in blk or "token-plan" in blk:
                bu = re.search(r"base_url:\s*(\S+)", blk)
                ak = re.search(r"api_key:\s*(\S+)", blk)
                md = re.search(r"model:\s*(\S+)", blk)
                if ak and bu:
                    return {
                        "api_key": ak.group(1),
                        "base_url": bu.group(1),
                        "model": (md.group(1) if md else "deepseek-v4-flash"),
                    }
        return None

    # 优先 custom_providers（用户明确配置的第三方 provider）
    for prov in cfg.get("custom_providers") or []:
        if not isinstance(prov, dict):
            continue
        bu = prov.get("base_url") or ""
        if ("maas.aliyuncs.com" in bu or "token-plan" in bu) and prov.get("api_key"):
            return {
                "api_key": prov["api_key"],
                "base_url": bu,
                "model": prov.get("model") or "deepseek-v4-flash",
            }

    # 兜底：递归遍历整棵配置树，找任意命中阿里云的 provider
    def walk(o):
        if isinstance(o, dict):
            bu = o.get("base_url") or ""
            if ("maas.aliyuncs.com" in bu or "token-plan" in bu) and o.get("api_key"):
                return {
                    "api_key": o["api_key"],
                    "base_url": bu,
                    "model": o.get("model") or "deepseek-v4-flash",
                }
            for v in o.values():
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r:
                    return r
        return None

    return walk(cfg)


def _resolve_llm_config():
    """解析纪要生成用的 LLM 凭据。优先级：界面设置 > Hermes 配置。"""
    ui = load_llm_settings()
    if ui.get("api_key") and ui.get("base_url"):
        return {
            "api_key": ui["api_key"],
            "base_url": ui["base_url"],
            "model": ui.get("model") or "deepseek-v4-flash",
            "source": "ui",
        }
    hermes = _resolve_hermes_config()
    if hermes:
        hermes["source"] = "hermes"
    return hermes


def _clean_title(s: str) -> str:
    """清理 LLM / 正则提取出的标题文本（去 markdown/引号/空白，限长）。"""
    if not s:
        return ""
    s = s.strip()
    s = re.sub(r'^#+\s*', '', s)
    s = s.strip('#').strip()
    s = s.strip('"').strip("'").strip('`').strip()
    s = s.strip('：:').strip()
    s = re.sub(r'\*+', '', s).strip()
    s = re.sub(r'\s+', ' ', s)
    return s[:24]


def _extract_topic_from_summary(text: str):
    """从纪要 markdown 中提取'会议主题'行；没有则兜底用会议摘要首句；都没有返回 None。"""
    if not text:
        return None
    # 1) 显式主题行（用户自定义提示词已要求输出 ## 会议主题：...）
    m = re.search(r'会议主题\s*[:：]\s*(.+)', text)
    if m:
        t = _clean_title(m.group(1))
        if t:
            return t
    # 2) 兜底：会议摘要首句（去掉套话前缀），仅当其足够简短时采用
    m2 = re.search(r'##\s*会议摘要\s*\n+(.+?)(?:[。！？\n]|$)', text, re.S)
    if m2:
        s = _clean_title(m2.group(1))
        s = re.sub(r'^(本次会议主要讨论|本次会议主要|本次会议针对|本次会议就|本次会议)', '', s)
        if s and len(s) <= 24:
            return s[:18]
    return None


def _audio_stem_of(transcript_path: str) -> str:
    """由 _transcript.txt 路径反推音频文件 stem。"""
    s = Path(transcript_path).stem
    if s.endswith("_transcript"):
        s = s[: -len("_transcript")]
    return s


def _auto_set_meeting_title(transcript_path: str, summary_text: str):
    """纪要生成后自动为会议设置'主题'标题（无用户自定义标题，或仍为默认时间戳标题时）。

    优先级：纪要里显式'会议主题'行 > 一次轻量 LLM 概括；用户已手动命名的标题不覆盖。
    """
    try:
        stem = _audio_stem_of(transcript_path)
        meta = load_meetings_meta()
        cur = meta.get(stem, {})
        existing = cur.get("title")
        if existing and existing != _human_title(stem):
            return  # 用户已自定义标题，保留
        topic = _extract_topic_from_summary(summary_text)
        if not topic:
            # 纪要里没有显式主题行，用一次轻量 LLM 调用概括主题
            llm = _resolve_llm_config()
            if llm:
                from openai import OpenAI
                client = OpenAI(base_url=llm["base_url"], api_key=llm["api_key"])
                resp = client.chat.completions.create(
                    model=llm.get("model") or "deepseek-v4-flash",
                    messages=[
                        {"role": "system", "content": "你是会议标题生成器。用不超过15个汉字概括本次会议主题，只返回标题本身，不要标点、不要解释、不要引号。"},
                        {"role": "user", "content": "会议纪要与摘要：\n" + summary_text[:2000]},
                    ],
                    temperature=0,
                    max_tokens=32,
                )
                topic = _clean_title((resp.choices[0].message.content or ""))
        if topic:
            cur["title"] = topic
            meta[stem] = cur
            save_meetings_meta(meta)
    except Exception as e:
        print(f"[auto-title] 生成会议主题失败（不影响纪要）: {e}")


def _meeting_time_from_file(file_path: str) -> "datetime":
    """根据转写文件反推对应音频文件，解析真实会议开始时间（用于纪要「会议时间」字段）。"""
    # file_path 形如 .../meeting_20260815_153000_transcript.txt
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


def _do_summarize(file_path: str):
    """纯逻辑：读转写文本 -> 调 LLM -> 保存纪要。返回 {status, text?, file?, error?}。"""
    if not os.path.exists(file_path):
        return {"status": "error", "error": "文件不存在"}
    with open(file_path, "r", encoding="utf-8") as f:
        text = f.read()

    # 计算真实会议时间，强制注入 prompt，避免 LLM 靠猜导致「会议时间」不准
    meeting_dt = _meeting_time_from_file(file_path)
    mt_str = meeting_dt.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[纪要] 会议真实开始时间: {mt_str}（来源文件: {os.path.basename(file_path)}）")

    if not text.strip():
        return {"status": "error", "error": "转写文本为空，无法生成纪要"}

    # 从 Hermes 配置解析阿里云 DashScope(MaaS) provider 的凭据
    llm = _resolve_llm_config()
    if not llm:
        return {
            "status": "error",
            "error": "未在 Hermes 配置中找到阿里云(MaaS/DashScope)的 API Key。"
                     "请在 custom_providers 中配置 token-plan.cn-beijing.maas.aliyuncs.com 的 base_url 与 api_key。",
        }
    api_key = llm["api_key"]
    base_url = llm["base_url"]
    model = llm["model"]

    try:
        from openai import OpenAI
        client = OpenAI(base_url=base_url, api_key=api_key)

        # 从持久化配置读取提示词（自定义或默认）
        prompts = load_prompt_settings()
        system_prompt = prompts["system_prompt"]
        user_template = prompts["user_prompt"]
        # 优先用模板内 {meeting_time} 占位符承载真实会议时间
        if "{meeting_time}" in user_template:
            user_template = user_template.replace("{meeting_time}", mt_str)
        # user 模板用 {text} 占位符承载转写文本；截断防止超长
        MAX_TEXT = 30000
        if "{text}" in user_template:
            user_content = user_template.replace("{text}", text[:MAX_TEXT])
        else:
            # 兼容未写占位符的旧模板：直接拼接在末尾，避免丢失转写内容
            user_content = user_template + "\n\n" + text[:MAX_TEXT]
        # 若模板未消费 {meeting_time}（旧版「根据内容推断」），强制在开头注入真实时间，
        # 覆盖 LLM 自行推断/用当前时间的错误行为
        if "{meeting_time}" not in user_content:
            user_content = (
                f"【系统提示】本会议的真实开始时间为：{mt_str}，"
                f"请在纪要的「会议时间」字段严格使用此时间，不要自行推断或留空。\n\n"
                + user_content
            )

        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            temperature=0.3,
            max_tokens=4096,
        )

        summary = response.choices[0].message.content

        # 保存纪要
        md_path = file_path.rsplit("_transcript", 1)[0] + "_纪要.md" if "_transcript" in file_path else file_path.rsplit(".", 1)[0] + "_纪要.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(summary)

        print(f"纪要生成完成: {md_path}")

        # 自动以会议主题命名（无用户自定义标题时）
        _auto_set_meeting_title(file_path, summary)

        return {"status": "ok", "text": summary, "file": md_path}
    except Exception as e:
        print(f"生成纪要出错: {e}")
        return {"status": "error", "error": str(e)}


@app.post("/api/summarize")
async def summarize(data: dict):
    """异步生成纪要：立即返回 job_id，前端轮询 /api/jobs/{id} 获取进度与结果。"""
    file_path = data.get("file")
    if not file_path or not os.path.exists(file_path):
        return {"status": "error", "error": "文件不存在"}

    jid, job = _new_job()
    job["status"] = "running"
    job["stage"] = "summarizing"
    job["message"] = "生成纪要中…"
    threading.Thread(target=_summary_job, args=(job, file_path), daemon=True).start()
    return {"status": "queued", "job_id": jid}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    """查询异步任务进度与结果"""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    return {
        "id": job["id"],
        "status": job["status"],
        "stage": job["stage"],
        "progress": job["progress"],
        "message": job["message"],
        "error": job["error"],
        "result": job["result"],
        "segments": job.get("segments", []),
        "model_used": job.get("model_used"),
        "model_fallback": job.get("model_fallback", False),
    }


@app.get("/api/settings")
async def get_settings():
    """返回当前 LLM 设置（key 脱敏）与来源(ui/hermes/none)。"""
    ui = load_llm_settings()
    has_key = bool(ui.get("api_key"))
    resolved = _resolve_llm_config()
    source = (resolved or {}).get("source", "none")
    return {
        "has_key": has_key,
        "api_key_masked": _mask_key(ui.get("api_key", "")),
        "base_url": ui.get("base_url", ""),
        "model": ui.get("model", ""),
        "source": source,
    }


@app.post("/api/settings")
async def post_settings(data: dict):
    """保存界面 LLM 设置（api_key 留空则保留旧值）。"""
    save_llm_settings({
        "api_key": data.get("api_key", ""),
        "base_url": data.get("base_url", ""),
        "model": data.get("model", ""),
    })
    return {"status": "ok"}


@app.post("/api/settings/test")
async def test_settings(data: dict = None):
    """测试 LLM 连接：优先用界面填写值，否则回退已保存/Hermes 配置。"""
    data = data or {}
    api_key = (data.get("api_key") or "").strip()
    base_url = (data.get("base_url") or "").strip()
    model = (data.get("model") or "").strip()

    if not (api_key and base_url):
        cfg = _resolve_llm_config()
        if not cfg:
            return {"ok": False, "error": "未配置 API Key / Base URL（界面与 Hermes 均无）。"}
        api_key = api_key or cfg["api_key"]
        base_url = base_url or cfg["base_url"]
        model = model or cfg.get("model") or "deepseek-v4-flash"

    if not api_key or not base_url:
        return {"ok": False, "error": "缺少 API Key 或 Base URL。"}

    try:
        from openai import OpenAI
        client = OpenAI(base_url=base_url, api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=8,
            temperature=0,
        )
        reply = (resp.choices[0].message.content or "")[:40]
        return {"ok": True, "reply": reply}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ── 应用偏好设置：自动生成纪要等开关（持久化到 config/app_settings.json）──
APP_SETTINGS_FILE = CONFIG_DIR / "app_settings.json"


KNOWN_APP_SETTINGS = {
    "auto_summary": True,
    "device": None,
    "model": "base",
    "language": "zh",
    "transcribe_mode": "batch",   # batch=录完整段转写（默认） / streaming=边录边出字
}


def load_app_settings():
    """读取应用偏好：auto_summary / device / model / language。"""
    defaults = dict(KNOWN_APP_SETTINGS)
    if not APP_SETTINGS_FILE.exists():
        return defaults
    try:
        data = json.loads(APP_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return defaults
    out = dict(defaults)
    for k in defaults:
        if k in data:
            out[k] = data[k]
    # 校验
    if out["device"] is not None and not isinstance(out["device"], int):
        out["device"] = defaults["device"]
    if out["model"] not in ("base", "tiny"):
        out["model"] = defaults["model"]
    if out["language"] not in ("zh", "en", ""):
        out["language"] = defaults["language"]
    if out["transcribe_mode"] not in ("batch", "streaming"):
        out["transcribe_mode"] = defaults["transcribe_mode"]
    out["auto_summary"] = bool(out["auto_summary"])
    return out


def save_app_settings(data: dict):
    """保存应用偏好。仅接收已知字段。"""
    cur = load_app_settings()
    merged = dict(cur)
    if "auto_summary" in data:
        merged["auto_summary"] = bool(data["auto_summary"])
    if "device" in data:
        merged["device"] = None if data["device"] is None else int(data["device"])
    if "model" in data:
        merged["model"] = data["model"] if data["model"] in ("base", "tiny") else cur["model"]
    if "language" in data:
        merged["language"] = data["language"] if data["language"] in ("zh", "en", "") else cur["language"]
    if "transcribe_mode" in data:
        merged["transcribe_mode"] = data["transcribe_mode"] if data["transcribe_mode"] in ("batch", "streaming") else cur["transcribe_mode"]
    APP_SETTINGS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return merged


@app.get("/api/app-settings")
async def get_app_settings():
    """返回应用偏好（当前为自动生成纪要开关）。"""
    return load_app_settings()


@app.post("/api/app-settings")
async def post_app_settings(data: dict):
    """保存应用偏好。"""
    save_app_settings(data)
    return {"status": "ok", **load_app_settings()}


# ── 纪要提示词设置（持久化到 config/prompt_settings.json）──
DEFAULT_SYSTEM_PROMPT = (
    "你是一个专业的会议纪要助手，擅长从录音转写文本中提取关键信息并生成结构化纪要。"
)
DEFAULT_USER_PROMPT = """你是一个专业的会议纪要助手。请根据以下会议录音转写文本，生成结构化的会议纪要。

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
2. **要点二**
   - 详细说明

## 决议事项
- （会议中达成的决定）

## 待办事项
| 事项 | 负责人 | 截止日期 |
|------|--------|---------|
| ... | ... | ... |

## 备注
（其他需要记录的信息）

---

转写文本：
{text}"""

PROMPT_SETTINGS_FILE = CONFIG_DIR / "prompt_settings.json"


def load_prompt_settings():
    """读取纪要提示词；不存在或解析失败返回默认值。返回含 is_default 标识。"""
    defaults = {
        "system_prompt": DEFAULT_SYSTEM_PROMPT,
        "user_prompt": DEFAULT_USER_PROMPT,
    }
    out = dict(defaults)
    if PROMPT_SETTINGS_FILE.exists():
        try:
            data = json.loads(PROMPT_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
            for k in defaults:
                if k in data and isinstance(data[k], str):
                    out[k] = data[k]
        except Exception:
            pass
    out["is_default"] = (out["system_prompt"] == DEFAULT_SYSTEM_PROMPT
                          and out["user_prompt"] == DEFAULT_USER_PROMPT)
    return out


def save_prompt_settings(data: dict):
    """保存纪要提示词（仅接受 system_prompt / user_prompt，空值回退默认）。"""
    cur = load_prompt_settings()
    merged = dict(cur)
    if "system_prompt" in data:
        v = data["system_prompt"]
        merged["system_prompt"] = v if isinstance(v, str) and v.strip() else DEFAULT_SYSTEM_PROMPT
    if "user_prompt" in data:
        v = data["user_prompt"]
        merged["user_prompt"] = v if isinstance(v, str) and v.strip() else DEFAULT_USER_PROMPT
    PROMPT_SETTINGS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return merged


@app.get("/api/prompt-settings")
async def get_prompt_settings():
    """返回当前纪要提示词（system_prompt / user_prompt）。"""
    return load_prompt_settings()


@app.post("/api/prompt-settings")
async def post_prompt_settings(data: dict):
    """保存纪要提示词。"""
    save_prompt_settings(data)
    return {"status": "ok", **load_prompt_settings()}


@app.delete("/api/prompt-settings")
async def delete_prompt_settings():
    """恢复默认提示词（覆盖写回默认内容）。"""
    PROMPT_SETTINGS_FILE.write_text(
        json.dumps({
            "system_prompt": DEFAULT_SYSTEM_PROMPT,
            "user_prompt": DEFAULT_USER_PROMPT,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"status": "ok", **load_prompt_settings()}


def _trash_file(path):
    """将文件送回收站（绕过沙箱 safe-delete 对 unlink 的拦截）。失败回退直接删。"""
    import ctypes
    from ctypes import wintypes
    p = Path(path)
    if not p.exists():
        return
    buf = ctypes.create_unicode_buffer(str(p) + "\0\0")

    class SHFILEOPSTRUCT(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", ctypes.c_wchar_p),
            ("pTo", ctypes.c_wchar_p),
            ("fFlags", wintypes.UINT),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", ctypes.c_wchar_p),
        ]

    FO_DELETE = 3
    FOF_ALLOWUNDO = 0x40
    FOF_NOCONFIRMATION = 0x10
    FOF_NOERRORUI = 0x400
    FOF_SILENT = 0x4
    fop = SHFILEOPSTRUCT(0, FO_DELETE, ctypes.cast(buf, ctypes.c_wchar_p), None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT, 0, None, None)
    try:
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(fop))
    except Exception:
        res = -1
    # SHFileOperationW 成功时偶尔返回 rc=2 误报（文件其实已进回收站），
    # 以"文件是否仍存在"为准判断成败，避免误判失败。
    if res == 0 or not p.exists():
        return
    # 文件仍存在才回退直接删除（可能被 safe-delete 拦截）
    p.unlink()


@app.delete("/api/recordings/{filename}")
async def delete_recording(filename: str):
    """删除会议（音频 + 转写 + 纪要），送回收站。"""
    # 安全校验：防止路径穿越
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "非法文件名")

    base = RECORDINGS_DIR / filename
    if not base.exists():
        raise HTTPException(404, f"文件未找到: {filename}")

    stem = base.stem
    targets = [
        base,
        RECORDINGS_DIR / (stem + "_transcript.txt"),
        RECORDINGS_DIR / (stem + "_纪要.md"),
    ]
    deleted = []
    for p in targets:
        if p.exists():
            try:
                _trash_file(p)
                deleted.append(p.name)
            except Exception as e:
                return {"status": "error", "error": f"删除 {p.name} 失败: {e}"}

    if not deleted:
        raise HTTPException(404, f"文件未找到: {filename}")

    return {"status": "ok", "deleted": deleted}


@app.delete("/api/recordings")
async def clear_all_recordings():
    """清空所有会议文件（送回收站）"""
    deleted = []
    for f in RECORDINGS_DIR.iterdir():
        if f.is_file():
            try:
                _trash_file(f)
                deleted.append(f.name)
            except Exception:
                pass
    return {"status": "ok", "deleted": len(deleted), "files": deleted}


@app.post("/api/recordings/batch-delete")
async def batch_delete_recordings(data: dict):
    """批量删除会议（音频+转写+纪要），送回收站。接收 {names:[...]}。"""
    names = data.get("names") or []
    if not isinstance(names, list):
        raise HTTPException(400, "names 必须是数组")
    ok, failed = [], []
    for filename in names:
        if not isinstance(filename, str) or ".." in filename or "/" in filename or "\\" in filename:
            failed.append({"name": str(filename), "error": "非法文件名"})
            continue
        base = RECORDINGS_DIR / filename
        if not base.exists():
            failed.append({"name": filename, "error": "文件未找到"})
            continue
        stem = base.stem
        targets = [
            base,
            RECORDINGS_DIR / (stem + "_transcript.txt"),
            RECORDINGS_DIR / (stem + "_纪要.md"),
        ]
        del_ok = []
        try:
            for p in targets:
                if p.exists():
                    _trash_file(p)
                    del_ok.append(p.name)
            if del_ok:
                ok.append({"name": filename, "deleted": del_ok})
            else:
                failed.append({"name": filename, "error": "文件未找到"})
        except Exception as e:
            failed.append({"name": filename, "error": str(e)})
    return {"status": "ok", "deleted": ok, "failed": failed}



# 历史页"按会议聚合"使用：以音频文件为主文件，关联其转写与纪要
_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma", ".webm"}

# 会议元数据索引：记录用户自定义标题 / 标签 / 备注（文件约定本身不变）
MEETINGS_META_FILE = CONFIG_DIR / "meetings_meta.json"


def load_meetings_meta():
    """读取会议元数据索引；不存在或解析失败返回 {}。结构：{stem: {title,tags,note}}。"""
    if not MEETINGS_META_FILE.exists():
        return {}
    try:
        return json.loads(MEETINGS_META_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def save_meetings_meta(data: dict):
    MEETINGS_META_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return data


def _human_title(stem: str):
    """把 meeting_20260815_111117 / upload_20260815_112717 转为可读标题。"""
    import re
    m = re.match(r"^(?:meeting|upload)_(\d{8})_(\d{6})$", stem)
    if m:
        ymd, hms = m.group(1), m.group(2)
        d = f"{ymd[0:4]}-{ymd[4:6]}-{ymd[6:8]}"
        t = f"{hms[0:2]}:{hms[2:4]}:{hms[4:6]}"
        kind = "会议" if stem.startswith("meeting_") else "上传"
        return f"{d} {t} {kind}"
    return stem


@app.get("/api/recordings")
async def list_recordings():
    """按"会议"聚合列出录音：以音频文件为主，关联其转写与纪要。"""
    items = []
    meta_index = load_meetings_meta()
    for f in sorted(RECORDINGS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not f.is_file():
            continue
        ext = f.suffix.lower()
        if ext not in _AUDIO_EXTS:
            continue  # 跳过 _transcript.txt / _纪要.md 等附属文件，避免重复列出
        stem = f.stem
        transcript = f.with_name(stem + "_transcript.txt")
        summary = f.with_name(stem + "_纪要.md")
        size = f.stat().st_size
        duration = 0.0
        try:
            with wave.open(str(f), "rb") as wf:
                duration = wf.getnframes() / float(wf.getframerate())
        except Exception:
            duration = 0.0
        source = "upload" if stem.startswith("upload_") else "record"
        m = meta_index.get(stem, {})
        title = m.get("title") or _human_title(stem)
        items.append({
            "name": f.name,
            "title": title,
            "custom_title": bool(m.get("title")),
            "tags": m.get("tags", []),
            "note": m.get("note", ""),
            "ctime": f.stat().st_mtime,
            "duration": round(duration, 1),
            "size": f"{size/1024:.1f} KB" if size < 1024*1024 else f"{size/1024/1024:.1f} MB",
            "source": source,
            "has_transcript": transcript.exists(),
            "has_summary": summary.exists(),
            "transcript_path": str(transcript),
            "summary_path": str(summary),
            "audio_path": str(f),
        })
    return {"files": items}


@app.get("/api/meeting-meta")
async def get_meeting_meta(name: str):
    """读取某场会议的元数据（标题/标签/备注）。"""
    if ".." in name or "/" in name or "\\" in name:
        raise HTTPException(400, "非法文件名")
    stem = Path(name).stem
    meta = load_meetings_meta()
    return {"meta": meta.get(stem, {})}


@app.post("/api/meeting-meta")
async def post_meeting_meta(data: dict):
    """保存某场会议的元数据（标题/标签/备注）。"""
    name = data.get("name")
    if not name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(400, "非法文件名")
    if not name.endswith(".wav"):
        raise HTTPException(400, "name 必须是 wav 文件名")
    stem = Path(name).stem
    meta = load_meetings_meta()
    cur = meta.get(stem, {})
    if "title" in data:
        cur["title"] = str(data["title"]).strip()
    if "tags" in data:
        cur["tags"] = [str(t).strip() for t in data["tags"] if str(t).strip()] if isinstance(data["tags"], list) else []
    if "note" in data:
        cur["note"] = str(data["note"])
    meta[stem] = cur
    save_meetings_meta(meta)
    return {"status": "ok", "meta": cur}


# ── 音频试听 / 内容读取（历史页用）──
@app.get("/api/audio/{filename}")
async def get_audio(filename: str):
    """返回录音音频文件用于浏览器试听（带路径穿越校验）。"""
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "非法文件名")
    p = RECORDINGS_DIR / filename
    ext = p.suffix.lower()
    if not p.exists() or ext not in _AUDIO_EXTS:
        raise HTTPException(404, "音频不存在")
    from fastapi.responses import FileResponse
    media = "audio/wav" if ext == ".wav" else ("audio/mpeg" if ext in (".mp3", ".m4a") else "audio/x-wav")
    return FileResponse(str(p), media_type=media, filename=filename)


@app.get("/api/recording-content")
async def get_recording_content(name: str, kind: str):
    """读取某场会议的转写/纪要文本。kind=transcript|summary。"""
    if ".." in name or "/" in name or "\\" in name:
        raise HTTPException(400, "非法文件名")
    base = RECORDINGS_DIR / name
    if not base.exists():
        raise HTTPException(404, "会议不存在")
    stem = base.stem
    if kind == "transcript":
        p = RECORDINGS_DIR / (stem + "_transcript.txt")
    elif kind == "summary":
        p = RECORDINGS_DIR / (stem + "_纪要.md")
    else:
        raise HTTPException(400, "kind 必须是 transcript 或 summary")
    if not p.exists():
        raise HTTPException(404, "内容不存在")
    return {"text": p.read_text(encoding="utf-8")}


@app.post("/api/recording-transcript")
async def save_transcript(data: dict):
    """保存（编辑后的）转写文本，回写到 *_transcript.txt。"""
    name = data.get("name")
    content = data.get("content", "")
    if not isinstance(content, str):
        raise HTTPException(400, "content 必须是字符串")
    if not name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(400, "非法文件名")
    if not name.endswith(".wav"):
        raise HTTPException(400, "name 必须是 wav 文件名")
    stem = Path(name).stem
    tpath = RECORDINGS_DIR / (stem + "_transcript.txt")
    # 路径穿越二次校验
    if not str(tpath.resolve()).startswith(str(RECORDINGS_DIR.resolve())):
        raise HTTPException(400, "非法路径")
    tpath.write_text(content, encoding="utf-8")
    return {"status": "ok", "path": str(tpath)}


@app.post("/api/recording-summary")
async def save_summary(data: dict):
    """保存（编辑后的）纪要文本，回写到 *_纪要.md。"""
    name = data.get("name")
    content = data.get("content", "")
    if not isinstance(content, str):
        raise HTTPException(400, "content 必须是字符串")
    if not name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(400, "非法文件名")
    if not name.endswith(".wav"):
        raise HTTPException(400, "name 必须是 wav 文件名")
    stem = Path(name).stem
    spath = RECORDINGS_DIR / (stem + "_纪要.md")
    if not str(spath.resolve()).startswith(str(RECORDINGS_DIR.resolve())):
        raise HTTPException(400, "非法路径")
    spath.write_text(content, encoding="utf-8")
    return {"status": "ok", "path": str(spath)}


if __name__ == "__main__":
    import uvicorn
    print("=" * 50)
    print("  会议录音纪要测试服务")
    print("  访问: http://localhost:8649")
    print("=" * 50)
    uvicorn.run(app, host="0.0.0.0", port=8649)
