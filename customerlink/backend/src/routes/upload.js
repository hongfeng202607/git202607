const express = require('express')
const multer = require('multer')
const path = require('path')
const fs = require('fs')
const { optionalAuthenticate } = require('../middleware/auth')

const router = express.Router()

// 确保上传目录存在
const uploadDir = path.join(__dirname, '../../uploads')
if (!fs.existsSync(uploadDir)) {
  fs.mkdirSync(uploadDir, { recursive: true })
}

// multer 配置
const storage = multer.diskStorage({
  destination: (req, file, cb) => cb(null, uploadDir),
  filename: (req, file, cb) => {
    const ext = path.extname(file.originalname)
    const name = Date.now() + '-' + Math.random().toString(36).slice(2, 8) + ext
    cb(null, name)
  }
})

const upload = multer({
  storage,
  limits: { fileSize: 10 * 1024 * 1024 }, // 10MB
  fileFilter: (req, file, cb) => {
    const allowed = ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp']
    const ext = path.extname(file.originalname).toLowerCase()
    if (allowed.includes(ext)) {
      cb(null, true)
    } else {
      cb(new Error('仅支持图片格式: jpg/png/gif/webp/bmp'))
    }
  }
})

// 上传图片（访客无需登录，客服带 token 可选）
router.post('/', optionalAuthenticate, (req, res) => {
  upload.single('file')(req, res, (err) => {
    if (err) {
      return res.status(400).json({ error: err.message || '上传失败' })
    }
    if (!req.file) {
      return res.status(400).json({ error: '请选择文件' })
    }
    // 使用绝对 URL（微信浏览器需要完整路径）
    const protocol = req.headers['x-forwarded-proto'] || req.protocol
    const host = req.headers['x-forwarded-host'] || req.headers['host']
    const url = `${protocol}://${host}/uploads/${req.file.filename}`
    res.json({ url })
  })
})

module.exports = router
