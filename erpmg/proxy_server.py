# -*- coding: utf-8 -*-
"""
ERP运维管理台 - 数据库代理服务器
单 HTML + Python 极简架构，负责中转 SQL Server 查询
"""

import json
import re
import os
import base64
import hashlib
import secrets
import time
import io
import urllib.request
import urllib.error
import ssl
import concurrent.futures
from datetime import datetime, date
from functools import wraps
from contextlib import contextmanager
from flask import Flask, request, jsonify, send_file
from flask.json.provider import DefaultJSONProvider

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class CustomJSONProvider(DefaultJSONProvider):
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.strftime('%Y-%m-%d %H:%M:%S')
        return super().default(obj)

app = Flask(__name__)
app.json = CustomJSONProvider(app)

# ============================================================
# 配置
# ============================================================
CONFIG_FILE = os.path.join(os.path.dirname(__file__), 'db_config.json')
AUTH_FILE = os.path.join(os.path.dirname(__file__), '.auth')
MONITOR_FILE = os.path.join(os.path.dirname(__file__), 'monitor_targets.json')
ACCOUNT_FILE = os.path.join(BASE_DIR, 'account_management.json')
PORT = 5805

# ============================================================
# 工具函数
# ============================================================
def load_auth():
    """读取登录账号"""
    if os.path.exists(AUTH_FILE):
        with open(AUTH_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data.get('username', 'admin'), data.get('password_hash', '')
    return 'admin', ''

def save_auth(username, password):
    """保存登录账号（密码哈希）"""
    pw_hash = hashlib.sha256(password.encode()).hexdigest()
    with open(AUTH_FILE, 'w', encoding='utf-8') as f:
        json.dump({'username': username, 'password_hash': pw_hash}, f, ensure_ascii=False, indent=2)

def encrypt_pwd(password):
    """简单加密（非高安全要求，内网工具用）"""
    key = hashlib.sha256(b'erp_monitor_2024').digest()[:16]
    raw = password.encode()
    result = bytearray()
    for i, b in enumerate(raw):
        result.append(b ^ key[i % len(key)])
    return base64.b64encode(bytes(result)).decode()

def decrypt_pwd(encrypted):
    """解密"""
    key = hashlib.sha256(b'erp_monitor_2024').digest()[:16]
    raw = base64.b64decode(encrypted.encode())
    result = bytearray()
    for i, b in enumerate(raw):
        result.append(b ^ key[i % len(key)])
    return bytes(result).decode()

def load_configs():
    """加载所有数据库配置"""
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []

def save_configs(configs):
    """保存所有数据库配置"""
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(configs, f, ensure_ascii=False, indent=2)

def load_monitors():
    """加载服务巡检目标列表"""
    if os.path.exists(MONITOR_FILE):
        try:
            with open(MONITOR_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return []
    return []

def save_monitors(monitors):
    """保存服务巡检目标列表"""
    with open(MONITOR_FILE, 'w', encoding='utf-8') as f:
        json.dump(monitors, f, ensure_ascii=False, indent=2)

# ============================================================
# 账号管理（U8账号 / 云联账号，含中国/新加坡两套）
# ============================================================
def _account_seed():
    return {'cn': {'u8': [], 'cloud': []}, 'sg': {'u8': [], 'cloud': []}}

def load_accounts():
    """加载账号管理数据，自动补齐 cn/sg × u8/cloud 结构"""
    if os.path.exists(ACCOUNT_FILE):
        try:
            with open(ACCOUNT_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            for rg in ('cn', 'sg'):
                data.setdefault(rg, {})
                for tp in ('u8', 'cloud'):
                    data[rg].setdefault(tp, [])
            return data
        except Exception:
            pass
    return _account_seed()

def save_accounts(data):
    """保存账号管理数据"""
    with open(ACCOUNT_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ============================================================
# 数据库连接 (pyodbc)
# ============================================================
def get_db(config_id):
    configs = load_configs()
    cfg = next((c for c in configs if c['id'] == config_id), None)
    if not cfg:
        raise ValueError(f'配置 {config_id} 不存在')
    import pyodbc
    password = decrypt_pwd(cfg['password'])
    conn_str = (
        "DRIVER={ODBC Driver 17 for SQL Server};"
        f"SERVER={cfg['server']};"
        f"DATABASE={cfg['database']};"
        f"UID={cfg['username']};"
        f"PWD={password};"
    )
    conn = pyodbc.connect(conn_str, timeout=10, autocommit=False)
    return conn


@contextmanager
def db_cursor(config_id):
    """统一获取游标并管理连接生命周期：退出时自动关闭连接，并提交事务；
    发生异常时回滚并重新抛出。使用方式：
        with db_cursor(config_id) as cursor:
            cursor.execute(...)
            rows = query_dict(cursor)
    """
    conn = get_db(config_id)
    cursor = conn.cursor()
    try:
        yield cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

def fix_encoding(obj):
    """修复被误读的中文字符串—仅当确实是误读的GBK文字时"""
    if isinstance(obj, str):
        try:
            raw = obj.encode('latin-1')
            # 先尝试用gbk解码，如果结果全是替换字符则不处理
            decoded = raw.decode('gbk')
            if '\ufffd' not in decoded:  # 没有替换字符，说明编码有效
                return decoded
        except:
            pass
    return obj

def query_dict(cursor):
    """将 pyodbc 结果转为字典列表，并修复中文编码"""
    cols = [fix_encoding(col[0]) for col in cursor.description]
    result = []
    for row in cursor.fetchall():
        d = {}
        for i, col in enumerate(cols):
            d[col] = fix_encoding(row[i])
        result.append(d)
    return result

# ============================================================
# 登录鉴权
# ============================================================
def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.headers.get('Authorization', '')
        if not token:
            return jsonify({'error': '未登录'}), 401
        uname, phash = load_auth()
        expected = hashlib.sha256((uname + ':' + phash).encode()).hexdigest()
        if token != expected:
            return jsonify({'error': '登录已过期或无效'}), 401
        return f(*args, **kwargs)
    return decorated

# ============================================================
# 路由：登录
# ============================================================
@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.get_json()
    username = data.get('username', '')
    password = data.get('password', '')

    stored_uname, stored_hash = load_auth()

    # 未配置登录账号：拒绝登录并提示在服务器端 .auth 配置（不在代码内建弱口令）
    if not stored_hash:
        return jsonify({'error': '尚未配置登录账号，请在服务端 .auth 文件配置用户名与 sha256 密码后再登录'}), 401

    if username != stored_uname:
        return jsonify({'error': '用户名或密码错误'}), 401

    pw_hash = hashlib.sha256(password.encode()).hexdigest()
    if pw_hash != stored_hash:
        return jsonify({'error': '用户名或密码错误'}), 401

    # 静态 token：sha256(用户名:密码哈希)，已知弱点（无过期、可重放），后续待加强
    token = hashlib.sha256((username + ':' + stored_hash).encode()).hexdigest()
    return jsonify({'token': token, 'username': username})

@app.route('/api/change-password', methods=['POST'])
@require_auth
def api_change_password():
    data = request.get_json()
    new_password = data.get('new_password', '')
    if len(new_password) < 4:
        return jsonify({'error': '密码至少4位'}), 400
    uname, _ = load_auth()
    save_auth(uname, new_password)
    return jsonify({'success': True})

# ============================================================
# 路由：数据库配置管理
# ============================================================
@app.route('/api/config/list', methods=['GET'])
@require_auth
def api_config_list():
    configs = load_configs()
    # 脱敏
    for c in configs:
        c['password'] = '******' if c.get('password') else ''
    return jsonify(configs)

@app.route('/api/config/save', methods=['POST'])
@require_auth
def api_config_save():
    data = request.get_json()
    configs = load_configs()
    
    cid = data.get('id', '')
    entry = {
        'id': cid,
        'name': data.get('name', ''),
        'server': data.get('server', ''),
        'database': data.get('database', ''),
        'username': data.get('username', ''),
        'password': ''
    }
    
    if data.get('password'):
        # 新密码
        entry['password'] = encrypt_pwd(data['password'])
    else:
        # 保留旧密码
        existing = next((c for c in configs if c['id'] == cid), None)
        if existing:
            entry['password'] = existing['password']

    # 单据锁定表组（可选）：逗号分隔，留空表示不查询单据锁定。
    # 已取消写死的默认表组——完全由管理配置决定（未配置=不查询任何表）。
    if 'lockvouch_tables' in data:
        raw_tables = (data.get('lockvouch_tables') or '').strip()
        if raw_tables:
            # 白名单校验：每张表名仅允许 字母/数字/下划线，可含 .. 分隔（库名..表名）
            _tbl_re = re.compile(r'^[A-Za-z0-9_]+(\.\.[A-Za-z0-9_]+)?$')
            for t in [x.strip() for x in raw_tables.split(',') if x.strip()]:
                if not _tbl_re.match(t):
                    return jsonify({'error': f'非法的锁定表名: {t}'}), 400
            entry['lockvouch_tables'] = raw_tables
        else:
            entry['lockvouch_tables'] = ''  # 留空=不查询单据锁定
    else:
        # 请求未携带该字段（向后兼容）：保留已有配置
        existing = next((c for c in configs if c['id'] == cid), None)
        if existing and existing.get('lockvouch_tables'):
            entry['lockvouch_tables'] = existing['lockvouch_tables']
    
    existing_idx = next((i for i, c in enumerate(configs) if c['id'] == cid), None)
    if existing_idx is not None:
        configs[existing_idx] = entry
    else:
        configs.append(entry)
    
    save_configs(configs)
    return jsonify({'success': True})

@app.route('/api/config/delete', methods=['POST'])
@require_auth
def api_config_delete():
    data = request.get_json()
    cid = data.get('id', '')
    configs = [c for c in load_configs() if c['id'] != cid]
    save_configs(configs)
    return jsonify({'success': True})

@app.route('/api/config/test', methods=['POST'])
@require_auth
def api_config_test():
    data = request.get_json() or {}
    try:
        # 路径1：传入了已保存配置的 id（右上角「测试连接」/切换账套后）
        # 复用 get_db，自动读取真实配置并解密密码，与在线用户等功能一致
        if data.get('id'):
            with db_cursor(data['id']) as _cur:
                pass
            return jsonify({'success': True, 'message': '连接成功'})
        # 路径2：直接传入完整配置字段（管理配置弹窗中尚未保存的新配置）
        import pyodbc
        server = data.get('server')
        database = data.get('database')
        if not server or not database:
            return jsonify({'error': '请至少填写服务器名和数据库名'}), 400
        password = data.get('password', '')
        conn_str = (
            "DRIVER={ODBC Driver 17 for SQL Server};"
            f"SERVER={server};"
            f"DATABASE={database};"
            f"UID={data.get('username', '')};"
            f"PWD={password};"
        )
        conn = pyodbc.connect(conn_str, timeout=10)
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='gbk')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='gbk')
        conn.close()
        return jsonify({'success': True, 'message': '连接成功'})
    except Exception as e:
        return jsonify({'error': f'连接失败: {str(e)}'}), 500

# ============================================================
# 路由：在线用户
# ============================================================
@app.route('/api/online-users', methods=['POST'])
@require_auth
def api_online_users():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            # 查询在线用户
            sql = """SELECT DISTINCT b.cAcc_Id AS 账套, b.cUser_Id AS 账号, e.cuser_name AS 姓名,
                            a.cstation AS 站点, a.cSub_Name AS 子系统,
                            d.cAuth_Name AS 执行功能, b.cTaskId AS 任务号,
                            CASE WHEN a.TaskState=0 OR a.TaskState=1 THEN '正常' ELSE '异常' END AS 运行状态,
                            CONVERT(varchar, a.dInTime, 120) AS 注册时间
                     FROM UA_TaskLog a
                     INNER JOIN ua_task b ON a.cTaskId = b.cTaskId AND a.cstation = b.cstation AND a.csub_id = B.csub_id
                     INNER JOIN ua_auth c ON c.cAuth_Id = b.cAuth_Id
                     INNER JOIN UA_Auth_lang d ON d.cAuth_ID = b.cAuth_Id
                     INNER JOIN ua_user e ON e.cuser_id = b.cuser_id
                     WHERE d.localeid='zh-CN'
                     ORDER BY 注册时间 DESC"""
            cursor.execute(sql)
            rows = query_dict(cursor)
            # 查询异常任务数
            cursor.execute("SELECT COUNT(*) AS cnt FROM UA_TaskLog WHERE TaskState='-1'")
            abnormal_cnt = cursor.fetchone()[0]
            # 查询单据锁定数
            lockvouch_tables = get_lockvouch_tables(config_id)
            if lockvouch_tables:
                cursor.execute(f"SELECT COUNT(*) FROM ({' UNION ALL '.join(_lockvouch_parts(lockvouch_tables, cols='AutoID'))}) AS lv")
                lockvouch_cnt = cursor.fetchone()[0]
            else:
                lockvouch_cnt = 0
        return jsonify({'users': rows, 'abnormal_cnt': abnormal_cnt, 'lockvouch_cnt': lockvouch_cnt})
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

# ============================================================
# 路由：异常任务
# ============================================================
@app.route('/api/abnormal/list', methods=['POST'])
@require_auth
def api_abnormal_list():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            cursor.execute("""
            SELECT b.cAcc_Id AS 账套, b.cUser_Id AS 账号, e.cuser_name AS 姓名, a.cstation AS 站点,
                   a.cSub_Name AS 子系统, a.cTaskId AS 任务号,
                   CONVERT(varchar, a.dInTime, 120) AS 注册时间
            FROM UA_TaskLog a
            LEFT JOIN ua_task b ON a.cTaskId = b.cTaskId AND a.cstation = b.cstation AND a.csub_id = B.csub_id
            LEFT JOIN ua_user e ON e.cuser_id = b.cuser_id
            WHERE a.TaskState='-1' ORDER BY a.dInTime DESC""")
            rows = query_dict(cursor)
        return jsonify(rows)
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

@app.route('/api/abnormal/clear', methods=['POST'])
@require_auth
def api_abnormal_clear():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            cursor.execute("DELETE FROM ua_task WHERE ctaskid IN (SELECT ctaskid FROM UA_TaskLog WHERE TaskState='-1')")
            cursor.execute("DELETE FROM UA_TaskLog WHERE TaskState='-1'")
            affected = cursor.rowcount
        return jsonify({'success': True, 'message': f'已清除 {affected} 条异常任务'})
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'清除失败: {str(e)}'}), 500

