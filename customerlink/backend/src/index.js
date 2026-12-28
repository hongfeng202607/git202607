const http = require('http')
const express = require('express')
const cors = require('cors')
const path = require('path')
const fs = require('fs')
const logger = require('./logger')
const mime = require('mime-types')
const { PORT } = require('./config')
const { setupSocket } = require('./socket')

// 全局异常保护，防止未捕获的 Promise 拒绝导致服务崩溃
process.on('unhandledRejection', (err) => {
  logger.error('[FATAL] 未捕获的 Promise 拒绝:', err)
})
process.on('uncaughtException', (err) => {
  logger.error('[FATAL] 未捕获的异常:', err)
})

// 路由
const authRoutes = require('./routes/auth')
const visitorRoutes = require('./routes/visitors')
const sessionRoutes = require('./routes/sessions')
const quickReplyRoutes = require('./routes/quickReplies')
const statsRoutes = require('./routes/statistics')
const adminRoutes = require('./routes/admin')
const uploadRoutes = require('./routes/upload')
const skillGroupRoutes = require('./routes/skillGroups')
const dashboardRoutes = require('./routes/dashboard')
const cleanupRoutes = require('./routes/cleanup')
const gitRoutes = require('./routes/gitManager')
const { router: backupRoutes, startScheduler } = require('./backup')
const { router: businessHoursRoutes } = require('./routes/businessHours')

const app = express()
const server = http.createServer(app)

// 中间件
app.use(cors())
app.use(express.json())
app.use(express.urlencoded({ extended: true }))

// 让 socket.io 的 HTTP 轮询请求跳过静态中间件，避免被 SPA 回退拦截
app.use('/visitor/socket.io', (req, res, next) => next())

// 静态文件（前端构建产物）— 根路径 + /visitor 路径（供域名映射用）
app.use(express.static(path.join(__dirname, '../../frontend/dist')))
app.use('/visitor', express.static(path.join(__dirname, '../../frontend/dist')))

