const { Server } = require('socket.io')
const jwt = require('jsonwebtoken')
const db = require('./db')
const { JWT_SECRET } = require('./config')
const { refreshOnlineAgents, assignToAgent } = require('./services/assignService')
const logger = require('./logger')
const { isOffHours } = require('./routes/businessHours')

// 存储在线客服的 socket
const agentSockets = new Map()  // agentId -> socketId
const socketToAgent = new Map() // socketId -> agentId
const reconnectTimers = new Map() // agentId -> setTimeout 定时器（断线重连宽限期）
const connectedVisitors = new Set() // 当前在线的访客 visitorId 集合

const RECONNECT_GRACE_MS = 8000 // 客服断线重连宽限期（毫秒）

function setupSocket(httpServer) {
  const io = new Server(httpServer, {
    cors: { origin: '*', methods: ['GET', 'POST'] },
    path: '/visitor/socket.io'
  })

  // 认证中间件
  io.use((socket, next) => {
    const token = socket.handshake.auth.token
    if (!token) {
      // 访客不需要 token
      socket.isVisitor = true
      return next()
    }
    try {
      const decoded = jwt.verify(token, JWT_SECRET)
      socket.agent = decoded
      socket.isVisitor = false
      next()
    } catch (err) {
      next(new Error('认证失败'))
    }
  })

  io.on('connection', (socket) => {
    if (!socket.isVisitor) {
      // ========== 客服连接 ==========
      const agent = socket.agent

      // 取消该客服的断线重连定时器（页面刷新后旧 socket 的离线逻辑不再执行）
      const pendingTimer = reconnectTimers.get(agent.id)
      if (pendingTimer) {
        clearTimeout(pendingTimer)
        reconnectTimers.delete(agent.id)
        logger.info(`[WS] 客服 ${agent.name} (${agent.id}) 重连成功，取消离线处理`)
      }

      agentSockets.set(agent.id, socket.id)
      socketToAgent.set(socket.id, agent.id)
      socket.join(`agent:${agent.id}`)

      logger.info(`[WS] 客服上线: ${agent.name} (${agent.id})`)

      // 更新客服在线状态
      db.query(`UPDATE agents SET status = 'online' WHERE id = $1`, [agent.id])
        .then(() => refreshOnlineAgentsList(io))
      // 非管理员才分配待处理会话（从数据库查角色确保准确）
      ;(async () => {
        const roleCheck = await db.query('SELECT role FROM agents WHERE id = $1', [agent.id])
        if (roleCheck.rows.length > 0 && roleCheck.rows[0].role !== 'admin') {
          assignPendingToAgent(io, agent)
        }
      })()

      // 客服回复消息
      socket.on('agent:send', async (data) => {
        try {
          const { sessionId, content, msgType } = data
          const messageType = msgType || 'text'

          // 检查会话是否已被访客结束
          const check = await db.query(
            'SELECT status FROM sessions WHERE id = $1', [sessionId]
          )
          if (check.rows.length > 0 && check.rows[0].status === 'closed') {
            socket.emit('message:error', { sessionId, msg: '会话已结束，无法发送消息' })
            return
          }

          const msg = await db.query(
            `INSERT INTO messages (session_id, direction, msg_type, content, sender_name, status)
             VALUES ($1, 'agent', $2, $3, $4, 'sent') RETURNING *`,
            [sessionId, messageType, content, agent.name]
          )

          // 更新会话最后消息时间（客服自己发的消息不计入未读）
          await db.query(
            `UPDATE sessions SET last_msg_at = NOW()
             WHERE id = $1`,
            [sessionId]
          )

          // 推送给访客
          const session = await db.query(
            'SELECT visitor_id FROM sessions WHERE id = $1', [sessionId]
          )
          if (session.rows.length > 0) {
            io.to(`visitor:${session.rows[0].visitor_id}`).emit('message', {
              ...msg.rows[0],
              direction: 'agent',
              agentName: agent.name
            })
          }

          socket.emit('message:sent', msg.rows[0])
        } catch (err) {
          logger.error('[WS] 客服发送消息错误:', err)
        }
      })

      // 客服撤回消息
      socket.on('agent:recall', async (data) => {
        try {
          const { messageId, sessionId } = data
          if (!messageId || !sessionId) {
            return socket.emit('message:error', { sessionId, msg: '参数不完整' })
          }

          // 1. 查询消息
          const msgResult = await db.query(
            `SELECT * FROM messages WHERE id = $1 AND session_id = $2`,
            [messageId, sessionId]
          )
          if (msgResult.rows.length === 0) {
            return socket.emit('message:error', { sessionId, msg: '消息不存在' })
          }
          const msg = msgResult.rows[0]

          // 2. 校验：只能撤回自己发送的客服消息
          if (msg.direction !== 'agent') {
            return socket.emit('message:error', { sessionId, msg: '只能撤回客服消息' })
          }
          if (msg.recalled) {
            return socket.emit('message:error', { sessionId, msg: '消息已被撤回' })
          }

          // 3. 校验：2 分钟时限（所有角色统一）
          const now = new Date()
          const created = new Date(msg.created_at)
          const diffMs = now - created
          if (diffMs > 120000) {
            return socket.emit('message:error', { sessionId, msg: '发送已超过2分钟，无法撤回' })
          }

          // 4. 更新数据库
          await db.query(
            `UPDATE messages SET recalled = TRUE, recalled_at = NOW() WHERE id = $1`,
            [messageId]
          )

          // 5. 获取会话信息，广播撤回通知
          const session = await db.query(
            'SELECT visitor_id, agent_id FROM sessions WHERE id = $1', [sessionId]
          )
          const recallEvent = {
            sessionId,
            messageId,
            content: '此消息已被撤回'
          }

          // 通知当前会话负责的客服（可能已被转接）
          if (session.rows.length > 0) {
            const s = session.rows[0]
            // 通知访客
            io.to(`visitor:${s.visitor_id}`).emit('message:recalled', {
              ...recallEvent,
              agentName: agent.name
            })
            // 通知当前会话的客服（与发起者不同时也通知）
            if (s.agent_id && s.agent_id !== agent.id) {
              io.to(`agent:${s.agent_id}`).emit('message:recalled', recallEvent)
            }
          }

          // 通知发起撤回的客服
          socket.emit('message:recalled', recallEvent)

          logger.info(`[WS] 客服 ${agent.name} 撤回消息 ${messageId}（会话 ${sessionId}）`)
        } catch (err) {
          logger.error('[WS] 客服撤回消息错误:', err)
        }
      })

      // 客服主动接起会话
      socket.on('agent:take', async (sessionId) => {
        // 管理员不允许接起会话
        if (agent.role === 'admin') {
          socket.emit('message:error', { sessionId, msg: '管理员不可接起会话' })
          return
        }
        const result = await db.query(
          `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2 AND status = 'waiting'`,
          [agent.id, sessionId]
        )
        if (result.rowCount === 0) {
          socket.emit('message:error', { sessionId, msg: '会话已被其他客服接起或已结束' })
          return
        }
        // 通知访客并发送欢迎语
        const session = await db.query(
          'SELECT visitor_id FROM sessions WHERE id = $1', [sessionId]
        )
        if (session.rows.length > 0) {
          const visitorId = session.rows[0].visitor_id
          io.to(`visitor:${visitorId}`).emit('agent:assigned', {
            agentName: agent.name
          })
          await sendWelcome(io, sessionId, visitorId, agent.id, agent.name)
        }
      })

      // 客服结束会话
      socket.on('agent:close', async (sessionId) => {
        const result = await db.query(
          `UPDATE sessions SET status = 'closed', closed_at = NOW() WHERE id = $1 AND agent_id = $2`,
          [sessionId, agent.id]
        )
        // 无匹配行：会话可能已被删除或不属于该客服
        if (result.rowCount === 0) {
          socket.emit('message:error', { sessionId, msg: '会话不存在或已结束' })
          return
        }
        // 插入系统消息
        const sysMsg = await db.query(
          `INSERT INTO messages (session_id, direction, msg_type, content)
           VALUES ($1, 'system', 'text', $2) RETURNING *`,
          [sessionId, `会话已结束（${agent.name}）`]
        )
        // 通知访客
        const session = await db.query(
          'SELECT visitor_id FROM sessions WHERE id = $1', [sessionId]
        )
        if (session.rows.length > 0) {
          io.to(`visitor:${session.rows[0].visitor_id}`).emit('session:closed', sysMsg.rows[0])
        }
        socket.emit('session:closed', { sessionId })
        logger.info(`[WS] 客服 ${agent.name} 结束会话 ${sessionId}`)
      })

      // 客服转接会话
      socket.on('agent:transfer', async (data) => {
        const { sessionId, targetAgentId } = data
        try {
          await db.query(
            `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2 AND agent_id = $3`,
            [targetAgentId, sessionId, agent.id]
          )

          // 获取访客信息和目标客服名
          const [session, targetAgentResult] = await Promise.all([
            db.query(
              `SELECT v.name as visitor_name FROM sessions s JOIN visitors v ON v.id = s.visitor_id WHERE s.id = $1`,
              [sessionId]
            ),
            db.query('SELECT name FROM agents WHERE id = $1', [targetAgentId])
          ])
          const visitorName = session.rows[0]?.visitor_name || '访客'
          const targetAgentName = targetAgentResult.rows[0]?.name || '其他客服'

          // 插入系统消息：由谁转接
          await db.query(
            `INSERT INTO messages (session_id, direction, msg_type, content)
             VALUES ($1, 'system', 'text', $2)`,
            [sessionId, `会话已由 ${agent.name} 转接给 ${targetAgentName}`]
          )

          // 通知目标客服有新会话（标记转接来源）
          io.to(`agent:${targetAgentId}`).emit('new:session', {
            sessionId,
            visitorName,
            transferredFrom: agent.name
          })

          // 通知原客服转接成功
          socket.emit('transfer:done', { sessionId })

          logger.info(`[WS] 客服 ${agent.name} 将会话 ${sessionId} 转接给 ${targetAgentName}`)
        } catch (err) {
          logger.error('[WS] 转接会话错误:', err)
        }
      })

      // 客服主动退出（跳过断线重连宽限期）
      socket.on('agent:logout', async (ack) => {
        // 取消该客服的重连定时器
        const timer = reconnectTimers.get(agent.id)
        if (timer) {
          clearTimeout(timer)
          reconnectTimers.delete(agent.id)
        }
        // 立即执行离线逻辑
        agentSockets.delete(agent.id)
        socketToAgent.delete(socket.id)
        logger.info(`[WS] 客服主动离线: ${agent.name} (${agent.id})`)
        const active = await db.query(
          `SELECT id, visitor_id, skill_group_id FROM sessions
           WHERE agent_id = $1 AND status = 'active'`,
          [agent.id]
        )
        for (const s of active.rows) {
          await db.query(
            `UPDATE sessions SET agent_id = NULL, status = 'waiting' WHERE id = $1`,
            [s.id]
          )
          await db.query(
            `INSERT INTO messages (session_id, direction, msg_type, content)
             VALUES ($1, 'system', 'text', $2)`,
            [s.id, `${agent.name} 已离线`]
          )
          io.to(`visitor:${s.visitor_id}`).emit('agent:offline', {
            msg: '当前客服已离线，系统会为您重新分配客服，请稍等。'
          })
        }
        await db.query(`UPDATE agents SET status = 'offline' WHERE id = $1`, [agent.id])
        await refreshOnlineAgentsList(io)

        logger.info(`[WS] 客服离线后释放的会话数: ${active.rows.length}, 准备尝试重新分配`)

        // 尝试为释放的会话重新分配其他在线客服
        for (const s of active.rows) {
          try {
            logger.info(`[WS] 尝试重新分配: 访客 ${s.visitor_id} 会话 ${s.id} 技能组 ${s.skill_group_id}`)
            const newAgent = await assignToAgent(s.visitor_id, s.id, s.skill_group_id)
            if (newAgent) {
              const visitorInfo = await db.query(
                'SELECT name FROM visitors WHERE id = $1', [s.visitor_id]
              )
              logger.info(`[WS] 分配成功: 客服 ${newAgent.name}(${newAgent.id}), 通知 new:session 到 agent:${newAgent.id}`)
              io.to(`agent:${newAgent.id}`).emit('new:session', {
                sessionId: s.id,
                visitorName: visitorInfo.rows[0]?.name || '访客',
                offlineMsgCount: 0,
                visitorOnline: connectedVisitors.has(s.visitor_id)
              })
              logger.info(`[WS] 通知 agent:assigned 到 visitor:${s.visitor_id}`)
              io.to(`visitor:${s.visitor_id}`).emit('agent:assigned', {
                agentName: newAgent.name
              })
              await sendWelcome(io, s.id, s.visitor_id, newAgent.id, newAgent.name)
              logger.info(`[WS] 客服离线后重新分配完成: 访客 ${s.visitor_id} → 客服 ${newAgent.name} (${newAgent.id})`)
            } else {
              logger.info(`[WS] 客服离线后无在线客服可分配: 访客 ${s.visitor_id} 会话 ${s.id}`)
            }
          } catch (err) {
            logger.error(`[WS] 客服离线后重新分配异常:`, err)
          }
        }
        // 通知客户端确认离线成功
        if (typeof ack === 'function') ack({ success: true })
      })

      // 客服标记会话已读
      socket.on('agent:mark-read', async (sessionId) => {
        // 更新会话未读数
        await db.query(
          `UPDATE sessions SET unread_count = 0 WHERE id = $1 AND agent_id = $2`,
          [sessionId, agent.id]
        )
        // 将该会话中所有未读的访客消息标记为已读
        const updated = await db.query(
          `UPDATE messages SET status = 'read'
           WHERE session_id = $1 AND direction = 'visitor' AND (status IS NULL OR status = 'sent')
           RETURNING id`,
          [sessionId]
        )
        if (updated.rowCount > 0) {
          // 通知访客：哪些消息已被客服阅读
          const session = await db.query(
            'SELECT visitor_id FROM sessions WHERE id = $1', [sessionId]
          )
          if (session.rows.length > 0) {
            io.to(`visitor:${session.rows[0].visitor_id}`).emit('messages:read', {
              sessionId,
              messageIds: updated.rows.map(r => r.id)
            })
          }
        }
      })

      // 客服离线
      socket.on('disconnect', async () => {
        // 1. 先删除 socket 映射
        socketToAgent.delete(socket.id)

        // 2. 检查该客服是否还有其他活跃的 socket（多标签页场景）
        const hasOtherSockets = [...socketToAgent.values()].some(id => id === agent.id)
        if (hasOtherSockets) {
          // 还有其他标签页连接中，不触发离线
          return
        }

        // 3. 没有其他 socket 了，标记离线
        agentSockets.delete(agent.id)

        // 4. 启动断线重连宽限期（允许页面刷新快速重连）
        const timer = setTimeout(async () => {
          logger.info(`[WS] 客服离线: ${agent.name} (${agent.id})`)

          // 释放该客服的所有活跃会话
          const active = await db.query(
            `SELECT id, visitor_id, skill_group_id FROM sessions
             WHERE agent_id = $1 AND status = 'active'`,
            [agent.id]
          )
          for (const s of active.rows) {
            await db.query(
              `UPDATE sessions SET agent_id = NULL, status = 'waiting' WHERE id = $1`,
              [s.id]
            )
            await db.query(
              `INSERT INTO messages (session_id, direction, msg_type, content)
               VALUES ($1, 'system', 'text', $2)`,
              [s.id, `${agent.name} 已离线`]
            )
            io.to(`visitor:${s.visitor_id}`).emit('agent:offline', {
              msg: '当前客服已离线，系统会为您重新分配客服，请稍等。'
            })
          }

          await db.query(`UPDATE agents SET status = 'offline' WHERE id = $1`, [agent.id])
          await refreshOnlineAgentsList(io)

          logger.info(`[WS] 客服断线后释放的会话数: ${active.rows.length}, 准备尝试重新分配`)

          // 尝试为释放的会话重新分配其他在线客服
          for (const s of active.rows) {
            try {
              logger.info(`[WS] 断线重分配尝试: 访客 ${s.visitor_id} 会话 ${s.id} 技能组 ${s.skill_group_id}`)
              const newAgent = await assignToAgent(s.visitor_id, s.id, s.skill_group_id)
              if (newAgent) {
                const visitorInfo = await db.query(
                  'SELECT name FROM visitors WHERE id = $1', [s.visitor_id]
                )
                logger.info(`[WS] 断线重分配成功: 客服 ${newAgent.name}(${newAgent.id}), 通知 new:session 到 agent:${newAgent.id}`)
                io.to(`agent:${newAgent.id}`).emit('new:session', {
                  sessionId: s.id,
                  visitorName: visitorInfo.rows[0]?.name || '访客',
                  offlineMsgCount: 0,
                  visitorOnline: connectedVisitors.has(s.visitor_id)
                })
                logger.info(`[WS] 断线重分配通知 agent:assigned 到 visitor:${s.visitor_id}`)
                io.to(`visitor:${s.visitor_id}`).emit('agent:assigned', {
                  agentName: newAgent.name
                })
                await sendWelcome(io, s.id, s.visitor_id, newAgent.id, newAgent.name)
                logger.info(`[WS] 断线重分配完成: 访客 ${s.visitor_id} → 客服 ${newAgent.name} (${newAgent.id})`)
              } else {
                logger.info(`[WS] 断线后无在线客服可分配: 访客 ${s.visitor_id} 会话 ${s.id}`)
              }
            } catch (err) {
              logger.error(`[WS] 断线重分配异常:`, err)
            }
          }

          reconnectTimers.delete(agent.id)
        }, RECONNECT_GRACE_MS)

        reconnectTimers.set(agent.id, timer)
      })

    } else {
      // ========== 访客连接 ==========
      const visitorId = socket.handshake.query.visitorId
      if (visitorId) {
        socket.join(`visitor:${visitorId}`)
        socket.visitorId = visitorId
        connectedVisitors.add(visitorId)
        logger.info(`[WS] 访客上线: ${visitorId}`)

        // 通知该访客的客服：访客已上线
        ;(async () => {
          try {
            const active = await db.query(
              `SELECT agent_id FROM sessions WHERE visitor_id = $1 AND status = 'active' LIMIT 1`,
              [visitorId]
            )
            if (active.rows.length > 0) {
              io.to(`agent:${active.rows[0].agent_id}`).emit('visitor:status', {
                visitorId: parseInt(visitorId),
                online: true
              })
            }
          } catch (e) {
            logger.error('[WS] 访客上线通知客服失败:', e)
          }
        })()
        // 检查是否有等待分配的会话，自动分配客服
        ;(async () => {
          try {
            // 查询该访客的等待中会话
            const sessResult = await db.query(
              `SELECT id FROM sessions WHERE visitor_id = $1 AND status = 'waiting' AND agent_id IS NULL ORDER BY created_at LIMIT 1`,
              [visitorId]
            )
            if (sessResult.rows.length > 0) {
              const sessionId = sessResult.rows[0].id
              // 获取会话技能组
              const skillInfo = await db.query(
                'SELECT skill_group_id FROM sessions WHERE id = $1', [sessionId]
              )
              const skillGroupId = skillInfo.rows[0]?.skill_group_id || null
              const agent = await assignToAgent(visitorId, sessionId, skillGroupId)
              if (agent) {
                // 通知客服新会话（含离线留言数）
                const visitorInfo = await db.query(
                  'SELECT name FROM visitors WHERE id = $1', [visitorId]
                )
                const offlineCount = await db.query(
                  `SELECT COUNT(*) FROM messages WHERE session_id = $1 AND direction = 'visitor'`,
                  [sessionId]
                )
                io.to(`agent:${agent.id}`).emit('new:session', {
                  sessionId,
                  visitorName: visitorInfo.rows[0]?.name || '访客',
                  offlineMsgCount: parseInt(offlineCount.rows[0].count),
                  visitorOnline: connectedVisitors.has(visitorId)
                })
                // 通知访客已分配
                io.to(`visitor:${visitorId}`).emit('agent:assigned', {
                  agentName: agent.name
                })
                // 发送客服欢迎语
                await sendWelcome(io, sessionId, visitorId, agent.id, agent.name)
                logger.info(`[ASSIGN] 访客上线自动分配: ${visitorId} → 客服 ${agent.name}`)
                return  // 分配成功，跳过无客服提示
              }
            }

            // 重要：如果访客已有活跃会话（已分配客服），不执行无客服逻辑
            const activeCheck = await db.query(
              `SELECT id, agent_id FROM sessions
               WHERE visitor_id = $1 AND status = 'active' AND agent_id IS NOT NULL
               LIMIT 1`,
              [visitorId]
            )
            if (activeCheck.rows.length > 0) {
              logger.info(`[WS] 访客 ${visitorId} 已有活跃会话，跳过无客服提示`)
              return
            }
            // 无在线客服时发送自动回复并通知访客
            const pendingSession = await db.query(
              `SELECT id FROM sessions WHERE visitor_id = $1 AND status = 'waiting' ORDER BY created_at DESC LIMIT 1`,
              [visitorId]
            )
            if (pendingSession.rows.length > 0) {
              // 非工作时间 → 发送 off_hours 回复（替代 no_agent）
              const offHoursSent = await sendOffHoursReplyIfNeeded(io, pendingSession.rows[0].id, visitorId)
              if (!offHoursSent) {
                const autoReplies = await db.query(
                  `SELECT content FROM auto_replies
                   WHERE (keyword IS NULL OR keyword = '') AND is_active = true
                   AND trigger_type = 'no_agent'
                   ORDER BY sort_order LIMIT 1`
                )
                if (autoReplies.rows.length > 0) {
                  logger.info('[ASSIGN] 无客服在线, 发送自动回复')
                  const autoMsg = await db.query(
                    `INSERT INTO messages (session_id, direction, msg_type, content, status, sender_name)
                     VALUES ($1, 'agent', 'text', $2, 'sent', '客服') RETURNING *`,
                    [pendingSession.rows[0].id, autoReplies.rows[0].content]
                  )
                  io.to(`visitor:${visitorId}`).emit('message', {
                    ...autoMsg.rows[0],
                    agentName: '客服'
                  })
                }
              }
            }
            io.to(`visitor:${visitorId}`).emit('no:agent', {
              msg: '当前暂无客服在线，请留言，客服上线后会第一时间回复您。'
            })
          } catch (err) {
            logger.error('[WS] 访客上线分配错误:', err)
          }
        })()
      }

      // 访客发送消息
      socket.on('visitor:send', async (data) => {
        try {
          let { sessionId, content, msgType } = data
          const messageType = msgType || 'text'

          // 检查会话是否存在
          const check = await db.query(
            `SELECT status FROM sessions WHERE id = $1`, [sessionId]
          )

          if (check.rows.length === 0) {
            // 会话已被删除（客服删除了历史记录），创建新会话
            logger.info(`[WS] 会话 ${sessionId} 已被删除，为该访客创建新会话`)
            const newSession = await db.query(
              `INSERT INTO sessions (visitor_id, status, channel)
               VALUES ($1, 'waiting', 'simulated')
               RETURNING id`,
              [visitorId]
            )
            sessionId = newSession.rows[0].id
            // 通知前端更新 sessionId
            socket.emit('session:renewed', { sessionId })
          } else if (check.rows[0].status === 'closed') {
            // 会话已关闭，自动重开
            await db.query(
              `UPDATE sessions SET status = 'waiting', agent_id = NULL WHERE id = $1`,
              [sessionId]
            )
            logger.info(`[WS] 会话 ${sessionId} 已重开（访客在已结束会话中发消息）`)
          }

          // 插入消息前，统计已有访客消息数（用于判断是否首次留言）
          const msgCountResult = await db.query(
            `SELECT COUNT(*) FROM messages WHERE session_id = $1 AND direction = 'visitor'`,
            [sessionId]
          )
          const isFirstMsg = parseInt(msgCountResult.rows[0].count) === 0

          const msg = await db.query(
            `INSERT INTO messages (session_id, direction, msg_type, content, status)
             VALUES ($1, 'visitor', $2, $3, 'sent') RETURNING *`,
            [sessionId, messageType, content]
          )
          // 通知访客消息已入库（附带数据库ID，用于后续已读状态匹配）
          socket.emit('message:sent', msg.rows[0])

          // 更新会话
          await db.query(
            `UPDATE sessions SET last_msg_at = NOW(), unread_count = COALESCE(unread_count, 0) + 1
             WHERE id = $1`,
            [sessionId]
          )

          // 如果会话还没有客服分配，或分配的客服是管理员，重新分配
          const session = await db.query(
            `SELECT s.agent_id, s.visitor_id, s.skill_group_id, a.role FROM sessions s
             LEFT JOIN agents a ON s.agent_id = a.id
             WHERE s.id = $1`,
            [sessionId]
          )
          const sess = session.rows[0]
          const agentIsAdmin = sess.role === 'admin'

          if (!sess.agent_id || agentIsAdmin) {
            // 如果是管理员正在占用，释放会话
            if (agentIsAdmin) {
              await db.query(
                `UPDATE sessions SET agent_id = NULL WHERE id = $1`,
                [sessionId]
              )
              sess.agent_id = null
            }
            const agent = await assignToAgent(visitorId, sessionId, sess.skill_group_id)
            if (agent) {
              // 通知客服有新消息（含离线留言数）
              const visitorInfo = await db.query(
                'SELECT name FROM visitors WHERE id = $1', [visitorId]
              )
              const offlineCount = await db.query(
                `SELECT COUNT(*) FROM messages WHERE session_id = $1 AND direction = 'visitor'`,
                [sessionId]
              )
              io.to(`agent:${agent.id}`).emit('new:session', {
                sessionId,
                visitorName: visitorInfo.rows[0]?.name || '访客',
                message: msg.rows[0],
                offlineMsgCount: parseInt(offlineCount.rows[0].count),
                visitorOnline: connectedVisitors.has(visitorId)
              })
              // 通知访客已分配客服
              io.to(`visitor:${visitorId}`).emit('agent:assigned', {
                agentName: agent.name
              })
              // 发送欢迎语
              await sendWelcome(io, sessionId, visitorId, agent.id, agent.name)
            } else {
              // 无客服在线 — 自动回复逻辑
              // 非工作时间 → 发送 off_hours 回复（替代 first_msg / no_agent）
              const offHoursSent = await sendOffHoursReplyIfNeeded(io, sessionId, visitorId)
              if (!offHoursSent && isFirstMsg) {
                // 首次留言 → 发送"留言确认"回复
                const firstMsgReply = await db.query(
                  `SELECT content FROM auto_replies
                   WHERE (keyword IS NULL OR keyword = '') AND is_active = true
                   AND trigger_type = 'first_msg'
                   ORDER BY sort_order LIMIT 1`
                )
                if (firstMsgReply.rows.length > 0) {
                  const autoMsg = await db.query(
                    `INSERT INTO messages (session_id, direction, msg_type, content, status, sender_name)
                     VALUES ($1, 'agent', 'text', $2, 'sent', '客服') RETURNING *`,
                    [sessionId, firstMsgReply.rows[0].content]
                  )
                  io.to(`visitor:${visitorId}`).emit('message', {
                    ...autoMsg.rows[0],
                    agentName: '客服'
                  })
                }
              }
              // 非首次留言 → 静默，不回复任何内容
              // 但无论首次还是后续，都需要告知前端无客服状态
              io.to(`visitor:${visitorId}`).emit('no:agent', {
                msg: '暂无客服在线，您的消息已保存，客服上线后会第一时间回复您。'
              })
            }
          } else {
            // 已有客服，推送给客服（附带访客名用于 Toast）
            const visitorInfo = await db.query(
              'SELECT name FROM visitors WHERE id = $1', [visitorId]
            )
            io.to(`agent:${sess.agent_id}`).emit('message', {
              ...msg.rows[0],
              visitorId: parseInt(visitorId),
              visitorName: visitorInfo.rows[0]?.name || '访客',
              visitorOnline: connectedVisitors.has(visitorId)
            })
          }
        } catch (err) {
          logger.error('[WS] 访客发送消息错误:', err)
        }
      })

      // 访客标记客服消息已读（消息在访客端展示时自动触发）
      socket.on('visitor:mark-read', async (data) => {
        try {
          const { sessionId, messageId } = data
          if (!sessionId || !messageId) return
          await db.query(
            `UPDATE messages SET status = 'read'
             WHERE id = $1 AND session_id = $2 AND direction = 'agent'`,
            [messageId, sessionId]
          )
          // 通知客服：该消息已被访客阅读
          const session = await db.query(
            'SELECT agent_id FROM sessions WHERE id = $1', [sessionId]
          )
          if (session.rows.length > 0 && session.rows[0].agent_id) {
            io.to(`agent:${session.rows[0].agent_id}`).emit('message:read', {
              sessionId,
              messageId
            })
          }
        } catch (err) {
          logger.error('[WS] 访客标记已读错误:', err)
        }
      })

      // 访客结束会话
      socket.on('visitor:close', async (data) => {
        try {
          const { sessionId } = data
          if (!sessionId || !visitorId) return

          // 先查会话是否有客服分配
          const sessionCheck = await db.query(
            'SELECT agent_id, status FROM sessions WHERE id = $1 AND visitor_id = $2',
            [sessionId, visitorId]
          )
          if (sessionCheck.rows.length === 0) return
          const sessionRow = sessionCheck.rows[0]

          // 如果会话还没有客服分配，不真正关闭（保持 waiting 状态），让客服上线后能看到留言
          if (!sessionRow.agent_id && sessionRow.status !== 'active') {
            // 插入系统消息
            await db.query(
              `INSERT INTO messages (session_id, direction, msg_type, content)
               VALUES ($1, 'system', 'text', '访客已离开') RETURNING *`,
              [sessionId]
            )
            socket.emit('session:closed', { id: Date.now(), content: '访客已离开', direction: 'system' })
            logger.info(`[WS] 访客 ${visitorId} 离开会话 ${sessionId}（无客服，保持等待）`)
            return
          }

          // 有关联客服 → 正常关闭
          const result = await db.query(
            `UPDATE sessions SET status = 'closed', closed_at = NOW()
             WHERE id = $1 AND visitor_id = $2 AND status != 'closed'`,
            [sessionId, visitorId]
          )
          // 无匹配行：会话可能已被删除或已经关闭
          if (result.rowCount === 0) return

          // 插入系统消息
          const sysMsg = await db.query(
            `INSERT INTO messages (session_id, direction, msg_type, content)
             VALUES ($1, 'system', 'text', '访客已结束会话') RETURNING *`,
            [sessionId]
          )

          // 通知客服（如有分配）
          const session = await db.query(
            'SELECT agent_id FROM sessions WHERE id = $1', [sessionId]
          )
          if (session.rows.length > 0 && session.rows[0].agent_id) {
            io.to(`agent:${session.rows[0].agent_id}`).emit('session:closed', {
              sessionId,
              closedBy: 'visitor'
            })
          }

          // 通知访客
          socket.emit('session:closed', sysMsg.rows[0])

          logger.info(`[WS] 访客 ${visitorId} 结束会话 ${sessionId}`)
        } catch (err) {
          logger.error('[WS] 访客结束会话错误:', err)
        }
      })

      socket.on('disconnect', () => {
        connectedVisitors.delete(visitorId)
        // 通知该访客的客服：访客已离线
        ;(async () => {
          try {
            const active = await db.query(
              `SELECT agent_id FROM sessions WHERE visitor_id = $1 AND status = 'active' LIMIT 1`,
              [visitorId]
            )
            if (active.rows.length > 0) {
              io.to(`agent:${active.rows[0].agent_id}`).emit('visitor:status', {
                visitorId: parseInt(visitorId),
                online: false
              })
            }
          } catch (e) {
            logger.error('[WS] 访客离线通知客服失败:', e)
          }
        })()
        logger.info(`[WS] 访客离线: ${visitorId}`)
      })
    }
  })

  return io
}