# ============================================================
# 路由：单据锁定
# ============================================================
def get_lockvouch_tables(config_id):
    """获取指定配置的单据锁定表名列表。
    完全取自管理配置中的 lockvouch_tables 字段；未配置则返回空列表。
    已取消写死的默认表组（不再按区域硬编码年份表名）。"""
    configs = load_configs()
    cfg = next((c for c in configs if c['id'] == config_id), None)
    if not cfg:
        return []
    # 仅使用配置中自定义的表名；未配置则不查询（无写死默认表组）
    tables = [t.strip() for t in (cfg.get('lockvouch_tables') or '').split(',') if t.strip()]
    return tables

def _lockvouch_parts(tables, cols='AutoID, cVouchType, ID, cAuth, cUser, cWorkStation'):
    """根据表组生成 UNION ALL 的 SELECT 片段列表（每张表带账套编码前缀与源表名）。空表组返回 []。"""
    import re
    parts = []
    for tbl in (tables or []):
        m = re.search(r'UFDATA_(\d+)_', tbl)
        code = m.group(1) if m else '?'
        parts.append(f"SELECT '{code}' AS code, '{tbl}' AS src_tbl, {cols} FROM {tbl}")
    return parts

@app.route('/api/lockvouch/list', methods=['POST'])
@require_auth
def api_lockvouch_list():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            tables = get_lockvouch_tables(config_id)
            if not tables:
                return jsonify({'rows': [], 'tables': [], 'message': '该配置未配置单据锁定表组'})
            cursor.execute(' UNION ALL '.join(_lockvouch_parts(tables)))
            rows = query_dict(cursor)
        # 各表锁定行数：按 src_tbl 精确聚合（支持同 code 多表场景）
        table_counts = {}
        for r in rows:
            t = r.get('src_tbl')
            if t:
                table_counts[t] = table_counts.get(t, 0) + 1
        return jsonify({'rows': rows, 'tables': tables, 'table_counts': table_counts})
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

