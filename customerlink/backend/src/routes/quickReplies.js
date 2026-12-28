const express = require('express')
const db = require('../db')
const { authenticate } = require('../middleware/auth')

const router = express.Router()

// 获取所有分组（含回复数量）
router.get('/groups', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      `SELECT g.*, COUNT(r.id)::int as reply_count
       FROM quick_reply_groups g
       LEFT JOIN quick_replies r ON r.group_id = g.id
       GROUP BY g.id
       ORDER BY g.sort_order`
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取分组下的快捷回复
router.get('/groups/:id/replies', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      'SELECT * FROM quick_replies WHERE group_id = $1 ORDER BY sort_order',
      [req.params.id]
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 创建分组
router.post('/groups', authenticate, async (req, res) => {
  try {
    const { name } = req.body
    const maxOrder = await db.query('SELECT COALESCE(MAX(sort_order), 0) + 1 as next FROM quick_reply_groups')
    const nextOrder = maxOrder.rows[0].next
    const result = await db.query(
      'INSERT INTO quick_reply_groups (name, sort_order) VALUES ($1, $2) RETURNING *',
      [name, nextOrder]
    )
    res.json(result.rows[0])
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除分组
router.delete('/groups/:id', authenticate, async (req, res) => {
  try {
    await db.query('DELETE FROM quick_replies WHERE group_id = $1', [req.params.id])
    await db.query('DELETE FROM quick_reply_groups WHERE id = $1', [req.params.id])
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 创建快捷回复
router.post('/', authenticate, async (req, res) => {
  try {
    const { groupId, title, content } = req.body
    const maxOrder = await db.query(
      'SELECT COALESCE(MAX(sort_order), 0) + 1 as next FROM quick_replies WHERE group_id = $1',
      [groupId]
    )
    const nextOrder = maxOrder.rows[0].next
    const result = await db.query(
      'INSERT INTO quick_replies (group_id, title, content, sort_order) VALUES ($1, $2, $3, $4) RETURNING *',
      [groupId, title, content, nextOrder]
    )
    res.json(result.rows[0])
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除快捷回复
router.delete('/:id', authenticate, async (req, res) => {
  try {
    await db.query('DELETE FROM quick_replies WHERE id = $1', [req.params.id])
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 编辑快捷回复
router.put('/:id', authenticate, async (req, res) => {
  try {
    const { title, content } = req.body
    await db.query(
      'UPDATE quick_replies SET title = $1, content = $2 WHERE id = $3',
      [title, content, req.params.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
