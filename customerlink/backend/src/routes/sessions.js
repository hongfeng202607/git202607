const express = require('express')
const db = require('../db')
const { authenticate } = require('../middleware/auth')
const logger = require('../logger')

const router = express.Router()

// 获取在线访客集合（在 socket.js 中维护）
function getConnectedVisitors() {
  try {
    return require('../socket').connectedVisitors || new Set()
  } catch { return new Set() }
}

// 获取当前客服的活跃会话列表
router.get('/active', authenticate, async (req, res) => {
  try {
    const onlineVisitors = getConnectedVisitors()
    const result = await db.query(
      `SELECT s.*, v.name as visitor_name, v.channel, v.province, v.city, v.avatar as visitor_avatar, v.province, v.city,
        g.name as skill_group_name,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') as offline_msg_count
       FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN skill_groups g ON g.id = s.skill_group_id
       WHERE s.agent_id = $1 AND s.status IN ('active', 'waiting')
       ORDER BY s.last_msg_at DESC NULLS LAST, s.created_at DESC`,
      [req.agent.id]
    )
    const rows = result.rows.map(r => ({
      ...r,
      visitor_online: onlineVisitors.has(String(r.visitor_id))
    }))
    res.json(rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取所有等待分配的会话
router.get('/waiting', authenticate, async (req, res) => {
  try {
    // 管理员不显示等待会话
    if (req.agent.role === 'admin') return res.json([])
    const onlineVisitors = getConnectedVisitors()
    const result = await db.query(
      `SELECT s.*, v.name as visitor_name, v.channel, v.province, v.city,
        g.name as skill_group_name,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') as offline_msg_count
       FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN skill_groups g ON g.id = s.skill_group_id
       WHERE s.status = 'waiting' AND s.agent_id IS NULL
       ORDER BY s.created_at`
    )
    const rows = result.rows.map(r => ({
      ...r,
      visitor_online: onlineVisitors.has(String(r.visitor_id))
    }))
    res.json(rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 客服接起会话
router.post('/:id/take', authenticate, async (req, res) => {
  try {
    if (req.agent.role === 'admin') {
      return res.status(403).json({ error: '管理员不可接起会话' })
    }
    await db.query(
      `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2 AND status = 'waiting'`,
      [req.agent.id, req.params.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 关闭会话
router.post('/:id/close', authenticate, async (req, res) => {
  try {
    await db.query(
      `UPDATE sessions SET status = 'closed', closed_at = NOW() WHERE id = $1 AND agent_id = $2`,
      [req.params.id, req.agent.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 转接会话给其他客服
router.post('/:id/transfer', authenticate, async (req, res) => {
  try {
    const { targetAgentId } = req.body
    await db.query(
      `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2 AND agent_id = $3`,
      [targetAgentId, req.params.id, req.agent.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取客服的已关闭会话列表（历史记录）
router.get('/closed', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      `SELECT s.*, v.name as visitor_name, v.channel, v.province, v.city,
        g.name as skill_group_name,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction != 'system') as msg_count
       FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN skill_groups g ON g.id = s.skill_group_id
       WHERE s.agent_id = $1 AND s.status = 'closed' AND s.deleted_at IS NULL
       ORDER BY s.closed_at DESC
       LIMIT 50`,
      [req.agent.id]
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除历史会话（仅允许删除已关闭的会话）
router.delete('/:id', authenticate, async (req, res) => {
  const client = await db.getClient()
  try {
    await client.query('BEGIN')
    // 先删消息（外键约束）
    // 软删除：标记 deleted_at，保留数据用于统计
    const result = await client.query(
      `UPDATE sessions SET deleted_at = NOW() WHERE id = $1 AND agent_id = $2 AND status = 'closed'
       RETURNING id`,
      [req.params.id, req.agent.id]
    )
    await client.query('COMMIT')
    if (result.rows.length === 0) {
      return res.status(404).json({ error: '会话不存在或无权删除' })
    }
    res.json({ success: true })
  } catch (err) {
    await client.query('ROLLBACK')
    logger.error('[SESSIONS] 删除历史会话错误:', err)
    res.status(500).json({ error: '服务器错误' })
  } finally {
    client.release()
  }
})

// 获取会话历史消息
router.get('/:id/messages', authenticate, async (req, res) => {
  try {
    // 标记已读
    await db.query(
      'UPDATE sessions SET unread_count = 0 WHERE id = $1 AND agent_id = $2',
      [req.params.id, req.agent.id]
    )
    const result = await db.query(
      `SELECT * FROM messages WHERE session_id = $1 ORDER BY created_at LIMIT 200`,
      [req.params.id]
    )
    const onlineVisitors = getConnectedVisitors()
    const rows = result.rows.map(r => ({
      ...r,
      visitor_online: onlineVisitors.has(String(r.visitor_id))
    }))
    res.json(rows)
  } catch (err) {
    logger.error('[SESSIONS] 获取历史会话错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
