const { execSync } = require('child_process')
const fs = require('fs')
const path = require('path')
const { DB } = require('./config')

const DEFAULT_BACKUP_DIR = path.join(__dirname, '..', 'backups')
const CONFIG_PATH = path.join(__dirname, '..', 'config', 'backup.json')

if (!fs.existsSync(DEFAULT_BACKUP_DIR)) fs.mkdirSync(DEFAULT_BACKUP_DIR, { recursive: true })
const configDir = path.dirname(CONFIG_PATH)
if (!fs.existsSync(configDir)) fs.mkdirSync(configDir, { recursive: true })

let schedulerTimer = null

function getSchedule() {
  try {
    return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf-8'))
  } catch { return {} }
}

function saveSchedule(config) {
  fs.writeFileSync(CONFIG_PATH, JSON.stringify(config, null, 2))
}

function getBackupDir() {
  const schedule = getSchedule()
  return schedule.backupDir || DEFAULT_BACKUP_DIR
}

function ensureDir(dir) {
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true })
}

function listBackups() {
  const dir = getBackupDir()
  if (!fs.existsSync(dir)) return []
  const files = fs.readdirSync(dir).filter(f => f.endsWith('.sql'))
  return files.map(f => {
    const stat = fs.statSync(path.join(dir, f))
    return { filename: f, filepath: path.join(dir, f), size: stat.size, createdAt: stat.mtime }
  }).sort((a, b) => b.createdAt - a.createdAt)
}

function doBackup() {
  const schedule = getSchedule()
  const dir = schedule.backupDir || DEFAULT_BACKUP_DIR
  ensureDir(dir)
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  const filename = `linkchat${y}${m}${d}.sql`
  const filepath = path.join(dir, filename)
  const pgDump = DB.pg_dump_path || 'pg_dump'
  // --clean --if-exists 让备份包含 DROP TABLE，确保还原时不会因表已存在而失败
  const cmd = `"${pgDump}" --clean --if-exists -h ${DB.host} -p ${DB.port} -U ${DB.user} -d ${DB.database} -f "${filepath}"`
  execSync(cmd, { env: { ...process.env, PGPASSWORD: DB.password }, timeout: 120000 })
  return filename
}

function cleanExpired(retentionDays) {
  const dir = getBackupDir()
  if (!fs.existsSync(dir)) return 0
  const cutoff = Date.now() - retentionDays * 86400000
  let cleaned = 0
  for (const f of fs.readdirSync(dir)) {
    const fp = path.join(dir, f)
    if (f.endsWith('.sql') && fs.statSync(fp).mtimeMs < cutoff) {
      fs.unlinkSync(fp)
      cleaned++
    }
  }
  return cleaned
}

function startScheduler() {
  if (schedulerTimer) return
  const logger = require('./logger')
  schedulerTimer = setInterval(() => {
    try {
      const schedule = getSchedule()
      if (!schedule.enabled) return
      const now = new Date()
      const [h, m] = (schedule.time || '03:00').split(':').map(Number)
      if (now.getHours() !== h || now.getMinutes() !== m) return

      const freq = schedule.frequency || 'daily'
      if (freq === 'weekly' && now.getDay() !== (schedule.dayOfWeek ?? 1)) return
      if (freq === 'monthly' && now.getDate() !== (schedule.dayOfMonth ?? 1)) return

      const filename = doBackup()
      logger.info(`[BACKUP] 自动备份完成: ${filename}`)
      schedule.lastBackupAt = new Date().toISOString()
      saveSchedule(schedule)

      const cleaned = cleanExpired(schedule.retentionDays || 30)
      if (cleaned > 0) logger.info(`[BACKUP] 自动清理了 ${cleaned} 个过期备份`)
    } catch (err) {
      const logger = require('./logger')
      logger.error('[BACKUP] 自动备份出错:', err.message)
    }
  }, 60000)
}

function stopScheduler() {
  if (schedulerTimer) { clearInterval(schedulerTimer); schedulerTimer = null }
}

// ====== Express Router ======
const express = require('express')
const router = express.Router()
const { authenticate } = require('./middleware/auth')

