const fs = require('fs')
const path = require('path')

const CONFIG_PATH = path.join(__dirname, '..', '..', 'config', 'business_hours.json')

function getConfig() {
  try {
    return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8'))
  } catch { return {} }
}

function saveConfig(config) {
  const dir = path.dirname(CONFIG_PATH)
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true })
  fs.writeFileSync(CONFIG_PATH, JSON.stringify(config, null, 2))
}

const express = require('express')
const { authenticate } = require('../middleware/auth')
const router = express.Router()

router.use(authenticate)

// GET /visitor/api/admin/business-hours
router.get('/', (req, res) => {
  const config = getConfig()
  res.json({
    enabled: config.enabled || false,
    days: config.days || [1, 2, 3, 4, 5],    // 1=周一 ... 7=周日
    startTime: config.startTime || '09:00',
    endTime: config.endTime || '18:00'
  })
})

// PUT /visitor/api/admin/business-hours
router.put('/', (req, res) => {
  try {
    const { enabled, days, startTime, endTime } = req.body
    saveConfig({ enabled, days, startTime, endTime, updatedAt: new Date().toISOString() })
    res.json({ success: true })
  } catch (err) {
    res.json({ success: false, error: err.message })
  }
})

// 判断当前是否非工作时间（供 socket.js 调用）
function isOffHours(config) {
  if (!config || !config.enabled) return false
  const now = new Date()
  // 检查星期
  const dayOfWeek = now.getDay() || 7  // JS: 0=Sun, 1=Mon... 转为 7=Sun, 1=Mon...
  if (!config.days.includes(dayOfWeek)) return true  // 不在工作日 → 非工作时间
  // 检查时间
  const [startH, startM] = (config.startTime || '09:00').split(':').map(Number)
  const [endH, endM] = (config.endTime || '18:00').split(':').map(Number)
  const nowMinutes = now.getHours() * 60 + now.getMinutes()
  const startMinutes = startH * 60 + startM
  const endMinutes = endH * 60 + endM
  return nowMinutes < startMinutes || nowMinutes >= endMinutes
}

module.exports = { router, isOffHours }
