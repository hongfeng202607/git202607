from flask import Flask, request, jsonify
import pandas as pd
import os
import shutil
from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler

app = Flask(__name__)

# ===================== 核心路径配置 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "备份记录")
CATEGORY_CONFIG = os.path.join(BASE_DIR, "category_config.json")
LOG_FILE = os.path.join(BASE_DIR, "operation.log")
# 新增：用户配置文件（存储账号密码）
USER_CONFIG = os.path.join(BASE_DIR, "user_config.json")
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

# ===================== 新增：用户配置初始化 =====================
def init_user_config():
    """初始化用户配置（默认账号admin，密码123456）"""
    if not os.path.exists(USER_CONFIG):
        default_user = {
            "username": "admin",
            "password": "123456"
        }
        with open(USER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(default_user, f, ensure_ascii=False, indent=2)
        logger.info("初始化 | 用户配置文件创建完成")

# 读取用户配置
def get_user_config():
    try:
        with open(USER_CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"读取用户配置 | 失败：{str(e)}")
        return {"username": "admin", "password": "123456"}

# 重置密码
def reset_password(new_pwd):
    try:
        user_config = get_user_config()
        user_config["password"] = new_pwd.strip()
        with open(USER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(user_config, f, ensure_ascii=False, indent=2)
        logger.info(f"密码重置 | 成功 | 新密码：{new_pwd[:3]}****")
        return True
    except Exception as e:
        logger.error(f"密码重置 | 失败：{str(e)}")
        return False

# ===================== 备份清理 =====================
def clean_old_backups(keep_count=10):
    if not os.path.exists(BACKUP_DIR):
        return
    backup_files = [f for f in os.listdir(BACKUP_DIR) if f.startswith("运维记录_备份_") and f.endswith(".xlsx")]
    backup_files = [os.path.join(BACKUP_DIR, f) for f in backup_files]
    backup_files.sort(key=lambda x: os.path.getmtime(x))
    
    if len(backup_files) > keep_count:
        for old_file in backup_files[:-keep_count]:
            try:
                os.remove(old_file)
                logger.info(f"备份清理 | 自动删除旧备份文件：{old_file}")
            except Exception as e:
                logger.error(f"备份清理 | 删除旧备份失败：{old_file} | 错误：{str(e)}")

# ===================== 分类管理 =====================
def init_category_config():
    if not os.path.exists(CATEGORY_CONFIG):
        default = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
        with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
            json.dump(default, f, ensure_ascii=False, indent=2)
        logger.info("初始化 | 分类配置文件创建完成")

def get_categories():
    try:
        with open(CATEGORY_CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"读取分类 | 失败：{str(e)}")
        return ["未分类"]

def save_categories(cate_list):
    try:
        cate_list = [item.strip() for item in cate_list if item.strip()]
        with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cate_list, f, ensure_ascii=False, indent=2)
        logger.info(f"分类管理 | 保存分类配置 | 分类列表：{cate_list}")
        print("✅ 分类已成功保存到 category_config.json")
    except Exception as e:
        logger.error(f"分类管理 | 保存失败：{str(e)}")
        print(f"❌ 保存分类失败: {e}")

# ===================== 备份/Excel初始化 =====================
def init_backup_dir():
    if not os.path.exists(BACKUP_DIR):
        os.mkdir(BACKUP_DIR)
        logger.info("初始化 | 备份文件夹创建完成")

def init_excel():
    init_backup_dir()
    # 新增：回收站状态列
    cols_new = ["ID", "分类", "问题描述", "处理方法", "备注", "记录时间", "回收站状态"]
    if not os.path.exists(EXCEL_FILE):
        df = pd.DataFrame(columns=cols_new)
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info("初始化 | Excel文件创建完成")
        return

    df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    for c in cols_new:
        if c not in df.columns:
            df[c] = "正常"  # 默认正常状态
    df = df[cols_new]
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")

def backup_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    try:
        t = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_path = os.path.join(BACKUP_DIR, f"运维记录_备份_{t}.xlsx")
        shutil.copyfile(EXCEL_FILE, bak_path)
        logger.info(f"备份操作 | 生成备份文件：{bak_path}")
        clean_old_backups(keep_count=10)
    except Exception as e:
        logger.error(f"备份操作 | 失败：{str(e)}")
        print(f"备份Excel失败: {e}")

# ===================== Excel读取/操作 =====================
def read_excel(include_recycle=False):
    """
    读取Excel数据
    :param include_recycle: 是否包含回收站数据，默认不包含
    """
    try:
        df = pd.read_excel(EXCEL_FILE, engine="openpyxl")
        df = df.fillna("")
        df["ID"] = pd.to_numeric(df["ID"], errors='coerce').fillna(0).astype(int)
        # 新增：过滤回收站状态
        if not include_recycle:
            df = df[df["回收站状态"] == "正常"]
        return df
    except Exception as e:
        logger.error(f"读取Excel | 失败：{str(e)}")
        print(f"读取Excel失败: {e}")
        cols = ["ID", "分类", "问题描述", "处理方法", "备注", "记录时间", "回收站状态"]
        return pd.DataFrame(columns=cols)

# ===================== 路由 =====================
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

# 新增：登录验证接口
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
        
        # 验证通过：区分登录/重置密码
        if reset_flag:
            return jsonify({"status": "reset", "msg": "验证通过，可重置密码"})
        else:
            return jsonify({"status": "success", "msg": "登录成功"})
    except Exception as e:
        logger.error(f"登录验证 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": f"登录异常：{str(e)}"}), 500

