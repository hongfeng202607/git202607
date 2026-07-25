from flask import Flask, request, jsonify
import pandas as pd
import os
import shutil
from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import sqlite3
from contextlib import closing

app = Flask(__name__)

# ===================== 核心路径配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(BASE_DIR, "运维记录.db")
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "备份记录")
LOG_FILE = os.path.join(BASE_DIR, "operation.log")
# ========================================================

# ===================== 日志配置 =====================
def init_logger():
    formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s',
                                  datefmt='%Y-%m-%d %H:%M:%S')
    handler = RotatingFileHandler(LOG_FILE, maxBytes=10*1024*1024,
                                  backupCount=3, encoding='utf-8')
    handler.setFormatter(formatter)

    logger = logging.getLogger('operation_log')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return logger

logger = init_logger()

# ===================== 数据库核心操作 =====================
def get_db_connection():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_database():
    with closing(get_db_connection()) as conn:
        with conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS operation_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    question TEXT NOT NULL,
                    solution TEXT NOT NULL,
                    remark TEXT,
                    record_time TEXT NOT NULL,
                    recycle_status TEXT DEFAULT '正常'
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS user_config (
                    username TEXT PRIMARY KEY,
                    password TEXT NOT NULL
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS category_config (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    keyword TEXT UNIQUE,
                    count INTEGER DEFAULT 1,
                    last_time TEXT NOT NULL
                )
            ''')
    logger.info("数据库 | 表结构初始化完成")

def sync_all_categories():
    try:
        with closing(get_db_connection()) as conn:
            with conn:
                rows = conn.execute('SELECT DISTINCT category FROM operation_records WHERE category != ""').fetchall()
                cate_list = [row["category"].strip() for row in rows if row["category"].strip()]

                for cate in cate_list:
                    conn.execute('INSERT OR IGNORE INTO category_config (name) VALUES (?)', (cate,))
        logger.info(f"分类同步 | 成功同步 {len(cate_list)} 个分类")
    except Exception as e:
        logger.error(f"分类同步 | 失败：{str(e)}")

def migrate_from_excel():
    if not os.path.exists(EXCEL_FILE):
        logger.info("数据迁移 | 无Excel文件，跳过迁移")
        return

    with closing(get_db_connection()) as conn:
        count = conn.execute('SELECT COUNT(*) FROM operation_records').fetchone()[0]
        if count > 0:
            logger.info("数据迁移 | 数据库已有数据，跳过迁移")
            return

    df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    if df.empty:
        logger.info("数据迁移 | Excel无数据，跳过迁移")
        return

    with closing(get_db_connection()) as conn:
        with conn:
            for _, row in df.iterrows():
                recycle_status = row.get("回收站状态", "正常")
                conn.execute('''
                    INSERT INTO operation_records
                    (category, question, solution, remark, record_time, recycle_status)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (
                    row.get("分类", "未分类"),
                    row.get("问题描述", ""),
                    row.get("处理方法", ""),
                    row.get("备注", ""),
                    row.get("记录时间", ""),
                    recycle_status
                ))

            user_count = conn.execute('SELECT COUNT(*) FROM user_config').fetchone()[0]
            if user_count == 0:
                conn.execute('INSERT INTO user_config (username, password) VALUES (?, ?)', ("admin", "123456"))

    sync_all_categories()
    logger.info(f"数据迁移 | 成功从Excel迁移 {len(df)} 条记录")

# ===================== 备份 =====================
def backup_database():
    if not os.path.exists(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)
    t = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = os.path.join(BACKUP_DIR, f"运维记录_数据库备份_{t}.db")
    shutil.copyfile(DB_FILE, bak_path)
    logger.info(f"数据库备份 | 生成备份文件：{bak_path}")
    clean_old_backups(keep_count=10)

def clean_old_backups(keep_count=10):
    if not os.path.exists(BACKUP_DIR):
        return
    backup_files = [f for f in os.listdir(BACKUP_DIR) if f.startswith("运维记录_")]
    backup_files = [os.path.join(BACKUP_DIR, f) for f in backup_files]
    backup_files.sort(key=lambda x: os.path.getmtime(x))

    if len(backup_files) > keep_count:
        for old_file in backup_files[:-keep_count]:
            try:
                os.remove(old_file)
                logger.info(f"备份清理 | 已删除：{old_file}")
            except Exception as e:
                logger.error(f"备份清理 | 失败：{str(e)}")

# ===================== 用户 =====================
def init_user_config():
    with closing(get_db_connection()) as conn:
        with conn:
            count = conn.execute('SELECT COUNT(*) FROM user_config').fetchone()[0]
            if count == 0:
                conn.execute('INSERT INTO user_config (username, password) VALUES (?, ?)', ("admin", "123456"))
                logger.info("初始化 | 默认账号 admin/123456")

