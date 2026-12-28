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

// 所有管理接口都需要管理权限
router.use(authenticate, requireAdminRole)

// 获取所有自动回复（按类型）
router.get('/auto-replies', authenticate, async (req, res) => {
  try {
    const { type } = req.query
    let query = 'SELECT * FROM auto_replies'
    const params = []
    if (type) {
      query += ' WHERE trigger_type = $1'
      params.push(type)
    }
    query += ' ORDER BY sort_order'
    const result = await db.query(query, params)
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 创建自动回复
router.post('/auto-replies', authenticate, async (req, res) => {
  try {
    const { keyword, content, triggerType } = req.body
    const result = await db.query(
      'INSERT INTO auto_replies (keyword, content, trigger_type) VALUES ($1, $2, $3) RETURNING *',
      [keyword || '', content, triggerType || 'no_agent']
    )
    res.json(result.rows[0])
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 修改自动回复
router.put('/auto-replies/:id', authenticate, async (req, res) => {
  try {
    const { keyword, content, triggerType } = req.body
    await db.query(
      'UPDATE auto_replies SET keyword = $1, content = $2, trigger_type = $3 WHERE id = $4',
      [keyword || '', content, triggerType || 'no_agent', req.params.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除自动回复
router.delete('/auto-replies/:id', authenticate, async (req, res) => {
  try {
    await db.query('DELETE FROM auto_replies WHERE id = $1', [req.params.id])
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 启用/停用自动回复
router.put('/auto-replies/:id/toggle', authenticate, async (req, res) => {
  try {
    const { isActive } = req.body
    await db.query(
      'UPDATE auto_replies SET is_active = $1 WHERE id = $2',
      [isActive, req.params.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 强制清退客服（仅超级管理员可用）
router.post('/agents/:id/force-logout', authenticate, async (req, res) => {
  try {
    if (req.agent.role !== 'admin') {
      return res.status(403).json({ error: '仅超级管理员可执行此操作' })
    }
    const targetId = parseInt(req.params.id)
    if (targetId === req.agent.id) {
      return res.status(400).json({ error: '不能清退自己' })
    }

    const { forceLogoutAgent } = require('../socket')
    const io = req.app.get('io')
    await forceLogoutAgent(io, targetId)

    res.json({ success: true, message: '客服已被强制清退' })
  } catch (err) {
    console.error('[ADMIN] 强制清退错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
