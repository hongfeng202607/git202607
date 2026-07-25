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
import requests
import json
import hashlib
import difflib

# ===================== 初始化 Flask =====================
app = Flask(__name__, static_folder="uploads", static_url_path="/upload")
app.config['SECRET_KEY'] = 'super-secret-key-' + str(uuid.uuid4())

# ====================== 附件上传配置 ======================
UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), "uploads")
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'xls', 'xlsx', 'html', 'htm'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ===================== 路径配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "KnowledgeBase.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "Backup")
LOG_FILE = os.path.join(BASE_DIR, "server.log")
MAX_BACKUP_NUM = 10

# ===================== AI在线接口配置 =====================
BAILIAN_API_URL = "https://api.deepseek.com/v1/chat/completions"
BAILIAN_API_KEY="sk-ce81d5abeaa0404bba8abcc9339a0555"
BAILIAN_MODEL = "deepseek-chat"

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
def hash_pwd(pwd):
    return hashlib.sha256(pwd.encode()).hexdigest()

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
        attachments TEXT DEFAULT '',
        is_important INTEGER DEFAULT 0
    )''')

    # 兼容旧数据库（若 is_important 列不存在则添加）
    try:
        conn.execute("ALTER TABLE operation_records ADD COLUMN is_important INTEGER DEFAULT 0")
    except:
        pass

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
    # ===================== 系统配置表 =====================
    conn.execute('''
    CREATE TABLE IF NOT EXISTS sys_config (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')
    # ===================== 索引优化 =====================
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_recycle ON operation_records(recycle_status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_category ON operation_records(category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_time ON operation_records(record_time)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_submitter ON operation_records(submitter)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_knowledge ON attachments(knowledge_id)")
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
def super_admin_required(f):
    """仅超级管理员admin可访问"""
    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if g.user["role"] != "admin" or g.user["username"] != "admin":
            return jsonify({"status": "error", "msg": "仅超级管理员可操作"}), 403
        return f(*args, **kwargs)
    return wrapper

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
            ("admin", hash_pwd("123456"), "admin", 1, now)
        )
        conn.commit()
    conn.close()

# ===================== 自动备份 =====================
def clear_old_backups():
    if not os.path.exists(BACKUP_DIR):
        return
    backup_files = glob.glob(os.path.join(BACKUP_DIR, "Backup_*.db"))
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
        backup_file = os.path.join(BACKUP_DIR, f"Backup_{time_str}.db")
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
            default = ["默认分类"]
            for c in default:
                conn.execute("INSERT INTO category_config (name) VALUES (?)", (c,))
        # 初始化系统配置（AI 接口等，仅首次写入）
        conn.execute("INSERT OR IGNORE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_url", BAILIAN_API_URL))
        conn.execute("INSERT OR IGNORE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_key", ""))
        conn.execute("INSERT OR IGNORE INTO sys_config (key, value) VALUES (?, ?)", ("ai_model", BAILIAN_MODEL))
        conn.commit()

def get_ai_config():
    """从数据库读取AI配置，返回dict"""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT key, value FROM sys_config").fetchall()
    cfg = {r["key"]: r["value"] for r in rows}
    return {
        "url": cfg.get("ai_api_url", BAILIAN_API_URL),
        "key": cfg.get("ai_api_key", ""),
        "model": cfg.get("ai_model", BAILIAN_MODEL)
    }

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
                row.get("分类", "默认分类").strip(),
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
    with open(os.path.join(BASE_DIR, "index.html"), encoding="utf-8") as f:
        return f.read()

# ===================== 登录 =====================
@app.route('/api/weekly_added_count', methods=['GET'])
@login_required
def get_weekly_added_count():
    now = datetime.now()
    week_start = now - timedelta(days=now.weekday())  # 本周的开始日期
    week_start = week_start.strftime("%Y-%m-%d %H:%M:%S")
    
    with get_db_connection() as conn:
        count = conn.execute('SELECT COUNT(*) FROM operation_records WHERE record_time >= ?', (week_start,)).fetchone()[0]
    return jsonify({"status": "success", "count": count})

