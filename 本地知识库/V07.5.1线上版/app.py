from flask import Flask, request, jsonify
import pandas as pd
import os
import shutil
from datetime import datetime
import json
import logging
from logging.handlers import RotatingFileHandler

app = Flask(__name__)

# ===================== 核心修复：强制使用绝对路径 =====================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXCEL_FILE = os.path.join(BASE_DIR, "运维记录.xlsx")
BACKUP_DIR = os.path.join(BASE_DIR, "备份记录")
CATEGORY_CONFIG = os.path.join(BASE_DIR, "category_config.json")
LOG_FILE = os.path.join(BASE_DIR, "operation.log")  # 新增：操作日志文件路径
# ====================================================================

# ===================== 新增：操作日志配置 =====================
def init_logger():
    """初始化操作日志记录器"""
    # 配置日志格式：时间 | 操作类型 | 操作人 | 操作内容 | 状态
    formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s', 
                                  datefmt='%Y-%m-%d %H:%M:%S')
    # 日志文件最大10MB，保留3个备份
    handler = RotatingFileHandler(LOG_FILE, maxBytes=10*1024*1024, 
                                  backupCount=3, encoding='utf-8')
    handler.setFormatter(formatter)
    
    logger = logging.getLogger('operation_log')
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return logger

logger = init_logger()
# ====================================================================

# ===================== 新增：备份文件自动清理 =====================
def clean_old_backups(keep_count=10):
    """清理旧备份，保留最近的keep_count个"""
    if not os.path.exists(BACKUP_DIR):
        return
    # 获取所有备份文件，按创建时间排序（升序：最早的在前）
    backup_files = [f for f in os.listdir(BACKUP_DIR) if f.startswith("运维记录_备份_") and f.endswith(".xlsx")]
    # 拼接完整路径并按修改时间排序
    backup_files = [os.path.join(BACKUP_DIR, f) for f in backup_files]
    backup_files.sort(key=lambda x: os.path.getmtime(x))
    
    # 超过保留数量则删除最早的
    if len(backup_files) > keep_count:
        for old_file in backup_files[:-keep_count]:
            try:
                os.remove(old_file)
                logger.info(f"备份清理 | 自动删除旧备份文件：{old_file}")
            except Exception as e:
                logger.error(f"备份清理 | 删除旧备份失败：{old_file} | 错误：{str(e)}")
# ====================================================================

# 初始化分类配置文件
def init_category_config():
    if not os.path.exists(CATEGORY_CONFIG):
        default = ["未分类", "系统故障", "网络问题", "打印机", "软件报错", "域控账号"]
        with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
            json.dump(default, f, ensure_ascii=False, indent=2)
        logger.info("初始化 | 分类配置文件创建完成")

# 读取分类
def get_categories():
    try:
        with open(CATEGORY_CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"读取分类 | 失败：{str(e)}")
        return ["未分类"]

# 保存分类（修复版）
def save_categories(cate_list):
    try:
        # 去重 + 去空，保证干净
        cate_list = [item.strip() for item in cate_list if item.strip()]
        with open(CATEGORY_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cate_list, f, ensure_ascii=False, indent=2)
        logger.info(f"分类管理 | 保存分类配置 | 分类列表：{cate_list}")
        print("✅ 分类已成功保存到 category_config.json")
    except Exception as e:
        logger.error(f"分类管理 | 保存失败：{str(e)}")
        print(f"❌ 保存分类失败: {e}")

# 备份文件夹初始化
def init_backup_dir():
    if not os.path.exists(BACKUP_DIR):
        os.mkdir(BACKUP_DIR)
        logger.info("初始化 | 备份文件夹创建完成")

# 初始化Excel文件
def init_excel():
    init_backup_dir()
    cols_new = ["ID", "分类", "问题描述", "处理方法", "备注", "记录时间"]
    if not os.path.exists(EXCEL_FILE):
        df = pd.DataFrame(columns=cols_new)
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info("初始化 | Excel文件创建完成")
        return

    df = pd.read_excel(EXCEL_FILE, engine="openpyxl").fillna("")
    for c in cols_new:
        if c not in df.columns:
            df[c] = ""
    df = df[cols_new]
    df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")

# 备份Excel文件（新增：备份后自动清理）
def backup_excel():
    if not os.path.exists(EXCEL_FILE):
        return
    try:
        t = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak_path = os.path.join(BACKUP_DIR, f"运维记录_备份_{t}.xlsx")
        shutil.copyfile(EXCEL_FILE, bak_path)
        logger.info(f"备份操作 | 生成备份文件：{bak_path}")
        # 备份后自动清理旧文件
        clean_old_backups(keep_count=10)
    except Exception as e:
        logger.error(f"备份操作 | 失败：{str(e)}")
        print(f"备份Excel失败: {e}")

