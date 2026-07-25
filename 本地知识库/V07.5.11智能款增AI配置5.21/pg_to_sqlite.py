# ===================== PostgreSQL → SQLite 数据迁移脚本 =====================
# 运行方式：
#   "C:\Program Files\Python312\python.exe" pg_to_sqlite.py
#
# 注意：该脚本需要 psycopg2-binary（已安装在 Python 3.12）

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "KnowledgeBase.db")

PG_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "user": "sa",
    "password": "123456",
    "dbname": "knowledge_base",
}

# ===================== 建表 DDL（与 db.py 一致） =====================
CREATE_TABLES_SQL = [
    """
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
    )""",
    """
    CREATE TABLE IF NOT EXISTS roles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        description TEXT DEFAULT '',
        is_system INTEGER DEFAULT 0
    )""",
    """
    CREATE TABLE IF NOT EXISTS permissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        group_name TEXT DEFAULT ''
    )""",
    """
    CREATE TABLE IF NOT EXISTS role_permissions (
        role_id INTEGER REFERENCES roles(id) ON DELETE CASCADE,
        permission_code TEXT REFERENCES permissions(code) ON DELETE CASCADE,
        PRIMARY KEY (role_id, permission_code)
    )""",
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT DEFAULT 'user',
        role_id INTEGER REFERENCES roles(id),
        status INTEGER DEFAULT 1,
        create_time TEXT,
        is_super INTEGER DEFAULT 0
    )""",
    """
    CREATE TABLE IF NOT EXISTS user_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        token TEXT NOT NULL,
        expire_time TEXT NOT NULL
    )""",
    """
    CREATE TABLE IF NOT EXISTS category_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE
    )""",
    """
    CREATE TABLE IF NOT EXISTS search_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keyword TEXT UNIQUE,
        count INTEGER DEFAULT 1,
        last_time TEXT NOT NULL
    )""",
    """
    CREATE TABLE IF NOT EXISTS attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        knowledge_id INTEGER NOT NULL,
        origin_name TEXT NOT NULL,
        save_name TEXT NOT NULL,
        file_ext TEXT,
        create_time TEXT NOT NULL
    )""",
    """
    CREATE TABLE IF NOT EXISTS sys_config (
        key TEXT PRIMARY KEY,
        value TEXT
    )""",
]

INDEX_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_records_recycle ON operation_records(recycle_status)",
    "CREATE INDEX IF NOT EXISTS idx_records_category ON operation_records(category)",
    "CREATE INDEX IF NOT EXISTS idx_records_time ON operation_records(record_time)",
    "CREATE INDEX IF NOT EXISTS idx_records_submitter ON operation_records(submitter)",
    "CREATE INDEX IF NOT EXISTS idx_attachments_knowledge ON attachments(knowledge_id)",
]

# ===================== 表插入顺序（按外键依赖排序） =====================
TABLES_IN_ORDER = [
    "permissions",
    "roles",
    "role_permissions",
    "users",
    "user_tokens",
    "category_config",
    "operation_records",
    "search_history",
    "attachments",
    "sys_config",
]


def get_pg_columns(cur, table):
    """获取 PostgreSQL 表的列名列表"""
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
        (table,),
    )
    return [r[0] for r in cur.fetchall()]


def extract_pg_data(pg_conn, table):
    """从 PostgreSQL 读取全部数据"""
    cur = pg_conn.cursor()
    # 查询表的列信息，判断是否有 id 列
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
        (table,),
    )
    cols = [r[0] for r in cur.fetchall()]
    has_id = "id" in cols
    order_clause = " ORDER BY id" if has_id else ""
    cur.execute(f'SELECT * FROM "{table}"{order_clause}')
    rows = cur.fetchall()
    cur.close()
    return cols, rows


def migrate_table(pg_conn, sqlite_conn, table, progress_prefix=""):
    """迁移单个表"""
    cols, rows = extract_pg_data(pg_conn, table)
    if not rows:
        print(f"  {progress_prefix}{table}: 0 条，跳过")
        return

    # 拼 INSERT
    placeholders = ",".join("?" for _ in cols)
    col_names = ",".join(cols)
    insert_sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"

    sqlite_cur = sqlite_conn.cursor()
    count = 0
    batch_size = 100
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        sqlite_cur.executemany(insert_sql, batch)
        count += len(batch)
        print(f"  {progress_prefix}{table}: {count}/{len(rows)}", end="\r")
    sqlite_conn.commit()
    sqlite_cur.close()
    print(f"  {progress_prefix}{table}: {count} 条 ✓")


def main():
    print("=" * 60)
    print("  PostgreSQL → SQLite 数据迁移")
    print("=" * 60)
    print()

    # 确认
    force = "--force" in sys.argv
    if os.path.exists(DB_FILE):
        if force:
            print(f"  ⚠ SQLite 文件已存在，--force 指定，直接覆盖")
            os.remove(DB_FILE)
        else:
            print(f"⚠  SQLite 数据库已存在：{DB_FILE}")
            confirm = input("  覆盖它？(输入 YES 确认): ").strip()
            if confirm != "YES":
                print("  已取消")
                return
            os.remove(DB_FILE)
        print("  已删除旧文件")
    print()

    # 1. 连接 PostgreSQL
    print("[1/4] 连接 PostgreSQL...")
    try:
        pg_conn = psycopg2.connect(**PG_CONFIG)
        print(f"  ✓ PostgreSQL 已连接 (localhost:5432/knowledge_base)")
    except Exception as e:
        print(f"  ✗ 连接失败: {e}")
        return
    print()

    # 2. 创建 SQLite 数据库
    print("[2/4] 创建 SQLite 数据库...")
    sqlite_conn = sqlite3.connect(DB_FILE)
    sqlite_conn.execute("PRAGMA foreign_keys=OFF")  # 临时关闭外键，方便插入
    sqlite_cur = sqlite_conn.cursor()
    for ddl in CREATE_TABLES_SQL:
        sqlite_cur.execute(ddl.strip())
    for idx_sql in INDEX_SQL:
        try:
            sqlite_cur.execute(idx_sql.strip())
        except Exception:
            pass
    sqlite_conn.commit()
    print(f"  ✓ SQLite 表已创建 → {DB_FILE}")
    print()

    # 3. 迁移数据
    print("[3/4] 迁移数据...")
    for table in TABLES_IN_ORDER:
        migrate_table(pg_conn, sqlite_conn, table)

    # 4. 验证
    print()
    print("[4/4] 验证...")
    sqlite_cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables_in_sqlite = {r[0] for r in sqlite_cur.fetchall()}
    pg_cur = pg_conn.cursor()
    pg_cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name")
    tables_in_pg = {r[0] for r in pg_cur.fetchall()}
    pg_cur.close()

    # 行数比对
    all_ok = True
    for table in sorted(tables_in_sqlite & tables_in_pg):
        sqlite_cur.execute(f"SELECT COUNT(*) FROM {table}")
        sqlite_cnt = sqlite_cur.fetchone()[0]
        pg_cur2 = pg_conn.cursor()
        pg_cur2.execute(f'SELECT COUNT(*) FROM "{table}"')
        pg_cnt = pg_cur2.fetchone()[0]
        pg_cur2.close()
        status = "✓" if sqlite_cnt == pg_cnt else "✗"
        if sqlite_cnt != pg_cnt:
            all_ok = False
        print(f"  {status} {table}: SQLite={sqlite_cnt}  PostgreSQL={pg_cnt}")

    sqlite_conn.execute("PRAGMA foreign_keys=ON")  # 重新启用外键
    sqlite_cur.close()

    # 清理
    pg_conn.close()

    print()
    if all_ok:
        print("=" * 60)
        print("  迁移完成！所有表数据一致 ✓")
        print(f"  数据库文件: {DB_FILE}")
        print("=" * 60)
    else:
        print("=" * 60)
        print("  迁移完成，但部分表数据不一致！请检查上方 ✗ 标记")
        print("=" * 60)


if __name__ == "__main__":
    import sqlite3
    import psycopg2

    main()
