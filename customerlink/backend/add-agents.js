// 批量添加客服 — 直接运行即可
// 使用方式: node add-agents.js

const { Pool } = require('pg')
const bcrypt = require('bcryptjs')

async function run() {
  const pool = new Pool({
    host: process.env.DB_HOST || 'localhost',
    port: parseInt(process.env.DB_PORT || '5432'),
    database: process.env.DB_NAME || 'customerlink',
    user: process.env.DB_USER || 'postgres',
    password: process.env.DB_PASSWORD || '123456'
  })

  const agents = [
    { name: '客服小王', username: 'wang', password: '123456' },
    { name: '客服小李', username: 'li', password: '123456' },
    { name: '客服小张', username: 'zhang', password: '123456' },
    { name: '客服小刘', username: 'liu', password: '123456' },
    { name: '客服小赵', username: 'zhao', password: '123456' }
  ]

  console.log('  批量创建客服:\n')
  for (const a of agents) {
    const hashed = await bcrypt.hash(a.password, 10)
    try {
      const r = await pool.query(
        `INSERT INTO agents (name, username, password) VALUES ($1, $2, $3)
         ON CONFLICT (username) DO NOTHING RETURNING id`,
        [a.name, a.username, hashed]
      )
      if (r.rows.length > 0) {
        console.log(`  ✓ ${a.name} (${a.username}) — 密码: ${a.password}`)
      } else {
        console.log(`  - ${a.name} (${a.username}) — 已存在`)
      }
    } catch (e) {
      console.log(`  ✗ ${a.username}: ${e.message}`)
    }
  }

  console.log('\n  全部客服账号创建完成')
  console.log('  登录地址: http://localhost:3000/agent')
  await pool.end()
}

run()
