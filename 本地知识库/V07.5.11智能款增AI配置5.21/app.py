# ===================== 智行知识库 V07.5.11 — 入口 =====================
import os
import uuid
from flask import Flask

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def create_app():
    app = Flask(__name__, static_folder="uploads", static_url_path="/upload")
    app.config['SECRET_KEY'] = 'super-secret-key-' + str(uuid.uuid4())
    app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, "uploads")
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    # 注册蓝图
    from blueprints.auth import auth_bp
    from blueprints.knowledge import knowledge_bp
    from blueprints.ai import ai_bp
    from blueprints.attachment import attachment_bp
    from blueprints.category import category_bp
    from blueprints.role import role_bp
    from blueprints.data_permission import data_permission_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(knowledge_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(attachment_bp)
    app.register_blueprint(category_bp)
    app.register_blueprint(role_bp)
    app.register_blueprint(data_permission_bp)

    # 首页路由
    @app.route('/')
    def index():
        with open(os.path.join(BASE_DIR, "index.html"), encoding="utf-8") as f:
            return f.read()

    return app

app = create_app()

if __name__ == '__main__':
    from blueprints.db import get_db_connection, init_rbac, init_sadmin, init_database_data, auto_import_excel, logger
    get_db_connection()      # 建表
    init_rbac()               # 初始化 RBAC 角色和权限
    init_sadmin()             # 初始化超级管理员
    init_database_data()      # 初始化默认数据
    auto_import_excel()       # 自动导入Excel
    logger.info("服务启动成功")
    app.run(host="0.0.0.0", port=8901, debug=False, use_reloader=False)
