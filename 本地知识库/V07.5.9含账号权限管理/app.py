import re
import os
import uuid
import secrets
from flask import send_from_directory
from flask import Flask, request, jsonify, g
import pandas as pd
import shutil
from datetime import datetime, timedelta
import logging
from logging.handlers import RotatingFileHandler
import sqlite3
import glob
import functools

# ===================== 初始化 Flask =====================
app = Flask(__name__, static_folder="uploads", static_url_path="/upload")
app.config['SECRET_KEY'] = 'super-secret-key-' + str(uuid.uuid4())

# ====================== 附件上传配置 ======================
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

    # ===================== 【新增】用户表（支持多账号） =====================
    conn.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT DEFAULT 'user',
        status INTEGER DEFAULT 1,
        create_time TEXT
    )''')

    # ===================== 【新增】登录token表 =====================
    conn.execute('''
    CREATE TABLE IF NOT EXISTS user_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        token TEXT NOT NULL,
        expire_time TEXT NOT NULL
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

# ===================== 登录校验装饰器 =====================
def login_required(f):
    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        token = request.headers.get("token")
        if not token:
            return jsonify({"status": "error", "msg": "请先登录"}), 401

        conn = get_db_connection()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        user = conn.execute("SELECT * FROM user_tokens WHERE token=? AND expire_time > ?",
                            (token, now)).fetchone()

        if not user:
            return jsonify({"status": "error", "msg": "登录已过期"}), 401

        u = conn.execute("SELECT * FROM users WHERE username=?", (user["username"],)).fetchone()
        if not u or u["status"] != 1:
            return jsonify({"status": "error", "msg": "账号已禁用"}), 401

        g.user = u
        return f(*args, **kwargs)
    return wrapper

# ===================== 管理员权限校验 =====================
def admin_required(f):
    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if g.user["role"] != "admin":
            return jsonify({"status": "error", "msg": "无管理员权限"}), 403
        return f(*args, **kwargs)
    return wrapper

# ===================== 自动初始化管理员 =====================
def init_admin():
    conn = get_db_connection()
    admin = conn.execute("SELECT * FROM users WHERE username='admin'").fetchone()
    if not admin:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO users (username,password,role,status,create_time) VALUES (?,?,?,?,?)",
            ("admin", "123456", "admin", 1, now)
        )
        conn.commit()
    conn.close()

# ===================== 自动备份 =====================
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

def init_database_data():
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) FROM category_config').fetchone()[0] == 0:
            default = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
            for c in default:
                conn.execute("INSERT INTO category_config (name) VALUES (?)", (c,))
        conn.commit()

def auto_import_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) FROM operation_records').fetchone()[0] > 0:
            return
    try:
        df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    except:
        return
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

# ===================== 页面 =====================
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

# ===================== 登录 =====================
@app.route('/login', methods=['POST'])
def login():
    data = request.json
    u = data.get("username", "").strip()
    p = data.get("password", "").strip()

    conn = get_db_connection()
    user = conn.execute("SELECT * FROM users WHERE username=? AND password=? AND status=1",
                       (u, p)).fetchone()

    if not user:
        return jsonify({"status": "error", "msg": "账号或密码错误"})

    token = secrets.token_hex(32)
    expire = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("INSERT INTO user_tokens (username, token, expire_time) VALUES (?,?,?)",
                 (u, token, expire))
    conn.commit()

    return jsonify({
        "status": "success",
        "token": token,
        "username": u,
        "role": user["role"]
    })

# ===================== 登出 =====================
@app.route('/logout', methods=['POST'])
@login_required
def logout():
    token = request.headers.get("token")
    conn = get_db_connection()
    conn.execute("DELETE FROM user_tokens WHERE token=?", (token,))
    conn.commit()
    return jsonify({"status": "success"})

# ===================== 重置自己密码 =====================
@app.route('/reset_pwd', methods=['POST'])
@login_required
def reset_pwd():
    data = request.json
    new_pwd = data.get("new_pwd", "").strip()
    if len(new_pwd) < 6:
        return jsonify({"status": "error", "msg": "密码至少6位"})
    conn = get_db_connection()
    conn.execute("UPDATE users SET password=? WHERE username=?",
                 (new_pwd, g.user["username"]))
    conn.commit()
    return jsonify({"status": "success", "msg": "密码已修改"})

# ===================== 【新增】账号管理（仅管理员） =====================
@app.route('/user/list', methods=['GET'])
@login_required
@admin_required
def user_list():
    conn = get_db_connection()
    users = conn.execute("SELECT id,username,role,status,create_time FROM users").fetchall()
    return jsonify([dict(u) for u in users])

@app.route('/user/add', methods=['POST'])
@login_required
@admin_required
def user_add():
    data = request.json
    username = data.get("username")
    password = data.get("password", "123456")
    role = data.get("role", "user")
    if not username:
        return jsonify({"status": "error", "msg": "账号不能为空"})
    conn = get_db_connection()
    try:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO users (username,password,role,status,create_time) VALUES (?,?,?,?,?)",
            (username, password, role, 1, now)
        )
        conn.commit()
        return jsonify({"status": "success"})
    except:
        return jsonify({"status": "error", "msg": "账号已存在"})

@app.route('/user/reset', methods=['POST'])
@login_required
@admin_required
def user_reset():
    data = request.json
    username = data.get("username")
    conn = get_db_connection()
    conn.execute("UPDATE users SET password='123456' WHERE username=?", (username,))
    conn.commit()
    return jsonify({"status": "success"})

