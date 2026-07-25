# ===================== 数据库层 =====================
import os
import sqlite3
import glob
import shutil
import hashlib
import pandas as pd
from datetime import datetime

# ===================== 路径配置 =====================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.path.join(BASE_DIR, "KnowledgeBase.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "Backup")
LOG_FILE = os.path.join(BASE_DIR, "server.log")
MAX_BACKUP_NUM = 10

# ===================== 附件上传配置 =====================
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'xls', 'xlsx', 'html', 'htm'}

# ===================== AI配置（仅数据库存储，无硬编码默认） =====================

# ===================== 日志 =====================
import logging
from logging.handlers import RotatingFileHandler

def init_logger():
    formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')
    handler = RotatingFileHandler(LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=3, encoding='utf-8')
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

    conn.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT DEFAULT 'user',
        status INTEGER DEFAULT 1,
        create_time TEXT
    )''')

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

    conn.execute('''
    CREATE TABLE IF NOT EXISTS sys_config (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')

    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_recycle ON operation_records(recycle_status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_category ON operation_records(category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_time ON operation_records(record_time)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_records_submitter ON operation_records(submitter)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_knowledge ON attachments(knowledge_id)")
    conn.commit()
    return conn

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
    """从操作记录中同步分类到 category_config，不存在的自动添加"""
    try:
        with get_db_connection() as conn:
            rows = conn.execute('SELECT DISTINCT category FROM operation_records WHERE category != ""').fetchall()
            for row in rows:
                cate = row["category"].strip()
                if cate:
                    exist = conn.execute("SELECT COUNT(*) FROM category_config WHERE name=?", (cate,)).fetchone()[0]
                    if exist == 0:
                        max_id = conn.execute("SELECT MAX(id) FROM category_config").fetchone()[0] or 0
                        conn.execute("INSERT INTO category_config (id, name) VALUES (?, ?)", (max_id + 1, cate))
            # 始终确保"默认分类"存在
            exist_def = conn.execute("SELECT COUNT(*) FROM category_config WHERE name='默认分类'").fetchone()[0]
            if exist_def == 0:
                max_id = conn.execute("SELECT MAX(id) FROM category_config").fetchone()[0] or 0
                conn.execute("INSERT INTO category_config (id, name) VALUES (?, ?)", (max_id + 1, "默认分类"))
            conn.commit()
    except Exception as e:
        logger.error(f"同步分类失败: {e}")

# ===================== AI配置读取 =====================
def get_ai_config():
    """从数据库读取AI配置，返回dict"""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT key, value FROM sys_config").fetchall()
    cfg = {r["key"]: r["value"] for r in rows}
    return {
        "url": cfg.get("ai_api_url", ""),
        "key": cfg.get("ai_api_key", ""),
        "model": cfg.get("ai_model", "")
    }

# ===================== 初始化数据 =====================
def init_database_data():
    """初始化默认数据（从知识库记录中提取分类，同步到 category_config）"""
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) FROM category_config').fetchone()[0] == 0:
            # 先从记录中同步分类
            sync_all_categories()
            # 如果记录里也没有分类，才插入默认分类兜底
            if conn.execute('SELECT COUNT(*) FROM category_config').fetchone()[0] == 0:
                conn.execute("INSERT INTO category_config (id, name) VALUES (1, ?)", ("默认分类",))
        conn.commit()

# ===================== Excel自动导入 =====================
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