function requireAdmin(req, res, next) {
  if (req.agent.role !== 'admin') return res.status(403).json({ error: '仅超级管理员可操作' })
  next()
}
router.use(authenticate, requireAdmin)

router.post('/backup', (req, res) => {
  try {
    const filename = doBackup()
    const dir = getBackupDir()
    res.json({ success: true, filename, filepath: path.join(dir, filename) })
  } catch (err) {
    const msg = err.message
    if (msg.includes('not recognized') || msg.includes('not found') || msg.includes('ENOENT')) {
      res.json({ success: false, error: `pg_dump 未找到，请在 config.js 中配置 DB.pg_dump_path（当前: ${DB.pg_dump_path || '未设置'}）` })
    } else {
      res.json({ success: false, error: msg })
    }
  }
})

router.get('/backups', (req, res) => {
  try { res.json({ files: listBackups(), backupDir: getBackupDir() }) }
  catch (err) { res.json({ success: false, error: err.message }) }
})

router.get('/backups/:filename/download', (req, res) => {
  const filename = decodeURIComponent(req.params.filename)
  const fp = path.join(getBackupDir(), filename)
  if (!fs.existsSync(fp)) return res.status(404).json({ error: '文件不存在' })
  res.download(fp)
})

router.delete('/backups/:filename', (req, res) => {
  try {
    const filename = decodeURIComponent(req.params.filename)
    const fp = path.join(getBackupDir(), filename)
    if (!fs.existsSync(fp)) return res.json({ success: false, error: '文件不存在' })
    fs.unlinkSync(fp)
    res.json({ success: true })
  } catch (err) {
    res.json({ success: false, error: err.message })
  }
})

router.post('/backup/restore', (req, res) => {
  try {
    const { filename } = req.body
    if (!filename) return res.json({ success: false, error: '请指定备份文件' })
    const fp = path.join(getBackupDir(), filename)
    if (!fs.existsSync(fp)) return res.json({ success: false, error: '文件不存在' })
    const pgDump = DB.pg_dump_path || 'pg_dump'
    const psqlPath = pgDump.replace('pg_dump.exe', 'psql.exe').replace('pg_dump', 'psql')
    // --set ON_ERROR_STOP=1 让 psql 遇到错误立即停止并返回非零退出码
    const cmd = `"${psqlPath}" -h ${DB.host} -p ${DB.port} -U ${DB.user} -d ${DB.database} --set ON_ERROR_STOP=1 -f "${fp}"`
    execSync(cmd, { env: { ...process.env, PGPASSWORD: DB.password }, timeout: 300000 })
    res.json({ success: true })
  } catch (err) {
    res.json({ success: false, error: err.message })
  }
})

router.get('/backup/schedule', (req, res) => {
  res.json(getSchedule())
})

router.put('/backup/schedule', (req, res) => {
  try {
    const config = { ...getSchedule(), ...req.body, updatedAt: new Date().toISOString() }
    saveSchedule(config)
    res.json({ success: true })
  } catch (err) {
    res.json({ success: false, error: err.message })
  }
})

// 目录浏览
router.get('/backup/drives', (req, res) => {
  if (process.platform === 'win32') {
    const drives = []
    for (let i = 65; i <= 90; i++) {
      const d = String.fromCharCode(i) + ':\\'
      if (fs.existsSync(d)) drives.push(d)
    }
    res.json(drives)
  } else {
    res.json(['/'])
  }
})

router.get('/backup/dir-browser', (req, res) => {
  try {
    const dir = req.query.path || (process.platform === 'win32' ? 'C:\\' : '/')
    const entries = fs.readdirSync(dir, { withFileTypes: true })
    const subdirs = entries
      .filter(e => e.isDirectory())
      .map(e => ({ name: e.name, path: path.join(dir, e.name) }))
      .sort((a, b) => a.name.localeCompare(b.name))
    res.json({ currentPath: dir, dirs: subdirs })
  } catch (err) {
    res.json({ currentPath: req.query.path || '', dirs: [], error: err.message })
  }
})

module.exports = { router, startScheduler, stopScheduler }
