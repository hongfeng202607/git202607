from flask import Flask, render_template, request, jsonify
import json
import os
import webbrowser
from threading import Timer
from datetime import datetime
import sys

app = Flask(__name__)
DB_FILE = "data.json"

def open_browser():
    webbrowser.open("http://127.0.0.1:5002")

def init_db():
    if not os.path.exists(DB_FILE):
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "cate": ["默认分类", "故障处理", "日常操作"],
                "list": []
            }, f, ensure_ascii=False, indent=4)

def get_db():
    with open(DB_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_db(data):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/get_cate", methods=["POST"])
def get_cate():
    db = get_db()
    return jsonify(db["cate"])

@app.route("/save_cate", methods=["POST"])
def save_cate():
    data = request.json
    db = get_db()
    db["cate"] = data.get("list", [])
    save_db(db)
    return jsonify({"status": "ok"})

@app.route("/search", methods=["POST"])
def search():
    data = request.json
    kw = data.get("keyword","")
    cate = data.get("cate","全部")
    db = get_db()
    arr = []
    for item in db["list"]:
        mc = (cate == "全部" or item["分类"] == cate)
        mk = (kw == "" or kw in item["问题描述"] or kw in item["处理方法"])
        if mc and mk:
            arr.append(item)
    return jsonify(arr)

@app.route("/add", methods=["POST"])
def add():
    data = request.json
    db = get_db()
    new_id = max([x["ID"] for x in db["list"]], default=0) + 1
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db["list"].append({
        "ID": new_id,
        "分类": data["cate"],
        "问题描述": data["question"],
        "处理方法": data["solution"],
        "备注": data.get("remark",""),
        "记录时间": now
    })
    save_db(db)
    return jsonify({"status":"ok"})

@app.route("/del", methods=["POST"])
def delete():
    did = request.json.get("id")
    db = get_db()
    db["list"] = [x for x in db["list"] if x["ID"] != did]
    save_db(db)
    return jsonify({"status":"ok"})

@app.route("/edit", methods=["POST"])
def edit():
    data = request.json
    db = get_db()
    for item in db["list"]:
        if item["ID"] == int(data["id"]):
            item["分类"] = data["cate"]
            item["问题描述"] = data["question"]
            item["处理方法"] = data["solution"]
            item["备注"] = data.get("remark","")
            break
    save_db(db)
    return jsonify({"status":"ok"})

# 批量导入：自动新增分类+去重
@app.route("/batch_import", methods=["POST"])
def batch_import():
    try:
        rows = request.json.get("rows", [])
        db = get_db()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        success = 0
        errors = []

        # 1. 收集Excel里所有分类
        excel_cate_set = set()
        for row in rows:
            c = str(row.get("分类", "")).strip()
            if c:
                excel_cate_set.add(c)

        # 2. 自动追加不存在的分类 + 去重
        curr_cate = set(db["cate"])
        for c in excel_cate_set:
            if c not in curr_cate:
                db["cate"].append(c)
                curr_cate.add(c)

        # 3. 逐条导入数据
        for idx, row in enumerate(rows):
            cate = str(row.get("分类", "")).strip()
            q = str(row.get("问题描述", "")).strip()
            s = str(row.get("处理方法", "")).strip()
            rem = str(row.get("备注", "")).strip()

            if not q or not s:
                errors.append(f"第{idx+1}行：问题描述/处理方法不能为空")
                continue

            new_id = max([x["ID"] for x in db["list"]], default=0) + 1
            db["list"].append({
                "ID": new_id,
                "分类": cate,
                "问题描述": q,
                "处理方法": s,
                "备注": rem,
                "记录时间": now
            })
            success += 1

        save_db(db)
        return jsonify({
            "status": "ok",
            "success": success,
            "errors": errors,
            "new_cate": list(excel_cate_set)
        })
    except Exception as e:
        return jsonify({"status":"fail","msg":str(e)})

# 前端关闭通知，退出进程
@app.route("/close_server", methods=["POST"])
def close_server():
    Timer(0.5, lambda: sys.exit(0)).start()
    return jsonify({"status":"ok"})

if __name__ == "__main__":
    init_db()
    Timer(1, open_browser).start()
    # 禁用调试，避免残留进程
    app.run(host="127.0.0.1", port=5002, debug=False, use_reloader=False)