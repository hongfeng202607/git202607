# ===================== SQLite 恢复脚本 =====================
# 用法：
#   双击运行，选备份文件恢复
#   或拖拽 .db 备份文件到这个脚本上
#
# 注意：恢复会覆盖当前工作目录下的 KnowledgeBase.db，请谨慎操作！

import os
import sys
import shutil

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(BASE_DIR, "Backup")
DB_FILE = os.path.join(BASE_DIR, "KnowledgeBase.db")


def list_backups():
    if not os.path.exists(BACKUP_DIR):
        return []
    files = [f for f in os.listdir(BACKUP_DIR) if f.endswith('.db') and f.startswith('自动备份_')]
    files.sort(reverse=True)
    return files


def restore_database(db_file):
    """用 shutil.copy2 覆盖当前数据库文件"""
    if not os.path.exists(db_file):
        print(f"[FAIL] 备份文件不存在：{db_file}")
        input("\n按 Enter 键退出...")
        return

    print(f"正在从以下文件恢复：")
    print(f"  {db_file}")
    print(f"  (大小: {os.path.getsize(db_file) / 1024:.0f} KB)")
    print()
    print("⚠  警告：此操作将覆盖当前数据库 KnowledgeBase.db！")
    print("  当前数据库的所有未备份数据将丢失。")
    confirm = input("确认恢复？(输入 YES 确认): ").strip()
    if confirm != "YES":
        print("已取消")
        input("\n按 Enter 键退出...")
        return

    try:
        shutil.copy2(db_file, DB_FILE)
        print(f"[OK] 恢复成功！")
        print(f"  已覆盖: {DB_FILE}")
    except Exception as e:
        print(f"[FAIL] 恢复失败: {e}")

    input("\n按 Enter 键退出...")


if __name__ == "__main__":
    # 支持拖拽文件
    if len(sys.argv) > 1:
        db_file = sys.argv[1]
        if os.path.exists(db_file):
            restore_database(db_file)
            sys.exit(0)

    # 交互模式
    backups = list_backups()
    if not backups:
        print("未找到任何备份文件 (.db)")
        print(f"备份文件夹: {BACKUP_DIR}")
        input("\n按 Enter 键退出...")
        sys.exit(0)

    print("可用的备份文件：")
    print("-" * 60)
    for i, f in enumerate(backups[:20], 1):
        size = os.path.getsize(os.path.join(BACKUP_DIR, f))
        print(f"  [{i}] {f}  ({size/1024:.0f} KB)")
    print("-" * 60)
    print("  [0] 取消")

    try:
        choice = input("\n请输入编号选择要恢复的备份: ").strip()
        if choice == "0" or not choice:
            sys.exit(0)
        idx = int(choice) - 1
        if 0 <= idx < len(backups):
            db_file = os.path.join(BACKUP_DIR, backups[idx])
            print()
            restore_database(db_file)
        else:
            print("无效编号")
            input("按 Enter 退出...")
    except (ValueError, EOFError):
        print("已取消")
