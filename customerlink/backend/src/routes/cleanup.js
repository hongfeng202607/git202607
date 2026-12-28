// 测试数据清理接口
const express = require('express')
const db = require('../db')
const logger = require('../logger')

const router = express.Router()

// 获取各表数据量
router.get('/counts', async (req, res) => {
  try {
    const [msgR, sessR, visR, invalidR] = await Promise.all([
      db.query('SELECT COUNT(*) FROM messages'),
      db.query('SELECT COUNT(*) FROM sessions'),
      db.query('SELECT COUNT(*) FROM visitors'),
      db.query(`SELECT COUNT(*) FROM sessions s WHERE s.status = 'closed'
        AND (
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') = 0
          OR
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') = 0
        )`)
    ])
    res.json({
      messages: parseInt(msgR.rows[0].count),
      sessions: parseInt(sessR.rows[0].count),
      visitors: parseInt(visR.rows[0].count),
      invalidSessions: parseInt(invalidR.rows[0].count)
    })
  } catch (err) {
    logger.error('[CLEANUP] 获取数据量失败:', err)
    res.status(500).json({ error: '获取数据量失败' })
  }
})

// 清理测试数据
router.post('/clean', async (req, res) => {
  const { cleanMessages, cleanSessions, cleanVisitors, cleanInvalidSessions } = req.body

  if (!cleanMessages && !cleanSessions && !cleanVisitors && !cleanInvalidSessions) {
    return res.status(400).json({ error: '请选择要清理的数据' })
  }

  try {
    const result = {}

    // 0. 先删无效会话（优先处理，避免与其他清理重叠）
    if (cleanInvalidSessions) {
      // 先删消息，再删会话（避免外键约束）
      const delMsg = await db.query(
        `DELETE FROM messages WHERE session_id IN (
          SELECT id FROM sessions s WHERE s.status = 'closed'
          AND (
            (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') = 0
            OR
            (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') = 0
          )
        )`
      )
      result.deletedInvalidMessages = parseInt(delMsg.rowCount)

      const delSess = await db.query(
        `DELETE FROM sessions s WHERE s.status = 'closed'
        AND (
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') = 0
          OR
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') = 0
        )`
      )
      result.deletedInvalidSessions = delSess.rowCount
      logger.info(`[CLEANUP] 删除了 ${delSess.rowCount} 个无效会话、${delMsg.rowCount} 条消息`)
    }

    // 1. 先删消息
    if (cleanMessages) {
      // 只删已关闭会话的消息（活跃会话的消息保留）
      const delMsg = await db.query(
        `DELETE FROM messages WHERE session_id IN
         (SELECT id FROM sessions WHERE status = 'closed')`
      )
      result.deletedMessages = delMsg.rowCount
      logger.info(`[CLEANUP] 删除了 ${delMsg.rowCount} 条消息`)
    }

    // 2. 再删会话
    if (cleanSessions) {
      // 删已关闭且无关联消息的会话（避免外键冲突）
      const delSess = await db.query(
        `DELETE FROM sessions WHERE status = 'closed'
         AND id NOT IN (SELECT DISTINCT session_id FROM messages)`
      )
      result.deletedSessions = delSess.rowCount

      // 如果只删会话不删消息，先把消息删了再删会话
      if (!cleanMessages) {
        const extraMsg = await db.query(
          `DELETE FROM messages WHERE session_id IN
           (SELECT id FROM sessions WHERE status = 'closed')`
        )
        const delSess2 = await db.query(
          `DELETE FROM sessions WHERE status = 'closed'`
        )
        result.deletedMessages = (result.deletedMessages || 0) + parseInt(extraMsg.rowCount)
        result.deletedSessions = parseInt(delSess2.rowCount)
      }
      logger.info(`[CLEANUP] 删除了 ${result.deletedSessions} 个会话`)
    }

    // 3. 最后删访客（无关联会话的孤立的访客）
    if (cleanVisitors) {
      // 先删干净会话和消息
      if (!cleanSessions) {
        const delSess = await db.query(
          `DELETE FROM sessions WHERE status = 'closed'`
        )
        result.extraSessions = parseInt(delSess.rowCount)
      }
      if (!cleanMessages) {
        const delMsg = await db.query(
          `DELETE FROM messages WHERE session_id IN
           (SELECT id FROM sessions WHERE status = 'closed')`
        )
        result.extraMessages = (result.extraMessages || 0) + parseInt(delMsg.rowCount)
      }

      const delVis = await db.query(
        `DELETE FROM visitors WHERE id NOT IN
         (SELECT DISTINCT visitor_id FROM sessions)`
      )
      result.deletedVisitors = delVis.rowCount
      logger.info(`[CLEANUP] 删除了 ${delVis.rowCount} 个访客`)
    }

    // 查询删除后的数据量
    const [msgR, sessR, visR, invalidR] = await Promise.all([
      db.query('SELECT COUNT(*) FROM messages'),
      db.query('SELECT COUNT(*) FROM sessions'),
      db.query('SELECT COUNT(*) FROM visitors'),
      db.query(`SELECT COUNT(*) FROM sessions s WHERE s.status = 'closed'
        AND (
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'visitor') = 0
          OR
          (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id AND m.direction = 'agent' AND m.sender_name IS NOT NULL AND m.sender_name != '客服') = 0
        )`)
    ])
    result.remaining = {
      messages: parseInt(msgR.rows[0].count),
      sessions: parseInt(sessR.rows[0].count),
      visitors: parseInt(visR.rows[0].count),
      invalidSessions: parseInt(invalidR.rows[0].count)
    }

    logger.info('[CLEANUP] 清理完成:', result)
    res.json({ success: true, ...result })
  } catch (err) {
    logger.error('[CLEANUP] 清理失败:', err)
    res.status(500).json({ error: '清理失败: ' + err.message })
  }
})

module.exports = router
