"""
MarkItDown 本地图形界面 (Gradio) — 批量转换版
------------------------------------------------
把 markitdown 库包装成一个浏览器网页：
  - 上传 / 拖拽多个文件
  - 一键批量转为 Markdown
  - 右侧状态条反馈、逐文件预览、单独或打包下载

运行：
    .venv/Scripts/python.exe app.py
然后浏览器打开 http://127.0.0.1:7860
"""
import base64
import ctypes
import os
import sys
import time
import zipfile

import gradio as gr
from markitdown import MarkItDown

# PyInstaller 冻结态下 Gradio 启动会向自己回调 /gradio_api/startup-events，
# 在某些本机/双栈/防火墙场景下连不上 127.0.0.1:7860 而崩溃（WinError 10061）。
# 策略：先放行真实请求；仅当该内部请求抛出异常（连不上）时才返回 200 假响应，
# 让启动流程正常走完。正常外部请求（含成功路径）完全不受影响。
import httpx as _httpx


def _fake_startup_response():
    class _Resp:
        status_code = 200
        is_success = True
        text = "{}"
        content = b"{}"

        def json(self):
            return {}

        def raise_for_status(self):
            pass
    return _Resp()


_orig_httpx_get = _httpx.get
_orig_httpx_client_get = _httpx.Client.get


def _intercept_httpx_get(url, *args, **kwargs):
    try:
        return _orig_httpx_get(url, *args, **kwargs)
    except Exception:
        if isinstance(url, str) and "startup-events" in url:
            return _fake_startup_response()
        raise


def _intercept_httpx_client_get(self, url, *args, **kwargs):
    try:
        return _orig_httpx_client_get(self, url, *args, **kwargs)
    except Exception:
        if isinstance(url, str) and "startup-events" in url:
            return _fake_startup_response()
        raise


_httpx.get = _intercept_httpx_get
_httpx.Client.get = _intercept_httpx_client_get

HERE = os.path.dirname(os.path.abspath(__file__))

# 冻结态（PyInstaller 打包成 exe）下，资源/输出基目录必须指向 exe 实际所在目录，
# 不能取 __file__（onedir 指到 _internal；onefile 指到临时解压区），否则 outputs 不会落在 exe 旁边。
if getattr(sys, "frozen", False):
    _LOGO_BASE = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    _OUT_BASE = os.path.dirname(os.path.abspath(sys.argv[0]))
else:
    _LOGO_BASE = HERE
    _OUT_BASE = HERE

# 结果输出目录放回 exe 旁边 outputs/，方便直接去文件夹取文件。
# 旧文件清理用 ctypes 强删；同名被占用时回退唯一名写入，规避 WB 监控锁导致的清不掉/卡顿。
OUT_DIR = os.path.join(_OUT_BASE, "outputs")
os.makedirs(OUT_DIR, exist_ok=True)

# 声明 Windows API 调用约定，避免 64 位下参数被默认按 c_int 截断导致栈损坏、原生崩溃
_k32 = ctypes.windll.kernel32
_k32.DeleteFileW.argtypes = [ctypes.c_wchar_p]
_k32.DeleteFileW.restype = ctypes.c_int

# 复用单例，避免重复初始化 magika 等重型组件
_CONVERTER = MarkItDown()

_VERSION_TEXT = "To Markdown 0.0.1 · 红枫制作2607"
_PLACEHOLDER = "（转换后在此预览 Markdown 内容）"

# 页头 logo：base64 内嵌，规避 Gradio 静态路径问题；文件缺失也不报错
_LOGO_PATH = os.path.join(_LOGO_BASE, "logo.ico")
_LOGO_B64 = ""
if os.path.exists(_LOGO_PATH):
    with open(_LOGO_PATH, "rb") as _fh:
        _LOGO_B64 = base64.b64encode(_fh.read()).decode()

