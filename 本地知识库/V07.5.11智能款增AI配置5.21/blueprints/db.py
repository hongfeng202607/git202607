# ===================== 数据库层 (SQLite) =====================
import os
import re
import glob
import shutil
import hashlib
import sqlite3
import pandas as pd
from datetime import datetime

# ===================== 数据库连接配置 =====================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.path.join(BASE_DIR, "KnowledgeBase.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "Backup")
LOG_FILE = os.path.join(BASE_DIR, "server.log")
MAX_BACKUP_NUM = 10

# ===================== 附件上传配置 =====================
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'xls', 'xlsx', 'html', 'htm'}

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

# ===================== SQL 语法适配 =====================
_ADAPT_SQL_RE = re.compile(r'%s')

def _adapt_sql(sql):
    """将 psycopg2 风格 %s 占位符转为 sqlite3 的 ? 占位符，
    将 UPSERT 中的 EXCLUDED 转为 excluded（SQLite 要求小写），
    给裸 COUNT(*) 加 AS count 别名（sqlite3.Row 的列名是 COUNT(*) 而非 count）"""
    sql = _ADAPT_SQL_RE.sub('?', sql)
    sql = sql.replace('EXCLUDED.', 'excluded.')
    # 给裸 COUNT(*) 加 AS count 别名（但跳过已有 AS 别名的）
    # 注意：\b 在 ) 后面不匹配空格（因为 ) 和空格都是 non-word），
    # 所以用 (?=\s|$) 代替 \b 做右边界
    sql = re.sub(r'\bCOUNT\(\*\)(?!\s+AS\b)(?=\s|$)', 'COUNT(*) AS count', sql, flags=re.IGNORECASE)
    return sql