# 新增：密码重置接口
@app.route('/reset_pwd', methods=['POST'])
def api_reset_pwd():
    try:
        data = request.json
        new_pwd = data.get("new_pwd", "").strip()
        confirm_pwd = data.get("confirm_pwd", "").strip()
        
        if not new_pwd or len(new_pwd) < 6:
            return jsonify({"status": "error", "msg": "新密码不能为空且长度≥6"})
        
        if new_pwd != confirm_pwd:
            return jsonify({"status": "error", "msg": "两次密码输入不一致"})
        
        if reset_password(new_pwd):
            return jsonify({"status": "success", "msg": "密码重置成功，请重新登录"})
        else:
            return jsonify({"status": "error", "msg": "密码重置失败"})
    except Exception as e:
        logger.error(f"密码重置接口 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": f"重置异常：{str(e)}"}), 500

@app.route('/get_cate', methods=['POST'])
def api_get_cate():
    try:
        cate_list = get_categories()
        logger.info(f"分类查询 | 获取分类列表：{cate_list}")
        return jsonify(cate_list)
    except Exception as e:
        logger.error(f"分类查询 | 失败：{str(e)}")
        return jsonify(["未分类"])

@app.route('/save_cate', methods=['POST'])
def api_save_cate():
    try:
        cate_list = request.json.get("list", [])
        save_categories(cate_list)
        return jsonify({"status": "success"})
    except Exception as e:
        logger.error(f"分类保存接口 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": str(e)}), 500

# 优化：搜索支持ID
@app.route('/search', methods=['POST'])
def search():
    try:
        data = request.json
        keyword = data.get("keyword", "").strip()
        cate = data.get("cate", "全部")
        df = read_excel()

        # 分类过滤
        if cate != "全部":
            df = df[df["分类"] == cate]

        # 关键词搜索（新增ID搜索）
        if keyword:
            # 先判断是否为数字（ID搜索）
            if keyword.isdigit():
                mask = df["ID"] == int(keyword)
            else:
                # 原有文本搜索
                mask = (
                    df["问题描述"].astype(str).str.contains(keyword, case=False, na=False) |
                    df["处理方法"].astype(str).str.contains(keyword, case=False, na=False) |
                    df["备注"].astype(str).str.contains(keyword, case=False, na=False)
                )
            df = df[mask]

        df = df.sort_values("ID", ascending=False)
        result = df.to_dict("records")
        logger.info(f"搜索操作 | 关键词：{keyword} | 分类：{cate} | 匹配结果数：{len(result)}")
        return jsonify(result)
    except Exception as e:
        logger.error(f"搜索操作 | 失败：{str(e)}")
        return jsonify([]), 500

@app.route('/clear_search', methods=['POST'])
def clear_search():
    try:
        df = read_excel()
        df = df.sort_values("ID", ascending=False)
        result = df.to_dict("records")
        logger.info("搜索操作 | 一键清空搜索条件，返回全部数据")
        return jsonify(result)
    except Exception as e:
        logger.error(f"清空搜索 | 失败：{str(e)}")
        return jsonify([]), 500

@app.route('/add', methods=['POST'])
def add():
    try:
        backup_excel()
        data = request.json
        cate = data.get("cate", "").strip()
        question = data.get("question", "").strip()
        solution = data.get("solution", "").strip()
        remark = data.get("remark", "").strip()

        if not question or not solution:
            logger.warning(f"新增记录 | 失败：问题描述/处理方法为空 | 分类：{cate} | 问题：{question}")
            return jsonify({"status": "error", "msg": "问题描述和处理方法不能为空"})

        df = read_excel(include_recycle=True)
        new_id = 1 if df.empty else int(df["ID"].max()) + 1
        now_time = datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")

        new_row = {
            "ID": new_id,
            "分类": cate,
            "问题描述": question,
            "处理方法": solution,
            "备注": remark,
            "记录时间": now_time,
            "回收站状态": "正常"  # 新增：默认正常状态
        }

        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"新增记录 | 成功 | ID：{new_id} | 分类：{cate} | 问题：{question[:50]}")
        return jsonify({"status": "success", "msg": f"保存成功 ID:{new_id}"})
    except Exception as e:
        logger.error(f"新增记录 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": f"保存失败: {str(e)}"}), 500