// 刷新在线客服列表
async function refreshOnlineAgentsList(io) {
  // 全部在线（排除超级管理员，不对业务展示）
  const allResult = await db.query(
    `SELECT a.id, a.name, a.avatar, a.max_session, a.status, a.role,
      (SELECT string_agg(sg.name, '、' ORDER BY sg.sort_order)
       FROM agent_skills sk JOIN skill_groups sg ON sg.id = sk.skill_group_id
       WHERE sk.agent_id = a.id) as skill_groups
     FROM agents a WHERE a.status = 'online' AND a.role != 'admin'`
  )
  // 可分配访客的（排除超级管理员），用于轮询分配
  const assignable = allResult.rows.filter(a => a.role !== 'admin')
  refreshOnlineAgents(assignable)
  io.emit('agents:online', allResult.rows)
}

// 客服上线后，分配待处理的访客给该客服
async function assignPendingToAgent(io, agent) {
  try {
    const db = require('./db')
    const pending = await db.query(
      `SELECT s.id as session_id, v.id as visitor_id, v.name as visitor_name, s.skill_group_id
       FROM sessions s JOIN visitors v ON v.id = s.visitor_id
       WHERE s.status = 'waiting' AND s.agent_id IS NULL
       ORDER BY s.created_at LIMIT 1`
    )
    if (pending.rows.length === 0) return

    const { session_id, visitor_id, visitor_name, skill_group_id } = pending.rows[0]

    // 有技能组时，检查该客服是否具备对应技能
    if (skill_group_id) {
      const hasSkill = await db.query(
        `SELECT 1 FROM agent_skills WHERE agent_id = $1 AND skill_group_id = $2`,
        [agent.id, skill_group_id]
      )
      if (hasSkill.rows.length === 0) {
        logger.info(`[ASSIGN] 客服 ${agent.name} 无技能组 ${skill_group_id} 权限，跳过`)
        return
      }
    }

    await db.query(
      `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2`,
      [agent.id, session_id]
    )
    logger.info(`[ASSIGN] 客服上线分配: ${agent.name} → 访客 ${visitor_name} (会话 ${session_id})`)

    // 获取离线留言数
    const offlineCount = await db.query(
      `SELECT COUNT(*) FROM messages WHERE session_id = $1 AND direction = 'visitor'`,
      [session_id]
    )

    // 通知客服有新会话（含离线留言数）
    io.to(`agent:${agent.id}`).emit('new:session', {
      sessionId: session_id,
      visitorName: visitor_name,
      offlineMsgCount: parseInt(offlineCount.rows[0].count),
      visitorOnline: connectedVisitors.has(visitor_id)
    })
    // 通知访客已分配
    io.to(`visitor:${visitor_id}`).emit('agent:assigned', {
      agentName: agent.name
    })
    // 发送欢迎语
    await sendWelcome(io, session_id, visitor_id, agent.id, agent.name)
  } catch (err) {
    logger.error('[ASSIGN] 上线分配错误:', err)
  }
}