# ===================== 数据库连接封装 =====================
class DBConnection:
    """封装 sqlite3 连接，兼容旧 psycopg2 的 execute() 调用风格"""

    def __init__(self):
        self.conn = sqlite3.connect(DB_FILE)
        self.conn.row_factory = sqlite3.Row  # 支持 row["column"] 访问
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._ensure_tables()

    def _ensure_tables(self):
        cur = self.conn.cursor()
        cur.execute('''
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
            is_important INTEGER DEFAULT 0,
            proposer TEXT DEFAULT ''
        )''')
        # 兼容旧表：添加 proposer 列（如果不存在）
        cols = {r[1] for r in cur.execute("PRAGMA table_info(operation_records)").fetchall()}
        if 'proposer' not in cols:
            try:
                cur.execute("ALTER TABLE operation_records ADD COLUMN proposer TEXT DEFAULT ''")
            except Exception:
                self.conn.rollback()
                cur = self.conn.cursor()
        # ===================== RBAC 权限表 =====================
        cur.execute('''
        CREATE TABLE IF NOT EXISTS roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            description TEXT DEFAULT '',
            is_system INTEGER DEFAULT 0
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS permissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            group_name TEXT DEFAULT ''
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS role_permissions (
            role_id INTEGER REFERENCES roles(id) ON DELETE CASCADE,
            permission_code TEXT REFERENCES permissions(code) ON DELETE CASCADE,
            PRIMARY KEY (role_id, permission_code)
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            role_id INTEGER REFERENCES roles(id),
            status INTEGER DEFAULT 1,
            create_time TEXT,
            is_super INTEGER DEFAULT 0
        )''')
        # 兼容旧表：添加 role_id 和 is_super 列
        cols = {r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
        if 'role_id' not in cols:
            try:
                cur.execute("ALTER TABLE users ADD COLUMN role_id INTEGER REFERENCES roles(id)")
            except Exception:
                self.conn.rollback()
                cur = self.conn.cursor()
        if 'is_super' not in cols:
            try:
                cur.execute("ALTER TABLE users ADD COLUMN is_super INTEGER DEFAULT 0")
            except Exception:
                self.conn.rollback()
                cur = self.conn.cursor()
        cur.execute('''
        CREATE TABLE IF NOT EXISTS user_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            token TEXT NOT NULL,
            expire_time TEXT NOT NULL
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS category_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS search_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            keyword TEXT UNIQUE,
            count INTEGER DEFAULT 1,
            last_time TEXT NOT NULL
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            knowledge_id INTEGER NOT NULL,
            origin_name TEXT NOT NULL,
            save_name TEXT NOT NULL,
            file_ext TEXT,
            create_time TEXT NOT NULL
        )''')
        cur.execute('''
        CREATE TABLE IF NOT EXISTS sys_config (
            key TEXT PRIMARY KEY,
            value TEXT
        )''')
        # ===================== 数据权限表 =====================
        cur.execute('''
        CREATE TABLE IF NOT EXISTS user_data_permissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            granted_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            granted_username TEXT,
            UNIQUE (user_id, granted_user_id),
            UNIQUE (user_id, granted_username)
        )''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_udp_user ON user_data_permissions(user_id)")
        # 迁移：添加 granted_username 列（兼容旧表）
        try:
            cols = [row[1] for row in cur.execute("PRAGMA table_info(user_data_permissions)").fetchall()]
            if "granted_username" not in cols:
                cur.execute("ALTER TABLE user_data_permissions ADD COLUMN granted_username TEXT")
        except Exception:
            pass
        cur.execute("CREATE INDEX IF NOT EXISTS idx_records_recycle ON operation_records(recycle_status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_records_category ON operation_records(category)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_records_time ON operation_records(record_time)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_records_submitter ON operation_records(submitter)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_attachments_knowledge ON attachments(knowledge_id)")
        self.conn.commit()
        cur.close()

    def execute(self, query, params=None):
        """返回 sqlite3.Row 游标，支持 .fetchall() .fetchone() 等"""
        cur = self.conn.cursor()
        sql = _adapt_sql(query)
        cur.execute(sql, params or ())
        return cur

    def execute_with_returning(self, query, params=None):
        """执行 INSERT ... RETURNING 并返回新行的 id"""
        cur = self.conn.cursor()
        sql = _adapt_sql(query)
        cur.execute(sql, params or ())
        row = cur.fetchone()
        self.conn.commit()
        cur.close()
        return row["id"] if row else None

    def commit(self):
        self.conn.commit()

    def close(self):
        if self.conn:
            self.conn.close()

    def rollback(self):
        self.conn.rollback()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            try:
                self.conn.commit()
            except:
                pass
        else:
            try:
                self.conn.rollback()
            except:
                pass
        self.close()


def get_db_connection():
    return DBConnection()


# ===================== RBAC 初始化 =====================
PERMISSIONS_DATA = [
    # (code, name, group_name)
    ("knowledge.view", "查看知识", "知识管理"),
    ("knowledge.add", "新增知识", "知识管理"),
    ("knowledge.edit", "编辑知识", "知识管理"),
    ("knowledge.delete", "删除知识（移入回收站）", "知识管理"),
    ("knowledge.permanent_del", "永久删除", "知识管理"),
    ("recycle.view", "查看回收站", "回收站"),
    ("recycle.restore", "恢复回收站记录", "回收站"),
    ("attachment.upload", "上传附件", "附件管理"),
    ("attachment.delete", "删除附件", "附件管理"),
    ("category.manage", "管理分类", "分类管理"),
    ("user.manage", "管理用户账号", "用户管理"),
    ("settings.dedup", "查重设置", "系统设置"),
    ("settings.data_perm", "数据权限管理", "系统设置"),
    ("ai.manage", "管理AI接口配置", "AI功能"),
    ("ai.use", "使用AI功能", "AI功能"),
]

ROLES_DATA = [
    # (name, description, is_system, permission_codes)
    ("admin", "普通管理员，可管理知识库和用户", 1, [
        p[0] for p in PERMISSIONS_DATA if p[0] not in ("ai.manage",)
    ]),
    ("editor", "编辑员，可管理知识记录", 1, [
        "knowledge.view", "knowledge.add", "knowledge.edit",
        "recycle.view", "recycle.restore",
        "attachment.upload", "attachment.delete",
        "ai.use",
    ]),
    ("user", "普通用户，仅查看和使用AI", 1, [
        "knowledge.view",
        "ai.use",
    ]),
]

def init_rbac():
    """初始化 RBAC：权限 + 系统角色 + 迁移旧用户"""
    with get_db_connection() as conn:
        # 1. 插入权限
        for code, name, group_name in PERMISSIONS_DATA:
            conn.execute(
                "INSERT INTO permissions (code, name, group_name) VALUES (?, ?, ?) ON CONFLICT (code) DO NOTHING",
                (code, name, group_name)
            )
        # 2. 插入系统角色
        for name, desc, is_sys, perms in ROLES_DATA:
            existing = conn.execute("SELECT id FROM roles WHERE name=?", (name,)).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO roles (name, description, is_system) VALUES (?, ?, ?)",
                    (name, desc, is_sys)
                )
                conn.commit()
                rid = conn.execute("SELECT id FROM roles WHERE name=?", (name,)).fetchone()["id"]
            else:
                rid = existing["id"]
                conn.execute("UPDATE roles SET description=?, is_system=? WHERE id=?", (desc, is_sys, rid))
            # 重新绑定权限（全量替换）
            conn.execute("DELETE FROM role_permissions WHERE role_id=?", (rid,))
            for pc in perms:
                conn.execute(
                    "INSERT INTO role_permissions (role_id, permission_code) VALUES (?, ?) ON CONFLICT DO NOTHING",
                    (rid, pc)
                )
        conn.commit()

        # 3. 迁移旧用户：role TEXT → role_id
        role_map = {}
        for r in conn.execute("SELECT id, name FROM roles").fetchall():
            role_map[r["name"]] = r["id"]
        users_to_migrate = conn.execute(
            "SELECT id, role FROM users WHERE role_id IS NULL"
        ).fetchall()
        for u in users_to_migrate:
            target_id = role_map.get(u["role"])
            if target_id:
                conn.execute("UPDATE users SET role_id=? WHERE id=?", (target_id, u["id"]))
        if users_to_migrate:
            conn.commit()
            op_log(f"RBAC：已迁移 {len(users_to_migrate)} 个旧用户到新角色体系")

# ===================== 自动初始化超级管理员 =====================
def init_sadmin():
    """初始化超级管理员 sadmin（is_super=1）"""
    conn = get_db_connection()
    super_user = conn.execute("SELECT * FROM users WHERE is_super=1").fetchone()
    if not super_user:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO users (username,password,role,role_id,status,is_super,create_time) VALUES (?,?,?,?,?,?,?)",
            ("sadmin", hash_pwd("123456"), "sadmin", None, 1, 1, now)
        )
        conn.commit()
        op_log("超级管理员 sadmin 已初始化（密码 123456）")
    # 清理旧"admin"用户（如果存在的话）
    old_admin = conn.execute("SELECT * FROM users WHERE username='admin' AND is_super=0").fetchone()
    if old_admin:
        conn.execute("DELETE FROM user_tokens WHERE username='admin'")
        conn.execute("DELETE FROM users WHERE username='admin'")
        conn.commit()
        op_log("已清理旧的 admin 账号")
    conn.close()

# ===================== 自动备份 =====================
def clear_old_backups():
    if not os.path.exists(BACKUP_DIR):
        return
    backup_files = glob.glob(os.path.join(BACKUP_DIR, "自动备份_*.db"))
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
    """SQLite：先 checkpoint 确保 WAL 数据写入主文件，再拷贝文件做备份"""
    try:
        if not os.path.exists(BACKUP_DIR):
            os.makedirs(BACKUP_DIR)
        if not os.path.exists(DB_FILE):
            return
        # 先 checkpoint 确保 WAL 数据刷入主文件
        try:
            tmp_conn = sqlite3.connect(DB_FILE)
            tmp_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            tmp_conn.close()
        except Exception:
            pass
        time_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = os.path.join(BACKUP_DIR, f"自动备份_{time_str}.db")
        shutil.copy2(DB_FILE, backup_file)
        clear_old_backups()
        op_log(f"数据库备份成功 → 自动备份_{time_str}.db")
    except Exception as e:
        op_log(f"数据库备份失败：{str(e)}")

def sync_all_categories():
    """从操作记录中同步分类到 category_config，不存在的自动添加"""
    try:
        with get_db_connection() as conn:
            rows = conn.execute('SELECT DISTINCT category FROM operation_records WHERE category != ?', ("",)).fetchall()
            for row in rows:
                cate = row["category"].strip()
                if cate:
                    conn.execute(
                        "INSERT INTO category_config (name) VALUES (?) ON CONFLICT (name) DO NOTHING",
                        (cate,)
                    )
            # 始终确保"默认分类"存在
            conn.execute(
                "INSERT INTO category_config (name) VALUES (?) ON CONFLICT (name) DO NOTHING",
                ("默认分类",)
            )
            conn.commit()
    except Exception as e:
        logger.error(f"同步分类失败: {e}")

# ==================== AI配置读取 =====================
_ai_config_cache = None
_ai_config_cache_time = 0
_AI_CONFIG_CACHE_TTL = 30  # 缓存30秒

def get_ai_config():
    """从数据库读取AI配置，返回dict（带30秒内存缓存）"""
    global _ai_config_cache, _ai_config_cache_time
    now = datetime.now().timestamp()
    if _ai_config_cache is not None and (now - _ai_config_cache_time) < _AI_CONFIG_CACHE_TTL:
        return _ai_config_cache
    with get_db_connection() as conn:
        rows = conn.execute("SELECT key, value FROM sys_config").fetchall()
    cfg = {r["key"]: r["value"] for r in rows}
    result = {
        "url": cfg.get("ai_api_url", ""),
        "key": cfg.get("ai_api_key", ""),
        "model": cfg.get("ai_model", "")
    }
    _ai_config_cache = result
    _ai_config_cache_time = now
    return result

def clear_ai_config_cache():
    """清除AI配置内存缓存（保存配置后调用）"""
    global _ai_config_cache, _ai_config_cache_time
    _ai_config_cache = None
    _ai_config_cache_time = 0

# ===================== 初始化数据 =====================
def init_database_data():
    """初始化默认数据（从知识库记录中提取分类，同步到 category_config）"""
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) AS cnt FROM category_config').fetchone()["cnt"] == 0:
            sync_all_categories()
            if conn.execute('SELECT COUNT(*) AS cnt FROM category_config').fetchone()["cnt"] == 0:
                conn.execute("INSERT INTO category_config (name) VALUES (?)", ("默认分类",))
        conn.commit()

# ===================== Excel自动导入 =====================
def auto_import_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    with get_db_connection() as conn:
        if conn.execute('SELECT COUNT(*) AS cnt FROM operation_records').fetchone()["cnt"] > 0:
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
            (category, submitter, question, solution, remark, record_time, recycle_status, proposer)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                str(row.get("分类", "默认分类")).strip(),
                str(row.get("提交人", "")).strip(),
                str(row.get("问题描述", "")).strip(),
                str(row.get("处理方法", "")).strip(),
                str(row.get("备注", "")).strip(),
                pd.to_datetime(row.get("记录时间")).strftime("%Y年%m月%d日 %H时%M分%S秒") if pd.notna(row.get("记录时间")) else datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒"),
                "正常",
                str(row.get("提出人", "")).strip()
            ))
        conn.commit()
    sync_all_categories()
    op_log("执行Excel自动导入完成")

# ===================== 数据权限辅助函数 =====================
def is_data_permission_enabled(conn=None):
    """从 sys_config 读取 data_permission_enabled，返回 bool。可传入已有连接避免嵌套。"""
    own_conn = conn is None
    if own_conn:
        conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT value FROM sys_config WHERE key='data_permission_enabled'"
        ).fetchone()
        return row is not None and row["value"] == "1"
    finally:
        if own_conn:
            conn.close()


def get_visible_submitters(conn, user_id):
    """返回当前用户可查看的 submitter 用户名列表（含自己 + 被授权的用户 + 其他创建人）"""
    user = conn.execute("SELECT username FROM users WHERE id=%s", (user_id,)).fetchone()
    if not user:
        return []
    result = [user["username"]]
    # 被授权的用户（通过 user_id 关联）
    grants = conn.execute(
        "SELECT u.username FROM user_data_permissions udp "
        "JOIN users u ON u.id = udp.granted_user_id "
        "WHERE udp.user_id=%s AND udp.granted_user_id IS NOT NULL",
        (user_id,)
    ).fetchall()
    for g in grants:
        if g["username"] not in result:
            result.append(g["username"])
    # 被授权的"其他"创建人（通过 username 关联）
    extra = conn.execute(
        "SELECT granted_username FROM user_data_permissions "
        "WHERE user_id=%s AND granted_username IS NOT NULL",
        (user_id,)
    ).fetchall()
    for e in extra:
        if e["granted_username"] not in result:
            result.append(e["granted_username"])
    return result


def build_data_perm_where(conn, username, base_where, params):
    """
    如果数据权限开启，追加 submitter IN (...) 条件。
    admin 角色或 is_super=1 的用户豁免（始终看全部）。
    返回 (where_str, params_list)。
    """
    if not is_data_permission_enabled(conn):
        return base_where, params

    # 查当前用户的角色信息，admin/super 豁免
    user = conn.execute(
        "SELECT id, role, role_id, is_super FROM users WHERE username=%s",
        (username,)
    ).fetchone()
    if not user:
        return base_where + " AND 1=0", params
    user = dict(user)

    # admin 角色（role_id 对应 roles.name='admin'）或 is_super=1 豁免
    if user.get("is_super") == 1 or user.get("username") == "admin":
        return base_where, params
    if user.get("role_id"):
        role = conn.execute("SELECT name FROM roles WHERE id=%s", (user["role_id"],)).fetchone()
        if role and role["name"] == "admin":
            return base_where, params

    # 普通用户：只看自己 + 被授权的创建人
    visible = get_visible_submitters(conn, user["id"])
    if visible:
        placeholders = ",".join(["%s"] * len(visible))
        return base_where + f" AND submitter IN ({placeholders})", params + list(visible)
    return base_where + " AND 1=0", params
