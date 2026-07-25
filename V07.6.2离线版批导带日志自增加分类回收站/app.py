from flask import Flask, render_template, request, jsonify
import json
import os
from datetime import datetime
import shutil
import glob
import subprocess
import sys

# ==============================================
# 🔥 核心修复：强制把 data.json / logs / backup 放在 exe 所在文件夹
# ==============================================
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DB_FILE = os.path.join(BASE_DIR, "data.json")
BACKUP_DIR = os.path.join(BASE_DIR, "backup")
LOG_DIR = os.path.join(BASE_DIR, "logs")

app = Flask(__name__)

# ====================== 分类格式化 ======================
def clean_category_name(name):
    if not name:
        return "默认分类"
    return " ".join(str(name).strip().split())

# ====================== 备份 ======================
def init_backup():
    if not os.path.exists(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)

def auto_backup():
    try:
        init_backup()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(BACKUP_DIR, f"{timestamp}_data.json")
        if os.path.exists(DB_FILE):
            shutil.copy(DB_FILE, backup_path)
        
        backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "*.json")))
        while len(backups) > 10:
            os.remove(backups.pop(0))
    except Exception as e:
        pass

# ====================== ✅ 日志系统（修复完成） ======================
def init_log():
    try:
        if not os.path.exists(LOG_DIR):
            os.makedirs(LOG_DIR)
    except:
        pass

def write_log(msg):
    try:
        init_log()
        log_file = os.path.join(LOG_DIR, datetime.now().strftime("%Y-%m-%d") + ".log")
        time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{time_str}] {msg}\n")
    except:
        pass

# ====================== 数据库 ======================
def init_db():
    try:
        if not os.path.exists(DB_FILE):
            default = {
                "cate": ["默认分类", "故障处理", "日常操作"],
                "list": [],
                "recycle_bin": []
            }
            with open(DB_FILE, "w", encoding="utf-8") as f:
                json.dump(default, f, ensure_ascii=False, indent=2)
    except:
        pass

def get_db():
    init_db()
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "cate" not in data: data["cate"] = ["默认分类"]
        if "list" not in data: data["list"] = []
        if "recycle_bin" not in data: data["recycle_bin"] = []
        return data
    except:
        return {
            "cate": ["默认分类"],
            "list": [],
            "recycle_bin": []
        }

def save_db(data):
    try:
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except:
        pass

# ====================== 进程退出（无残留） ======================
def force_exit():
    try:
        if os.name == "nt":
            subprocess.run(f"taskkill /F /PID {os.getpid()}", shell=True, capture_output=True)
        else:
            os._exit(0)
    except:
        os._exit(0)

# ====================== 接口 ======================
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/get_cate", methods=["POST"])
def get_cate():
    db = get_db()
    clean = []
    seen = set()
    for c in db["cate"]:
        c2 = clean_category_name(c)
        if c2 not in seen:
            seen.add(c2)
            clean.append(c2)
    db["cate"] = clean
    save_db(db)
    return jsonify(clean)

@app.route("/save_cate", methods=["POST"])
def save_cate():
    db = get_db()
    lst = request.json.get("list", [])
    new_cate = []
    seen = set()
    for c in lst:
        c2 = clean_category_name(c)
        if c2 and c2 not in seen:
            seen.add(c2)
            new_cate.append(c2)
    db["cate"] = new_cate
    save_db(db)
    auto_backup()
    write_log(f"分类已保存")
    return jsonify({"status": "ok"})

@app.route("/search", methods=["POST"])
def search():
    d = request.json
    kw = d.get("keyword", "")
    cate = d.get("cate", "全部")
    db = get_db()
    arr = []
    for item in db["list"]:
        match_cate = (cate == "全部" or item.get("分类") == cate)
        match_kw = (not kw or
                    kw in item.get("问题描述","") or
                    kw in item.get("处理方法","") or
                    (kw.isdigit() and str(item.get("ID")) == kw))
        if match_cate and match_kw:
            arr.append(item)
    return jsonify(sorted(arr, key=lambda x: x.get("ID",0), reverse=True))