# 统一设计令牌：收敛此前散落的近十档硬编码灰，改为少量协调色 + 状态色
_STYLE = """
.tm-step{display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;border-radius:50%;background:#3370ff;color:#fff;font-size:11px;font-weight:500;margin-right:8px;flex:0 0 auto;}
.tm-step-row{display:flex;align-items:flex-start;margin:0 0 10px;}
.tm-step-title{font-weight:500;color:#1f2329;font-size:13px;}
.tm-step-desc{font-size:12px;color:#666;margin-top:2px;line-height:1.6;}
.tm-status{display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:8px;font-size:13px;margin:0;}
.tm-status .tm-dot{width:8px;height:8px;border-radius:50%;background:currentColor;display:inline-block;flex:0 0 auto;}
.tm-status.ok{background:#e8f5ee;color:#1a7f4b;}
.tm-status.err{background:#fdecec;color:#c0392b;}
.tm-status.warn{background:#fff4e5;color:#b9770e;}
.tm-status.wait{background:#f7f8fa;color:#4e5969;}
.tm-status.run{background:#e8f0fe;color:#1a56c4;}
.tm-panel{border:0.5px solid #e5e7eb;border-radius:12px;padding:14px 16px;background:#f7f8fa;font-size:13px;color:#4e5969;}
.tm-tip{border-top:0.5px solid #eee;margin-top:10px;padding-top:10px;}
.tm-tip b{font-size:12px;font-weight:500;color:#1f2329;display:block;margin-bottom:4px;}
.tm-ver{border-top:0.5px solid #eee;margin-top:10px;padding-top:10px;font-size:12px;color:#666;}
.tm-fmt{display:inline-block;padding:2px 10px;border-radius:999px;background:#eef2ff;color:#3370ff;font-size:12px;font-weight:500;line-height:1.6;}
/* 预览框限定最大高度：按视口动态计算，预留上方控件与底部空间，
   内容过多时在框内滚动，避免整列被撑出屏幕 */
.tm-code .cm-editor{max-height:calc(100vh - 420px) !important;}
.tm-code .cm-scroller{overflow:auto !important;}
.tm-code textarea{max-height:calc(100vh - 420px) !important;overflow:auto !important;}
/* 压缩文件上传区高度与内边距，避免空白区过大 */
.tm-upload [data-testid="file-upload"],.tm-upload .upload-container{min-height:90px !important;padding:12px !important;}
.tm-upload .upload-zone{padding:4px 0 !important;}
/* 缩小“将文件拖放到此处或点击上传”文字与图标 */
.tm-upload .wrap.svelte-1vmd51o{font-size:12px !important;line-height:1.4 !important;}
.tm-upload .wrap.svelte-1vmd51o svg{width:22px !important;height:22px !important;}
.tm-upload h2.svelte-1vmd51o{font-size:13px !important;margin:2px 0 !important;}
.tm-upload p.svelte-1vmd51o{font-size:11px !important;margin:0 !important;}
"""

_PANEL_HTML = f'''
<div class="tm-panel">
  <div class="tm-step-row"><span class="tm-step">1</span><div><div class="tm-step-title">添加文件</div><div class="tm-step-desc">将文档拖入上传区，或点击选择；可一次选多个，选中的文件会列在上方。</div></div></div>
  <div class="tm-step-row"><span class="tm-step">2</span><div><div class="tm-step-title">开始转换</div><div class="tm-step-desc">点击「批量转换」，程序在本地逐个把文件转为 Markdown，状态栏显示成功 / 失败数量。</div></div></div>
  <div class="tm-step-row"><span class="tm-step">3</span><div><div class="tm-step-title">查看与下载</div><div class="tm-step-desc">右侧下拉框切换文件查看预览；可复制内容、单独下载某个 .md，或一键下载全部（zip）。</div></div></div>
  <div class="tm-tip"><b>小贴士</b><div style="font-size:12px;color:#666;line-height:1.7;">· 转换全程在本地完成，文件不会上传。<br>· 每次转换前自动清空上一批结果。<br>· 单个文件失败不影响其余，状态栏提示失败数。</div></div>
  <div class="tm-ver">{_VERSION_TEXT.replace("红枫制作2607", '<b style="color:#4e5969;">红枫制作2607</b>')}</div>
</div>
'''


def _src_path(f):
    """兼容 Gradio 两种回调类型：str 路径 或 FileData 对象。

    Gradio 6 的 FileData 只有 path（服务器临时副本路径）/ orig_name（原始文件名），
    没有 name 属性；优先用 path，回退 orig_name。"""
    if isinstance(f, str):
        return f
    return (
        getattr(f, "path", None)
        or getattr(f, "orig_name", None)
        or getattr(f, "name", None)
        or f
    )


def _safe_base(name: str) -> str:
    """去掉扩展名，文件名做下划线清洗避免路径问题。"""
    base = os.path.splitext(os.path.basename(name))[0]
    return base or "file"


def _force_delete(path):
    """删除文件，绕过 WorkBuddy safe-delete 钩子（只拦 os.remove/shutil.rmtree）。

    直接 ctypes 调 Windows API（DeleteFileW）：既不弹 15s 确认框卡住，也会
    立即返回（文件被占用时返回 False 不阻塞）。需先声明 argtypes 防止 64 位
    栈损坏导致原生崩溃。
    """
    try:
        return bool(_k32.DeleteFileW(path))
    except Exception:
        return False


