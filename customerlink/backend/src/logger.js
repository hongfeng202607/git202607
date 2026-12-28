const fs = require('fs')
const path = require('path')

const LOG_DIR = path.join(__dirname, '..', 'logs')
const LOG_LEVELS = { ERROR: 0, WARN: 1, INFO: 2, DEBUG: 3 }

// 日志染色
const COLORS = {
  ERROR: '\x1b[31m',
  WARN:  '\x1b[33m',
  INFO:  '\x1b[36m',
  DEBUG: '\x1b[90m',
  RESET: '\x1b[0m'
}

let currentLevel = process.env.LOG_LEVEL || 'INFO'

function ensureDir() {
  if (!fs.existsSync(LOG_DIR)) {
    fs.mkdirSync(LOG_DIR, { recursive: true })
  }
}

function getLogFile() {
  const date = new Date().toISOString().slice(0, 10)
  return path.join(LOG_DIR, `${date}.log`)
}

function formatArgs(args) {
  return args.map(a =>
    typeof a === 'object' && a !== null
      ? (a instanceof Error ? a.stack : JSON.stringify(a, null, 2))
      : String(a)
  ).join(' ')
}

function formatTimestamp(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  const hh = String(date.getHours()).padStart(2, '0')
  const mm = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  return `${y}-${m}-${d} ${hh}:${mm}:${ss}`
}

function write(level, ...args) {
  if (LOG_LEVELS[level] > LOG_LEVELS[currentLevel]) return
  ensureDir()

  const now = new Date()
  const timestamp = formatTimestamp(now)
  const message = formatArgs(args)
  const line = `[${timestamp}] [${level}] ${message}`

  // 文件（纯文本）
  fs.appendFileSync(getLogFile(), line + '\n', 'utf-8')

  // 控制台（带颜色）
  const color = COLORS[level] || ''
  console.log(`${color}${line}${COLORS.RESET}`)
}

module.exports = {
  debug: (...args) => write('DEBUG', ...args),
  info:  (...args) => write('INFO', ...args),
  warn:  (...args) => write('WARN', ...args),
  error: (...args) => write('ERROR', ...args),
  setLevel: (lvl) => { currentLevel = lvl }
}