// 上传目录 - 自定义路由（替代 express.static，显式设置 Content-Type 解决微信浏览器兼容问题）
const uploadsDir = path.join(__dirname, '../uploads')
function serveUpload(req, res) {
  // 从原始 URL 中提取文件名：支持 /uploads/xxx.jpg 和 /visitor/uploads/xxx.jpg
  const filename = (req.originalUrl || req.url).replace(/^\/.*uploads\//, '')
  if (!filename || filename.includes('..')) {
    return res.status(400).end()
  }
  const filePath = path.join(uploadsDir, filename)
  if (!fs.existsSync(filePath)) {
    return res.status(404).end()
  }
  const contentType = mime.lookup(filePath) || 'application/octet-stream'
  res.set({
    'Content-Type': contentType,
    'Cache-Control': 'public, max-age=86400',
    'Access-Control-Allow-Origin': '*',
    'X-Content-Type-Options': 'nosniff'
  })
  res.sendFile(filePath)
}
app.use('/uploads', serveUpload)
app.use('/visitor/uploads', serveUpload)
app.use('/api/upload', uploadRoutes)
app.use('/visitor/api/upload', uploadRoutes)

// API 路由（根路径 + /visitor 路径）
app.use('/api/auth', authRoutes)
app.use('/api/visitors', visitorRoutes)
app.use('/api/sessions', sessionRoutes)
app.use('/api/quick-replies', quickReplyRoutes)
app.use('/api/statistics', statsRoutes)
app.use('/api/admin', adminRoutes)
app.use('/visitor/api/auth', authRoutes)
app.use('/visitor/api/visitors', visitorRoutes)
app.use('/visitor/api/sessions', sessionRoutes)
app.use('/visitor/api/quick-replies', quickReplyRoutes)
app.use('/visitor/api/statistics', statsRoutes)
app.use('/visitor/api/admin', adminRoutes)
app.use('/api/skill-groups', skillGroupRoutes)
app.use('/visitor/api/skill-groups', skillGroupRoutes)
app.use('/visitor/api/dashboard', dashboardRoutes)
app.use('/visitor/api/cleanup', cleanupRoutes)
app.use('/api/git', gitRoutes)
app.use('/visitor/api/admin/business-hours', businessHoursRoutes)
app.use('/visitor/api/admin', backupRoutes)
const wechatService = require('./services/wechatService')
app.get('/wechat/callback', (req, res) => {
  const { signature, timestamp, nonce, echostr } = req.query
  if (wechatService.verifySignature(signature, timestamp, nonce)) {
    res.send(echostr)
  } else {
    res.send('invalid signature')
  }
})

app.post('/wechat/callback', async (req, res) => {
  try {
    const msg = await wechatService.parseXmlMessage(req.body)
    const { msgType, event, eventKey, fromUser, toUser } = msg

    if (msgType === 'event' && event === 'CLICK' && eventKey === 'CUSTOMER_SERVICE') {
      // 用户点击公众号菜单【欧客服】→ 返回引导消息
      const reply = wechatService.buildSkillMenuReply(fromUser, toUser)
      return res.send(reply)
    }

    // 其他消息类型暂不处理
    res.send('success')
  } catch (err) {
    console.error('[WECHAT] 处理消息错误:', err)
    res.send('success')
  }
})

// 图片 base64 代理：返回图片的数据 URI 格式，供微信浏览器等兼容性兜底使用
app.get('/visitor/api/image-base64/:filename', (req, res) => {
  const filename = req.params.filename
  if (!filename || filename.includes('..')) {
    return res.status(400).json({ error: 'Invalid filename' })
  }
  const filePath = path.join(uploadsDir, filename)
  if (!fs.existsSync(filePath)) {
    return res.status(404).json({ error: 'File not found' })
  }
  const contentType = mime.lookup(filePath) || 'image/png'
  try {
    const buf = fs.readFileSync(filePath)
    const base64 = buf.toString('base64')
    res.json({ dataUri: `data:${contentType};base64,${base64}` })
  } catch (err) {
    res.status(500).json({ error: 'Failed to read file' })
  }
})

// 图片直接代理：返回原始图片字节（可作为 <img> 的 src 直接使用）
// 放在 /visitor/api/ 下以匹配 nginx 转发规则
app.get('/visitor/api/image/:filename', (req, res) => {
  const filename = req.params.filename
  if (!filename || filename.includes('..')) {
    return res.status(400).end()
  }
  const filePath = path.join(uploadsDir, filename)
  if (!fs.existsSync(filePath)) {
    return res.status(404).end()
  }
  const contentType = mime.lookup(filePath) || 'application/octet-stream'
  res.set({
    'Content-Type': contentType,
    'Cache-Control': 'public, max-age=86400',
    'Access-Control-Allow-Origin': '*'
  })
  res.sendFile(filePath)
})

// SPA 回退 — Express 5 使用 {*path} 语法
app.get('/{*path}', (req, res) => {
  res.sendFile(path.join(__dirname, '../../frontend/dist/index.html'))
})
app.get('/visitor/{*path}', (req, res) => {
  // socket.io 的 HTTP 轮询请求不应返回 SPA 页面，让 engine.io 处理
  if (req.path.startsWith('/visitor/socket.io')) {
    return res.status(404).end()
  }
  res.sendFile(path.join(__dirname, '../../frontend/dist/index.html'))
})

// 启动 WebSocket
const io = setupSocket(server)
app.set('io', io)

// 启动服务器
server.listen(PORT, async () => {
  // 启动时将所有客服置为离线（避免上次运行的残留在线状态）
  try {
    const db = require('./db')
    await db.query(`UPDATE agents SET status = 'offline' WHERE status = 'online'`)
    logger.info('  [初始化] 所有客服已重置为离线状态')
  } catch (err) {
    console.error('  [初始化] 重置客服状态失败:', err.message)
  }

  // 自动迁移：messages 表增加 recalled 字段（支持消息撤回）
  try {
    const db = require('./db')
    await db.query(`ALTER TABLE messages ADD COLUMN IF NOT EXISTS recalled BOOLEAN DEFAULT FALSE`)
    await db.query(`ALTER TABLE messages ADD COLUMN IF NOT EXISTS recalled_at TIMESTAMP`)
    logger.info('  [迁移] messages 表 recalled 字段已就绪')
  } catch (err) {
    console.error('  [迁移] 添加 recalled 字段失败:', err.message)
  }

  logger.info(`\n  🐱 LinkChat 客服系统 v1.0.6\n  ─────────────────────\n  服务地址: http://localhost:${PORT}\n  客服工作台: http://localhost:${PORT}/agent\n  访客页面: http://localhost:${PORT}/visitor\n  API: http://localhost:${PORT}/api\n  ─────────────────────\n  按 Ctrl+C 停止服务\n`)

  // 启动自动备份调度
  startScheduler()
})
