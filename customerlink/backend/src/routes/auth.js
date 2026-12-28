const express = require('express')
const bcrypt = require('bcryptjs')
const jwt = require('jsonwebtoken')
const db = require('../db')
const { JWT_SECRET } = require('../config')
const { authenticate } = require('../middleware/auth')

const router = express.Router()

// 客服登录
router.post('/login', async (req, res) => {
  try {
    const { username, password } = req.body
    if (!username || !password) {
      return res.status(400).json({ error: '请输入账号和密码' })
    }

    const result = await db.query(
      'SELECT * FROM agents WHERE username = $1', [username]
    )
    const agent = result.rows[0]
    if (!agent) {
      return res.status(401).json({ error: '账号或密码错误' })
    }

    const valid = await bcrypt.compare(password, agent.password)
    if (!valid) {
      return res.status(401).json({ error: '账号或密码错误' })
    }

    // 更新在线状态
    await db.query(
      "UPDATE agents SET status = 'online', updated_at = NOW() WHERE id = $1",
      [agent.id]
    )

    const token = jwt.sign(
      { id: agent.id, name: agent.name, username: agent.username, role: agent.role },
      JWT_SECRET,
      { expiresIn: '24h' }
    )

    res.json({
      token,
      agent: {
        id: agent.id,
        name: agent.name,
        username: agent.username,
        avatar: agent.avatar,
        max_session: agent.max_session,
        role: agent.role
      }
    })
  } catch (err) {
    console.error('[AUTH] 登录错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取当前客服信息
router.get('/me', authenticate, (req, res) => {
  res.json({ agent: req.agent })
})

// 获取在线客服列表
router.get('/online', authenticate, async (req, res) => {
  try {
    const result = await db.query(
      `SELECT a.id, a.name, a.avatar, a.max_session, a.status, a.role,
        (SELECT string_agg(sg.name, '、' ORDER BY sg.sort_order)
         FROM agent_skills sk JOIN skill_groups sg ON sg.id = sk.skill_group_id
         WHERE sk.agent_id = a.id) as skill_groups
       FROM agents a WHERE a.status = 'online' AND a.role != 'admin'`
    )
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 获取全部客服列表（默认排除超级管理员 admin）
router.get('/list', authenticate, async (req, res) => {
  try {
    const { all } = req.query
    let query = `SELECT id, name, username, avatar, status, max_session, role, created_at,
      (SELECT string_agg(sg.name, '、' ORDER BY sg.sort_order)
       FROM agent_skills sk JOIN skill_groups sg ON sg.id = sk.skill_group_id
       WHERE sk.agent_id = agents.id) as skill_groups`
    if (all !== 'true') query += " FROM agents WHERE role IN ('agent', 'manager')"
    else query += ' FROM agents'
    query += ' ORDER BY id'
    const result = await db.query(query)
    res.json(result.rows)
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 创建管理员（开发用，首次运行后建议注释掉）
router.post('/setup', async (req, res) => {
  try {
    const { username, password, name } = req.body
    const hashed = await bcrypt.hash(password, 10)
    await db.query(
      'INSERT INTO agents (name, username, password) VALUES ($1, $2, $3) ON CONFLICT (username) DO UPDATE SET password = $3',
      [name || '管理员', username, hashed]
    )
    res.json({ success: true, message: `管理员 ${username} 已创建` })
  } catch (err) {
    res.status(500).json({ error: '创建失败' })
  }
})

// 批量创建客服（开发用）
router.post('/create-batch', authenticate, async (req, res) => {
  try {
    const { agents } = req.body  // [{username, password, name}, ...]
    if (!Array.isArray(agents) || agents.length === 0) {
      return res.status(400).json({ error: '请提供客服列表' })
    }
    const results = []
    for (const a of agents) {
      const hashed = await bcrypt.hash(a.password || '123456', 10)
      try {
        const r = await db.query(
          'INSERT INTO agents (name, username, password, role) VALUES ($1, $2, $3, $4) ON CONFLICT (username) DO NOTHING RETURNING id, name, username, role',
          [a.name || a.username, a.username, hashed, a.role || 'agent']
        )
        if (r.rows.length > 0) {
          results.push({ username: a.username, name: r.rows[0].name, status: 'ok' })
        } else {
          results.push({ username: a.username, status: '已存在' })
        }
      } catch (e) {
        results.push({ username: a.username, status: '失败: ' + e.message })
      }
    }
    res.json({ success: true, results })
  } catch (err) {
    res.status(500).json({ error: '服务器错误' })
  }
})

// 当前客服修改自己的密码
router.put('/change-password', authenticate, async (req, res) => {
  try {
    const { oldPassword, newPassword } = req.body
    if (!oldPassword || !newPassword) {
      return res.status(400).json({ error: '请填写当前密码和新密码' })
    }
    if (newPassword.length < 4) {
      return res.status(400).json({ error: '新密码至少4位' })
    }

    // 验证当前密码
    const result = await db.query('SELECT password FROM agents WHERE id = $1', [req.agent.id])
    const valid = await require('bcryptjs').compare(oldPassword, result.rows[0].password)
    if (!valid) {
      return res.status(401).json({ error: '当前密码错误' })
    }

    const hashed = await require('bcryptjs').hash(newPassword, 10)
    await db.query(
      'UPDATE agents SET password = $1, updated_at = NOW() WHERE id = $2',
      [hashed, req.agent.id]
    )
    res.json({ success: true })
  } catch (err) {
    console.error('[AUTH] 修改密码错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 修改客服信息
router.put('/:id', authenticate, async (req, res) => {
  try {
    const { name, password, maxSession, role } = req.body
    const fields = []
    const values = []
    let idx = 1

    if (name) { fields.push(`name = $${idx++}`); values.push(name) }
    if (role) { fields.push(`role = $${idx++}`); values.push(role) }
    if (maxSession) { fields.push(`max_session = $${idx++}`); values.push(maxSession) }
    if (password) {
      const bcrypt = require('bcryptjs')
      const hashed = await bcrypt.hash(password, 10)
      fields.push(`password = $${idx++}`)
      values.push(hashed)
    }

    if (fields.length === 0) {
      return res.status(400).json({ error: '没有需要修改的字段' })
    }

    fields.push(`updated_at = NOW()`)
    values.push(req.params.id)

    await db.query(
      `UPDATE agents SET ${fields.join(', ')} WHERE id = $${idx}`,
      values
    )
    res.json({ success: true })
  } catch (err) {
    console.error('[AUTH] 修改客服错误:', err)
    res.status(500).json({ error: '服务器错误' })
  }
})

// 删除客服
router.delete('/:id', authenticate, async (req, res) => {
  const client = await db.getClient()
  try {
    const targetId = parseInt(req.params.id)

    await client.query('BEGIN')

    // 释放该客服的所有会话
    // 活跃和等待中的 → 设为未分配+等待状态（可被其他客服接起）
    await client.query(
      `UPDATE sessions SET agent_id = NULL, status = 'waiting' WHERE agent_id = $1 AND status IN ('active', 'waiting')`,
      [targetId]
    )
    // 已关闭的 → 仅清空 agent_id，保留会话记录
    await client.query(
      `UPDATE sessions SET agent_id = NULL WHERE agent_id = $1 AND status = 'closed'`,
      [targetId]
    )

    // 删除技能关联
    await client.query('DELETE FROM agent_skills WHERE agent_id = $1', [targetId])

    // 删除该客服的统计数据
    await client.query('DELETE FROM statistics WHERE agent_id = $1', [targetId])

    // 删除客服账号
    const result = await client.query('DELETE FROM agents WHERE id = $1', [targetId])

    await client.query('COMMIT')

    if (result.rowCount === 0) {
      return res.status(404).json({ error: '客服不存在' })
    }

    res.json({ success: true })
  } catch (err) {
    await client.query('ROLLBACK')
    console.error('[AUTH] 删除客服错误:', err)
    res.status(500).json({ error: '删除失败，请确认该客服没有关联的会话数据' })
  } finally {
    client.release()
  }
})

module.exports = router