@app.route('/api/lockvouch/clear', methods=['POST'])
@require_auth
def api_lockvouch_clear():
    data = request.get_json()
    config_id = data.get('config_id', '')
    # 选定要清除的表（可选）：传了则只清这几张；不传或空则清全部配置的表
    selected = [str(t).strip() for t in (data.get('tables') or []) if str(t).strip()]
    try:
        with db_cursor(config_id) as cursor:
            all_tables = get_lockvouch_tables(config_id)
            if not all_tables:
                return jsonify({'error': '该配置未配置单据锁定表组，无法清除'}), 400
            if selected:
                # 安全校验：只能清配置白名单内的表，禁止越权清任意表
                allowed = set(all_tables)
                invalid = [t for t in selected if t not in allowed]
                if invalid:
                    return jsonify({'error': f'非法的锁定表名: {"，".join(invalid)}'}), 400
                tables = selected
            else:
                tables = all_tables
            total = 0
            for tbl in tables:
                cursor.execute(f"DELETE FROM {tbl}")
                total += cursor.rowcount
        return jsonify({'success': True, 'message': f'已清除 {total} 条单据锁定', 'affected': total, 'tables': tables})
    except Exception as e:
        return jsonify({'error': f'清除失败: {str(e)}'}), 500

# ============================================================
# 路由：结账状态（模块详情）
# 中国/新加坡均在各自连接的「默认数据库」中查询「结账进度1」视图
# （中国库验证可用；新加坡该视图也在其连接默认库内，无需库名前缀，
#   此前误以为在 system 库，实测 system 库不存在）
# ============================================================
@app.route('/api/close/detail', methods=['POST'])
@require_auth
def api_close_detail():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            cursor.execute("SELECT * FROM [结账进度1]")
            rows = query_dict(cursor)
        return jsonify(rows)
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500