def get_user_config():
    try:
        with closing(get_db_connection()) as conn:
            row = conn.execute('SELECT * FROM user_config WHERE username = ?', ("admin",)).fetchone()
            if row:
                return {"username": row["username"], "password": row["password"]}
            else:
                return {"username": "admin", "password": "123456"}
    except Exception as e:
        logger.error(f"读取用户配置 | 失败：{str(e)}")
        return {"username": "admin", "password": "123456"}

def reset_password(new_pwd):
    try:
        new_pwd = new_pwd.strip()
        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('UPDATE user_config SET password = ? WHERE username = ?', (new_pwd, "admin"))
        logger.info(f"密码重置 | 成功")
        return True
    except Exception as e:
        logger.error(f"密码重置 | 失败：{str(e)}")
        return False

# ===================== 分类 =====================
def init_category_config():
    with closing(get_db_connection()) as conn:
        with conn:
            count = conn.execute('SELECT COUNT(*) FROM category_config').fetchone()[0]
            if count == 0:
                default_cates = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
                for cate in default_cates:
                    conn.execute('INSERT INTO category_config (name) VALUES (?)', (cate,))
                logger.info("初始化 | 默认分类已创建")

def get_categories():
    sync_all_categories()
    try:
        with closing(get_db_connection()) as conn:
            rows = conn.execute('SELECT name FROM category_config ORDER BY id').fetchall()
            return [row["name"] for row in rows]
    except Exception as e:
        logger.error(f"读取分类 | 失败：{str(e)}")
        return ["未分类"]

def save_categories(cate_list):
    try:
        cate_list = [item.strip() for item in cate_list if item.strip()]
        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('DELETE FROM category_config')
                for cate in cate_list:
                    conn.execute('INSERT INTO category_config (name) VALUES (?)', (cate,))
        logger.info(f"分类管理 | 保存成功：{cate_list}")
        return True
    except Exception as e:
        logger.error(f"分类管理 | 失败：{str(e)}")
        return False

# ===================== 路由 =====================
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

@app.route('/login', methods=['POST'])
def api_login():
    try:
        data = request.json
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()
        reset_flag = data.get("reset_flag", False)

        user_config = get_user_config()
        if username != user_config["username"]:
            return jsonify({"status": "error", "msg": "账号错误"})
        if password != user_config["password"]:
            return jsonify({"status": "error", "msg": "密码错误"})

        if reset_flag:
            return jsonify({"status": "reset", "msg": "验证通过，可重置密码"})
        else:
            return jsonify({"status": "success", "msg": "登录成功"})
    except Exception as e:
        return jsonify({"status": "error", "msg": "登录异常"}), 500

@app.route('/reset_pwd', methods=['POST'])
def api_reset_pwd():
    try:
        data = request.json
        new_pwd = data.get("new_pwd", "").strip()
        confirm_pwd = data.get("confirm_pwd", "").strip()

        if not new_pwd or len(new_pwd) < 6:
            return jsonify({"status": "error", "msg": "密码长度≥6"})
        if new_pwd != confirm_pwd:
            return jsonify({"status": "error", "msg": "两次密码不一致"})

        if reset_password(new_pwd):
            return jsonify({"status": "success", "msg": "密码重置成功"})
        else:
            return jsonify({"status": "error", "msg": "重置失败"})
    except Exception as e:
        return jsonify({"status": "error", "msg": "重置异常"}), 500

@app.route('/get_cate', methods=['POST'])
def api_get_cate():
    return jsonify(get_categories())

@app.route('/save_cate', methods=['POST'])
def api_save_cate():
    try:
        cate_list = request.json.get("list", [])
        save_categories(cate_list)
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "msg": str(e)}), 500

@app.route('/search', methods=['POST'])
def search():
    try:
        data = request.json
        keyword = data.get("keyword", "").strip()
        cate = data.get("cate", "全部")

        with closing(get_db_connection()) as conn:
            query = '''
                SELECT * FROM operation_records
                WHERE recycle_status = '正常'
            '''
            params = []

            if cate != "全部":
                query += " AND category = ?"
                params.append(cate)

            if keyword:
                if keyword.isdigit():
                    query += " AND id = ?"
                    params.append(int(keyword))
                else:
                    like_key = f"%{keyword}%"
                    query += " AND (question LIKE ? OR solution LIKE ? OR remark LIKE ?)"
                    params.extend([like_key, like_key, like_key])

            query += " ORDER BY id DESC"
            rows = conn.execute(query, params).fetchall()
            return jsonify([dict(row) for row in rows])
    except Exception as e:
        return jsonify([]), 500

@app.route('/clear_search', methods=['POST'])
def clear_search():
    try:
        with closing(get_db_connection()) as conn:
            rows = conn.execute('''
                SELECT * FROM operation_records WHERE recycle_status="正常" ORDER BY id DESC
            ''').fetchall()
            return jsonify([dict(row) for row in rows])
    except:
        return jsonify([])

