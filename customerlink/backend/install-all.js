// LinkChat 一键安装脚本
// 用法: node install-all.js
// 环境变量:
//   DB_PASSWORD - PostgreSQL 密码（默认 123456）
//   DB_HOST     - 数据库主机（默认 localhost）
//   DB_PORT     - 数据库端口（默认 5432）
//   DB_USER     - 数据库用户（默认 postgres）

const { execSync } = require('child_process')
const path = require('path')

const DB_PASSWORD = process.env.DB_PASSWORD || '123456'
const DB_HOST = process.env.DB_HOST || 'localhost'
const DB_PORT = process.env.DB_PORT || '5432'
const DB_USER = process.env.DB_USER || 'postgres'
const DB_NAME = 'customerlink'

async function run() {
  console.log('\n  ========================================')
  console.log('    LinkChat 一键安装')
  console.log('  ========================================\n')

  // 1. 创建数据库
  const psql = (cmd) => {
    try {
      const isWin = process.platform === 'win32'
      const env = { ...process.env, PGPASSWORD: DB_PASSWORD }
      if (isWin) {
        execSync(`"${cmd}"`, { env, stdio: 'pipe', shell: true })
      } else {
        execSync(cmd, { env, stdio: 'pipe', shell: true })
      }
      return true
    } catch (e) {
      return false
    }
  }

  // 查找 psql
  function findPsql() {
    const commonPaths = [
      'F:\\PostgreSQL\\bin\\psql.exe',
      'C:\\Program Files\\PostgreSQL\\18\\bin\\psql.exe',
      'C:\\Program Files\\PostgreSQL\\17\\bin\\psql.exe',
      'C:\\Program Files\\PostgreSQL\\16\\bin\\psql.exe',
      'C:\\Program Files\\PostgreSQL\\15\\bin\\psql.exe',
      'D:\\PostgreSQL\\bin\\psql.exe',
      '/usr/bin/psql',
      '/usr/local/bin/psql'
    ]
    for (const p of commonPaths) {
      try {
        require('fs').accessSync(p)
        return p
      } catch (e) { /* 不存在 */ }
    }
    return 'psql' // 尝试默认
  }

  const psqlPath = findPsql()
  const conn = `"${psqlPath}" -U ${DB_USER} -h ${DB_HOST} -p ${DB_PORT}`

  console.log('  [1/5] 创建数据库...')
  try {
    execSync(`${conn} -c "CREATE DATABASE ${DB_NAME};" 2>nul`, {
      env: { ...process.env, PGPASSWORD: DB_PASSWORD },
      stdio: 'pipe', shell: true
    })
    console.log('  ✓ 数据库已创建\n')
  } catch (e) {
    console.log('  - 数据库可能已存在，继续...\n')
  }

  const { Pool } = require('pg')
  const bcrypt = require('bcryptjs')

  const pool = new Pool({
    host: DB_HOST,
    port: parseInt(DB_PORT),
    database: DB_NAME,
    user: DB_USER,
    password: DB_PASSWORD
  })

  // 2. 创建表结构
  console.log('  [2/5] 创建数据表...')
  await pool.query(`
    CREATE TABLE IF NOT EXISTS agents (
      id          SERIAL PRIMARY KEY,
      name        VARCHAR(50) NOT NULL,
      username    VARCHAR(50) NOT NULL UNIQUE,
      password    VARCHAR(255) NOT NULL,
      avatar      VARCHAR(255) DEFAULT '',
      status      VARCHAR(20) DEFAULT 'offline',
      max_session INT DEFAULT 5,
      role        VARCHAR(20) DEFAULT 'agent',
      created_at  TIMESTAMP DEFAULT NOW(),
      updated_at  TIMESTAMP DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS visitors (
      id            SERIAL PRIMARY KEY,
      name          VARCHAR(50),
      openid        VARCHAR(100) DEFAULT '',
      channel       VARCHAR(20) DEFAULT 'simulated',
      ip            VARCHAR(45) DEFAULT '',
      user_agent    TEXT DEFAULT '',
      source_url    VARCHAR(500) DEFAULT '',
      avatar        VARCHAR(255) DEFAULT '',
      created_at    TIMESTAMP DEFAULT NOW(),
      last_visit_at TIMESTAMP DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS sessions (
      id            SERIAL PRIMARY KEY,
      visitor_id    INT NOT NULL REFERENCES visitors(id),
      agent_id      INT REFERENCES agents(id),
      status        VARCHAR(20) DEFAULT 'waiting',
      channel       VARCHAR(20) DEFAULT 'simulated',
      last_msg_at   TIMESTAMP,
      unread_count  INT DEFAULT 0,
      created_at    TIMESTAMP DEFAULT NOW(),
      closed_at     TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_agent_status ON sessions(agent_id, status);
    CREATE INDEX IF NOT EXISTS idx_sessions_visitor ON sessions(visitor_id);

    CREATE TABLE IF NOT EXISTS messages (
      id            SERIAL PRIMARY KEY,
      session_id    INT NOT NULL REFERENCES sessions(id),
      msg_id        VARCHAR(100) DEFAULT '',
      direction     VARCHAR(10) NOT NULL,
      msg_type      VARCHAR(20) DEFAULT 'text',
      content       TEXT DEFAULT '',
      media_url     VARCHAR(500) DEFAULT '',
      status        VARCHAR(20) DEFAULT 'sent',
      sender_name   VARCHAR(50) DEFAULT '',
      created_at    TIMESTAMP DEFAULT NOW()
    );
    CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

    CREATE TABLE IF NOT EXISTS quick_reply_groups (
      id          SERIAL PRIMARY KEY,
      name        VARCHAR(100) NOT NULL,
      sort_order  INT DEFAULT 0,
      created_at  TIMESTAMP DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS quick_replies (
      id          SERIAL PRIMARY KEY,
      group_id    INT NOT NULL REFERENCES quick_reply_groups(id) ON DELETE CASCADE,
      title       VARCHAR(100) NOT NULL,
      content     TEXT NOT NULL,
      sort_order  INT DEFAULT 0,
      created_at  TIMESTAMP DEFAULT NOW(),
      updated_at  TIMESTAMP DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS auto_replies (
      id            SERIAL PRIMARY KEY,
      keyword       VARCHAR(100) DEFAULT '',
      content       TEXT NOT NULL,
      is_active     BOOLEAN DEFAULT true,
      trigger_type  VARCHAR(20) DEFAULT 'no_agent',
      sort_order    INT DEFAULT 0,
      created_at    TIMESTAMP DEFAULT NOW()
    );

    CREATE TABLE IF NOT EXISTS statistics (
      id                SERIAL PRIMARY KEY,
      agent_id          INT NOT NULL REFERENCES agents(id),
      date              DATE NOT NULL,
      session_count     INT DEFAULT 0,
      msg_count         INT DEFAULT 0,
      avg_response_sec  INT DEFAULT 0,
      created_at        TIMESTAMP DEFAULT NOW(),
      UNIQUE (agent_id, date)
    );
  `)
  console.log('  ✓ 数据表创建完成\n')

  // 3. 创建管理员
  console.log('  [3/5] 创建管理员账号...')
  const adminHashed = await bcrypt.hash('admin123', 10)
  await pool.query(
    `INSERT INTO agents (name, username, password, role)
     VALUES ('管理员', 'admin', $1, 'admin')
     ON CONFLICT (username) DO UPDATE SET password = $1, role = 'admin'`,
    [adminHashed]
  )
  console.log('  ✓ 管理员 (admin / admin123)\n')

  // 4. 创建默认客服
  console.log('  [4/5] 创建默认客服账号...')
  const agents = [
    { name: '客服小王', username: 'wang' },
    { name: '客服小李', username: 'li' },
    { name: '客服小张', username: 'zhang' },
    { name: '客服小刘', username: 'liu' },
    { name: '客服小赵', username: 'zhao' }
  ]
  for (const a of agents) {
    const hashed = await bcrypt.hash('123456', 10)
    await pool.query(
      `INSERT INTO agents (name, username, password, role)
       VALUES ($1, $2, $3, 'agent')
       ON CONFLICT (username) DO NOTHING`,
      [a.name, a.username, hashed]
    )
    console.log(`  ✓ ${a.name} (${a.username} / 123456)`)
  }

  // 5. 插入默认数据
  console.log('\n  [5/5] 插入默认快捷回复与自动回复...')

  await pool.query(`
    INSERT INTO quick_reply_groups (id, name, sort_order) VALUES
      (1, '常用问候', 1), (2, '售前话术', 2), (3, '售后话术', 3)
    ON CONFLICT (id) DO NOTHING;
  `)

  await pool.query(`
    INSERT INTO quick_replies (group_id, title, content, sort_order) VALUES
      (1, '开场白', '您好，欢迎咨询！请问有什么可以帮您的？', 1),
      (1, '结束语', '感谢您的咨询，祝您生活愉快！如有其他问题，随时联系我们。', 2),
      (1, '等待回复', '您好，正在为您查询，请稍等片刻。', 3),
      (2, '产品介绍', '如果您感兴趣，可以留下联系方式，我们的销售顾问会为您详细讲解。', 1),
      (2, '价格咨询', '关于价格问题，请问您方便留个联系方式吗？', 2),
      (3, '退换货', '请您提供订单号，我来帮您查询具体政策。', 1),
      (3, '投诉处理', '非常抱歉给您带来不好的体验，我会尽快为您处理。', 2)
    ON CONFLICT DO NOTHING;
  `)

  await pool.query(`
    INSERT INTO auto_replies (trigger_type, keyword, content, is_active, sort_order) VALUES
      ('no_agent', '', '您好！感谢您的留言。客服上线后会第一时间回复您，请稍等。', true, 1)
    ON CONFLICT DO NOTHING;
  `)

  await pool.query(`
    INSERT INTO auto_replies (trigger_type, keyword, content, is_active, sort_order) VALUES
      ('welcome', '', '您好，很高兴为您服务，请问有什么可以帮助您的？', true, 1)
    ON CONFLICT DO NOTHING;
  `)

  await pool.end()

  console.log('  ✓ 默认数据插入完成\n')
  console.log('  ========================================')
  console.log('  安装完成！')
  console.log('  ========================================')
  console.log('  访客页面: http://localhost:3000/visitor')
  console.log('  客服登录: http://localhost:3000/agent')
  console.log('  管理后台: http://localhost:3000/admin')
  console.log('')
  console.log('  启动服务: npm start\n')
}

run().catch(err => {
  console.error('\n  ✗ 安装失败:', err.message)
  process.exit(1)
})