def compute_accounting_period():
    """按服务器本地时间计算默认会计月(YYYYMM)。
    规则：每月 1~9 日归属上月；10 日及之后归属当月。
    （等价：28日~次月9日的窗口整体归属其起始月/上月，次月10日起才切到下月）"""
    now = datetime.now()
    y, m, d = now.year, now.month, now.day
    if d <= 9:
        if m == 1:
            return f"{y - 1}12"
        return f"{y}{m - 1:02d}"
    return f"{y}{m:02d}"


@app.route('/api/close/current-period', methods=['POST'])
@require_auth
def api_close_current_period():
    return jsonify({'period': compute_accounting_period()})

# ============================================================
# 路由：备份检查
# ============================================================
@app.route('/api/backup/list', methods=['POST'])
@require_auth
def api_backup_list():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            cursor.execute("SELECT * FROM beifen")
            rows = query_dict(cursor)
        return jsonify(rows)
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

@app.route('/api/backup/eseg', methods=['POST'])
@require_auth
def api_backup_eseg():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            cursor.execute("EXEC master..xp_dirtree 'e:/backup',3,2")
            rows = query_dict(cursor)
        return jsonify(rows)
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

# ============================================================
# 路由：U8用户查询
# ============================================================
@app.route('/api/users/list', methods=['POST'])
@require_auth
def api_users_list():
    data = request.get_json()
    config_id = data.get('config_id', '')
    try:
        with db_cursor(config_id) as cursor:
            sql = """SELECT a.cUser_Id AS 用户编码, a.cUser_Name AS 姓名,
                        a.dPasswordDate AS 密码启用时间, a.dCrDate AS 创建时间,
                        b.lastintime AS 最后登录时间,
                        a.bDuaLoginException AS 重复登录例外,
                        a.bAutoCloseException AS 自动关闭例外,
                        a.iErrorCount AS 错误次数, a.cUserEmail AS 邮箱,
                        b.lasttime AS 退出时间
                 FROM UA_User a WITH (NOLOCK)
                 LEFT JOIN (
                     SELECT cuser_id,
                            CAST(MAX(douttime) AS DATETIME) AS lasttime,
                            CAST(MAX(dintime) AS DATETIME) AS lastintime
                     FROM (
                         SELECT cuser_id, dintime, douttime FROM ua_log WITH (NOLOCK)
                         UNION ALL
                         SELECT cuser_id, dintime, douttime FROM ua_aalog WITH (NOLOCK)
                     ) AS log
                     GROUP BY cuser_id
                 ) AS b ON a.cuser_id = b.cuser_id
                 WHERE a.nstate = 0
                   AND a.cUser_Id NOT IN ('WorkFlowServices','UFSOFT','SYSTEM','SAdmin','admin')
                 ORDER BY a.cuser_id"""
            cursor.execute(sql)
            rows = query_dict(cursor)
        return jsonify(rows)
    except ImportError as e:
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': f'查询失败: {str(e)}'}), 500

