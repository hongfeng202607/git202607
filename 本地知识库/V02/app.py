from flask import Flask, request, jsonify
import pandas as pd
import os

app = Flask(__name__)
EXCEL_FILE = "运维记录.xlsx"

# 初始化Excel
def init_excel():
    if not os.path.exists(EXCEL_FILE):
        df = pd.DataFrame(columns=["ID", "问题描述", "处理方法", "备注"])
        df.to_excel(EXCEL_FILE, index=False)

# 实时读取Excel
def read_excel():
    try:
        df = pd.read_excel(EXCEL_FILE, engine="openpyxl")
        df = df[["ID", "问题描述", "处理方法", "备注"]].copy()
        df = df.fillna("")
        return df
    except:
        return pd.DataFrame(columns=["ID", "问题描述", "处理方法", "备注"])

# 首页
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

# 搜索接口
@app.route('/search', methods=['POST'])
def search():
    keyword = request.json.get("keyword", "").strip()
    df = read_excel()

    if not keyword:
        return jsonify(df.to_dict("records"))

    result = df[
        df["问题描述"].astype(str).str.contains(keyword, case=False, na=False) |
        df["处理方法"].astype(str).str.contains(keyword, case=False, na=False) |
        df["备注"].astype(str).str.contains(keyword, case=False, na=False)
    ]
    return jsonify(result.to_dict("records"))

# 新增知识
@app.route('/add', methods=['POST'])
def add():
    data = request.json
    question = data.get("question", "").strip()
    solution = data.get("solution", "").strip()
    remark = data.get("remark", "").strip()

    if not question or not solution:
        return jsonify({"status": "error", "msg": "问题和处理方法不能为空"}), 400

    df = read_excel()
    if df.empty or df["ID"].dropna().empty:
        new_id = 1
    else:
        new_id = int(df["ID"].max()) + 1

    new_row = {
        "ID": new_id,
        "问题描述": question,
        "处理方法": solution,
        "备注": remark
    }

    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
    return jsonify({"status": "success", "msg": f"保存成功！ID：{new_id}"})

# 新增：删除知识接口
@app.route('/del', methods=['POST'])
def del_item():
    data = request.json
    del_id = data.get("id")
    df = read_excel()
    # 删除对应ID行
    df = df[df["ID"] != del_id]
    # 重新写入Excel
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
    return jsonify({"status":"success","msg":"删除成功"})

if __name__ == '__main__':
    init_excel()
    app.run(host="0.0.0.0", port=5000, debug=True)