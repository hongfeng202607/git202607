import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import sqlite3
from datetime import datetime
import os
import sys
import openpyxl
from openpyxl import Workbook

# ==============================================
# ✅ 强制锁死：数据库必须在 【程序文件夹的上一级】
# ==============================================
# 程序所在目录（Database Management 文件夹）
APP_FOLDER = os.path.dirname(os.path.abspath(sys.argv[0]))

# 上一级（真正的根目录）
ROOT_FOLDER = os.path.dirname(APP_FOLDER)

# ✅ 锁死数据库路径：根目录 / 运维记录.db
DB_PATH = os.path.join(ROOT_FOLDER, "运维记录.db")

# ✅ 导出目录：根目录 / 导出文件
EXPORT_DIR = os.path.join(ROOT_FOLDER, "导出文件")
os.makedirs(EXPORT_DIR, exist_ok=True)

# ===================== 初始化表 =====================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS operation_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            question TEXT,
            solution TEXT,
            remark TEXT,
            record_time TEXT,
            recycle_status TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_db()

# ===================== 导出 Excel =====================
def export_excel():
    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("SELECT id, category, question, solution, remark, record_time FROM operation_records WHERE recycle_status='正常'")
        rows = cur.fetchall()
        conn.close()

        wb = Workbook()
        ws = wb.active
        ws.title = "数据"
        ws.append(["ID", "分类", "问题描述", "处理方法", "备注", "记录时间"])
        for row in rows:
            ws.append(row)

        t = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"运维记录_导出_{t}.xlsx"
        save_path = os.path.join(EXPORT_DIR, filename)
        wb.save(save_path)

        messagebox.showinfo("成功", f"文件已保存到：\n{save_path}")
    except Exception as e:
        messagebox.showerror("错误", str(e))

# ===================== 清空数据 =====================
def clear_all_data():
    if not messagebox.askyesno("警告", "确定要清空【正确数据库】所有数据？\n此操作不可恢复！"):
        return

    try:
        # 只操作正确的数据库
        conn = sqlite3.connect(DB_PATH)
        conn.execute("DELETE FROM operation_records")
        conn.execute("DELETE FROM sqlite_sequence WHERE name='operation_records'")
        conn.commit()
        conn.close()

        conn2 = sqlite3.connect(DB_PATH)
        conn2.execute("VACUUM")
        conn2.commit()
        conn2.close()

        messagebox.showinfo("完成", "✅ 正确数据库已清空！")
    except Exception as e:
        messagebox.showerror("错误", str(e))

# ===================== 导入 Excel + 进度条 =====================
def import_excel():
    file_path = filedialog.askopenfilename(filetypes=[("Excel 文件", "*.xlsx")])
    if not file_path:
        return

    try:
        wb = openpyxl.load_workbook(file_path)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) <= 1:
            messagebox.showwarning("提示", "无数据")
            return

        data_rows = rows[1:]
        total = len(data_rows)
        success = 0
        fails = []

        # 进度条窗口
        pwin = tk.Toplevel(root)
        pwin.title("导入进度")
        pwin.geometry("400x120")
        pwin.resizable(0, 0)
        pwin.grab_set()

        label = ttk.Label(pwin, text="读取中...")
        label.pack(pady=10)
        bar = ttk.Progressbar(pwin, length=350, maximum=total)
        bar.pack()

        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()

        for i, row in enumerate(data_rows):
            try:
                cat = str(row[1]) if len(row) > 1 and row[1] else "未分类"
                q = str(row[2]) if len(row) > 2 and row[2] else ""
                sol = str(row[3]) if len(row) > 3 and row[3] else ""
                rem = str(row[4]) if len(row) > 4 and row[4] else ""
                rt = str(row[5]) if len(row) > 5 and row[5] else datetime.now().strftime("%Y年%m月%d日 %H时%M分%S秒")

                cur.execute('''INSERT INTO operation_records
                    (category, question, solution, remark, record_time, recycle_status)
                    VALUES (?,?,?,?,?,?)''', (cat, q, sol, rem, rt, "正常"))
                success += 1
            except Exception as e:
                fails.append(f"第{i+2}行：{str(e)}")

            bar["value"] = i + 1
            label.config(text=f"已导入 {i+1}/{total}")
            pwin.update()

        conn.commit()
        conn.close()
        pwin.destroy()

        msg = f"导入完成\n总数：{total}\n成功：{success}\n失败：{len(fails)}"
        if fails:
            msg += "\n\n失败：\n" + "\n".join(fails[:10])
        messagebox.showinfo("结果", msg)
    except Exception as e:
        messagebox.showerror("失败", str(e))

# ===================== 界面 =====================
root = tk.Tk()
root.title("Database Management")
root.geometry("460x330")
root.resizable(False, False)

frame = ttk.Frame(root, padding=35)
frame.pack(fill=tk.BOTH, expand=True)

ttk.Label(frame, text="Excel 数据库管理工具", font=("微软雅黑", 16, "bold")).pack(pady=18)
ttk.Button(frame, text="📤 导出 Excel", command=export_excel).pack(fill=tk.X, pady=9)
ttk.Button(frame, text="📥 导入 Excel", command=import_excel).pack(fill=tk.X, pady=9)
ttk.Button(frame, text="🗑️ 清空所有数据", command=clear_all_data).pack(fill=tk.X, pady=9)

root.mainloop()