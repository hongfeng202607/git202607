// 首次安装脚本 — 创建数据库表结构和默认管理员
// 使用方式: node setup.js

const { execSync } = require('child_process')
const path = require('path')

async function run() {
  console.log('\n  LinkChat 安装初始化\n')
  console.log('  1. 请确保 PostgreSQL 已启动')
  console.log('  2. 请确保已创建数据库 (createdb customerlink)\n')

  // 执行迁移
  const migrationFile = path.join(__dirname, 'migrations/001_init.sql')
  const password = process.env.DB_PASSWORD || 'postgres'
  const user = process.env.DB_USER || 'postgres'

  try {
    console.log('  创建数据表...')
    execSync(
      `set PGPASSWORD=${password}&& psql -U ${user} -d customerlink -f "${migrationFile}"`,
      { stdio: 'inherit', shell: true }
    )
    console.log('  ✓ 数据表创建成功\n')
  } catch (e) {
    console.log('  ✗ 数据表创建失败，可能已存在\n')
  }

  // 创建管理员账号
  try {
    console.log('  创建管理员账号...')
    const bcrypt = require('bcryptjs')
    const { Pool } = require('pg')
    const pool = new Pool({
      host: 'localhost',
      port: 5432,
      database: 'customerlink',
      user: user,
      password: password
    })

    const hashed = await bcrypt.hash('admin123', 10)
    await pool.query(
      `INSERT INTO agents (name, username, password) VALUES ($1, $2, $3)
       ON CONFLICT (username) DO UPDATE SET password = $3`,
      ['管理员', 'admin', hashed]
    )
    await pool.end()
    console.log('  ✓ 管理员账号创建成功\n')
  } catch (e) {
    console.log('  ✗ 创建管理员失败:', e.message, '\n')
  }

  console.log('  ─────────────────────')
  console.log('  管理员登录信息:')
  console.log('  账号: admin')
  console.log('  密码: admin123')
  console.log('  ─────────────────────')
  console.log('  启动服务: npm start\n')
}

run()
