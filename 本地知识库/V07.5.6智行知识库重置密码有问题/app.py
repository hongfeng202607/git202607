from flask import Flask, request, jsonify
import pandas as pd
import os
import shutil
from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler
import sqlite3
import glob

app = Flask(__name__)

# ===================== 路径配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "运维记录.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "备份")
LOG_FILE = os.path.join(BASE_DIR, "server.log")
MAX_BACKUP_NUM = 10   # 最多保留10个备份

# ===================== 日志 =====================
def init_logger():
    formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')
    handler = RotatingFileHandler(LOG_FILE, maxBytes=10*1024*1024, backupCount=3, encoding='utf-8')
    handler.setFormatter(formatter)
    logger = logging.getLogger('app')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return logger

logger = init_logger()

# ========== 业务操作日志打印函数 ==========
def op_log(content):
    logger.info(f"【操作日志】{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {content}")

# ===================== 数据库连接 =====================
def get_db_connection():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute('''
    CREATE TABLE IF NOT EXISTS operation_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        submitter TEXT,
        question TEXT NOT NULL,
        solution TEXT NOT NULL,
        remark TEXT,
        record_time TEXT NOT NULL,
        recycle_status TEXT DEFAULT '正常'
    )''')
    conn.execute('''
    CREATE TABLE IF NOT EXISTS user_config (
        username TEXT PRIMARY KEY,
        password TEXT NOT NULL
    )''')
    conn.execute('''
    CREATE TABLE IF NOT EXISTS category_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE
    )''')
    conn.execute('''
    CREATE TABLE IF NOT EXISTS search_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keyword TEXT UNIQUE,
        count INTEGER DEFAULT 1,
        last_time TEXT NOT NULL
    )''')
    conn.commit()
    return conn

# ===================== 清理旧备份，只保留最近MAX_BACKUP_NUM个 =====================
def clear_old_backups():
    if not os.path.exists(BACKUP_DIR):
        return
    # 匹配所有备份db文件
    backup_files = glob.glob(os.path.join(BACKUP_DIR, "备份_*.db"))
    # 按文件修改时间排序，旧的在前
    backup_files.sort(key=lambda x: os.path.getmtime(x))
    # 超出数量就删除最旧的
    if len(backup_files) > MAX_BACKUP_NUM:
        need_del = backup_files[:len(backup_files) - MAX_BACKUP_NUM]
        for f in need_del:
            try:
                os.remove(f)
                op_log(f"自动清理过期备份：{os.path.basename(f)}")
            except:
                pass

# ===================== 执行一次数据库备份 + 自动清理旧备份 =====================
def auto_backup_database():
    try:
        if not os.path.exists(BACKUP_DIR):
            os.makedirs(BACKUP_DIR)
        
        time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = os.path.join(BACKUP_DIR, f"备份_{time_str}.db")
        shutil.copyfile(DB_FILE, backup_file)
        # 备份完清理旧的
        clear_old_backups()
        op_log(f"数据库备份成功 → {os.path.basename(backup_file)}，最多保留{MAX_BACKUP_NUM}个")
    except Exception as e:
        op_log(f"数据库备份失败：{str(e)}")

# ===================== 同步分类 =====================
def sync_all_categories():
    try:
        with get_db_connection() as conn:
            rows = conn.execute('SELECT DISTINCT category FROM operation_records WHERE category != ""').fetchall()
            for row in rows:
                cate = row["category"].strip()
                if cate:
                    conn.execute('INSERT OR IGNORE INTO category_config (name) VALUES (?)', (cate,))
            conn.commit()
    except Exception as e:
        logger.error(f"同步分类失败: {e}")

# ===================== 初始化数据 =====================
def init_database_data():
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) FROM user_config').fetchone()[0] == 0:
            conn.execute('INSERT INTO user_config (username, password) VALUES (?, ?)', ("admin", "123456"))
        if conn.execute('SELECT COUNT(*) FROM category_config').fetchone()[0] == 0:
            default = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
            for c in default:
                conn.execute('INSERT INTO category_config (name) VALUES (?)', (c,))
        conn.commit()