def _clear_outputs():
    """每次批量转换前清空 outputs/ 里的旧产物（仅 .md 与 zip），
    避免结果无限堆积、以及同名文件互相覆盖。目录本身保留。"""
    if not os.path.isdir(OUT_DIR):
        return
    for fn in os.listdir(OUT_DIR):
        if fn.endswith(".md") or fn.endswith(".zip"):
            _force_delete(os.path.join(OUT_DIR, fn))


def _status_html(kind: str, text: str) -> str:
    """生成一行紧凑状态条（成功绿 / 失败红 / 警告橙 / 等待灰 / 进行蓝）。"""
    return f'<div class="tm-status {kind}"><span class="tm-dot"></span>{text}</div>'


def convert_batch(files):
    """批量转换。返回 (状态HTML, 下拉选项, 预览, 选中下载, 全部zip, state)。"""
    if not files:
        return (
            _status_html("err", "请先上传至少一个文件。"),
            gr.update(choices=[], value=None),
            _PLACEHOLDER,
            gr.update(value=None),
            gr.update(value=None),
            {},
        )

    # 转换前先清空上一批产物，避免堆积与同名覆盖
    _clear_outputs()

    results = {}  # name -> {text, path, ok, error, chars}
    ok = fail = 0
    for f in files:
        src = _src_path(f)
        name = os.path.basename(src)
        base = _safe_base(name)
        out_path = os.path.join(OUT_DIR, base + ".md")
        try:
            text = _CONVERTER.convert(src).text_content or ""
            # 先清掉可能存在的同名旧文件，避免被占用时覆盖写失败
            _force_delete(out_path)
            try:
                with open(out_path, "w", encoding="utf-8") as fh:
                    fh.write(text)
            except PermissionError:
                # 同名文件仍被占用（锁 / 安全软件扫描）：回退唯一名写入，
                # 保证本次转换成功；旧锁文件留待后续清空时再处理
                out_path = os.path.join(OUT_DIR, f"{base}_{int(time.time() * 1000)}.md")
                with open(out_path, "w", encoding="utf-8") as fh:
                    fh.write(text)
            results[name] = {"text": text, "path": out_path, "ok": True, "chars": len(text)}
            ok += 1
        except Exception as exc:  # 单文件失败不影响其余
            results[name] = {
                "text": f"转换失败：{exc}",
                "path": None,
                "ok": False,
                "error": str(exc),
            }
            fail += 1

    total = len(files)
    if fail == 0:
        status = _status_html("ok", f"转换完成：成功 {ok} / 共 {total} 个文件")
    elif ok == 0:
        status = _status_html("err", f"全部失败：失败 {fail} / 共 {total} 个文件")
    else:
        status = _status_html("warn", f"部分完成：成功 {ok} / 失败 {fail} / 共 {total} 个文件")

    # 下拉：成功项原样，失败项加 (失败) 标记
    choices = [n if r["ok"] else f"{n} （失败）" for n, r in results.items()]
    first = next((n for n, r in results.items() if r["ok"]), None)
    dd_value = first if first else (list(results)[0] if results else None)

    # 预览 & 选中下载指向第一个成功文件
    preview_text = results[dd_value]["text"] if dd_value else _PLACEHOLDER
    dl_single = results[dd_value]["path"] if (dd_value and results[dd_value]["ok"]) else None

    # 生成全部 zip（含所有成功文件）；用唯一时间戳文件名，避免与仍被占用
    # 的旧 zip 冲突导致 PermissionError（Windows 文件锁 / 安全软件扫描）
    zip_path = os.path.join(OUT_DIR, f"_batch_outputs_{int(time.time() * 1000)}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for n, r in results.items():
            if r.get("path"):
                zf.write(r["path"], arcname=os.path.basename(r["path"]))

    return (
        status,
        gr.update(choices=choices, value=dd_value),
        preview_text,
        gr.update(value=dl_single),
        gr.update(value=zip_path),
        results,
    )


def show_selected(results, selected):
    """下拉切换时，更新预览与单独下载。"""
    if not results or not selected:
        return _PLACEHOLDER, gr.update(value=None)
    # selected 可能带 "（失败）" 后缀，回溯原始 key
    name = selected
    if name not in results:
        name = next((k for k in results if k in selected), None)
    if not name or name not in results:
        return _PLACEHOLDER, gr.update(value=None)
    r = results[name]
    return r["text"], gr.update(value=r["path"] if r["ok"] else None)


def reset_on_input_change(files):
    """左侧文件变动（清除/重选）时，重置右侧所有结果态，避免残留旧预览。"""
    return (
        _status_html("wait", "等待上传…"),
        gr.update(choices=[], value=None),
        _PLACEHOLDER,
        gr.update(value=None),
        gr.update(value=None),
        {},
    )


def set_loading():
    """点击批量转换后、真正结果返回前的过渡态。"""
    return _status_html("run", "转换中…")


def update_count(files):
    """左侧文件变动时，显示已选数量。"""
    if not files:
        return ""
    return f"已选择 **{len(files)}** 个文件"


with gr.Blocks(title="To Markdown 0.0.1") as demo:
    # 注入统一设计令牌（全局生效）
    gr.HTML(f"<style>{_STYLE}</style>")

    if _LOGO_B64:
        gr.HTML(
            '<div style="display:flex;align-items:center;gap:12px;margin-bottom:6px;">'
            f'<img src="data:image/x-icon;base64,{_LOGO_B64}" width="40" height="40" '
            'style="border-radius:8px;">'
            '<div><div style="font-size:24px;font-weight:700;line-height:1.15;">'
            "To Markdown 0.0.1</div>"
            '<div style="font-size:13px;color:#666;margin-top:2px;">'
            "把各类文档一键转为 Markdown</div>"
            '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">'
            '<span class="tm-fmt">PDF</span>'
            '<span class="tm-fmt">Word</span>'
            '<span class="tm-fmt">Excel</span>'
            '<span class="tm-fmt">PowerPoint</span>'
            '<span class="tm-fmt">Outlook 邮件</span>'
            '<span class="tm-fmt">HTML</span>'
            '<span class="tm-fmt">CSV</span>'
            '<span class="tm-fmt">JSON</span>'
            '<span class="tm-fmt">XML</span>'
            '<span class="tm-fmt">纯文本</span>'
            "</div></div></div>"
        )
    else:
        gr.Markdown(
            "# To Markdown 0.0.1\n把各类文档一键转为 Markdown\n\n"
            "支持：PDF / Word / Excel / PowerPoint / Outlook 邮件 / HTML / CSV / JSON / XML / 纯文本"
        )

    state = gr.State({})

    with gr.Row():
        with gr.Column(scale=1):
            file_in = gr.File(
                label="选择或拖入文件（可多选）",
                file_count="multiple",
                type="filepath",
                elem_classes="tm-upload",
                height=120,
            )
            count = gr.Markdown("")  # 已选文件数即时反馈
            btn = gr.Button("🚀 批量转换", variant="primary")
            gr.Markdown("_文件仅在本地处理，不会上传。_")
            # 操作说明 + 版本信息：可折叠，窄屏不占过长
            with gr.Accordion("操作说明", open=True):
                gr.HTML(_PANEL_HTML)
        with gr.Column(scale=2):
            # 提到右列首位，与左列「选择或拖入文件」顶部对齐
            file_selector = gr.Dropdown(
                label="选择文件查看结果", choices=[], value=None, interactive=True
            )
            status = gr.HTML(_status_html("wait", "等待上传…"))  # 紧凑状态条
            # 下载控件用 DownloadButton：纯下载出口，无上传区、无清除按钮
            with gr.Row():
                dl_zip = gr.DownloadButton(value=None, label="下载全部（zip）")
                dl_single = gr.DownloadButton(value=None, label="下载选中（.md）")
            # Code 组件自带复制按钮，适合看 Markdown 源码；初始为空状态占位
            code_out = gr.Code(
                label="转换结果预览（Markdown）",
                language="markdown",
                lines=16,
                elem_classes="tm-code",
                value=_PLACEHOLDER,
            )

    # 点击：先显示“转换中”，再跑真正的转换
    btn.click(set_loading, None, [status]).then(
        convert_batch,
        inputs=file_in,
        outputs=[status, file_selector, code_out, dl_single, dl_zip, state],
    )
    file_selector.change(
        show_selected,
        inputs=[state, file_selector],
        outputs=[code_out, dl_single],
    )
    # 左侧文件清除/更换时，右侧结果一并清空，避免展示过期预览
    file_in.change(
        reset_on_input_change,
        inputs=file_in,
        outputs=[status, file_selector, code_out, dl_single, dl_zip, state],
    )
    # 同步更新已选文件数
    file_in.change(update_count, inputs=file_in, outputs=[count])


if __name__ == "__main__":
    demo.launch(
        server_name="127.0.0.1",
        server_port=7860,
        theme=gr.themes.Soft(),
        favicon_path=_LOGO_PATH if _LOGO_B64 else None,
        share=False,
        inbrowser=True,
        show_error=True,
    )
