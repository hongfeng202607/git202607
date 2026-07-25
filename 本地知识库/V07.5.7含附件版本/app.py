import re
import os
import uuid
from flask import send_from_directory
from flask import Flask, request, jsonify
import pandas as pd
import shutil
from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler
import sqlite3
import glob

# ===================== 初始化 Flask（只定义1次，修复重复定义） =====================
app = Flask(__name__, static_folder="uploads", static_url_path="/upload")

# ====================== 附件上传配置（统一目录：uploads） ======================
UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), "uploads")
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'xls', 'xlsx'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ===================== 路径配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "运维记录.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "备份")
LOG_FILE = os.path.join(BASE_DIR, "server.log")
MAX_BACKUP_NUM = 10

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

# ===================== 文件格式验证 =====================
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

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
        recycle_status TEXT DEFAULT '正常',
        attachments TEXT DEFAULT ''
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
    conn.execute('''
    CREATE TABLE IF NOT EXISTS attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        knowledge_id INTEGER NOT NULL,
        origin_name TEXT NOT NULL,
        save_name TEXT NOT NULL,
        file_ext TEXT,
        create_time TEXT NOT NULL
    )''')
    conn.commit()
    return conn

# ===================== 清理旧备份 =====================
def clear_old_backups():
    if not os.path.exists(BACKUP_DIR):
        return
    backup_files = glob.glob(os.path.join(BACKUP_DIR, "备份_*.db"))
    backup_files.sort(key=lambda x: os.path.getmtime(x))
    if len(backup_files) > MAX_BACKUP_NUM:
        need_del = backup_files[:len(backup_files) - MAX_BACKUP_NUM]
        for f in need_del:
            try:
                os.remove(f)
                op_log(f"自动清理过期备份：{os.path.basename(f)}")
            except:
                pass

# ===================== 自动备份数据库 =====================
def auto_backup_database():
    try:
        if not os.path.exists(BACKUP_DIR):
            os.makedirs(BACKUP_DIR)
        time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = os.path.join(BACKUP_DIR, f"备份_{time_str}.db")
        shutil.copyfile(DB_FILE, backup_file)
        clear_old_backups()
        op_log(f"数据库备份成功 → {os.path.basename(backup_file)}")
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

# ===================== 页面接口 =====================
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

@app.route('/login', methods=['POST'])
def login():
    data = request.json
    u = data.get("username", "").strip()
    p = data.get("password", "").strip()
    # 新增：获取重置密码标记
    reset_flag = data.get("reset_flag", False)
    
    with get_db_connection() as conn:
        row = conn.execute('SELECT * FROM user_config WHERE username=? AND password=?', (u, p)).fetchone()
    
    if row:
        # 新增：勾选重置密码，返回reset状态
        if reset_flag:
            return jsonify({"status": "reset"})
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

        if startDate:
            sql += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) >= ?"
            params.append(startDate)
        if endDate:
            sql += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) <= ?"
            params.append(endDate)

        sql += " ORDER BY id DESC"
        rows = conn.execute(sql, params).fetchall()

        result = []
        for r in rows:
            item = dict(r)
            # 👇 核心：直接查询是否有附件
            has_attach = conn.execute(
                "SELECT 1 FROM attachments WHERE knowledge_id=?",
                (item["id"],)
            ).fetchone() is not None
            item["has_attachment"] = has_attach  # 返给前端
            result.append(item)
        return jsonify(result)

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

@app.route('/edit', methods=['POST'])
def edit():
    data = request.json
    id = data.get("id")
    category = data.get("cate", "").strip()
    submitter = data.get("submitter", "").strip()
    question = data.get("question", "").strip()
    solution = data.get("solution", "").strip()
    remark = data.get("remark", "").strip()

    attach_text = "\n".join(re.findall(r'\[附件:.*?\]', remark))
    clean_remark = re.sub(r'\[附件:.*?\]', '', remark).strip()

    with get_db_connection() as conn:
        conn.execute('''
        UPDATE operation_records
        SET category=?, submitter=?, question=?, solution=?, remark=?, attachments=?
        WHERE id=?
        ''', (category, submitter, question, solution, clean_remark, attach_text, id))
        conn.commit()
    sync_all_categories()
    op_log(f"编辑保存记录 ID={id}，分类：{category}")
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

