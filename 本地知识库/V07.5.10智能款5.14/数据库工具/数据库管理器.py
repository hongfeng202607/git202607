import sqlite3
import pandas as pd
from datetime import datetime
import os
import time
import sys

# 进度条
def print_progress_bar(iteration, total, prefix='导入进度', suffix='完成', length=40, fill='█'):
    percent = ("{0:.1f}").format(100 * (iteration / float(total)))
    filled_length = int(length * iteration // total)
    bar = fill * filled_length + '-' * (length - filled_length)
    print(f'\r{prefix} |{bar}| {percent}% {suffix}', end='')
    if iteration == total:
        print()

conn = sqlite3.connect("运维记录.db")

# 拖拽文件支持
excel_path_from_drop = None
if len(sys.argv) > 1:
    excel_path_from_drop = sys.argv[1]
    if excel_path_from_drop.endswith(('.xlsx', '.xls')):
        print("✅ 检测到拖拽的 Excel 文件，自动进入导入功能...")
        c = "2"
    else:
        print("⚠️  拖入的不是 Excel 文件")
        c = None
else:
    c = None

# 主菜单（精简版）
while True:
    if c is None:
        print("\n===== 运维知识库 · 导入导出工具 =====")
        print("1. 导出数据到 Excel")
        print("2. 从 Excel 导入（支持拖拽）")
        print("3. 清空所有数据（危险）")
        print("0. 退出")
        c = input("请输入选项：")

    # 1. 导出
    if c == "1":
        t = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"运维记录_导出_{t}.xlsx"
        df = pd.read_sql("""
            SELECT id AS ID,category AS 分类,submitter AS 提交人,question AS 问题描述,solution AS 处理方法,remark AS 备注,record_time AS 记录时间
            FROM operation_records WHERE recycle_status='正常'
        """, conn)
        df.to_excel(name, index=False, engine="openpyxl")
        print("✅ 已导出：", name)
        c = None

    # 2. 导入（带进度条 + 拖拽）
    elif c == "2":
        print("\n========================================")
        print(" 📂 导入模式（直接把 Excel 拖到本工具上运行）")
        print("========================================\n")

        if excel_path_from_drop:
            excel_file = excel_path_from_drop
            print(f"📂 自动路径：{excel_file}")
        else:
            excel_file = input("请输入 Excel 路径（可拖入窗口）：").strip().strip('"').strip("'")

        if not os.path.exists(excel_file):
            print(f"❌ 文件不存在")
            c = None
            excel_path_from_drop = None
            continue

        try:
            df = pd.read_excel(excel_file, engine="openpyxl").fillna("")
            if df.empty:
                print("❌ Excel 无数据")
                c = None
                excel_path_from_drop = None
                continue

            total = len(df)
            success = 0
            fail = 0
            start_time = time.time()
            print(f"\n📊 共 {total} 条，开始导入...")
            print_progress_bar(0, total)

            for idx, (_, row) in enumerate(df.iterrows()):
                try:
                    conn.execute('''
                        INSERT INTO operation_records
                        (category, submitter, question, solution, remark, record_time, recycle_status)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    ''', (
                        row.get("分类", "未分类"),
                        row.get("提交人", ""),
                        row.get("问题描述", ""),
                        row.get("处理方法", ""),
                        row.get("备注", ""),
                        row.get("记录时间", datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")),
                        "正常"
                    ))
                    conn.commit()
                    success += 1
                except:
                    fail += 1
                print_progress_bar(idx + 1, total)

            print(f"\n🎉 导入完成！成功：{success} 条 | 失败：{fail} 条")

        except Exception as e:
            print(f"\n❌ 导入失败：{e}")

        c = None
        excel_path_from_drop = None

    # 3. 清空数据
    elif c == "3":
        print("\n⚠️  确认清空所有数据？(y/n)")
        if input("请确认：").lower() == "y":
            try:
                conn.execute("DELETE FROM operation_records")
                conn.commit()
                print("✅ 已清空所有数据")
            except Exception as e:
                print(f"❌ 清空失败：{e}")
        else:
            print("ℹ️ 已取消")
        c = None

    # 0. 退出
    elif c == "0":
        break

conn.close()