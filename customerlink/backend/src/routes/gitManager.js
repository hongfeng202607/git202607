// Git 版本快照管理接口
// 注意：当前环境限制 child_process 可用性，使用预加载缓存方案
const express = require('express')
const path = require('path')
const fs = require('fs')
const logger = require('../logger')

const router = express.Router()
const PROJECT_DIR = path.resolve(__dirname, '../../..')
const GIT_DIR = path.join(PROJECT_DIR, '.git')

// ========== 缓存层 ==========
const cache = {
  status: { branch: '-', dirty: false, dirtyCount: 0, last: null, changes: [] },
  log: { commits: [] },
  updatedAt: null
}

/**
 * 执行 git 命令（失败时或不可用时返回 null）
 */
function tryGit(args) {
  try {
    const { execFileSync } = require('child_process')
    const git = path.join('F:', 'Git', 'bin', 'git.exe')
    const result = execFileSync(git, args, { cwd: PROJECT_DIR, encoding: 'utf-8', timeout: 10000 })
    return result.trim()
  } catch (_) {
    return null
  }
}

/**
 * 刷新状态缓存
 */
function refreshStatus() {
  try {
    const raw = tryGit(['status', '--porcelain'])
    if (raw === null) return false

    const changes = raw
      ? raw.split('\n').filter(Boolean).map(line => {
          const status = line.slice(0, 2).trim()
          const file = line.slice(2).trim()
          return { status, file }
        })
      : []

    const branch = tryGit(['rev-parse', '--abbrev-ref', 'HEAD']) || '-'
    const lastCommit = tryGit(['log', '-1', '--format=%H|%an|%ai|%s']) || ''

    let last = null
    if (lastCommit) {
      const [hash, author, date, ...msgParts] = lastCommit.split('|')
      last = { hash: hash.slice(0, 8), author, date, message: msgParts.join('|') }
    }

    cache.status = { branch, dirty: changes.length > 0, dirtyCount: changes.length, last, changes }
    return true
  } catch (_) {
    return false
  }
}

/**
 * 刷新日志缓存
 */
function refreshLog() {
  try {
    const log = tryGit(['log', '-20', '--format=%H|%an|%ai|%s'])
    if (log === null) return false

    const commits = log.split('\n').filter(Boolean).map(line => {
      const [hash, author, date, ...msgParts] = line.split('|')
      return { hash: hash.slice(0, 8), author, date, message: msgParts.join('|') }
    })
    cache.log = { commits }
    return true
  } catch (_) {
    return false
  }
}

// ========== 通过文件系统读取 git 状态（备用方案） ==========
function readRef(path) {
  try {
    return fs.readFileSync(path, 'utf-8').trim()
  } catch (_) {
    return null
  }
}

/**
 * 通过 .git 目录读取 HEAD 信息
 */
function headFromFS() {
  const head = readRef(path.join(GIT_DIR, 'HEAD'))
  if (!head) return null
  // "ref: refs/heads/master" 或直接是 commit hash (detached HEAD)
  if (head.startsWith('ref: ')) {
    const ref = head.slice(5)
    const commit = readRef(path.join(GIT_DIR, ref))
    return { branch: ref.replace('refs/heads/', ''), commit: commit ? commit.slice(0, 8) : '-' }
  }
  return { branch: '(detached)', commit: head.slice(0, 8) }
}

/**
 * 从 .git/logs/HEAD 读取最近 N 条提交
 */
function logsFromFS(count = 20) {
  try {
    const content = fs.readFileSync(path.join(GIT_DIR, 'logs', 'HEAD'), 'utf-8')
    const lines = content.trim().split('\n').filter(Boolean).reverse().slice(0, count)
    return lines.map(line => {
      const parts = line.split('\t')
      const msg = parts[1] || ''
      const meta = parts[0] ? parts[0].split(' ') : []
      const hash2 = meta[1] || ''
      return { hash: hash2.slice(0, 8), message: msg }
    })
  } catch (_) {
    return []
  }
}

// ========== 启动时刷新 ==========
// 先尝试用 git 命令
const initOk = refreshStatus() && refreshLog()
if (!initOk) {
  // 备用：从 .git 文件系统读取
  logger.info('[GIT] 使用文件系统方式读取 git 信息')
  const head = headFromFS()
  if (head) {
    cache.status.branch = head.branch
    cache.status.last = { hash: head.commit, message: '(来自 .git/HEAD)' }
  }
  cache.log.commits = logsFromFS(20)
}
cache.updatedAt = new Date().toISOString()
logger.info(`[GIT] 初始化完成: branch=${cache.status.branch}, commits=${cache.log.commits.length}`)

// 定期刷新（每30秒）
setInterval(() => {
  const ok = refreshStatus() && refreshLog()
  if (!ok) {
    // 尝试一次子进程模式
    const head = headFromFS()
    if (head) {
      cache.status.branch = head.branch
    }
    cache.log.commits = logsFromFS(20)
  }
  cache.updatedAt = new Date().toISOString()
}, 30000).unref()

// ========== 路由 ==========

/**
 * GET /api/git/status — 返回缓存的 git 状态
 */
router.get('/status', (req, res) => {
  res.json({ ...cache.status, _cached: cache.updatedAt })
})

/**
 * GET /api/git/log — 返回缓存的提交历史
 */
router.get('/log', (req, res) => {
  const count = Math.min(parseInt(req.query.count) || 20, 100)
  const commits = cache.log.commits.slice(0, count)
  res.json({ commits, _cached: cache.updatedAt })
})

/**
 * POST /api/git/snapshot — 无法通过 API 实现，返回指导信息
 */
router.post('/snapshot', (req, res) => {
  res.status(400).json({
    error: '当前环境不支持通过 API 创建 git 快照',
    guide: '请使用项目根目录的 git-snapshot.bat 脚本'
  })
})

module.exports = router
