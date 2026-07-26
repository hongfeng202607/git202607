"""
make_release.py — 生成「To Markdown」应用发布包（zip）

只打包运行必需的核心文件，排除虚拟环境 / 缓存 / 测试 / 上游仓库噪音。
运行：  python make_release.py
输出：  <本目录>/ToMarkdown_release.zip

如需附带 packages 下的 mcp / ocr / sample-plugin 子包，
把对应路径加入下方的 INCLUDE_DIRS 即可。
"""
import os
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_ZIP = os.path.join(ROOT, "ToMarkdown_release.zip")

# 明确要打入的根级文件
INCLUDE_ROOT_FILES = ["app.py", "logo.ico", "README.md", "LICENSE"]

# 明确要递归打入的目录（仅核心包；如需其他子包自行追加）
INCLUDE_DIRS = [os.path.join(ROOT, "packages", "markitdown")]

# 排除规则
EXCLUDE_TOP_DIRS = {".venv", ".workbuddy", "outputs", ".github", ".devcontainer"}
EXCLUDE_DIR_NAMES = {"__pycache__", ".egg-info", "tests", ".git", "node_modules", ".pytest_cache"}
EXCLUDE_ROOT_FILES = {
    ".dockerignore", ".gitattributes", ".gitignore", ".pre-commit-config.yaml",
    "Dockerfile", "CODE_OF_CONDUCT.md", "SECURITY.md", "SUPPORT.md",
    "diag.log", "_gradio_install.log", "make_release.py",
}


def _rel(path):
    return os.path.relpath(path, ROOT)


def _keep(rel):
    parts = rel.split(os.sep)
    if parts[0] in EXCLUDE_TOP_DIRS or parts[0] in EXCLUDE_ROOT_FILES:
        return False
    for p in parts:
        if p in EXCLUDE_DIR_NAMES:
            return False
    return True


def main():
    count = 0
    with zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in INCLUDE_ROOT_FILES:
            fp = os.path.join(ROOT, f)
            if os.path.isfile(fp) and _keep(f):
                zf.write(fp, arcname=f)
                count += 1
                print("+", f)
        for d in INCLUDE_DIRS:
            for dirpath, dirnames, filenames in os.walk(d):
                rel_dir = _rel(dirpath)
                if not _keep(rel_dir):
                    dirnames[:] = []  # 剪枝，不进入
                    continue
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    rel = _rel(full)
                    if _keep(rel):
                        zf.write(full, arcname=rel)
                        count += 1
        note = (
            "To Markdown 发布包\n"
            "==================\n"
            "内容：app.py（Gradio 界面）、logo.ico、packages/markitdown（核心源码）。\n\n"
            "【在目标机器重建依赖】\n"
            "  python -m venv .venv\n"
            "  .venv\\Scripts\\activate\n"
            "  pip install -e \"packages/markitdown[pptx,docx,xlsx,xls,pdf,outlook]\"\n"
            "  pip install gradio\n\n"
            "【运行】\n"
            "  python app.py\n"
            "  然后浏览器打开 http://127.0.0.1:7860\n"
        )
        zf.writestr("RELEASE_NOTES.txt", note)
        count += 1
    size = os.path.getsize(OUT_ZIP)
    print(f"\n完成：{OUT_ZIP}\n文件数：{count}  大小：{size/1024/1024:.2f} MB")


if __name__ == "__main__":
    main()