// 发送客服欢迎语
async function sendWelcome(io, sessionId, visitorId, agentId, agentName) {
  try {
    const db = require('./db')

    // 访客离线时不产生任何欢迎消息（包括"进入对话"和欢迎语）
    if (!connectedVisitors.has(visitorId)) return

    const visitorInfo = await db.query(
      'SELECT name FROM visitors WHERE id = $1', [visitorId]
    )
    const visitorName = visitorInfo.rows[0]?.name || '访客'
    const enterMsg = await db.query(
      `INSERT INTO messages (session_id, direction, msg_type, content)
       VALUES ($1, 'system', 'text', $2) RETURNING *`,
      [sessionId, `${visitorName} 已进入对话`]
    )
    // 只推送给客服（访客无需看到自己进入的提示）
    io.to(`agent:${agentId}`).emit('message', { ...enterMsg.rows[0], session_id: sessionId })

    // 发送客服欢迎语
    const welcome = await db.query(
      `SELECT content FROM auto_replies
       WHERE trigger_type = 'welcome' AND is_active = true
       ORDER BY sort_order LIMIT 1`
    )
    if (welcome.rows.length > 0) {
      const msg = await db.query(
        `INSERT INTO messages (session_id, direction, msg_type, content, sender_name)
         VALUES ($1, 'agent', 'text', $2, $3) RETURNING *`,
        [sessionId, welcome.rows[0].content, agentName]
      )
      io.to(`visitor:${visitorId}`).emit('message', {
        ...msg.rows[0],
        agentName
      })
    }
  } catch (err) {
    logger.error('[WS] 发送欢迎语错误:', err)
  }
}