# 实时读取Excel数据
def read_excel():
    try:
        df = pd.read_excel(EXCEL_FILE, engine="openpyxl")
        df = df.fillna("")
        df["ID"] = pd.to_numeric(df["ID"], errors='coerce').fillna(0).astype(int)
        return df
    except Exception as e:
        logger.error(f"读取Excel | 失败：{str(e)}")
        print(f"读取Excel失败: {e}")
        return pd.DataFrame(columns=["ID", "分类", "问题描述", "处理方法", "备注", "记录时间"])

# 首页路由
@app.route('/')
def index():
    with open("index.html", encoding="utf-8") as f:
        return f.read()

# 获取分类列表接口
@app.route('/get_cate', methods=['POST'])
def api_get_cate():
    try:
        cate_list = get_categories()
        logger.info(f"分类查询 | 获取分类列表：{cate_list}")
        return jsonify(cate_list)
    except Exception as e:
        logger.error(f"分类查询 | 失败：{str(e)}")
        return jsonify(["未分类"])

# 保存分类配置接口（修复版）
@app.route('/save_cate', methods=['POST'])
def api_save_cate():
    try:
        cate_list = request.json.get("list", [])
        save_categories(cate_list)  # 强制写入文件
        return jsonify({"status": "success"})
    except Exception as e:
        logger.error(f"分类保存接口 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": str(e)}), 500

# 搜索接口
@app.route('/search', methods=['POST'])
def search():
    try:
        data = request.json
        keyword = data.get("keyword", "").strip()
        cate = data.get("cate", "全部")
        df = read_excel()

        if cate != "全部":
            df = df[df["分类"] == cate]

        if keyword:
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

# ===================== 新增：清空搜索接口（配合前端一键清空） =====================
@app.route('/clear_search', methods=['POST'])
def clear_search():
    try:
        # 返回空关键词+全部分类的搜索结果（即全部数据）
        df = read_excel()
        df = df.sort_values("ID", ascending=False)
        result = df.to_dict("records")
        logger.info("搜索操作 | 一键清空搜索条件，返回全部数据")
        return jsonify(result)
    except Exception as e:
        logger.error(f"清空搜索 | 失败：{str(e)}")
        return jsonify([]), 500
# ====================================================================

# 新增记录接口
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

        df = read_excel()
        new_id = 1 if df.empty else int(df["ID"].max()) + 1
        now_time = datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")

        new_row = {
            "ID": new_id,
            "分类": cate,
            "问题描述": question,
            "处理方法": solution,
            "备注": remark,
            "记录时间": now_time
        }

        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"新增记录 | 成功 | ID：{new_id} | 分类：{cate} | 问题：{question[:50]}")  # 截断长文本
        return jsonify({"status": "success", "msg": f"保存成功 ID:{new_id}"})
    except Exception as e:
        logger.error(f"新增记录 | 失败：{str(e)}")
        return jsonify({"status": "error", "msg": f"保存失败: {str(e)}"}), 500

# 删除记录接口
@app.route('/del', methods=['POST'])
def delete():
    try:
        backup_excel()
        del_id = request.json.get("id")
        if not del_id:
            logger.warning("删除记录 | 失败：ID为空")
            return jsonify({"status": "error", "msg": "ID不能为空"})
        
        df = read_excel()
        # 记录删除前的信息
        del_row = df[df["ID"] == int(del_id)]
        del_question = del_row["问题描述"].values[0][:50] if not del_row.empty else "未知"
        df = df[df["ID"] != int(del_id)]
        df.to_excel(EXCEL_FILE, index=False, engine="openpyxl")
        logger.info(f"删除记录 | 成功 | ID：{del_id} | 问题：{del_question}")
        return jsonify({"status": "success", "msg": "删除成功"})
    except Exception as e:
        logger.error(f"删除记录 | 失败：ID={del_id} | 错误：{str(e)}")
        return jsonify({"status": "error", "msg": f"删除失败: {str(e)}"}), 500

# 编辑记录接口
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

        df = read_excel()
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

if __name__ == '__main__':
    init_category_config()
    init_excel()
    logger.info("系统启动 | 运维知识库服务开始运行")
    app.run(host="0.0.0.0", port=5000, debug=True)