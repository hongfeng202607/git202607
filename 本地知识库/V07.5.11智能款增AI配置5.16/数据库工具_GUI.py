import sqlite3
import pandas as pd
import os
import sys
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox

# -------------------------- 配置 --------------------------
DB_NAME = "KnowledgeBase.db"
APP_NAME = "智行知识库V07.5.11数据库管理台"
LOGO_PATH = "logo.ico"

# -------------------------- 导出 --------------------------
def export_excel():
    try:
        conn = sqlite3.connect(DB_NAME)
        df = pd.read_sql('''
            SELECT id AS ID,category AS 分类,submitter AS 创建人,question AS 标题,solution AS 核心内容,remark AS 补充说明,record_time AS 记录时间
            FROM operation_records WHERE recycle_status='正常'
        ''', conn)
        conn.close()

        if df.empty:
            messagebox.showinfo("提示", "无数据可导出")
            return

        filename = f"知识记录_导出_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        df.to_excel(filename, index=False, engine="openpyxl")
        messagebox.showinfo("成功", f"导出完成：\n{filename}")
    except Exception as e:
        messagebox.showerror("错误", f"导出失败：{str(e)}")

# -------------------------- 导入 --------------------------
def import_excel():
    path = filedialog.askopenfilename(title="选择Excel", filetypes=[("Excel文件", "*.xlsx;*.xls")])
    if not path:
        return

    try:
        df = pd.read_excel(path, engine="openpyxl").fillna("")
        if df.empty:
            messagebox.showwarning("警告", "Excel无数据")
            return

        conn = sqlite3.connect(DB_NAME)
        success = 0
        for _, row in df.iterrows():
            try:
                conn.execute('''
                    INSERT INTO operation_records
                    (category, submitter, question, solution, remark, record_time, recycle_status)
                    VALUES (?,?,?,?,?,?,?)
                ''', (
                    row.get("分类", "默认分类"),
                    row.get("创建人", ""),
                    row.get("标题", ""),
                    row.get("核心内容", ""),
                    row.get("补充说明", ""),
                    row.get("记录时间", datetime.now().strftime("%Y年%m月%d日 %H时%M分%S")),
                    "正常"
                ))
                success += 1
            except:
                continue

        conn.commit()
        conn.close()
        messagebox.showinfo("完成", f"导入成功：{success} 条")
    except Exception as e:
        messagebox.showerror("错误", f"导入失败：{str(e)}")

# -------------------------- 清空表 --------------------------
def clear_table():
    if not messagebox.askyesno("⚠️ 危险操作",
                               "确定要清空所有【知识记录】吗？\n此操作不可恢复！"):
        return
    try:
        conn = sqlite3.connect(DB_NAME)
        conn.execute("DELETE FROM operation_records")
        conn.commit()
        conn.close()
        messagebox.showinfo("✅ 已清空", "所有知识记录已清空")
    except Exception as e:
        messagebox.showerror("错误", f"清空失败：{str(e)}")

# -------------------------- GUI 主界面 --------------------------
def main():
    root = tk.Tk()
    root.title(APP_NAME)
    root.geometry("520x320")
    root.resizable(False, False)

    # 加载LOGO
    if os.path.exists(LOGO_PATH):
        try:
            icon = tk.PhotoImage(file=LOGO_PATH)
            root.iconphoto(True, icon)
        except:
            pass

    # 标题
    tk.Label(root, text=APP_NAME, font=("微软雅黑", 16, "bold")).pack(pady=18)

    # 按钮
    frame = tk.Frame(root)
    frame.pack(pady=10)

    btn_style = {"width":26, "height":2, "font":("微软雅黑", 10)}

    tk.Button(frame, text="导出数据到 Excel", **btn_style, command=export_excel).grid(row=0, column=0, padx=6, pady=6)
    tk.Button(frame, text="从 Excel 导入数据", **btn_style, command=import_excel).grid(row=0, column=1, padx=6, pady=6)
    tk.Button(frame, text="清空【知识记录】数据", **btn_style, bg="#ff4444", fg="white", command=clear_table).grid(row=1, column=0, padx=6, pady=6)
    tk.Button(frame, text="退出程序", **btn_style, command=root.quit).grid(row=1, column=1, padx=6, pady=6)

    root.mainloop()

if __name__ == "__main__":
    main()