# ===================== 登录 =====================
@app.route('/login', methods=['POST'])
def login():
    data = request.json
    u = data.get("username", "").strip()
    p = data.get("password", "").strip()

    conn = get_db_connection()
    p_hashed = hash_pwd(p)
    user = conn.execute("SELECT * FROM users WHERE username=? AND password=? AND status=1",
                       (u, p_hashed)).fetchone()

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
                 (hash_pwd(new_pwd), g.user["username"]))
    conn.commit()
    return jsonify({"status": "success", "msg": "密码已修改"})

# ===================== 【新增】账号管理（仅管理员） =====================
@app.route('/user/list', methods=['GET'])
@login_required
@admin_required
def user_list():
    conn = get_db_connection()
    # 隐藏内置超级管理员admin，admin不可见不可操作
    users = conn.execute("SELECT id,username,role,status,create_time FROM users WHERE username != 'admin'").fetchall()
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
            (username, hash_pwd(password), role, 1, now)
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
    conn.execute("UPDATE users SET password=? WHERE username=?", (hash_pwd("123456"), username))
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

# ===================== AI配置管理（仅管理员） =====================
@app.route('/api/admin/ai_config', methods=['GET'])
@login_required
@super_admin_required
def get_ai_config_api():
    cfg = get_ai_config()
    key_raw = cfg["key"]
    if key_raw and len(key_raw) > 8:
        masked = key_raw[:4] + "****" + key_raw[-4:]
    elif key_raw:
        masked = key_raw[:2] + "****" + key_raw[-2:]
    else:
        masked = ""
    return jsonify({
        "status": "success",
        "url": cfg["url"],
        "key": masked,
        "key_exists": bool(cfg["key"]),
        "model": cfg["model"]
    })

@app.route('/api/admin/ai_config', methods=['POST'])
@login_required
@super_admin_required
def set_ai_config_api():
    data = request.json
    url = data.get("url", "").strip()
    key = data.get("key", "").strip()
    model = data.get("model", "").strip()
    if not url or not model:
        return jsonify({"status": "error", "msg": "API地址和模型名称不能为空"})
    with get_db_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_url", url))
        if key:
            conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_key", key))
        conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_model", model))
        conn.commit()
    op_log(f"AI配置已更新：URL={url}, Model={model}")
    return jsonify({"status": "success", "msg": "AI配置已保存"})