// 非工作时间自动回复：如果当前是非工作时间且配置了 off_hours 回复，则发送并返回 true
async function sendOffHoursReplyIfNeeded(io, sessionId, visitorId) {
  try {
    const fs = require('fs')
    const path = require('path')
    let config = {}
    try {
      config = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'config', 'business_hours.json'), 'utf-8'))
    } catch { return false }
    if (!isOffHours(config)) return false

    const offHoursReply = await db.query(
      `SELECT content FROM auto_replies
       WHERE trigger_type = 'off_hours' AND is_active = true
       ORDER BY sort_order LIMIT 1`
    )
    if (offHoursReply.rows.length === 0) return false

    const autoMsg = await db.query(
      `INSERT INTO messages (session_id, direction, msg_type, content, status, sender_name)
       VALUES ($1, 'agent', 'text', $2, 'sent', '客服') RETURNING *`,
      [sessionId, offHoursReply.rows[0].content]
    )
    io.to(`visitor:${visitorId}`).emit('message', {
      ...autoMsg.rows[0],
      agentName: '客服'
    })
    logger.info('[WS] 非工作时间自动回复已发送')
    return true
  } catch (err) {
    logger.error('[WS] 非工作时间回复错误:', err)
    return false
  }
}

// 强制客服下线（由管理员在后台触发）
// 释放该客服的所有活跃会话并断开 WebSocket 连接
async function forceLogoutAgent(io, targetAgentId) {
  try {
    const logger = require('./logger')

    // 1. 获取该客服的所有活跃会话
    const active = await db.query(
      `SELECT id, visitor_id, skill_group_id FROM sessions
       WHERE agent_id = $1 AND status = 'active'`,
      [targetAgentId]
    )

    // 2. 释放会话
    for (const s of active.rows) {
      await db.query(
        `UPDATE sessions SET agent_id = NULL, status = 'waiting' WHERE id = $1`,
        [s.id]
      )
      await db.query(
        `INSERT INTO messages (session_id, direction, msg_type, content)
         VALUES ($1, 'system', 'text', '当前客服已被管理员清退')`,
        [s.id]
      )
      io.to(`visitor:${s.visitor_id}`).emit('agent:offline', {
        msg: '当前客服已被清退，系统会为您重新分配客服，请稍等。'
      })
    }

    // 3. 更新客服状态为离线
    await db.query(`UPDATE agents SET status = 'offline' WHERE id = $1`, [targetAgentId])

    // 4. 先发通知给该客服的所有在线页面，再断开连接
    const targetSockets = []
    for (const [sid, aid] of socketToAgent) {
      if (aid === targetAgentId) {
        const sock = io.sockets.sockets.get(sid)
        if (sock) {
          targetSockets.push(sock)
        }
      }
    }
    // 先发事件（让页面跳转到登录页并显示提示），再断开
    targetSockets.forEach(sock => {
      sock.emit('force:logout', { reason: '你已被管理员清退' })
    })
    // 等待 500ms 让事件送达后再断开
    await new Promise(r => setTimeout(r, 500))
    targetSockets.forEach(sock => {
      sock.disconnect(true)
    })
    // 清理 Map
    agentSockets.delete(targetAgentId)
    targetSockets.forEach(sock => {
      socketToAgent.delete(sock.id)
    })

    // 5. 刷新在线客服列表
    const allResult = await db.query(
      `SELECT a.id, a.name, a.avatar, a.max_session, a.status, a.role,
        (SELECT string_agg(sg.name, '、' ORDER BY sg.sort_order)
         FROM agent_skills sk JOIN skill_groups sg ON sg.id = sk.skill_group_id
         WHERE sk.agent_id = a.id) as skill_groups
       FROM agents a WHERE a.status = 'online' AND a.role != 'admin'`
    )
    const assignable = allResult.rows.filter(a => a.role !== 'admin')
    refreshOnlineAgents(assignable)
    io.emit('agents:online', allResult.rows)

    // 6. 尝试为释放的会话重新分配
    for (const s of active.rows) {
      try {
        const newAgent = await assignToAgent(s.visitor_id, s.id, s.skill_group_id)
        if (newAgent) {
          const visitorInfo = await db.query(
            'SELECT name FROM visitors WHERE id = $1', [s.visitor_id]
          )
          io.to(`agent:${newAgent.id}`).emit('new:session', {
            sessionId: s.id,
            visitorName: visitorInfo.rows[0]?.name || '访客',
            visitorOnline: connectedVisitors.has(String(s.visitor_id))
          })
          io.to(`visitor:${s.visitor_id}`).emit('agent:assigned', {
            agentName: newAgent.name
          })
          await sendWelcome(io, s.id, s.visitor_id, newAgent.id, newAgent.name)
        }
      } catch (err) {
        logger.error('[FORCE-LOGOUT] 重新分配异常:', err)
      }
    }

    logger.info(`[FORCE-LOGOUT] 客服 ${targetAgentId} 已被管理员强制清退，释放 ${active.rows.length} 个会话`)
  } catch (err) {
    const logger = require('./logger')
    logger.error('[FORCE-LOGOUT] 强制清退出错:', err)
  }
}

module.exports = { setupSocket, connectedVisitors, agentSockets, forceLogoutAgent }