@app.route("/add", methods=["POST"])
def add():
    d = request.json
    q = d.get("question","").strip()
    s = d.get("solution","").strip()
    if not q or not s:
        return jsonify({"status":"fail","msg":"必填项不能为空"})
    db = get_db()
    ids = [int(x.get("ID",0)) for x in db["list"] if str(x.get("ID",0)).isdigit()]
    new_id = max(ids) + 1 if ids else 1
    db["list"].append({
        "ID": new_id,
        "分类": clean_category_name(d.get("cate")),
        "问题描述": q,
        "处理方法": s,
        "备注": d.get("remark",""),
        "记录时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_db(db)
    auto_backup()
    write_log(f"新增记录 ID={new_id}")
    return jsonify({"status":"ok"})

@app.route("/del", methods=["POST"])
def delete():
    did = request.json.get("id")
    db = get_db()
    new_list = []
    target = None
    for item in db["list"]:
        if item.get("ID") == did:
            target = item
        else:
            new_list.append(item)
    if target:
        target["删除时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        db["recycle_bin"].append(target)
        db["list"] = new_list
        save_db(db)
        auto_backup()
        write_log(f"删除记录 ID={did}")
    return jsonify({"status":"ok"})

@app.route("/edit", methods=["POST"])
def edit():
    d = request.json
    did = int(d.get("id",0))
    db = get_db()
    for item in db["list"]:
        if item.get("ID") == did:
            item["分类"] = clean_category_name(d.get("cate"))
            item["问题描述"] = d.get("question","")
            item["处理方法"] = d.get("solution","")
            item["备注"] = d.get("remark","")
            break
    save_db(db)
    auto_backup()
    write_log(f"编辑记录 ID={did}")
    return jsonify({"status":"ok"})

@app.route("/batch_import", methods=["POST"])
def batch_import():
    rows = request.json.get("rows", [])
    db = get_db()
    success = 0
    err = []
    cate_set = set()
    ids = [int(x.get("ID",0)) for x in db["list"] if str(x.get("ID",0)).isdigit()]
    next_id = max(ids) + 1 if ids else 1

    for idx, row in enumerate(rows):
        cate = clean_category_name(row.get("分类",""))
        q = str(row.get("问题描述","")).strip()
        s = str(row.get("处理方法","")).strip()
        rem = str(row.get("备注","")).strip()
        if not q or not s:
            err.append(f"第{idx+1}行：问题/处理方法为空")
            continue
        db["list"].append({
            "ID": next_id,
            "分类": cate,
            "问题描述": q,
            "处理方法": s,
            "备注": rem,
            "记录时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        })
        cate_set.add(cate)
        next_id +=1
        success +=1

    for c in cate_set:
        if c not in db["cate"]:
            db["cate"].append(c)
    save_db(db)
    auto_backup()
    write_log(f"批量导入成功 {success} 条")
    return jsonify({"status":"ok","success":success,"errors":err,"new_cate":list(cate_set)})

@app.route("/get_recycle", methods=["POST"])
def get_recycle():
    return jsonify(get_db().get("recycle_bin", []))

@app.route("/recover_recycle", methods=["POST"])
def recover_recycle():
    did = request.json.get("id")
    db = get_db()
    new_rec = []
    for item in db.get("recycle_bin",[]):
        if item.get("ID") == did:
            item.pop("删除时间", None)
            db["list"].append(item)
        else:
            new_rec.append(item)
    db["recycle_bin"] = new_rec
    save_db(db)
    auto_backup()
    write_log(f"恢复记录 ID={did}")
    return jsonify({"status":"ok"})

@app.route("/del_recycle", methods=["POST"])
def del_recycle():
    did = request.json.get("id")
    db = get_db()
    db["recycle_bin"] = [x for x in db.get("recycle_bin",[]) if x.get("ID") != did]
    save_db(db)
    auto_backup()
    write_log(f"永久删除记录 ID={did}")
    return jsonify({"status":"ok"})

@app.route("/close_server", methods=["POST"])
def close_server():
    write_log("用户关闭页面，服务已退出")
    import threading
    threading.Timer(0.2, force_exit).start()
    return jsonify({"status":"ok"})

# ====================== 启动 ======================
if __name__ == "__main__":
    init_db()
    init_backup()
    init_log()
    write_log("服务启动成功")

    import threading
    import webbrowser
    threading.Timer(1, lambda: webbrowser.open("http://127.0.0.1:5002")).start()
    
    app.run(host="127.0.0.1", port=5002, debug=False, use_reloader=False)