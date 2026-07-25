from flask import Flask, render_template, request, send_file, jsonify
import sqlite3
import pandas as pd
from datetime import datetime
import os
import uuid

app = Flask(__name__)
DB_FILE = "运维记录.db"
EXPORT_DIR = "export"
os.makedirs(EXPORT_DIR, exist_ok=True)

# 自动初始化表
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS operation_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            question TEXT,
            solution TEXT,
            remark TEXT,
            record_time TEXT,
            recycle_status TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_db()

def get_conn():
    return sqlite3.connect(DB_FILE, check_same_thread=False)

@app.route('/')
def index():
    return render_template("index.html")

# 导出Excel
@app.route('/api/export')
def export_excel():
    conn = get_conn()
    t = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"运维记录_导出_{t}.xlsx"
    save_path = os.path.join(EXPORT_DIR, filename)
    df = pd.read_sql("""
        SELECT id AS ID,category AS 分类,question AS 问题描述,solution AS 处理方法,remark AS 备注,record_time AS 记录时间
        FROM operation_records WHERE recycle_status='正常'
    """, conn)
    conn.close()
    df.to_excel(save_path, index=False, engine="openpyxl")
    return send_file(save_path, as_attachment=True)

# 导入Excel
@app.route('/api/import', methods=["POST"])
def import_excel():
    file = request.files.get("file")
    if not file:
        return jsonify({"code": -1, "msg": "未上传文件"})

    temp_name = str(uuid.uuid4()) + ".xlsx"
    temp_path = os.path.join(EXPORT_DIR, temp_name)
    file.save(temp_path)

    try:
        df = pd.read_excel(temp_path, engine="openpyxl").fillna("")
        os.remove(temp_path)

        if df.empty:
            return jsonify({"code": -1, "msg": "Excel 无数据"})

        total = len(df)
        success = 0
        fail_details = []
        conn = get_conn()

        for idx, (_, row) in enumerate(df.iterrows()):
            try:
                conn.execute('''
                    INSERT INTO operation_records
                    (category, question, solution, remark, record_time, recycle_status)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (
                    str(row.get("分类", "未分类"))[:200],
                    str(row.get("问题描述", "")),
                    str(row.get("处理方法", "")),
                    str(row.get("备注", "")),
                    str(row.get("记录时间", datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒"))),
                    "正常"
                ))
                conn.commit()
                success += 1
            except Exception as e:
                fail_details.append(f"第{idx+1}行失败：{str(e)}")

        conn.close()

        return jsonify({
            "code": 0,
            "total": total,
            "success": success,
            "fail": len(fail_details),
            "fail_details": fail_details
        })

    except Exception as e:
        os.remove(temp_path)
        return jsonify({"code": -1, "msg": f"读取失败：{str(e)}"})

# 清空数据
@app.route('/api/clear', methods=['POST'])
def clear_data():
    try:
        conn = get_conn()
        conn.execute("DELETE FROM operation_records")
        conn.execute("DELETE FROM sqlite_sequence WHERE name='operation_records'")
        conn.commit()
        conn.close()

        conn2 = get_conn()
        conn2.execute("VACUUM")
        conn2.commit()
        conn2.close()

        return jsonify({"code": 0, "msg": "✅ 已清空所有数据！"})
    except Exception as e:
        return jsonify({"code": -1, "msg": str(e)})

if __name__ == "__main__":
    app.run(debug=True, port=8080, use_reloader=False)