@app.route('/add', methods=['POST'])
def add():
    try:
        backup_database()
        data = request.json
        cate = data.get("cate","").strip()
        question = data.get("question","").strip()
        solution = data.get("solution","").strip()
        remark = data.get("remark","").strip()
        if not question or not solution:
            return jsonify({"status":"error","msg":"必填项不能为空"})
        now_time = datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")
        with closing(get_db_connection()) as conn:
            with conn:
                cursor = conn.execute('''
                    INSERT INTO operation_records (category,question,solution,remark,record_time)
                    VALUES (?,?,?,?,?)
                ''',(cate,question,solution,remark,now_time))
                new_id = cursor.lastrowid
                conn.execute('INSERT OR IGNORE INTO category_config (name) VALUES (?)',(cate,))
        sync_all_categories()
        return jsonify({"status":"success","msg":f"保存成功 ID:{new_id}"})
    except:
        return jsonify({"status":"error","msg":"保存失败"}),500

@app.route('/del', methods=['POST'])
def delete():
    try:
        backup_database()
        del_id = request.json.get("id")  # 这行本来就有

        # ====================== 在这里加日志 ======================
        logger.info(f"操作日志 | 记录移入回收站 | ID：{del_id}")
        # ==========================================================

        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('UPDATE operation_records SET recycle_status="回收站" WHERE id=?',(del_id,))
        return jsonify({"status":"success","msg":"移入回收站成功"})
    except:
        return jsonify({"status":"error","msg":"操作失败"}),500

@app.route('/edit', methods=['POST'])
def edit():
    try:
        backup_database()
        data = request.json
        edit_id = data.get("id")        # 这行本来就有
        cate = data.get("cate","")      # 这行本来就有

        # ====================== 在这里加日志 ======================
        logger.info(f"操作日志 | 编辑记录 | ID：{edit_id} | 分类：{cate}")
        # ==========================================================

        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('''
                    UPDATE operation_records SET category=?,question=?,solution=?,remark=? WHERE id=?
                ''',(cate,question,solution,remark,edit_id))
        return jsonify({"status":"success","msg":"修改成功"})
    except:
        return jsonify({"status":"error","msg":"修改失败"}),500

@app.route('/get_recycle', methods=['POST'])
def get_recycle():
    try:
        with closing(get_db_connection()) as conn:
            rows = conn.execute('SELECT * FROM operation_records WHERE recycle_status="回收站" ORDER BY id DESC').fetchall()
            return jsonify([dict(row) for row in rows])
    except:
        return jsonify([])

@app.route('/restore_recycle', methods=['POST'])
def restore_recycle():
    try:
        backup_database()
        rid = request.json.get("id")
        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('UPDATE operation_records SET recycle_status="正常" WHERE id=?',(rid,))
        return jsonify({"status":"success","msg":"恢复成功"})
    except:
        return jsonify({"status":"error","msg":"恢复失败"}),500

@app.route('/delete_permanent', methods=['POST'])
def delete_permanent():
    try:
        backup_database()
        did = request.json.get("id")
        with closing(get_db_connection()) as conn:
            with conn:
                conn.execute('DELETE FROM operation_records WHERE id=?',(did,))
        return jsonify({"status":"success","msg":"永久删除成功"})
    except:
        return jsonify({"status":"error","msg":"删除失败"}),500
        # 智能联想接口
@app.route('/api/suggest', methods=['GET'])
def api_suggest():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    
    try:
        with closing(get_db_connection()) as conn:
            suggestions = []
            
            # 1. 问题标题前缀匹配
            cur = conn.execute('''
                SELECT DISTINCT question FROM operation_records
                WHERE recycle_status="正常" AND question LIKE ?
                LIMIT 6
            ''', (q + '%',))
            for row in cur.fetchall():
                suggestions.append(row['question'])
            
            # 2. 历史搜索词补充
            cur = conn.execute('''
                SELECT DISTINCT keyword FROM search_history
                WHERE keyword LIKE ?
                ORDER BY count DESC, last_time DESC
                LIMIT 4
            ''', (q + '%',))
            for row in cur.fetchall():
                if row['keyword'] not in suggestions:
                    suggestions.append(row['keyword'])
            
            return jsonify(suggestions[:10])
    except:
        return jsonify([])

# 记录搜索历史
@app.route('/api/log_search', methods=['POST'])
def api_log_search():
    keyword = request.json.get('keyword', '').strip()
    if not keyword:
        return jsonify({"status": "ok"})
    
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with closing(get_db_connection()) as conn:
            with conn:
                exist = conn.execute('SELECT id FROM search_history WHERE keyword=?', (keyword,)).fetchone()
                if exist:
                    conn.execute('UPDATE search_history SET count=count+1, last_time=? WHERE keyword=?', (now, keyword))
                else:
                    conn.execute('INSERT INTO search_history (keyword, last_time) VALUES (?, ?)', (keyword, now))
        return jsonify({"status": "ok"})
    except:
        return jsonify({"status": "error"})

# ===================== 启动 =====================
if __name__ == '__main__':
    init_database()
    migrate_from_excel()
    init_category_config()
    init_user_config()
    sync_all_categories()
    logger.info("系统启动 | 运维知识库（SQLite版）服务开始运行")
    app.run(host="0.0.0.0", port=5000, debug=True)