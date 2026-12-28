const express = require('express')
const db = require('../db')
const { authenticate } = require('../middleware/auth')

const router = express.Router()

// 获取技能组列表
router.get('/', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      `SELECT sg.*,
        (SELECT COUNT(*) FROM agent_skills WHERE skill_group_id = sg.id) as agent_count
       FROM skill_groups sg
       ORDER BY sg.sort_order`
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 创建技能组
router.post('/', authenticate, async (req, res) => {
  try {
    const { name, description, isFallback } = req.body
    if (!name) return res.status(400).json({ error: '请填写技能组名称' })
    const result = await db.query(
      `INSERT INTO skill_groups (name, description, is_fallback, sort_order)
       VALUES ($1, $2, $3, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM skill_groups))
       RETURNING *`,
      [name, description || '', isFallback || false]
    )
    res.json(result.rows[0])
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 更新技能组
router.put('/:id', authenticate, async (req, res) => {
  try {
    const { name, description, isFallback } = req.body
    await db.query(
      `UPDATE skill_groups SET name = COALESCE($1, name), description = COALESCE($2, description),
       is_fallback = COALESCE($3, is_fallback) WHERE id = $4`,
      [name, description, isFallback, req.params.id]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除技能组（级联删除 agent_skills 关联）
router.delete('/:id', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      'DELETE FROM skill_groups WHERE id = $1 RETURNING id',
      [req.params.id]
    )
    if (result.rows.length === 0) {
      return res.status(404).json({ error: '技能组不存在' })
    }
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取指定客服的技能分配
router.get('/agents/:agentId', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      `SELECT sk.id as agent_skill_id, sg.id as group_id, sg.name as group_name
       FROM agent_skills sk
       JOIN skill_groups sg ON sg.id = sk.skill_group_id
       WHERE sk.agent_id = $1
       ORDER BY sg.sort_order`,
      [req.params.agentId]
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 分配客服技能
router.post('/agents', authenticate, async (req, res) => {
  try {
    const { agentId, skillGroupId } = req.body
    await db.query(
      `INSERT INTO agent_skills (agent_id, skill_group_id) VALUES ($1, $2)
       ON CONFLICT DO NOTHING`,
      [agentId, skillGroupId]
    )
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 移除客服技能
router.delete('/agents/:id', authenticate, async (req, res) => {
  try {
    await db.query('DELETE FROM agent_skills WHERE id = $1', [req.params.id])
    res.json({ success: true })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

module.exports = router