@app.route('/user/status', methods=['POST'])
@login_required
@admin_required
def user_status():
    data = request.json
    username = data.get("username")
    status = data.get("status")
    conn = get_db_connection()
    conn.execute("UPDATE users SET status=? WHERE username=?", (status, username))
    conn.commit()
    return jsonify({"status": "success"})

@app.route('/user/delete', methods=['POST'])
@login_required
@admin_required
def user_delete():
    data = request.json
    username = data.get("username")
    # 禁止删除超级管理员admin
    if username == "admin":
        return jsonify({"status":"error","msg":"禁止删除超级管理员admin"})
    
    conn = get_db_connection()
    try:
        # 同时删除该用户所有登录token，强制下线
        conn.execute("DELETE FROM user_tokens WHERE username=?", (username,))
        conn.execute("DELETE FROM users WHERE username=?", (username,))
        conn.commit()
        return jsonify({"status":"success"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status":"error","msg":"删除失败："+str(e)})
    finally:
        conn.close()
# ===================== 分类 =====================
@app.route('/get_cate', methods=['POST'])
@login_required
def get_cate():
    with get_db_connection() as conn:
        rows = conn.execute('SELECT name FROM category_config ORDER BY id').fetchall()
    return jsonify([r["name"] for r in rows])

@app.route('/save_cate', methods=['POST'])
@login_required
def save_cate():
    data = request.json
    new_list = data.get("list", [])
    try:
        with get_db_connection() as conn:
            # 编辑员禁止删除分类：对比原有分类数量，变少就拒绝
            if g.user["role"] == "editor":
                old_rows = conn.execute("SELECT name FROM category_config").fetchall()
                old_list = [r["name"] for r in old_rows]
                if len(new_list) < len(old_list):
                    return jsonify({"status": "error", "msg": "编辑员不允许删除分类，仅可新增/修改名称"})

            conn.execute("DELETE FROM category_config")
            for name in new_list:
                if name.strip():
                    conn.execute("INSERT INTO category_config (name) VALUES (?)", (name.strip(),))
            conn.commit()
        op_log(f"分类配置已保存，当前分类总数：{len(new_list)}")
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)})

# ===================== 知识查询 =====================
@app.route('/search', methods=['POST'])
@login_required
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
            has_attach = conn.execute(
                "SELECT 1 FROM attachments WHERE knowledge_id=?",
                (item["id"],)
            ).fetchone() is not None
            item["has_attachment"] = has_attach
            result.append(item)
        return jsonify(result)

@app.route('/add', methods=['POST'])
@login_required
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
@login_required
@admin_required
def delete():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("UPDATE operation_records SET recycle_status='回收站' WHERE id=?", (id,))
        conn.commit()
    op_log(f"将ID={id} 移入回收站")
    return jsonify({})

@app.route('/edit', methods=['POST'])
@login_required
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
    op_log(f"编辑保存记录 ID={id}")
    auto_backup_database()
    return jsonify({"status": "success"})

@app.route('/get_recycle', methods=['POST'])
@login_required
def get_recycle():
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM operation_records WHERE recycle_status='回收站' ORDER BY id DESC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route('/restore_recycle', methods=['POST'])
@login_required
def restore_recycle():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("UPDATE operation_records SET recycle_status='正常' WHERE id=?", (id,))
        conn.commit()
    op_log(f"恢复记录 ID={id}")
    return jsonify({})

@app.route('/delete_permanent', methods=['POST'])
@login_required
@admin_required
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
        op_log(f"永久删除记录 ID={id}")
    except Exception as e:
        op_log(f"永久删除失败：{str(e)}")
    auto_backup_database()
    return jsonify({})

# ===================== 搜索建议 =====================
@app.route('/api/suggest', methods=['GET'])
@login_required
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
@login_required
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

# ===================== 附件 =====================
@app.route('/upload', methods=['POST'])
@login_required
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
                "file_ext": ext
            })
        return jsonify({"status": "error", "msg": "不支持此格式"})
    except Exception as e:
        return jsonify({"status": "error", "msg": "服务器错误：" + str(e)})

@app.route('/download/<save_name>')
@login_required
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

@app.route('/bind_attachment', methods=['POST'])
@login_required
def bind_attachment():
    data = request.form
    knowledge_id = data.get("knowledge_id")
    origin_name = data.get("origin_name")
    save_name = data.get("save_name")
    file_ext = data.get("file_ext")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection() as conn:
        conn.execute('''
            INSERT INTO attachments (knowledge_id, origin_name, save_name, file_ext, create_time)
            VALUES (?, ?, ?, ?, ?)
        ''', (knowledge_id, origin_name, save_name, file_ext, now))
        conn.commit()
    return jsonify({"status": "success"})

@app.route('/get_attachments', methods=['GET'])
@login_required
def get_attachments():
    knowledge_id = request.args.get("knowledge_id")
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM attachments WHERE knowledge_id=?", (knowledge_id,)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route('/del_attachment', methods=['POST'])
@login_required
def del_attachment():
    data = request.json
    attach_id = data.get("id")
    with get_db_connection() as conn:
        attach = conn.execute("SELECT * FROM attachments WHERE id=?", (attach_id,)).fetchone()
        if attach:
            fpath = os.path.join(app.config["UPLOAD_FOLDER"], attach["save_name"])
            if os.path.exists(fpath):
                os.remove(fpath)
            conn.execute("DELETE FROM attachments WHERE id=?", (attach_id,))
            conn.commit()
    return jsonify({"status": "success"})

# ===================== 启动 =====================
if __name__ == '__main__':
    get_db_connection()
    init_admin()
    init_database_data()
    auto_import_excel()
    logger.info("服务启动成功")
    app.run(host="0.0.0.0", port=8901, debug=True)