# ============================================================
# 路由：服务可用性巡检
# ============================================================
def check_url(url, timeout=8):
    """后端真实 HTTP 探测：返回状态码、耗时与是否可用（2xx/3xx 视为正常）"""
    t0 = time.time()
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        req = urllib.request.Request(
            url, method='GET',
            headers={'User-Agent': 'U8Monitor-ServiceCheck/1.0'})
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            code = resp.getcode()
            dt = int((time.time() - t0) * 1000)
            ok = 200 <= code < 400
            return {'ok': ok, 'status': code, 'time_ms': dt, 'error': ''}
    except urllib.error.HTTPError as e:
        dt = int((time.time() - t0) * 1000)
        return {'ok': False, 'status': e.code, 'time_ms': dt, 'error': f'HTTP {e.code}'}
    except Exception as e:
        dt = int((time.time() - t0) * 1000)
        return {'ok': False, 'status': 0, 'time_ms': dt, 'error': str(e) or '无法连通'}


@app.route('/api/monitor/list', methods=['GET'])
@require_auth
def api_monitor_list():
    monitors = load_monitors()
    for m in monitors:
        m['enabled'] = m.get('enabled', True)
    return jsonify(monitors)


@app.route('/api/monitor/save', methods=['POST'])
@require_auth
def api_monitor_save():
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    url = (data.get('url') or '').strip()
    if not name or not url:
        return jsonify({'error': '名称和网址不能为空'}), 400
    if not url.startswith(('http://', 'https://')):
        url = 'http://' + url
    try:
        timeout = int(data.get('timeout') or 8)
    except Exception:
        timeout = 8
    monitors = load_monitors()
    cid = data.get('id', '')
    if cid:
        t = next((m for m in monitors if m.get('id') == cid), None)
        if t:
            t['name'], t['url'], t['timeout'] = name, url, timeout
        else:
            monitors.append({'id': cid, 'name': name, 'url': url, 'timeout': timeout})
    else:
        monitors.append({'id': 'm_' + secrets.token_hex(6), 'name': name,
                         'url': url, 'timeout': timeout})
    save_monitors(monitors)
    return jsonify({'success': True})


@app.route('/api/monitor/delete', methods=['POST'])
@require_auth
def api_monitor_delete():
    data = request.get_json(silent=True) or {}
    cid = data.get('id', '')
    monitors = [m for m in load_monitors() if m.get('id') != cid]
    save_monitors(monitors)
    return jsonify({'success': True})


