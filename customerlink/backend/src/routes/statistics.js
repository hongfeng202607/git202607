const express = require('express')
const db = require('../db')
const { authenticate } = require('../middleware/auth')

const router = express.Router()

// 获取今日统计数据
router.get('/today', authenticate, async (req, res) => {
  try {
    const today = new Date().toISOString().split('T')[0]

    // 我的今日统计
    const myStats = await db.query(
      `SELECT * FROM statistics WHERE agent_id = $1 AND date = $2`,
      [req.agent.id, today]
    )

    // 今日全平台会话数
    const sessionsToday = await db.query(
      `SELECT COUNT(*) as count FROM sessions WHERE DATE(created_at) = $1`,
      [today]
    )

    // 今日消息数
    const msgsToday = await db.query(
      `SELECT COUNT(*) as count FROM messages WHERE DATE(created_at) = $1`,
      [today]
    )

    // 当前活跃会话数
    const activeNow = await db.query(
      `SELECT COUNT(*) as count FROM sessions WHERE status IN ('active', 'waiting')`
    )

    // 所有客服今日统计排行
    const allStats = await db.query(
      `SELECT a.name, COALESCE(s.session_count, 0) as session_count,
              COALESCE(s.msg_count, 0) as msg_count
       FROM agents a
       LEFT JOIN statistics s ON s.agent_id = a.id AND s.date = $1
       WHERE a.status = 'online'
       ORDER BY s.msg_count DESC NULLS LAST`,
      [today]
    )

    res.json({
      myStats: myStats.rows[0] || { session_count: 0, msg_count: 0, avg_response_sec: 0 },
      totalSessionsToday: parseInt(sessionsToday.rows[0].count),
      totalMessagesToday: parseInt(msgsToday.rows[0].count),
      activeSessions: parseInt(activeNow.rows[0].count),
      agentRanking: allStats.rows
    })
  } catch (err) {
    console.error('[STATS] 获取统计错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