# ===================== 自动导入Excel =====================
def auto_import_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) FROM operation_records').fetchone()[0] > 0:
            return

    df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    if df.empty:
        return

    with get_db_connection() as conn:
        for _, row in df.iterrows():
            conn.execute('''
            INSERT INTO operation_records
            (category, submitter, question, solution, remark, record_time, recycle_status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                row.get("分类", "未分类").strip(),
                row.get("提交人", "").strip(),
                row.get("问题描述", "").strip(),
                row.get("处理方法", "").strip(),
               str(row.get("备注", "")).strip(),
               pd.to_datetime(row.get("记录时间")).strftime("%Y年%m月%d日 %H时%M分%S秒") if pd.notna(row.get("记录时间")) else datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒"),
                "正常"
            ))
        conn.commit()
    sync_all_categories()
    op_log("执行Excel自动导入完成")

# ===================== 接口 =====================
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

@app.route('/login', methods=['POST'])
def login():
    data = request.json
    u = data.get("username", "").strip()
    p = data.get("password", "").strip()
    with get_db_connection() as conn:
        row = conn.execute('SELECT * FROM user_config WHERE username=? AND password=?', (u, p)).fetchone()
    if row:
        return jsonify({"status": "success"})
    return jsonify({"status": "error", "msg": "账号或密码错误"})

@app.route('/reset_pwd', methods=['POST'])
def reset_pwd():
    data = request.json
    new_pwd = data.get("new_pwd", "").strip()
    if len(new_pwd) >= 6:
        with get_db_connection() as conn:
            conn.execute('UPDATE user_config SET password=? WHERE username="admin"', (new_pwd,))
            conn.commit()
        return jsonify({"status": "success"})
    return jsonify({"status": "error"})

@app.route('/get_cate', methods=['POST'])
def get_cate():
    with get_db_connection() as conn:
        rows = conn.execute('SELECT name FROM category_config ORDER BY id').fetchall()
    return jsonify([r["name"] for r in rows])

@app.route('/save_cate', methods=['POST'])
def save_cate():
    data = request.json
    new_list = data.get("list", [])
    try:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM category_config")
            for name in new_list:
                if name.strip():
                    conn.execute("INSERT INTO category_config (name) VALUES (?)", (name.strip(),))
            conn.commit()
        op_log(f"分类配置已保存，当前分类总数：{len(new_list)}")
        return jsonify({"status": "success"})
    except Exception as e:
        op_log(f"分类保存失败：{str(e)}")
        return jsonify({"status": "error", "msg": str(e)})

@app.route('/search', methods=['POST'])
def search():
    data = request.json
    key = data.get("keyword", "").strip()
    cate = data.get("cate", "全部")
    startDate = data.get("startDate", "").strip()
    endDate = data.get("endDate", "").strip()

    with get_db_connection() as conn:
        sql = "SELECT * FROM operation_records WHERE recycle_status='正常'"
        params = []

        if cate != "全部":
            sql += " AND category=?"
            params.append(cate)

        if key:
            if key.isdigit():
                sql += " AND id=?"
                params.append(int(key))
            else:
                sql += " AND (question LIKE ? OR solution LIKE ? OR remark LIKE ? OR submitter LIKE ?)"
                params.extend([f"%{key}%", f"%{key}%", f"%{key}%", f"%{key}%"])

        # 👇 日期筛选修复（正确格式 + 正确缩进）
        if startDate:
            sql += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) >= ?"
            params.append(startDate)
        if endDate:
            sql += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) <= ?"
            params.append(endDate)

        sql += " ORDER BY id DESC"
        rows = conn.execute(sql, params).fetchall()

    return jsonify([dict(r) for r in rows])
@app.route('/add', methods=['POST'])
def add():
    data = request.json
    category = data.get("cate", "").strip()
    submitter = data.get("submitter", "").strip()
    question = data.get("question", "").strip()
    solution = data.get("solution", "").strip()
    remark = data.get("remark", "").strip()

    if not question or not solution:
        return jsonify({"status": "error", "msg": "请填写完整"})

    now = datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")
    with get_db_connection() as conn:
        conn.execute('''
        INSERT INTO operation_records
        (category, submitter, question, solution, remark, record_time)
        VALUES (?, ?, ?, ?, ?, ?)
        ''', (category, submitter, question, solution, remark, now))
        conn.commit()
    sync_all_categories()
    op_log(f"新增知识记录，分类：{category}，提交人：{submitter}")
    return jsonify({"status": "success"})

@app.route('/del', methods=['POST'])
def delete():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("UPDATE operation_records SET recycle_status='回收站' WHERE id=?", (id,))
        conn.commit()
    op_log(f"将ID={id} 移入回收站")
    return jsonify({})

# 编辑保存：触发备份
@app.route('/edit', methods=['POST'])
def edit():
    data = request.json
    id = data.get("id")
    category = data.get("cate", "").strip()
    submitter = data.get("submitter", "").strip()
    question = data.get("question", "").strip()
    solution = data.get("solution", "").strip()
    remark = data.get("remark", "").strip()

    with get_db_connection() as conn:
        conn.execute('''
        UPDATE operation_records
        SET category=?, submitter=?, question=?, solution=?, remark=?
        WHERE id=?
        ''', (category, submitter, question, solution, remark, id))
        conn.commit()
    sync_all_categories()
    op_log(f"编辑保存记录 ID={id}，分类：{category}")
    # 编辑完成触发备份
    auto_backup_database()
    return jsonify({"status": "success"})

@app.route('/get_recycle', methods=['POST'])
def get_recycle():
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM operation_records WHERE recycle_status='回收站' ORDER BY id DESC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route('/restore_recycle', methods=['POST'])
def restore_recycle():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("UPDATE operation_records SET recycle_status='正常' WHERE id=?", (id,))
        conn.commit()
    op_log(f"恢复回收站记录 ID={id}")
    return jsonify({})

# 永久删除：触发备份
@app.route('/delete_permanent', methods=['POST'])
def delete_permanent():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("DELETE FROM operation_records WHERE id=?", (id,))
        conn.commit()
    op_log(f"永久删除记录 ID={id}")
    # 永久删除完成触发备份
    auto_backup_database()
    return jsonify({})

@app.route('/api/suggest', methods=['GET'])
def api_suggest():
    q = request.args.get('q', '')
    if not q:
        return jsonify([])
    with get_db_connection() as conn:
        rows = conn.execute('''
        SELECT DISTINCT question FROM operation_records
        WHERE recycle_status="正常" AND question LIKE ?
        LIMIT 6
        ''', (f'%{q}%',)).fetchall()
    return jsonify([r["question"] for r in rows])

@app.route('/api/log_search', methods=['POST'])
def log_search():
    key = request.json.get('keyword', '').strip()
    if not key:
        return jsonify({"status": "ok"})
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db_connection() as conn:
            exist = conn.execute('SELECT id FROM search_history WHERE keyword=?', (key,)).fetchone()
            if exist:
                conn.execute('UPDATE search_history SET count=count+1, last_time=? WHERE keyword=?', (now, key))
            else:
                conn.execute('INSERT INTO search_history (keyword, last_time) VALUES (?, ?)', (key, now))
            conn.commit()
        return jsonify({"status": "ok"})
    except:
        return jsonify({"status": "error"})

# ===================== 启动 =====================
if __name__ == '__main__':
    get_db_connection()
    init_database_data()
    auto_import_excel()
    # 启动时不再自动备份
    logger.info("服务启动成功")
    app.run(host="0.0.0.0", port=5000, debug=True)