from flask import Flask, request, jsonify
import pandas as pd
import os
import shutil
from datetime import datetime
import json

app = Flask(__name__)
EXCEL_FILE = "运维记录.xlsx"
BACKUP_DIR = "备份记录"
CATEGORY_CONFIG = "category_config.json"

# 初始化分类配置文件
def init_category_config():
    if not os.path.exists(CATEGORY_CONFIG):
        default = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
        with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
            json.dump(default, f, ensure_ascii=False, indent=2)

# 读取分类
def get_categories():
    try:
        with open(CATEGORY_CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return ["未分类"]

# 保存分类
def save_categories(cate_list):
    with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cate_list, f, ensure_ascii=False, indent=2)

# 备份文件夹
def init_backup_dir():
    if not os.path.exists(BACKUP_DIR):
        os.mkdir(BACKUP_DIR)

# 初始化Excel
def init_excel():
    init_backup_dir()
    cols_new = ["ID", "分类", "问题描述", "处理方法", "备注", "记录时间"]
    if not os.path.exists(EXCEL_FILE):
        df = pd.DataFrame(columns=cols_new)
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        return

    df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    for c in cols_new:
        if c not in df.columns:
            df[c] = ""
    df = df[cols_new]
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")

# 备份Excel
def backup_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    t = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = os.path.join(BACKUP_DIR, f"运维记录_备份_{t}.xlsx")
    shutil.copyfile(EXCEL_FILE, bak_path)

# 实时读取Excel
def read_excel():
    try:
        df = pd.read_excel(EXCEL_FILE, engine="openpyxl")
        df = df.fillna("")
        return df
    except:
        return pd.DataFrame(columns=["ID", "分类", "问题描述", "处理方法", "备注", "记录时间"])

# 首页
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

# 获取分类
@app.route('/get_cate', methods=['POST'])
def api_get_cate():
    return jsonify(get_categories())

# 保存分类
@app.route('/save_cate', methods=['POST'])
def api_save_cate():
    cate_list = request.json.get("list", [])
    save_categories(cate_list)
    return jsonify({"status": "success"})

# 搜索
@app.route('/search', methods=['POST'])
def search():
    data = request.json
    keyword = data.get("keyword", "")
    cate = data.get("cate", "全部")
    df = read_excel()

    if cate != "全部":
        df = df[df["分类"] == cate]

    if keyword:
        df = df[
            df["问题描述"].astype(str).str.contains(keyword, case=False, na=False) |
            df["处理方法"].astype(str).str.contains(keyword, case=False, na=False) |
            df["备注"].astype(str).str.contains(keyword, case=False, na=False)
        ]

    df = df.sort_values("ID", ascending=False)
    return jsonify(df.to_dict("records"))

# 新增
@app.route('/add', methods=['POST'])
def add():
    backup_excel()
    data = request.json
    cate = data.get("cate")
    question = data.get("question")
    solution = data.get("solution")
    remark = data.get("remark", "")

    if not question or not solution:
        return jsonify({"status": "error", "msg": "必填项不能为空"})

    df = read_excel()
    new_id = 1 if df.empty else int(df["ID"].max()) + 1
    now_time = datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")

    new_row = {
        "ID": new_id,
        "分类": cate,
        "问题描述": question,
        "处理方法": solution,
        "备注": remark,
        "记录时间": now_time
    }

    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
    return jsonify({"status": "success", "msg": f"保存成功 ID:{new_id}"})

# 删除
@app.route('/del', methods=['POST'])
def delete():
    backup_excel()
    del_id = request.json.get("id")
    df = read_excel()
    df = df[df["ID"] != del_id]
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
    return jsonify({"status": "success", "msg": "删除成功"})

# 编辑
@app.route('/edit', methods=['POST'])
def edit():
    backup_excel()
    data = request.json
    edit_id = data.get("id")
    df = read_excel()
    idx = df[df["ID"] == edit_id].index
    if len(idx) > 0:
        df.loc[idx[0], "分类"] = data.get("cate")
        df.loc[idx[0], "问题描述"] = data.get("question")
        df.loc[idx[0], "处理方法"] = data.get("solution")
        df.loc[idx[0], "备注"] = data.get("remark")
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
    return jsonify({"status": "success", "msg": "修改成功"})

if __name__ == '__main__':
    init_category_config()
    init_excel()
    app.run(host="0.0.0.0", port=5000, debug=True)