@app.route('/api/admin/ai_config/test', methods=['POST'])
@login_required
@super_admin_required
def test_ai_config_api():
    """测试AI连接：先保存配置→再从数据库读取测试，并校验返回体是合法JSON"""
    data = request.json or {}
    url = data.get("url", "").strip()
    key = data.get("key", "").strip()
    model = data.get("model", "").strip()

    # 先保存到数据库（与 set_ai_config_api 逻辑一致）
    if url and model:
        with get_db_connection() as conn:
            conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_url", url))
            if key:
                conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_api_key", key))
            conn.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", ("ai_model", model))
            conn.commit()

    # 从数据库读取配置（与实际功能保持一致）
    cfg = get_ai_config()
    url = cfg["url"]
    key = cfg["key"]
    model = cfg["model"]

    if not url or not model:
        return jsonify({"status": "error", "msg": "API地址和模型名称不能为空"})
    if not key:
        return jsonify({"status": "error", "msg": "API Key 未配置，无法测试"})

    try:
        payload = {
            "model": model,
            "messages": [
                {"role": "user", "content": "回复OK即可"}
            ],
            "temperature": 0.1,
            "max_tokens": 10
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json"
        }
        resp = requests.post(url, json=payload, headers=headers, timeout=10)

        # 尝试解析JSON —— 防止URL返回了HTML但HTTP 200
        try:
            result = resp.json()
        except Exception:
            preview = resp.text[:200]
            op_log(f"AI连接测试失败：URL={url} 返回非JSON内容（可能是网页），前200字符: {preview}")
            return jsonify({
                "status": "error",
                "msg": f"❌ API 返回的不是 JSON 格式，请检查 API 地址是否正确\n返回内容预览：{preview}"
            })

        # 校验是否有 choices[0].message.content
        try:
            content = result["choices"][0]["message"]["content"]
            op_log(f"AI连接测试成功：URL={url}, Model={model}")
            return jsonify({"status": "success", "msg": "✅ 连接成功！API 正常响应（配置已保存）"})
        except (KeyError, IndexError, TypeError):
            preview = json.dumps(result, ensure_ascii=False)[:200]
            op_log(f"AI连接测试失败：URL={url} 返回JSON结构不匹配，内容: {preview}")
            return jsonify({
                "status": "error",
                "msg": f"❌ API 返回格式异常，未找到 choices[0].message.content\n返回内容预览：{preview}"
            })

    except requests.Timeout:
        return jsonify({"status": "error", "msg": "⏱️ 请求超时，请检查 API 地址和网络"})
    except requests.ConnectionError:
        return jsonify({"status": "error", "msg": "🔌 无法连接，请检查 API 地址是否正确"})
    except Exception as e:
        return jsonify({"status": "error", "msg": f"❌ {str(e)[:100]}"})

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

            seen = set()
            for name in new_list:
                n = name.strip()
                if n in seen:
                    return jsonify({"status": "error", "msg": f"分类「{n}」重复，请检查后再保存"})
                if n:
                    seen.add(n)

            # 默认分类不可删除
            if "默认分类" not in seen:
                return jsonify({"status": "error", "msg": "默认分类为系统保留，不可删除"})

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
    page = data.get("page", 1)
    pageSize = data.get("pageSize", 20)

    with get_db_connection() as conn:
        where = " WHERE recycle_status='正常'"
        params = []

        if cate != "全部":
            where += " AND category=?"
            params.append(cate)

        if key:
            if key.isdigit():
                where += " AND id=?"
                params.append(int(key))
            else:
                # 分词搜索：按空格/标点分隔，超过4字拆2~3字碎片
                raw_words = re.split(r'[\\s,，。、；：！？\\t\\n\\r]+', key)
                keywords = []
                for w in raw_words:
                    w = w.strip()
                    if len(w) >= 2:
                        keywords.append(w)
                    # 仅对超过4字的纯中文拆滑动窗口（平衡精确度与召回率）
                    if len(w) > 4 and not re.search(r'[a-zA-Z]', w):
                        for i in range(len(w) - 1):
                            for j in [2, 3]:
                                if i + j <= len(w):
                                    kw = w[i:i+j]
                                    if kw not in keywords:
                                        keywords.append(kw)
                if not keywords:
                    keywords = [key]
                seen = set()
                keywords = [x for x in keywords if not (x in seen or seen.add(x))]

                conditions = []
                for w in keywords:
                    esc = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    conditions.append("(question LIKE ? ESCAPE '\\' OR solution LIKE ? ESCAPE '\\' OR remark LIKE ? ESCAPE '\\' OR submitter LIKE ? ESCAPE '\\')")
                    params.extend([f"%{esc}%"] * 4)
                where += " AND (" + " OR ".join(conditions) + ")"

        if startDate:
            where += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) >= ?"
            params.append(startDate)
        if endDate:
            where += " AND substr(record_time, 1, 4) || '-' || substr(record_time, 6, 2) || '-' || substr(record_time, 9, 2) <= ?"
            params.append(endDate)

        count_sql = "SELECT COUNT(*) FROM operation_records" + where
        total = conn.execute(count_sql, params).fetchone()[0]

        sql = "SELECT * FROM operation_records" + where + " ORDER BY id DESC LIMIT ? OFFSET ?"
        page_params = params + [pageSize, (page - 1) * pageSize]
        rows = conn.execute(sql, page_params).fetchall()

        result = []
        for r in rows:
            item = dict(r)
            has_attach = conn.execute(
                "SELECT 1 FROM attachments WHERE knowledge_id=?",
                (item["id"],)
            ).fetchone() is not None
            item["has_attachment"] = has_attach
            result.append(item)
        return jsonify({"records": result, "total": total})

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
        cursor = conn.execute('''
        INSERT INTO operation_records
        (category, submitter, question, solution, remark, record_time)
        VALUES (?, ?, ?, ?, ?, ?)
        ''', (category, submitter, question, solution, remark, now))
        new_id = cursor.lastrowid
        conn.commit()
    sync_all_categories()
    op_log(f"新增知识记录 ID={new_id}，分类：{category}，提交人：{submitter}")
    return jsonify({"status": "success", "id": new_id})

