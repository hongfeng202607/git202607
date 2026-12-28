const express = require('express')
const db = require('../db')
const config = require('../config')
const logger = require('../logger')

const router = express.Router()

// ========== 新增：检查访客是否有活跃会话（用于前端重连） ==========
router.get('/:id/session', async (req, res) => {
  try {
    const { id } = req.params
    const { skill } = req.query  // 技能组参数（如 order/after_sale/complaint）

    // 解析当前请求的技能组ID
    let requestedSkillGroupId = null
    if (skill && config.SKILL_MAP[skill]) {
      requestedSkillGroupId = config.SKILL_MAP[skill].groupId
    }

    const result = await db.query(
      `SELECT s.id, s.status, s.agent_id, s.skill_group_id, s.created_at FROM sessions s
       LEFT JOIN agents a ON s.agent_id = a.id
       WHERE s.visitor_id = $1 AND s.status IN ('active', 'waiting')
         AND (a.role IS NULL OR a.role != 'admin')
       ORDER BY s.created_at DESC LIMIT 1`,
      [id]
    )
    if (result.rows.length > 0) {
      const session = result.rows[0]

      // 如果请求的技能组与现有会话不匹配，关闭旧会话
      if (requestedSkillGroupId && session.skill_group_id !== requestedSkillGroupId) {
        logger.info(`[VISITOR] 访客 ${id} 技能组变更: ${session.skill_group_id} → ${requestedSkillGroupId}，关闭旧会话 ${session.id}`)
        await db.query(
          `UPDATE sessions SET status = 'closed' WHERE id = $1`,
          [session.id]
        )
        return res.json({ hasActiveSession: false, session: null })
      }

      // 如果会话是 waiting 状态且无客服分配，检查访客是否明确结束了会话
      if (!session.agent_id && session.status === 'waiting') {
        const leftCheck = await db.query(
          `SELECT 1 FROM messages WHERE session_id = $1 AND direction = 'system'
           AND content = '访客已离开' LIMIT 1`,
          [session.id]
        )
        if (leftCheck.rows.length > 0) {
          // 访客主动结束→不重连，让前端创建新会话
          logger.info(`[VISITOR] 访客 ${id} 已主动结束会话 ${session.id}，不重连`)
          return res.json({ hasActiveSession: false, session: null })
        }
      }

      let agentName = null
      if (session.agent_id) {
        const agentResult = await db.query(
          'SELECT name, status FROM agents WHERE id = $1', [session.agent_id]
        )
        if (agentResult.rows.length > 0) {
          const agent = agentResult.rows[0]
          if (agent.status === 'online') {
            agentName = agent.name
          } else {
            // 客服已离线，释放会话让其重新排队
            await db.query(
              `UPDATE sessions SET agent_id = NULL, status = 'waiting' WHERE id = $1`,
              [session.id]
            )
            session.agent_id = null
            session.status = 'waiting'
          }
        }
      }
      res.json({ hasActiveSession: true, session: { ...session, agentName } })
    } else {
      res.json({ hasActiveSession: false, session: null })
    }
  } catch (err) {
    logger.error('[VISITOR] 检查活跃会话错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// ========== 新增：获取消息历史（用于前端重连时恢复聊天记录） ==========
router.get('/:id/messages', async (req, res) => {
  try {
    const { sessionId } = req.query
    if (!sessionId) return res.status(400).json({ error: '缺少 sessionId' })

    const result = await db.query(
      `SELECT * FROM messages
       WHERE session_id = $1
       ORDER BY created_at ASC`,
      [sessionId]
    )
    // 为客服消息补充 agentName 字段（与 socket 推送格式一致）
    const messages = result.rows.map(msg => ({
      ...msg,
      agentName: msg.direction === 'agent' ? msg.sender_name : undefined
    }))
    res.json(messages)
  } catch (err) {
    console.error('[VISITOR] 获取消息历史错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// ========== 新增：访客创建新会话（支持首次创建和二次开新会话） ==========
router.post('/start', async (req, res) => {
  try {
    const { name, visitorId, skill, ip, userAgent, sourceUrl, province, city } = req.body

    // 解析技能分组
    let skillGroupId = null
    if (skill && config.SKILL_MAP[skill]) {
      skillGroupId = config.SKILL_MAP[skill].groupId
    }

    // 情况1：已有 visitorId，但所有旧会话都已结束 → 为其创建新会话
    if (visitorId) {
      // 检查访客是否还存在（清理数据后可能被删除）
      const exist = await db.query('SELECT id FROM visitors WHERE id = $1', [visitorId])
      if (exist.rows.length === 0) {
        // 访客已被删除，走新建流程
        return res.json({ visitorIdNotFound: true })
      }
      // 老访客补充定位信息
      if (province || city) {
        await db.query(
          `UPDATE visitors SET province = COALESCE(NULLIF($1, ''), province), city = COALESCE(NULLIF($2, ''), city) WHERE id = $3`,
          [province || '', city || '', visitorId]
        )
      }
      const session = await db.query(
        `INSERT INTO sessions (visitor_id, status, channel, skill_group_id)
         VALUES ($1, 'waiting', 'simulated', $2)
         RETURNING id, status, created_at`,
        [visitorId, skillGroupId]
      )
      return res.json({ visitor: { id: visitorId }, session: session.rows[0] })
    }

    // 情况2：第一次进入，创建访客+会话
    const safeName = (name || '').trim().substring(0, 50) || '访客' + Date.now().toString().slice(-4)
    const result = await db.query(
      `INSERT INTO visitors (name, channel, ip, user_agent, source_url, province, city)
       VALUES ($1, 'simulated', $2, $3, $4, $5, $6)
       RETURNING id, name, channel, province, city`,
      [safeName, ip || '', userAgent || '', sourceUrl || '', province || '', city || '']
    )
    const visitor = result.rows[0]
    const session = await db.query(
      `INSERT INTO sessions (visitor_id, status, channel, skill_group_id)
       VALUES ($1, 'waiting', 'simulated', $2)
       RETURNING id, status, created_at`,
      [visitor.id, skillGroupId]
    )
    res.json({ visitor, session: session.rows[0] })
  } catch (err) {
    console.error('[VISITOR] 创建访客/会话错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// ========== 原有：访客创建新访客+会话（保持向后兼容，但前端不再调用） ==========
router.post('/register', async (req, res) => {
  try {
    const { name, ip, userAgent, sourceUrl } = req.body
    const safeName = (name || '').trim().substring(0, 50) || '访客' + Date.now().toString().slice(-4)

    const result = await db.query(
      `INSERT INTO visitors (name, channel, ip, user_agent, source_url)
       VALUES ($1, 'simulated', $2, $3, $4)
       RETURNING id, name, channel`,
      [safeName, ip || '', userAgent || '', sourceUrl || '']
    )

    const visitor = result.rows[0]

    const session = await db.query(
      `INSERT INTO sessions (visitor_id, status, channel)
       VALUES ($1, 'waiting', 'simulated')
       RETURNING id, status, created_at`,
      [visitor.id]
    )

    res.json({
      visitor,
      session: session.rows[0]
    })
  } catch (err) {
    console.error('[VISITOR] 创建访客错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
