const { Pool } = require('pg')
const { DB } = require('./config')

const pool = new Pool({
  host: DB.host,
  port: DB.port,
  database: DB.database,
  user: DB.user,
  password: DB.password,
  max: 20,
  idleTimeoutMillis: 30000
})

pool.on('error', (err) => {
  console.error('[DB] 数据库连接池异常:', err.message)
})

// 执行 SQL 查询
async function query(text, params) {
  const start = Date.now()
  const res = await pool.query(text, params)
  const duration = Date.now() - start
  if (duration > 1000) {
    console.warn(`[DB] 慢查询 (${duration}ms):`, text.substring(0, 80))
  }
  return res
}

// 获取单个连接（用于事务）
async function getClient() {
  const client = await pool.connect()
  return client
}

module.exports = { pool, query, getClient }
