const express = require('express')
const db = require('../db')
const { authenticate } = require('../middleware/auth')
const router = express.Router()

// 管理权限中间件：仅 manager 和 admin 可访问
function requireAdminRole(req, res, next) {
  if (req.agent.role !== 'manager' && req.agent.role !== 'admin') {
    return res.status(403).json({ error: '无管理权限' })
  }
  next()
}

// 所有看板接口需要管理员权限
router.use(authenticate, requireAdminRole)

// 获取统计数据：年度/月度访客量、接待量
router.get('/stats', async (req, res) => {
  try {
    const [yearResult, monthResult] = await Promise.all([
      db.query(`
        SELECT
          (SELECT COUNT(DISTINCT visitor_id) FROM sessions WHERE EXTRACT(YEAR FROM created_at) = EXTRACT(YEAR FROM NOW())) as visitor_count,
          (SELECT COUNT(*) FROM sessions WHERE EXTRACT(YEAR FROM created_at) = EXTRACT(YEAR FROM NOW())) as session_count
      `),
      db.query(`
        SELECT
          (SELECT COUNT(DISTINCT visitor_id) FROM sessions WHERE EXTRACT(YEAR FROM created_at) = EXTRACT(YEAR FROM NOW()) AND EXTRACT(MONTH FROM created_at) = EXTRACT(MONTH FROM NOW())) as visitor_count,
          (SELECT COUNT(*) FROM sessions WHERE EXTRACT(YEAR FROM created_at) = EXTRACT(YEAR FROM NOW()) AND EXTRACT(MONTH FROM created_at) = EXTRACT(MONTH FROM NOW())) as session_count
      `)
    ])
    res.json({
      year: { visitorCount: parseInt(yearResult.rows[0].visitor_count), sessionCount: parseInt(yearResult.rows[0].session_count) },
      month: { visitorCount: parseInt(monthResult.rows[0].visitor_count), sessionCount: parseInt(monthResult.rows[0].session_count) }
    })
  } catch (err) {
    console.error('[DASHBOARD] 获取统计数据失败:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取会话明细数据（含有效/优质标记）
router.get('/details', async (req, res) => {
  try {
    const { page = 1, pageSize = 20, search, agentFilter, statusFilter, dateFrom, dateTo } = req.query
    const offset = (parseInt(page) - 1) * parseInt(pageSize)
    const conditions = ["s.status = 'closed'"]
    const params = []
    let idx = 1

    if (search) {
      conditions.push(`v.name ILIKE $${idx++}`)
      params.push(`%${search}%`)
    }
    if (agentFilter) {
      conditions.push(`a.name = $${idx++}`)
      params.push(agentFilter)
    }
    if (dateFrom) {
      conditions.push(`s.created_at >= $${idx++}`)
      params.push(dateFrom)
    }
    if (dateTo) {
      conditions.push(`s.created_at < $${idx++}::date + 1`)
      params.push(dateTo)
    }

    const where = conditions.join(' AND ')

    // 统计总数
    const countResult = await db.query(
      `SELECT COUNT(*) FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN agents a ON a.id = s.agent_id
       WHERE ${where}`,
      params
    )
    const total = parseInt(countResult.rows[0].count)

    // 查询明细
    const detailResult = await db.query(
      `SELECT
        s.id, s.created_at, s.closed_at,
        v.id as visitor_id, v.name as visitor_name, v.province, v.city,
        a.name as agent_name,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction != 'system') as msg_count,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') as visitor_msg_count,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') as agent_msg_count,
        (SELECT MIN(m.created_at) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') as first_visitor_msg_at,
        (SELECT MIN(m.created_at) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') as first_agent_reply_at,
        (SELECT EXTRACT(EPOCH FROM (MIN(m2.created_at) - MIN(m1.created_at)))
         FROM messages m1, messages m2
         WHERE m1.session_id = s.id AND m1.direction = 'visitor'
           AND m2.session_id = s.id AND m2.direction = 'agent' AND m2.sender_name IS NOT NULL AND m2.sender_name != '客服') as first_reply_seconds,
        EXTRACT(EPOCH FROM (COALESCE(s.closed_at, NOW()) - s.created_at)) as duration_seconds
       FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN agents a ON a.id = s.agent_id
       WHERE ${where}
       ORDER BY s.created_at DESC
       LIMIT $${idx++} OFFSET $${idx++}`,
      [...params, parseInt(pageSize), offset]
    )

    // 标记有效/优质
    const rows = detailResult.rows.map(r => {
      const visitorMsgCount = parseInt(r.visitor_msg_count)
      const agentMsgCount = parseInt(r.agent_msg_count)
      const totalMsg = parseInt(r.msg_count)
      const firstReplySeconds = r.first_reply_seconds ? parseFloat(r.first_reply_seconds) : null
      const durationSeconds = r.duration_seconds ? parseFloat(r.duration_seconds) : null

      // 有效：访客和客服都有消息
      const valid = visitorMsgCount >= 1 && agentMsgCount >= 1

      // 优质：有效 + 首响≤60秒 或 消息≥5条 或 时长≥3分钟
      const quality = valid && (
        (firstReplySeconds !== null && firstReplySeconds <= 60) ||
        totalMsg >= 5 ||
        (durationSeconds !== null && durationSeconds >= 180)
      )

      return {
        id: r.id,
        date: formatLocalDate(r.created_at),
        visitorName: r.visitor_name,
        province: r.province || '',
        city: r.city || '',
        agentName: r.agent_name || '',
        msgCount: totalMsg,
        valid,
        quality
      }
    })

    res.json({ rows, total, page: parseInt(page), pageSize: parseInt(pageSize) })
  } catch (err) {
    console.error('[DASHBOARD] 获取明细数据失败:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 导出Excel数据（无分页，返回全部，支持相同过滤条件）
router.get('/export', async (req, res) => {
  try {
    const { search, agentFilter, dateFrom, dateTo } = req.query
    const conditions = []
    const params = []
    let idx = 1

    if (search) {
      conditions.push(`v.name ILIKE $${idx++}`)
      params.push(`%${search}%`)
    }
    if (agentFilter) {
      conditions.push(`a.name = $${idx++}`)
      params.push(agentFilter)
    }
    if (dateFrom) {
      conditions.push(`s.created_at >= $${idx++}`)
      params.push(dateFrom)
    }
    if (dateTo) {
      conditions.push(`s.created_at < $${idx++}::date + 1`)
      params.push(dateTo)
    }

    const eWhere = conditions.length > 0 ? 'WHERE ' + conditions.join(' AND ') : ''

    const result = await db.query(
      `SELECT
        to_char(s.created_at, 'YYYY-MM-DD HH24:MI:SS') as datetime,
        v.name as visitor_name, v.province, v.city,
        a.name as agent_name,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction != 'system') as msg_count,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') as visitor_msg_count,
        (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') as agent_msg_count,
        EXTRACT(EPOCH FROM (MIN(reply.created_at) - MIN(first.created_at))) as first_reply_seconds,
        EXTRACT(EPOCH FROM (COALESCE(s.closed_at, NOW()) - s.created_at)) as duration_seconds
       FROM sessions s
       JOIN visitors v ON v.id = s.visitor_id
       LEFT JOIN agents a ON a.id = s.agent_id
       LEFT JOIN messages first ON first.session_id = s.id AND first.direction = 'visitor'
       LEFT JOIN messages reply ON reply.session_id = s.id AND reply.direction = 'agent' AND reply.sender_name IS NOT NULL AND reply.sender_name != '客服'
       ${eWhere}
       GROUP BY s.id, v.name, v.province, v.city, a.name
       ORDER BY s.created_at DESC`,
      params
    )

    const rows = result.rows.map(r => {
      const visitorMsg = parseInt(r.visitor_msg_count)
      const agentMsg = parseInt(r.agent_msg_count)
      const totalMsg = parseInt(r.msg_count)
      const valid = visitorMsg >= 1 && agentMsg >= 1
      const durationSeconds = r.duration_seconds ? parseFloat(r.duration_seconds) : null
      const quality = valid && (
        (r.first_reply_seconds !== null && parseFloat(r.first_reply_seconds) <= 60) ||
        totalMsg >= 5 ||
        (durationSeconds !== null && durationSeconds >= 180)
      )
      const location = [r.province || '', r.city || ''].filter(Boolean).join('')
      return { 日期: r.datetime, 访客名: r.visitor_name, 归属地: location, 客服: r.agent_name || '', 消息数: totalMsg, 有效会话: valid ? '是' : '否', 优质会话: quality ? '是' : '否' }
    })

    res.json(rows)
  } catch (err) {
    console.error('[DASHBOARD] 导出失败:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 格式化日期为本地时间字符串（非 UTC）
function formatLocalDate(d) {
  if (!d) return ''
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  const h = String(d.getHours()).padStart(2, '0')
  const min = String(d.getMinutes()).padStart(2, '0')
  const s = String(d.getSeconds()).padStart(2, '0')
  return `${y}-${m}-${day} ${h}:${min}:${s}`
}

module.exports = router
