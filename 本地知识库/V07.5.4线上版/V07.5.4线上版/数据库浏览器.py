import sqlite3
import pandas as pd
from datetime import datetime
import os
import time

# 进度条依赖（Python 自带，无需安装）
def print_progress_bar(iteration, total, prefix='导入进度', suffix='完成', length=40, fill='█'):
    percent = ("{0:.1f}").format(100 * (iteration / float(total)))
    filled_length = int(length * iteration // total)
    bar = fill * filled_length + '-' * (length - filled_length)
    print(f'\r{prefix} |{bar}| {percent}% {suffix}', end='')
    if iteration == total:
        print()

conn = sqlite3.connect("运维记录.db")

while True:
    print("\n===== 运维记录数据库浏览器 =====")
    print("1. 查看全部数据")
    print("2. 查看回收站")
    print("3. 按ID查看单条")
    print("4. 导出Excel")
    print("5. 从Excel导入（可拖拽/带进度条）")
    print("6. 清空所有数据（保留表结构）")
    print("0. 退出")
    c = input("请输入选项：")

    if c == "1":
        df = pd.read_sql("SELECT * FROM operation_records WHERE recycle_status='正常'", conn)
        print(df.to_string(index=False))

    elif c == "2":
        df = pd.read_sql("SELECT * FROM operation_records WHERE recycle_status='回收站'", conn)
        print(df.to_string(index=False))

    elif c == "3":
        id = input("输入ID：")
        df = pd.read_sql(f"SELECT * FROM operation_records WHERE id={id}", conn)
        print(df.to_string(index=False))

    elif c == "4":
        t = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"运维记录_导出_{t}.xlsx"
        df = pd.read_sql("""
            SELECT id AS ID,category AS 分类,question AS 问题描述,solution AS 处理方法,remark AS 备注,record_time AS 记录时间
            FROM operation_records WHERE recycle_status='正常'
        """, conn)
        df.to_excel(name, index=False, engine="openpyxl")
        print("✅ 已导出：", name)

    # ===================== 带进度条的导入功能 =====================
    elif c == "5":
        print("\nℹ️  使用方法：直接把 Excel 文件拖到本窗口，或输入完整路径，按回车")
        excel_file = input("Excel路径：").strip().strip('"')

        if not os.path.exists(excel_file):
            print(f"❌ 文件不存在：{excel_file}")
            continue

        try:
            print(f"正在读取：{excel_file}")
            df = pd.read_excel(excel_file, engine="openpyxl").fillna("")

            if df.empty:
                print("❌ Excel里没有数据！")
                continue

            total = len(df)
            success = 0
            fail = 0
            start_time = time.time()

            print(f"\n📊 共检测到 {total} 条数据，开始导入...")
            print_progress_bar(0, total)

            for idx, (_, row) in enumerate(df.iterrows()):
                try:
                    conn.execute('''
                        INSERT INTO operation_records
                        (category, question, solution, remark, record_time, recycle_status)
                        VALUES (?, ?, ?, ?, ?, ?)
                    ''', (
                        row.get("分类", "未分类"),
                        row.get("问题描述", ""),
                        row.get("处理方法", ""),
                        row.get("备注", ""),
                        row.get("记录时间", datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")),
                        "正常"
                    ))
                    conn.commit()
                    success += 1
                except Exception as e:
                    fail += 1

                # 更新进度条
                print_progress_bar(idx + 1, total)

            # 结束统计
            cost_time = round(time.time() - start_time, 2)
            print(f"\n🎉 导入完成！耗时：{cost_time} 秒")
            print(f"✅ 成功：{success} 条  |  ❌ 失败：{fail} 条")

        except Exception as e:
            print(f"\n❌ 导入出错：{e}")

    # ===================== 清空数据 =====================
    elif c == "6":
        print("\n⚠️  危险操作：将删除【所有数据】，表结构保持不变！")
        confirm = input("确定要清空吗？(y/n)：")
        if confirm.lower() == "y":
            try:
                conn.execute("DELETE FROM operation_records")
                conn.commit()
                print("✅ 已清空所有数据！")
            except Exception as e:
                print(f"❌ 清空失败：{e}")
        else:
            print("ℹ️ 已取消清空")

    elif c == "0":
        break

conn.close()