# ===================== 新增查重接口 =====================
@app.route('/api/check_duplicate', methods=['POST'])
@login_required
def check_duplicate():
    data = request.json
    question = data.get("question", "").strip()
    solution = data.get("solution", "").strip()
    # 接收前端传的阈值，默认 0.30
    threshold = float(data.get("threshold", 0.30))
    # 查重模式列表：["title"]（仅标题）或 ["title_content"]（标题+内容）或两者都有
    modes = data.get("modes", ["title"])
    if not question:
        return jsonify({"status": "error", "msg": "请填写标题"})

    if not modes or not isinstance(modes, list) or len(modes) == 0:
        return jsonify({"status": "success", "duplicates": [], "high_warning_count": 0, "total_found": 0})

    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT id, question, solution FROM operation_records WHERE recycle_status='正常' ORDER BY id DESC"
        ).fetchall()

    # 按 ID 去重，保留最高相似度
    result_map = {}

    for mode in modes:
        # 构建待比较文本
        if mode == "title_content":
            new_text = (question + " " + solution).strip()
        else:
            new_text = question

        for row in rows:
            if mode == "title_content":
                existing_text = ((row["question"] or "") + " " + (row["solution"] or "")).strip()
            else:
                existing_text = (row["question"] or "").strip()
            if not existing_text:
                continue

            ratio = difflib.SequenceMatcher(None, new_text, existing_text).ratio()
            if ratio >= threshold:
                rid = row["id"]
                sim = round(ratio * 100, 1)
                # 如果已存在则保留更高的相似度
                if rid not in result_map or sim > result_map[rid]["similarity"]:
                    solution_preview = (row["solution"] or "")
                    if len(solution_preview) > 200:
                        solution_preview = solution_preview[:200] + "..."
                    result_map[rid] = {
                        "id": rid,
                        "question": row["question"] or "",
                        "solution": solution_preview,
                        "similarity": sim
                    }

    results = list(result_map.values())
    results.sort(key=lambda x: x["similarity"], reverse=True)

    high_warn = [r for r in results if r["similarity"] >= 80]

    return jsonify({
        "status": "success",
        "duplicates": results,
        "high_warning_count": len(high_warn),
        "total_found": len(results)
    })


