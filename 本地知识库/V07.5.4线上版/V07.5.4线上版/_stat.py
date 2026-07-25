import sqlite3
conn = sqlite3.connect('运维记录.db')
cur = conn.cursor()

cur.execute("SELECT COUNT(*) FROM records WHERE recycle_status='正常'")
total = cur.fetchone()[0]

cur.execute("SELECT COUNT(*) FROM records WHERE recycle_status='回收站'")
recycled = cur.fetchone()[0]

cur.execute('SELECT name FROM category_config')
cats = [row[0] for row in cur.fetchall()]

conn.close()

print(f'总记录:{total}')
print(f'回收站:{recycled}')
print(f'分类数:{len(cats)}')
print(f'分类列表:{cats}')