# 优化：删除改为标记回收站
@app.route('/del', methods=['POST'])
def delete():
    try:
        backup_excel()
        del_id = request.json.get("id")
        if not del_id:
            logger.warning("删除记录 | 失败：ID为空")
            return jsonify({"status": "error", "msg": "ID不能为空"})
        
        df = read_excel(include_recycle=True)
        del_row = df[df["ID"] == int(del_id)]
        if del_row.empty:
            logger.warning(f"删除记录 | 失败：ID={del_id} 不存在")
            return jsonify({"status": "error", "msg": "记录不存在"})
        
        del_question = del_row["问题描述"].values[0][:50] if not del_row.empty else "未知"
        # 标记为回收站，而非直接删除
        df.loc[df["ID"] == int(del_id), "回收站状态"] = "回收站"
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"删除记录 | 移入回收站 | ID：{del_id} | 问题：{del_question}")
        return jsonify({"status": "success", "msg": "移入回收站成功"})
    except Exception as e:
        logger.error(f"删除记录 | 失败：ID={del_id} | 错误：{str(e)}")
        return jsonify({"status": "error", "msg": f"操作失败: {str(e)}"}), 500

@app.route('/edit', methods=['POST'])
def edit():
    try:
        backup_excel()
        data = request.json
        edit_id = data.get("id")
        cate = data.get("cate", "").strip()
        question = data.get("question", "").strip()
        solution = data.get("solution", "").strip()
        remark = data.get("remark", "").strip()

        if not edit_id or not question or not solution:
            logger.warning(f"编辑记录 | 失败：必填项为空 | ID：{edit_id} | 问题：{question}")
            return jsonify({"status": "error", "msg": "必填项不能为空"})

        df = read_excel(include_recycle=True)
        idx = df[df["ID"] == int(edit_id)].index
        if len(idx) > 0:
            old_question = df.loc[idx[0], "问题描述"][:50]
            df.loc[idx[0], "分类"] = cate
            df.loc[idx[0], "问题描述"] = question
            df.loc[idx[0], "处理方法"] = solution
            df.loc[idx[0], "备注"] = remark
            logger.info(f"编辑记录 | 成功 | ID：{edit_id} | 原问题：{old_question} | 新问题：{question[:50]}")
        
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        return jsonify({"status": "success", "msg": "修改成功"})
    except Exception as e:
        logger.error(f"编辑记录 | 失败：ID={edit_id} | 错误：{str(e)}")
        return jsonify({"status": "error", "msg": f"修改失败: {str(e)}"}), 500

# 新增：获取回收站数据
@app.route('/get_recycle', methods=['POST'])
def get_recycle():
    try:
        df = read_excel(include_recycle=True)
        df = df[df["回收站状态"] == "回收站"]
        df = df.sort_values("ID", ascending=False)
        result = df.to_dict("records")
        logger.info(f"回收站 | 获取数据 | 数量：{len(result)}")
        return jsonify(result)
    except Exception as e:
        logger.error(f"回收站 | 获取数据失败：{str(e)}")
        return jsonify([]), 500

# 新增：恢复回收站记录
@app.route('/restore_recycle', methods=['POST'])
def restore_recycle():
    try:
        backup_excel()
        restore_id = request.json.get("id")
        if not restore_id:
            return jsonify({"status": "error", "msg": "ID不能为空"})
        
        df = read_excel(include_recycle=True)
        if df[df["ID"] == int(restore_id)].empty:
            return jsonify({"status": "error", "msg": "记录不存在"})
        
        df.loc[df["ID"] == int(restore_id), "回收站状态"] = "正常"
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"回收站 | 恢复记录 | ID：{restore_id}")
        return jsonify({"status": "success", "msg": "恢复成功"})
    except Exception as e:
        logger.error(f"回收站 | 恢复失败：ID={restore_id} | 错误：{str(e)}")
        return jsonify({"status": "error", "msg": f"恢复失败: {str(e)}"}), 500

# 新增：永久删除回收站记录
@app.route('/delete_permanent', methods=['POST'])
def delete_permanent():
    try:
        backup_excel()
        del_id = request.json.get("id")
        if not del_id:
            return jsonify({"status": "error", "msg": "ID不能为空"})
        
        df = read_excel(include_recycle=True)
        df = df[df["ID"] != int(del_id)]
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"回收站 | 永久删除 | ID：{del_id}")
        return jsonify({"status": "success", "msg": "永久删除成功"})
    except Exception as e:
        logger.error(f"回收站 | 永久删除失败：ID={del_id} | 错误：{str(e)}")
        return jsonify({"status": "error", "msg": f"永久删除失败: {str(e)}"}), 500

if __name__ == '__main__':
    init_category_config()
    init_excel()
    init_user_config()  # 新增：初始化用户配置
    logger.info("系统启动 | 运维知识库 V07.5.2 服务开始运行")
    app.run(host="0.0.0.0", port=5000, debug=True)