@app.route('/api/monitor/toggle', methods=['POST'])
@require_auth
def api_monitor_toggle():
    """切换单个监控目标的启用/暂停状态（持久化到 monitor_targets.json）"""
    data = request.get_json(silent=True) or {}
    cid = data.get('id', '')
    monitors = load_monitors()
    t = next((m for m in monitors if m.get('id') == cid), None)
    if not t:
        return jsonify({'error': '未找到监控目标'}), 404
    t['enabled'] = not t.get('enabled', True)
    save_monitors(monitors)
    return jsonify({'success': True, 'enabled': t['enabled']})


@app.route('/api/monitor/check', methods=['POST'])
@require_auth
def api_monitor_check():
    data = request.get_json(silent=True) or {}
    url = (data.get('url') or '').strip()
    if not url:
        return jsonify({'error': '网址不能为空'}), 400
    try:
        timeout = int(data.get('timeout') or 8)
    except Exception:
        timeout = 8
    return jsonify(check_url(url, timeout))


@app.route('/api/monitor/status', methods=['GET'])
@require_auth
def api_monitor_status():
    """批量检测所有监控目标实时状态：后端并发探测，单次返回结果数组；已暂停目标不探测"""
    monitors = load_monitors()
    if not monitors:
        return jsonify([])
    results = [None] * len(monitors)
    active = []  # (position, monitor) 仅探测未暂停的
    for i, m in enumerate(monitors):
        if m.get('enabled', True) is False:
            # 暂停目标：占位为 paused，不发起探测
            results[i] = {
                'id': m.get('id', ''), 'name': m.get('name', ''), 'url': m.get('url', ''),
                'timeout': m.get('timeout', 8), 'ok': True, 'status': 0,
                'time_ms': 0, 'error': '', 'paused': True,
            }
        else:
            active.append((i, m))
    if active:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(active), 10)) as ex:
            fut_map = {ex.submit(check_url, m.get('url', ''), int(m.get('timeout') or 8)): (i, m)
                       for i, m in active}
            for f in concurrent.futures.as_completed(fut_map):
                i, m = fut_map[f]
                res = f.result()
                results[i] = {
                    'id': m.get('id', ''),
                    'name': m.get('name', ''),
                    'url': m.get('url', ''),
                    'timeout': m.get('timeout', 8),
                    'ok': res.get('ok', False),
                    'status': res.get('status', 0),
                    'time_ms': res.get('time_ms', 0),
                    'error': res.get('error', ''),
                    'paused': False,
                }
    return jsonify(results)


# ============================================================
# 路由：账号管理
# ============================================================
@app.route('/api/accounts/list', methods=['GET'])
@require_auth
def api_accounts_list():
    typ = request.args.get('type', 'u8')
    region = request.args.get('region', 'cn')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg'):
        return jsonify({'error': '参数错误'}), 400
    recs = load_accounts().get(region, {}).get(typ, [])
    # 云联密码解密后返回（前端默认明文展示，可切换隐藏）
    if typ == 'cloud':
        recs = [{**r, '密码': decrypt_pwd(r['密码']) if r.get('密码') else ''} for r in recs]
    return jsonify(recs)


@app.route('/api/accounts/save', methods=['POST'])
@require_auth
def api_accounts_save():
    d = request.get_json(silent=True) or {}
    typ, region, rec = d.get('type'), d.get('region'), d.get('record')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg') or not isinstance(rec, dict):
        return jsonify({'error': '参数错误'}), 400
    data = load_accounts()
    arr = data.setdefault(region, {}).setdefault(typ, [])
    rid = rec.get('id') or ('a_' + secrets.token_hex(6))
    rec['id'] = rid
    # 公用账号为空时默认「否」（非公用）
    if not rec.get('公用账号'):
        rec['公用账号'] = '否'
    # 云联密码加密落盘
    if typ == 'cloud' and rec.get('密码'):
        rec['密码'] = encrypt_pwd(rec['密码'])
    idx = next((i for i, r in enumerate(arr) if r.get('id') == rid), None)
    if idx is not None:
        # 合并更新：请求中缺失的字段（如留空的密码）保留原值，避免误清空
        arr[idx] = {**arr[idx], **rec}
    else:
        arr.append(rec)
    save_accounts(data)
    return jsonify({'success': True, 'id': rid})


@app.route('/api/accounts/delete', methods=['POST'])
@require_auth
def api_accounts_delete():
    d = request.get_json(silent=True) or {}
    typ, region, rid = d.get('type'), d.get('region'), d.get('id')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg') or not rid:
        return jsonify({'error': '参数错误'}), 400
    data = load_accounts()
    arr = data.get(region, {}).get(typ, [])
    data[region][typ] = [r for r in arr if r.get('id') != rid]
    save_accounts(data)
    return jsonify({'success': True})