@app.route('/delete_permanent', methods=['POST'])
def delete_permanent():
    id = request.json.get("id")
    try:
        with get_db_connection() as conn:
            attaches = conn.execute("SELECT save_name FROM attachments WHERE knowledge_id=?", (id,)).fetchall()
            for att in attaches:
                fpath = os.path.join(app.config['UPLOAD_FOLDER'], att["save_name"])
                if os.path.exists(fpath):
                    os.remove(fpath)
            conn.execute("DELETE FROM attachments WHERE knowledge_id=?", (id,))
            conn.execute("DELETE FROM operation_records WHERE id=?", (id,))
            conn.commit()
        op_log(f"永久删除记录 ID={id} 及所有附件")
    except Exception as e:
        op_log(f"永久删除失败：{str(e)}")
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

# ====================== 附件上传接口（修复语法错误） ======================
@app.route('/upload', methods=['POST'])
def upload_file():
    try:
        if 'file' not in request.files:
            return jsonify({"status": "error", "msg": "请选择文件"})
        file = request.files['file']
        if file.filename == '':
            return jsonify({"status": "error", "msg": "文件名为空"})
        if file and allowed_file(file.filename):
            ext = file.filename.rsplit('.', 1)[1].lower()
            new_filename = str(uuid.uuid4()) + "." + ext
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], new_filename))
            return jsonify({
                "status": "success",
                "origin_name": file.filename,
                "save_name": new_filename,
                "url": f"/download/{new_filename}",
                "file_ext": ext
            })
        return jsonify({"status": "error", "msg": "不支持此格式"})
    except Exception as e:
        return jsonify({"status": "error", "msg": "服务器错误：" + str(e)})

# ====================== 附件下载接口（修复404，无语法错误） ======================
@app.route('/download/<save_name>')
def download_file(save_name):
    try:
        with get_db_connection() as conn:
            row = conn.execute(
                "SELECT origin_name FROM attachments WHERE save_name=?", 
                (save_name,)
            ).fetchone()
            origin_name = row["origin_name"] if row else save_name
        return send_from_directory(
            app.config['UPLOAD_FOLDER'], 
            save_name, 
            as_attachment=True,
            download_name=origin_name
        )
    except Exception as e:
        return "文件不存在", 404

# ====================== 绑定附件到知识 ======================
@app.route('/bind_attachment', methods=['POST'])
def bind_attachment():
    data = request.form
    knowledge_id = data.get("knowledge_id")
    origin_name = data.get("origin_name")
    save_name = data.get("save_name")
    file_ext = data.get("file_ext")

    if not knowledge_id or not save_name:
        return jsonify({"status": "error", "msg": "参数错误"})

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with get_db_connection() as conn:
            conn.execute('''
                INSERT INTO attachments (knowledge_id, origin_name, save_name, file_ext, create_time)
                VALUES (?, ?, ?, ?, ?)
            ''', (knowledge_id, origin_name, save_name, file_ext, now))
            conn.commit()
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})

# ====================== 获取知识的所有附件 ======================
@app.route('/get_attachments', methods=['GET'])
def get_attachments():
    knowledge_id = request.args.get("knowledge_id")
    if not knowledge_id:
        return jsonify([])
    
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM attachments WHERE knowledge_id=?", (knowledge_id,)).fetchall()
    return jsonify([dict(r) for r in rows])

# ====================== 附件删除接口 ======================
@app.route('/del_attachment', methods=['POST'])
def del_attachment():
    try:
        data = request.json
        attach_id = data.get("id")

        if not attach_id:
            return jsonify({"status": "error", "msg": "缺少附件ID"})

        with get_db_connection() as conn:
            attach = conn.execute("SELECT * FROM attachments WHERE id=?", (attach_id,)).fetchone()
            if not attach:
                return jsonify({"status": "error", "msg": "附件不存在"})

            save_name = attach["save_name"]
            file_path = os.path.join(app.config["UPLOAD_FOLDER"], save_name)

            if os.path.exists(file_path):
                os.remove(file_path)

            conn.execute("DELETE FROM attachments WHERE id=?", (attach_id,))
            conn.commit()

        op_log(f"删除附件成功 ID={attach_id}")
        return jsonify({"status": "success"})

    except Exception as e:
        op_log(f"删除附件异常：{str(e)}")
        return jsonify({"status": "error", "msg": str(e)})

# ===================== 启动 =====================
if __name__ == '__main__':
    get_db_connection()
    init_database_data()
    auto_import_excel()
    logger.info("服务启动成功")
    app.run(host="0.0.0.0", port=5000, debug=True)