// 种子数据脚本 — 插入默认快捷回复和自动回复
// 独立于 SQL 文件，避免 GBK 编码问题
// 使用方式: node seed.js

const { Pool } = require('pg')
const { DB } = require('./src/config')

async function seed() {
  const pool = new Pool({
    host: DB.host,
    port: DB.port,
    database: DB.database,
    user: DB.user,
    password: DB.password
  })

  console.log('  [seed] 插入默认数据...')

  // 快捷回复分组
  await pool.query(
    `INSERT INTO quick_reply_groups (id, name, sort_order) VALUES
     (1, '常用问候', 1), (2, '售前话术', 2), (3, '售后话术', 3)
     ON CONFLICT (id) DO NOTHING`
  )

  // 快捷回复
  const replies = [
    [1, '开场白', '您好，欢迎咨询！请问有什么可以帮您的？', 1],
    [1, '结束语', '感谢您的咨询，祝您生活愉快！如有其他问题，随时联系我们。', 2],
    [1, '等待回复', '您好，正在为您查询，请稍等片刻。', 3],
    [2, '产品介绍', '这款产品的主要功能是... 如果您感兴趣，可以留下联系方式，我们的销售顾问会为您详细讲解。', 1],
    [2, '价格咨询', '关于价格问题，请问您方便留个联系方式吗？我们的销售经理会为您提供详细报价。', 2],
    [3, '退换货', '关于退换货问题，请您提供订单号，我来帮您查询具体政策。', 1],
    [3, '投诉处理', '非常抱歉给您带来不好的体验，您遇到的问题我已经记录，会尽快为您处理。', 2]
  ]
  for (const [gid, title, content, sort] of replies) {
    await pool.query(
      `INSERT INTO quick_replies (group_id, title, content, sort_order)
       VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING`,
      [gid, title, content, sort]
    )
  }

  // 自动回复
  await pool.query(
    `INSERT INTO auto_replies (keyword, content, is_active, sort_order) VALUES
     ('', $1, true, 1) ON CONFLICT DO NOTHING`,
    ['您好！感谢您的留言。我们的客服会在工作时间内尽快回复您，请稍等。']
  )

  await pool.end()
  console.log('  [seed] 默认数据插入完成')
}

seed().catch(err => {
  console.error('  [seed] 失败:', err.message)
  process.exit(1)
})