@app.route('/api/accounts/star', methods=['POST'])
@require_auth
def api_accounts_star():
    """切换单条记录的星标状态（置顶/标记），持久化到 account_management.json"""
    d = request.get_json(silent=True) or {}
    typ, region, rid = d.get('type'), d.get('region'), d.get('id')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg') or not rid:
        return jsonify({'error': '参数错误'}), 400
    data = load_accounts()
    arr = data.get(region, {}).get(typ, [])
    rec = next((r for r in arr if r.get('id') == rid), None)
    if not rec:
        return jsonify({'error': '未找到该账号'}), 404
    rec['starred'] = not bool(rec.get('starred'))
    save_accounts(data)
    return jsonify({'success': True, 'starred': rec['starred']})


@app.route('/api/accounts/export', methods=['GET'])
@require_auth
def api_accounts_export():
    typ = request.args.get('type', 'u8')
    region = request.args.get('region', 'cn')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg'):
        return jsonify({'error': '参数错误'}), 400
    try:
        import openpyxl
        from openpyxl.styles import Font, Alignment
    except ImportError:
        return jsonify({'error': '服务器未安装 openpyxl，无法导出'}), 500
    recs = load_accounts().get(region, {}).get(typ, [])
    region_label = '中国' if region == 'cn' else '新加坡'
    type_label = 'U8账号' if typ == 'u8' else '云联账号'
    if typ == 'u8':
        headers = ['星标', '序号', '服务器IP', '用户编码', '用户全名', '登录方式', '使用频率', '公用账号', '备注']
        keys = ['starred', '服务器IP', '用户编码', '用户全名', '登录方式', '使用频率', '公用账号', '备注']
    else:
        headers = ['星标', '序号', '服务器IP', '用户名', '账号', '密码', '使用频率', '启用日期', '公用账号', '启用状态', '备注']
        keys = ['starred', '服务器IP', '用户名', '账号', '密码', '使用频率', '启用日期', '公用账号', '启用状态', '备注']
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = type_label
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal='center')
    for i, r in enumerate(recs, 1):
        row = []
        for k in keys:
            v = r.get(k, '')
            if k == '密码':
                v = decrypt_pwd(v) if v else ''
            elif k == 'starred':
                v = '是' if r.get('starred') else '否'
            row.append(v)
        row.insert(1, i)  # 序号紧跟星标之后
        ws.append(row)
    for col in ws.columns:
        letter = col[0].column_letter
        maxlen = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[letter].width = min(max(maxlen + 2, 8), 40)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f'账号管理_{type_label}_{region_label}.xlsx'
    return send_file(buf, as_attachment=True, download_name=fname,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.route('/api/accounts/import', methods=['POST'])
@require_auth
def api_accounts_import():
    typ = request.form.get('type', 'u8')
    region = request.form.get('region', 'cn')
    mode = request.form.get('mode', 'append')
    if typ not in ('u8', 'cloud') or region not in ('cn', 'sg') or mode not in ('append', 'overwrite'):
        return jsonify({'error': '参数错误'}), 400
    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify({'error': '未接收到文件'}), 400
    try:
        import openpyxl
    except ImportError:
        return jsonify({'error': '服务器未安装 openpyxl，无法导入'}), 500
    # 与导出表头一致；"序号"列不入库
    if typ == 'u8':
        key_map = {'星标': 'starred', '服务器IP': '服务器IP', '用户编码': '用户编码', '用户全名': '用户全名', '登录方式': '登录方式',
                   '使用频率': '使用频率', '公用账号': '公用账号', '备注': '备注'}
        required = ['用户编码']
    else:
        key_map = {'星标': 'starred', '服务器IP': '服务器IP', '用户名': '用户名', '账号': '账号', '密码': '密码', '使用频率': '使用频率',
                   '启用日期': '启用日期', '公用账号': '公用账号', '启用状态': '启用状态', '备注': '备注'}
        required = ['账号']
    enum_rules = {
        '登录方式': {'云联', '客户端'},
        '使用频率': {'低', '中', '高'},
        '公用账号': {'是', '否'},
        '启用状态': {'停用', '启用'},
    }
    try:
        wb = openpyxl.load_workbook(io.BytesIO(f.read()), data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    except Exception as e:
        return jsonify({'error': 'Excel 解析失败：' + str(e)}), 400
    if not rows:
        return jsonify({'error': '文件为空'}), 400
    headers = [str(h).strip() if h is not None else '' for h in rows[0]]
    col_idx = {}
    for label in key_map:
        col_idx[label] = headers.index(label) if label in headers else -1

    data = load_accounts()
    if mode == 'overwrite':
        data.setdefault(region, {})[typ] = []
    else:
        data.setdefault(region, {}).setdefault(typ, [])
    arr = data[region][typ]

    imported = skipped = warnings = 0
    for row in rows[1:]:
        if row is None or all(c is None or str(c).strip() == '' for c in row):
            continue
        rec = {}
        missing = False
        for label, key in key_map.items():
            ci = col_idx[label]
            val = row[ci] if ci >= 0 and ci < len(row) else None
            val = str(val).strip() if val is not None else ''
            if key == '公用账号' and not val:
                val = '否'  # 空值默认非公用
            if label in enum_rules and val:
                if val not in enum_rules[label]:
                    warnings += 1  # 枚举值异常，保留原值并计数提醒
            rec[key] = val
        for rk in required:
            if not rec.get(rk):
                missing = True
                break
        if missing:
            skipped += 1
            continue
        # 星标：'是' -> True，其余 -> False
        rec['starred'] = str(rec.get('starred', '')).strip() == '是'
        if typ == 'cloud' and rec.get('密码'):
            rec['密码'] = encrypt_pwd(rec['密码'])
        rec['id'] = 'a_' + secrets.token_hex(6)
        arr.append(rec)
        imported += 1
    save_accounts(data)
    return jsonify({'success': True, 'imported': imported, 'skipped': skipped, 'warnings': warnings})


@app.route('/api/accounts/reconcile', methods=['POST'])
@require_auth
def api_accounts_reconcile():
    """U8 账号台账 vs U8 在用用户 对账（仅 U8，以用户编码匹配）"""
    d = request.get_json(silent=True) or {}
    region = d.get('region', 'cn')
    if region not in ('cn', 'sg'):
        return jsonify({'error': '参数错误'}), 400
    # 1) 台账 U8（本地 JSON）
    ledger = load_accounts().get(region, {}).get('u8', [])
    # 2) U8 在用用户（真实库，nstate=0 代表在用）
    configs = load_configs()
    cfg = next((c for c in configs if region == 'sg' and '新加坡' in c.get('name', '')), None) \
        or next((c for c in configs if region == 'cn' and '中国' in c.get('name', '') and '新加坡' not in c.get('name', '')), None) \
        or (configs[0] if configs else None)
    if not cfg:
        return jsonify({'error': '未找到对应的数据库配置'}), 400
    try:
        with db_cursor(cfg['id']) as cursor:
            sql = """SELECT a.cUser_Id AS 用户编码, a.cUser_Name AS 姓名,
                            a.dPasswordDate AS 密码启用时间, a.dCrDate AS 创建时间
                     FROM UA_User a WITH (NOLOCK)
                     WHERE a.nstate = 0
                       AND a.cUser_Id NOT IN ('WorkFlowServices','UFSOFT','SYSTEM','SAdmin','admin')
                     ORDER BY a.cUser_Id"""
            cursor.execute(sql)
            u8_rows = query_dict(cursor)
    except Exception as e:
        return jsonify({'error': f'U8查询失败: {str(e)}'}), 500

    def norm(s):
        return (s or '').strip().lower()

    ledger_map = {norm(r.get('用户编码')): r for r in ledger if norm(r.get('用户编码'))}
    u8_map = {norm(r.get('用户编码')): r for r in u8_rows if norm(r.get('用户编码'))}

    only_ledger = [r for k, r in ledger_map.items() if k not in u8_map]
    only_u8 = [r for k, r in u8_map.items() if k not in ledger_map]

    return jsonify({
        'success': True,
        'region': region,
        'summary': {
            'ledger': len(ledger_map),
            'u8': len(u8_map),
            'only_ledger': len(only_ledger),
            'only_u8': len(only_u8),
            'matched': len(ledger_map) - len(only_ledger),
        },
        'only_ledger': [{'用户编码': r.get('用户编码', ''), '用户全名': r.get('用户全名', ''),
                         '登录方式': r.get('登录方式', ''), '使用频率': r.get('使用频率', ''),
                         '公用账号': r.get('公用账号', ''), '备注': r.get('备注', '')} for r in only_ledger],
        'only_u8': [{'用户编码': r.get('用户编码', ''), '姓名': r.get('姓名', ''),
                     '密码启用时间': r.get('密码启用时间', ''), '创建时间': r.get('创建时间', '')} for r in only_u8],
    })


# ============================================================
# 路由：提供 HTML 文件
# ============================================================
@app.route('/')
def serve_index():
    return send_file(os.path.join(BASE_DIR, 'erp_monitor.html'))

# ============================================================
# 启动
# ============================================================
if __name__ == '__main__':
    print(f'  ERP运维管理台 - 代理服务器启动中...')
    print(f'  访问地址: http://localhost:{PORT}')
    print(f'  监听全部网卡(0.0.0.0)，同局域网其他电脑可用本机IP:{PORT} 访问')
    print(f'  {"="*40}')
    # 检查是否已配置登录账号（不在日志打印口令）
    uname, _ = load_auth()
    if not _:
        print(f'  [警告] 尚未配置登录账号，请编辑 .auth 文件配置用户名与 sha256 密码后再启动')
    app.run(host='0.0.0.0', port=PORT, debug=False)
