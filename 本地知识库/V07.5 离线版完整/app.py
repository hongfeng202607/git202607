from flask import Flask, render_template, request, jsonify
import json
import os
import webbrowser
from threading import Timer

app = Flask(__name__)
DB_FILE = "data.json"

# 打开浏览器
def open_browser():
    webbrowser.open("http://127.0.0.1:5002")

# 初始化数据库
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

# 页面
@app.route("/")
def index():
    return render_template("index.html")

# 分类接口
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

# 搜索
@app.route("/search", methods=["POST"])
def search():
    data = request.json
    kw = data.get("keyword", "")
    cate = data.get("cate", "全部")
    db = get_db()
    arr = []
    for item in db["list"]:
        match_cate = (cate == "全部" or item["分类"] == cate)
        match_kw = (kw == "" or kw in item["问题描述"] or kw in item["处理方法"])
        if match_cate and match_kw:
            arr.append(item)
    return jsonify(arr)

# 新增
@app.route("/add", methods=["POST"])
def add():
    data = request.json
    db = get_db()
    new_id = max([x["ID"] for x in db["list"]], default=0) + 1
    from datetime import datetime
    db["list"].append({
        "ID": new_id,
        "分类": data["cate"],
        "问题描述": data["question"],
        "处理方法": data["solution"],
        "备注": data.get("remark", ""),
        "记录时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_db(db)
    return jsonify({"status": "ok"})

# 删除
@app.route("/del", methods=["POST"])
def delete():
    data = request.json
    did = data.get("id")
    db = get_db()
    db["list"] = [x for x in db["list"] if x["ID"] != did]
    save_db(db)
    return jsonify({"status": "ok"})

# 编辑
@app.route("/edit", methods=["POST"])
def edit():
    data = request.json
    db = get_db()
    for item in db["list"]:
        if item["ID"] == int(data["id"]):
            item["分类"] = data["cate"]
            item["问题描述"] = data["question"]
            item["处理方法"] = data["solution"]
            item["备注"] = data.get("remark", "")
            break
    save_db(db)
    return jsonify({"status": "ok"})

if __name__ == "__main__":
    init_db()
    # 延迟 1 秒打开浏览器，保证服务启动
    Timer(1, open_browser).start()
    app.run(host="127.0.0.1", port=5002, debug=False)