# ===================== 认证 + 用户管理 =====================
import secrets
import functools
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, g

from .db import get_db_connection, hash_pwd, op_log

auth_bp = Blueprint('auth', __name__)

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

# ===================== 登录 =====================
@auth_bp.route('/login', methods=['POST'])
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
@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    token = request.headers.get("token")
    conn = get_db_connection()
    conn.execute("DELETE FROM user_tokens WHERE token=?", (token,))
    conn.commit()
    return jsonify({"status": "success"})

# ===================== 重置自己密码 =====================
@auth_bp.route('/reset_pwd', methods=['POST'])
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

# ===================== 账号管理（仅管理员） =====================
@auth_bp.route('/user/list', methods=['GET'])
@login_required
@admin_required
def user_list():
    conn = get_db_connection()
    # 隐藏内置超级管理员admin，admin不可见不可操作
    users = conn.execute("SELECT id,username,role,status,create_time FROM users WHERE username != 'admin'").fetchall()
    return jsonify([dict(u) for u in users])

@auth_bp.route('/user/add', methods=['POST'])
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

@auth_bp.route('/user/reset', methods=['POST'])
@login_required
@admin_required
def user_reset():
    data = request.json
    username = data.get("username")
    conn = get_db_connection()
    conn.execute("UPDATE users SET password=? WHERE username=?", (hash_pwd("123456"), username))
    conn.commit()
    return jsonify({"status": "success"})

@auth_bp.route('/user/status', methods=['POST'])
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

@auth_bp.route('/user/delete', methods=['POST'])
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
