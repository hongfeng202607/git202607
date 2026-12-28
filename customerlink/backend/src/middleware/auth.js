const jwt = require('jsonwebtoken')
const { JWT_SECRET } = require('../config')

// 验证 JWT token（必需）
function authenticate(req, res, next) {
  const header = req.headers.authorization
  if (!header || !header.startsWith('Bearer ')) {
    return res.status(401).json({ error: '未登录' })
  }

  const token = header.split(' ')[1]
  try {
    const decoded = jwt.verify(token, JWT_SECRET)
    req.agent = decoded
    next()
  } catch (err) {
    return res.status(401).json({ error: 'token 无效或已过期' })
  }
}

// 可选验证 JWT token（访客、客服均可）
function optionalAuthenticate(req, res, next) {
  const header = req.headers.authorization
  if (!header || !header.startsWith('Bearer ')) {
    return next()  // 无 token 也继续（访客场景）
  }
  try {
    const token = header.split(' ')[1]
    req.agent = jwt.verify(token, JWT_SECRET)
  } catch (err) {
    // token 无效也继续
  }
  next()
}

module.exports = { authenticate, optionalAuthenticate }
