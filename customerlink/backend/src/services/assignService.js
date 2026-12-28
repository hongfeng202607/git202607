// 客服分配服务
// 支持按技能组匹配、轮询分配、兜底回退

const db = require('../db')
const logger = require('../logger')

let onlineAgents = []
let roundRobinIndex = 0

// 刷新在线客服列表（从 socket.js 调用）
function refreshOnlineAgents(agents) {
  onlineAgents = agents.map(a => ({ id: a.id, name: a.name, role: a.role }))
}

// 分配客服给访客
// skillGroupId: 可选，指定技能组ID
async function assignToAgent(visitorId, sessionId, skillGroupId) {
  if (onlineAgents.length === 0) {
    roundRobinIndex = 0
    logger.info('[ASSIGN] 无在线客服，roundRobinIndex 已归零')
    return null
  }

  let candidates = onlineAgents

  // 有技能组 → 优先匹配该技能组下的客服
  if (skillGroupId) {
    const skillAgents = await db.query(
      `SELECT a.id, a.name, a.role FROM agents a
       JOIN agent_skills sk ON sk.agent_id = a.id
       WHERE sk.skill_group_id = $1
         AND a.status = 'online'`,
      [skillGroupId]
    )
    if (skillAgents.rows.length > 0) {
      candidates = skillAgents.rows
      logger.info(`[ASSIGN] 技能组 ${skillGroupId} 匹配到 ${candidates.length} 个客服`)
    } else {
      // 本组无人 → 找兜底组
      const fallbackResult = await db.query(
        `SELECT sg.id FROM skill_groups sg
         WHERE sg.is_fallback = true AND sg.id != $1
         LIMIT 1`,
        [skillGroupId]
      )
      if (fallbackResult.rows.length > 0) {
        const fallbackId = fallbackResult.rows[0].id
        const fallbackAgents = await db.query(
          `SELECT a.id, a.name, a.role FROM agents a
           JOIN agent_skills sk ON sk.agent_id = a.id
           WHERE sk.skill_group_id = $1
             AND a.status = 'online'`,
          [fallbackId]
        )
        if (fallbackAgents.rows.length > 0) {
          candidates = fallbackAgents.rows
          logger.info(`[ASSIGN] 技能组 ${skillGroupId} 无人，回退到兜底组 ${fallbackId}`)
        }
      }
      // 兜底也没人 → 保持 candidates = onlineAgents（任意在线客服）
    }
  }

  // 轮询分配
  roundRobinIndex = (roundRobinIndex + 1) % candidates.length
  const agent = candidates[roundRobinIndex]

  if (!agent) return null

  await db.query(
    `UPDATE sessions SET agent_id = $1, status = 'active' WHERE id = $2`,
    [agent.id, sessionId]
  )

  logger.info(`[ASSIGN] 访客 ${visitorId} → 客服 ${agent.name} (${agent.id})`)
  return agent
}

module.exports = { refreshOnlineAgents, assignToAgent }