@app.route('/del', methods=['POST'])
@login_required
@admin_required
def delete():
    id = request.json.get("id")
    with get_db_connection() as conn:
        conn.execute("UPDATE operation_records SET recycle_status='回收站' WHERE id=?", (id,))
        conn.commit()
    op_log(f"将ID={id} 移入回收站")
    return jsonify({"status": "success"})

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
    if not question or not solution:
        return jsonify({"status": "error", "msg": "请填写完整"})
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
        SELECT id, question FROM operation_records
        WHERE recycle_status="正常" AND question LIKE ?
        ORDER BY id DESC
        LIMIT 6
        ''', (f'%{q}%',)).fetchall()
    return jsonify([{"id": r["id"], "question": r["question"]} for r in rows])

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

# ===================== 语义搜索 =====================
@app.route('/api/semantic_search', methods=['POST'])
@login_required
def semantic_search():
    data = request.json
    query = data.get("keyword", "").strip()
    if not query:
        return jsonify({"records": [], "answer": "", "total": 0})

    with get_db_connection() as conn:
        # 1. 分词搜索：先按空格/标点拆，再取2~4字滑动窗口（解决中文无分隔符问题）
        raw_words = re.split(r'[\s,，。、；：！？\t\n\r]+', query)
        words = []
        for w in raw_words:
            w = w.strip()
            if len(w) >= 2:
                words.append(w)
            # 滑动窗口：超过2字即拆2字碎片，超过4字再拆3字碎片（解决中文无分隔符问题）
            if len(w) > 2:
                for i in range(len(w) - 1):
                    kw = w[i:i+2]
                    if kw not in words and len(kw) >= 2:
                        words.append(kw)
            if len(w) > 4:
                for i in range(len(w) - 2):
                    kw = w[i:i+3]
                    if kw not in words and len(kw) >= 3:
                        words.append(kw)
        if not words:
            words = [query]
        # 去重
        seen = set()
        words = [x for x in words if not (x in seen or seen.add(x))]

        # 构建 OR 条件：每个关键词匹配 question/solution/remark
        conditions = []
        params = []
        for w in words:
            esc = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conditions.append("(question LIKE ? ESCAPE '\\' OR solution LIKE ? ESCAPE '\\' OR remark LIKE ? ESCAPE '\\')")
            params.extend([f"%{esc}%"] * 3)

        sql = "SELECT id, category, question, solution, remark, record_time, submitter, is_important FROM operation_records WHERE recycle_status='正常' AND ({})".format(" OR ".join(conditions))
        rows = conn.execute(sql, params).fetchall()
        candidates = [dict(r) for r in rows]

        # 2. 按id倒序（最新优先）
        candidates.sort(key=lambda c: c['id'], reverse=True)

        # 3. 没候选 → 直接返回
        if not candidates:
            return jsonify({"records": [], "answer": "", "total": 0})

        # 4. 从数据库读取AI配置
        ai_cfg = get_ai_config()
        ai_answer = ""
        if ai_cfg["key"]:
            try:
                candidate_text = ""
                for i, c in enumerate(candidates[:12]):
                    question = (c['question'] or '').strip()
                    solution = (c['solution'] or '').replace('\n', ' ')[:200]
                    submitter = (c['submitter'] or '').strip()
                    info = f"[{i+1}] Q:{question} | 提交人:{submitter if submitter else '未知'} | S:{solution}"
                    candidate_text += info + "\n"

                system_prompt = "你是一个企业知识库搜索能手。根据下面知识库记录回答用户问题。你可以：\n从多条记录中归纳总结\n推断记录之间的关联关系（如某人是负责人、某系统有常见问题等）\n回答简洁准确，120字内\n如果知识库中完全没有相关信息，请如实说没找到"
                user_prompt = f"问题：{query}\n\n知识库：\n{candidate_text}"

                payload = {
                    "model": ai_cfg["model"],
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.1,
                    "max_tokens": 1024
                }
                headers = {
                    "Authorization": f"Bearer {ai_cfg['key']}",
                    "Content-Type": "application/json"
                }
                resp = requests.post(ai_cfg["url"], json=payload, headers=headers, timeout=15)
                resp.raise_for_status()
                ai_answer = resp.json()["choices"][0]["message"]["content"].strip()
            except requests.Timeout:
                op_log(f"AI问答超时: URL={ai_cfg['url']}")
                ai_answer = ""
            except requests.RequestException as e:
                resp_body = ""
                if e.response is not None:
                    resp_body = e.response.text[:200]
                op_log(f"AI问答失败: {str(e)[:100]}，响应: {resp_body}")
                ai_answer = ""
            except Exception as e:
                op_log(f"AI问答异常: {str(e)}")
                ai_answer = ""

        return jsonify({"records": candidates, "answer": ai_answer, "total": len(candidates)})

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

# ===================== AI智能解析接口（新增，不修改任何老接口） =====================
@app.route('/api/ai_parse', methods=['POST'])
@login_required
def ai_parse():
    data = request.json
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"status": "error", "msg": "请输入要解析的文本"})

    # 1. 读取系统全部分类列表
    with get_db_connection() as conn:
        rows = conn.execute("SELECT name FROM category_config ORDER BY id").fetchall()
    categories = [r["name"] for r in rows]

    # 2. 构建AI提取提示词（固定提取+分类列表）
    system_prompt = f"""你是一个运维知识库信息提取助手。严格按以下规则从用户输入的杂乱文本中提取信息：

【任务】
提取4个固定字段：知识分类、创建人、标题、核心内容

【分类规则 - 重要】
必须从以下系统分类列表中选最匹配的一项，严禁自行创造新分类：
{json.dumps(categories, ensure_ascii=False)}

【字段要求】
1. 知识分类：从上方的系统分类列表中选最匹配的一项
2. 创建人：提取人名或账号；如果文本中没有明确提及任何人名，返回空字符串
3. 标题：一句话概括核心问题/主题，简洁明了，不超过50字
4. 核心内容：提取关键的技术处理过程、解决方法或详细说明，保留重要细节

【输出格式】
只返回以下纯JSON，不要任何多余文字、不要markdown标记：
{{"knowledge_category": "分类名", "creator": "人名或空字符串", "title": "标题", "content": "核心内容"}}"""

    user_prompt = f"请解析以下文本：\n{text}"

    # 3. 从数据库读取AI配置并调用
    ai_cfg = get_ai_config()
    if not ai_cfg["key"]:
        return jsonify({"status": "error", "msg": "AI功能未配置，请联系管理员在「AI配置」中设置API Key"})
    try:
        payload = {
            "model": ai_cfg["model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.1,
            "max_tokens": 1024
        }
        headers = {
            "Authorization": f"Bearer {ai_cfg['key']}",
            "Content-Type": "application/json"
        }
        resp = requests.post(ai_cfg["url"], json=payload, headers=headers, timeout=30)
        resp.raise_for_status()
        result = resp.json()
        ai_text = result["choices"][0]["message"]["content"].strip()
        ai_text = ai_text.replace("```json", "").replace("```", "").strip()
        parsed = json.loads(ai_text)
    except requests.Timeout:
        op_log("AI解析接口请求超时")
        return jsonify({"status": "error", "msg": "AI接口请求超时，请稍后重试"})
    except requests.RequestException as e:
        resp_body = ""
        if e.response is not None:
            resp_body = e.response.text[:200]
        op_log(f"AI接口调用失败: {str(e)[:100]}，响应: {resp_body}")
        return jsonify({"status": "error", "msg": f"AI接口调用失败，请检查API配置或网络后重试"})
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        op_log(f"AI返回格式异常: {str(e)}，原始返回: {ai_text if 'ai_text' in dir() else 'N/A'}")
        return jsonify({"status": "error", "msg": "AI返回格式异常，请重试"})
    except Exception as e:
        op_log(f"AI解析异常: {str(e)}")
        return jsonify({"status": "error", "msg": f"解析异常：{str(e)}"})

    # 4. 提取字段
    category = parsed.get("knowledge_category", "").strip()
    creator = parsed.get("creator", "").strip()
    title = parsed.get("title", "").strip()
    content = parsed.get("content", "").strip()

    # 5. 分类二次校验兜底
    if not category or category not in categories:
        op_log(f"AI返回分类「{category}」不在系统列表中，兜底为「默认分类」")
        category = "默认分类"

    # 6. 创建人兜底：未识别到则用当前登录账号
    if not creator:
        creator = g.user["username"]

    # 7. 标题过长自动精简
    if len(title) > 100:
        title = title[:97] + "..."

    op_log(f"AI解析成功：分类={category}，创建人={creator}，标题={title[:30]}...")
    return jsonify({
        "status": "success",
        "data": {
            "category": category,
            "submitter": creator,
            "question": title,
            "solution": content
        }
    })


@app.route('/api/stat_counts', methods=['GET'])
@login_required
def get_stat_counts():
    now = datetime.now()
    week_start = (now - timedelta(days=now.weekday())).strftime("%Y年%m月%d日")
    month_start = now.strftime("%Y年%m月") + "01日"

    with get_db_connection() as conn:
        total = conn.execute('SELECT COUNT(*) FROM operation_records WHERE recycle_status="正常"').fetchone()[0]
        weekly = conn.execute('SELECT COUNT(*) FROM operation_records WHERE recycle_status="正常" AND record_time >= ?', (week_start,)).fetchone()[0]
        monthly = conn.execute('SELECT COUNT(*) FROM operation_records WHERE recycle_status="正常" AND record_time >= ?', (month_start,)).fetchone()[0]

    return jsonify({
        "status": "success",
        "total": total,
        "weekly": weekly,
        "monthly": monthly
    })


@app.route('/api/toggle_star/<int:id>', methods=['POST'])
@login_required
def toggle_star(id):
    with get_db_connection() as conn:
        row = conn.execute("SELECT is_important FROM operation_records WHERE id=?", (id,)).fetchone()
        if not row:
            return jsonify({"status": "error", "message": "记录不存在"}), 404
        new_val = 0 if row["is_important"] else 1
        conn.execute("UPDATE operation_records SET is_important=? WHERE id=?", (new_val, id))
    return jsonify({"status": "success", "is_important": new_val})

if __name__ == '__main__':
    get_db_connection()
    init_admin()
    init_database_data()
    auto_import_excel()
    logger.info("服务启动成功")
    app.run(host="0.0.0.0", port=8901, debug=True)
