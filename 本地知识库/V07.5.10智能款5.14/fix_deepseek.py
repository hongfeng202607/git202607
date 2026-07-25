import sqlite3
conn = sqlite3.connect('运维记录.db')
conn.execute("UPDATE sys_config SET value='https://api.deepseek.com/v1/chat/completions' WHERE key='ai_api_url'")
conn.execute("UPDATE sys_config SET value='deepseek-chat' WHERE key='ai_model'")
conn.commit()
rows = conn.execute('SELECT key, value FROM sys_config').fetchall()
for r in rows:
    print(f'{r[0]} = {r[1]}')
conn.close()
