// WeChat Gateway — 微信服务号对接
// 负责签名验证、消息解析、回复构建

const crypto = require('crypto')
const xml2js = require('xml2js')
const { WECHAT, SKILL_MAP, VISITOR_URL } = require('../config')

const parseXml = new xml2js.Parser({ explicitArray: false, trim: true })
const buildXml = new xml2js.Builder({ headless: true, cdata: true })

// 验证微信签名
function verifySignature(signature, timestamp, nonce) {
  const arr = [WECHAT.token, timestamp, nonce].sort()
  const sha1 = crypto.createHash('sha1').update(arr.join('')).digest('hex')
  return sha1 === signature
}

// 解析微信 XML 消息
async function parseXmlMessage(xmlBody) {
  const result = await parseXml.parseStringPromise(xmlBody)
  const xml = result.xml || {}
  return {
    msgType: xml.MsgType || '',
    event: xml.Event || '',
    eventKey: xml.EventKey || '',
    fromUser: xml.FromUserName || '',
    toUser: xml.ToUserName || '',
    msgId: xml.MsgId || '',
    content: xml.Content || ''
  }
}

// 构建文本回复 XML
function buildTextReply(fromUser, toUser, content) {
  const timestamp = Math.floor(Date.now() / 1000)
  return `<xml>
  <ToUserName><![CDATA[${fromUser}]]></ToUserName>
  <FromUserName><![CDATA[${toUser}]]></FromUserName>
  <CreateTime>${timestamp}</CreateTime>
  <MsgType><![CDATA[text]]></MsgType>
  <Content><![CDATA[${content}]]></Content>
</xml>`
}

// 构建技能引导消息（5个业务选项链接）
function buildSkillMenuReply(fromUser, toUser) {
  const lines = Object.entries(SKILL_MAP).map(([key, val]) => {
    const emojis = { order: '📦', after_sale: '🔧', complaint: '📢', activity: '🎉', other: '❓' }
    return `${emojis[key] || '•'} ${val.label}\n${VISITOR_URL}?skill=${key}`
  })

  const content = `您好，欢迎使用在线客服！请选择您要咨询的业务类型：\n\n${lines.join('\n\n')}\n\n点击以上链接即可进入在线客服。`
  return buildTextReply(fromUser, toUser, content)
}

// 调微信客服消息 API 主动推送（占位）
async function sendCustomMessage(openid, content, accessToken) {
  // TODO: 主动推送（需 access_token）
  return true
}

// 获取 access_token（占位）
async function getAccessToken() {
  // TODO: 缓存 + 定时刷新
  return ''
}

module.exports = {
  verifySignature,
  parseXmlMessage,
  buildTextReply,
  buildSkillMenuReply,
  sendCustomMessage,
  getAccessToken
}
