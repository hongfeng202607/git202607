<template>
  <div class="visitor-page">
    <!-- 未开始咨询 -->
    <div class="start-screen" v-if="!sessionId">
      <div class="start-card">
        <div class="logo">LinkChat</div>
        <h3>在线客服</h3>
        <p>您好！欢迎咨询，请点击下方按钮开始。</p>
        <button @click="startChat" :disabled="connecting">
          {{ connecting ? '连接中...' : '开始咨询' }}
        </button>
      </div>
    </div>

    <!-- 聊天界面 -->
    <div class="chat-screen" v-else>
      <div class="chat-header">
        <span class="header-title">在线客服</span>
        <div class="header-right">
          <span class="header-status">{{ agentName ? '已分配客服' : '等待客服...' }}</span>
          <button class="close-btn" :disabled="sessionEnded" :class="{ 'btn-disabled': sessionEnded }" @click="closeSession">结束会话</button>
        </div>
      </div>

      <div class="messages" ref="msgRef">
        <div
          v-for="msg in messages"
          :key="msg.id"
          :class="['msg', msg.direction === 'visitor' ? 'self' : (msg.recalled || msg.direction === 'system' ? 'system' : 'other')]"
        >
          <div class="msg-label" v-if="msg.direction === 'agent' && !msg.recalled">{{ msg.agentName === '客服' ? '系统' : msg.agentName }}</div>
          <div class="msg-bubble" v-if="msg.recalled">客服撤回了一条消息</div>
          <div class="msg-bubble" v-else-if="msg.msg_type === 'image'">
            <img :src="safeImgSrc(msg)" class="v-msg-image" @click="previewVisitorImage(msg)" @error="onImgError($event, msg)" />
          </div>
          <div class="msg-bubble" v-else>{{ msg.content }}</div>
          <div class="msg-time">{{ formatTime(msg.created_at) }}<span class="read-tag" v-if="msg.direction === 'visitor'">{{ msg.status === 'read' ? ' ✓✓' : ' ✓' }}</span></div>
        </div>
        <div class="no-agent-notice" v-if="noAgent">{{ noAgent }}</div>
      </div>

      <!-- 表情弹出面板 -->
      <div class="v-emoji-popup" v-if="showEmojiPicker && !sessionEnded" @click.stop>
        <div class="v-emoji-grid">
          <span v-for="e in (showAllEmoji ? emojiList : defaultEmojis)" :key="e" class="v-emoji-item" @click="insertEmoji(e)">{{ e }}</span>
          <span v-if="!showAllEmoji" class="v-emoji-item v-emoji-more" @click="showAllEmoji = true">更多</span>
        </div>
      </div>

      <div class="input-area" v-if="!sessionEnded">
        <button class="emoji-btn" @click.stop="showEmojiPicker = !showEmojiPicker" title="表情">😊</button>
        <button class="emoji-btn" @click="uploadImage()" title="图片">🖼️</button>
        <input
          v-model="inputText"
          placeholder="输入消息，按回车发送"
          @keyup.enter="sendMessage"
          maxlength="500"
        />
        <button @click="sendMessage" :disabled="!inputText.trim()">发送</button>
      </div>
      <div class="ended-area" v-else>
        <span>会话已结束</span>
        <button class="reopen-btn" @click="reopenSession">继续咨询</button>
      </div>
    </div>

    <!-- 图片页面内全屏预览 -->
    <div class="v-preview-overlay" v-if="previewUrl" @click="previewUrl = null">
      <span class="v-preview-close">✕</span>
      <img :src="previewUrl" class="v-preview-img" />
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { io } from 'socket.io-client'

const route = useRoute()

const VISITOR_ID_KEY = 'customerlink_visitor_id'

const nickname = ref('')
const sessionId = ref(null)
const visitorId = ref(null)
const messages = ref([])
const inputText = ref('')
const agentName = ref('')
const noAgent = ref('')
const emojiList = ['😀','😁','😂','🤣','😃','😄','😅','😆','😉','😊','😋','😎','😍','😘','🥰','😗','😙','😚','🙂','🤗','🤩','🤔','😮','😯','😌','😛','😜','😝','🤤','👍','👊','✊','🤛','🤜','👏','🙌','👐','🤲','🤝','🙏','✌️','🤘','🤙','💪','✋','👋','🤟','❤️','🧡','💛','💚','💙','💜','🖤','💔','❣️','💕','💞','💓','💗','💖','💘','💝','💟','🎉','🎊','🎈','🎁','🎀','💡','🔥','⭐','🌟','✨','💯','✅','❌','❓','❗','➕','➖','✔️','👌','👎']
const defaultEmojis = ['😀','😂','😊','😍','👍','❤️']
const showEmojiPicker = ref(false)
const showAllEmoji = ref(false)
const msgRef = ref(null)
const connecting = ref(false)
const sessionEnded = ref(false)
const previewUrl = ref(null)

// 访客端图片预览：页面内全屏显示，不跳转
function previewVisitorImage(msg) {
  if (!msg || !msg.content) return
  const filename = getFilename(msg.content)
  previewUrl.value = filename ? '/visitor/api/image/' + filename : msg.content
}

let socket = null

// ========== 页面加载时尝试重连已有活跃会话 ==========
onMounted(async () => {
  const savedVisitorId = localStorage.getItem(VISITOR_ID_KEY)
  if (savedVisitorId) {
    try {
      const skill = route.query.skill || ''
      const res = await fetch(`/visitor/api/visitors/${savedVisitorId}/session?skill=${encodeURIComponent(skill)}`)
      const data = await res.json()
      if (data.hasActiveSession) {
        // 有活跃会话，直接重连
        visitorId.value = parseInt(savedVisitorId)
        sessionId.value = data.session.id
        if (data.session.agentName) {
          agentName.value = data.session.agentName
        }
        // 加载消息历史
        const msgRes = await fetch(
          `/visitor/api/visitors/${visitorId.value}/messages?sessionId=${sessionId.value}`
        )
        messages.value = await msgRes.json()
        // 主动解析图片消息
        resolveAllImages(messages.value)
        // 连接 WebSocket
        connectSocket(visitorId.value)
        await nextTick()
        scrollToBottom()
        return
      }
    } catch (e) {
      console.error('重连失败，进入新会话流程:', e)
    }
  }
  // 没有活跃会话 → 停留在开始页，等待用户点击"开始咨询"
})

// ========== WebSocket 连接（抽取为独立函数，重连与新会话共用） ==========
function connectSocket(vId) {
  if (socket) {
    socket.disconnect()
    socket = null
  }

  socket = io({
    query: { visitorId: vId },
    path: '/visitor/socket.io'
  })

  socket.on('connect', () => {
    console.log('[访客] WebSocket 已连接')
  })

  socket.on('message', (msg) => {
    messages.value.push(msg)
    scrollToBottom()
    // 主动解析收到的图片消息
    if (msg.msg_type === 'image') resolveImageMsg(msg)
    // 客服的消息被显示在聊天区，自动标记为已读
    if (msg.direction === 'agent' && socket) {
      socket.emit('visitor:mark-read', { sessionId: sessionId.value, messageId: msg.id })
    }
    if (msg.direction !== 'visitor' && document.hidden) {
      notifyNewMessage(msg.content)
    }
  })

  socket.on('agent:assigned', (data) => {
    agentName.value = data.agentName || '客服'
    noAgent.value = ''
  })

  socket.on('no:agent', (data) => {
    noAgent.value = data.msg
  })

  socket.on('agents:online', (agents) => {
    const online = agents.filter(a => a.role !== 'admin')
    if (online.length === 0 && !agentName.value) {
      noAgent.value = '当前暂无客服在线，请留言，客服上线后会第一时间回复您。'
    } else {
      noAgent.value = ''
    }
  })

// ====== 消息已读追踪：解决 messages:read 比 message:sent 先到的竞态问题 ======
const readMessageIds = new Set()

// 客服已读消息
socket.on('messages:read', (data) => {
  if (!data.messageIds) return
  data.messageIds.forEach(id => readMessageIds.add(Number(id)))
  const idSet = new Set(data.messageIds.map(Number))
  messages.value.forEach(msg => {
    if (idSet.has(msg.id)) {
      msg.status = 'read'
    }
  })
})

// 服务端确认消息已入库，更新本地消息ID为数据库ID
socket.on('message:sent', (serverMsg) => {
  if (!serverMsg || !serverMsg.id || !serverMsg.session_id) return
  const local = messages.value.find(m =>
    m.session_id === serverMsg.session_id &&
    m.content === serverMsg.content &&
    m.direction === serverMsg.direction &&
    typeof m.id === 'number' && m.id > 1000000000000
  )
  if (local) {
    local.id = serverMsg.id
    // 如果该消息在 messages:read 中已被标记为已读，覆盖 status
    local.status = readMessageIds.has(serverMsg.id) ? 'read' : (serverMsg.status || 'sent')
  }
})

  socket.on('session:closed', (msg) => {
    messages.value.push({
      id: Date.now(),
      content: '—— 会话已结束 ——',
      direction: 'system',
      created_at: new Date().toISOString()
    })
    agentName.value = ''
    sessionEnded.value = true
    scrollToBottom()
  })

  socket.on('agent:offline', (data) => {
    messages.value.push({
      id: Date.now(),
      content: '—— 客服已离线，正在为您重新分配客服 ——',
      direction: 'system',
      created_at: new Date().toISOString()
    })
    agentName.value = ''
    noAgent.value = data.msg
    scrollToBottom()
  })

  // 会话被重建（原会话已被客服删除）
  socket.on('session:renewed', (data) => {
    sessionId.value = data.sessionId
    console.log('[访客] 会话已重建，新会话ID:', data.sessionId)
  })

  // 客服撤回消息
  socket.on('message:recalled', (data) => {
    if (data.sessionId && data.messageId) {
      const msg = messages.value.find(m => m.id === data.messageId)
      if (msg) {
        msg.recalled = true
      }
    }
  })
}

// ========== 开始咨询（新会话） ==========
// 新对话时顺便获取访客地理位置（浏览器端查询ip-api.com，避免服务端被nginx挡）
let cachedLocation = null
async function fetchVisitorLocation() {
  if (cachedLocation) return cachedLocation
  const timeout = (ms) => new Promise((_, reject) => setTimeout(() => reject(new Error('timeout')), ms))
  // 使用国内可用的 IPIP.net 定位服务（支持 HTTPS，国内网络友好）
  try {
    const r = await Promise.race([
      fetch('https://myip.ipip.net/json'),
      timeout(5000)
    ])
    const data = await r.json()
    if (data?.ret === 'ok' && data?.data?.location) {
      const loc = data.data.location
      cachedLocation = { province: loc[1] || '', city: loc[2] || '' }
      return cachedLocation
    }
  } catch (_) {}
  return { province: '', city: '' }
}

async function startChat() {
  if (!nickname.value.trim()) {
    nickname.value = '访客' + Date.now().toString().slice(-4)
  }
  connecting.value = true

  try {
    // 获取访客地理位置（异步并行，不阻塞后续流程）
    const locPromise = fetchVisitorLocation()
    const savedVisitorId = localStorage.getItem(VISITOR_ID_KEY)
    const skill = route.query.skill || ''
    const loc = await locPromise
    const body = savedVisitorId
      ? { name: nickname.value.trim(), visitorId: parseInt(savedVisitorId), skill, ...loc }
      : { name: nickname.value.trim(), skill, ...loc }

    const res = await fetch('/visitor/api/visitors/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    })
    const data = await res.json()

    // 访客已被删除（清理数据后），清除缓存重新创建
    if (data.visitorIdNotFound) {
      localStorage.removeItem(VISITOR_ID_KEY)
      startChat()
      return
    }

    visitorId.value = data.visitor.id
    sessionId.value = data.session.id

    // 持久化 visitorId（后续刷新页面可重连）
    localStorage.setItem(VISITOR_ID_KEY, data.visitor.id)

    // 连接 WebSocket
    connectSocket(visitorId.value)
  } catch (e) {
    console.error('启动聊天失败:', e)
  } finally {
    connecting.value = false
  }
}

// ========== 上传图片 ==========
async function uploadImage() {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = 'image/*'
  input.onchange = async () => {
    const file = input.files?.[0]
    if (!file) return
    const form = new FormData()
    form.append('file', file)
    try {
      const [res, dataUri] = await Promise.all([
        fetch('/visitor/api/upload', { method: 'POST', body: form }),
        // 等待上传的同时将文件转为 data URI（用于移动端直接显示）
        new Promise((resolve) => {
          const reader = new FileReader()
          reader.onload = () => resolve(reader.result)
          reader.onerror = () => resolve(null)
          reader.readAsDataURL(file)
        })
      ])
      const data = await res.json()
      if (data.url && socket) {
        socket.emit('visitor:send', {
          sessionId: sessionId.value,
          content: data.url,
          msgType: 'image'
        })
        messages.value.push({
          id: Date.now(),
          content: data.url,
          _localDataUri: dataUri,
          status: 'sent',
          msg_type: 'image',
          direction: 'visitor',
          session_id: sessionId.value,
          created_at: new Date().toISOString()
        })
        scrollToBottom()
      }
    } catch (e) {
      console.error('上传图片失败:', e)
    }
  }
  input.click()
}

function insertEmoji(e) {
  inputText.value += e
  showEmojiPicker.value = false
}

// 点击页面其他位置关闭表情/弹出面板
function closePopups(e) {
  showEmojiPicker.value = false
  showAllEmoji.value = false
}

// 注册关闭弹出面板的全局点击监听
document.addEventListener('click', closePopups)

// ========== 发送消息 ==========
function sendMessage() {
  const text = inputText.value.trim()
  if (!text || !socket) return

  // 如果会话已结束，发送消息时自动重开
  if (sessionEnded.value) {
    sessionEnded.value = false
  }

  socket.emit('visitor:send', {
    sessionId: sessionId.value,
    content: text
  })

  messages.value.push({
    id: Date.now(),
    content: text,
    status: 'sent',
    direction: 'visitor',
    session_id: sessionId.value,
    created_at: new Date().toISOString()
  })

  inputText.value = ''
  scrollToBottom()
}

// ========== 结束会话 ==========
function closeSession() {
  if (!socket || !sessionId.value || sessionEnded.value) return
  sessionEnded.value = true
  socket.emit('visitor:close', { sessionId: sessionId.value })
}

// ========== 继续咨询（重开已结束的会话） ==========
function reopenSession() {
  sessionEnded.value = false
  messages.value.push({
    id: Date.now() + 1,
    content: '—— 您已重新开启会话 ——',
    direction: 'system',
    created_at: new Date().toISOString()
  })
  scrollToBottom()
}

function formatTime(t) {
  if (!t) return ''
  const d = new Date(t)
  const now = new Date()
  const hhmm = d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })

  // 今天
  if (d.toDateString() === now.toDateString()) return hhmm

  // 昨天
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (d.toDateString() === yesterday.toDateString()) return `昨天 ${hhmm}`

  // 今年内
  if (d.getFullYear() === now.getFullYear()) {
    return `${d.getMonth() + 1}/${d.getDate()} ${hhmm}`
  }

  // 去年及更早
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()} ${hhmm}`
}

// ========== 图片加载（多方案主动解析，不依赖浏览器 onerror） ==========

function getFilename(url) {
  if (!url) return null
  const parts = url.split('/')
  return parts[parts.length - 1] || null
}

// 安全的初始图片源
function safeImgSrc(msg) {
  if (!msg || !msg.content) return ''
  if (msg._localDataUri) return msg._localDataUri
  if (msg.resolvedSrc) return msg.resolvedSrc
  const filename = getFilename(msg.content)
  if (filename) return '/visitor/api/image/' + filename
  return msg.content
}

// 主动解析图片：收到消息后立即异步尝试多种加载方式
async function resolveImageMsg(msg) {
  if (!msg || msg.msg_type !== 'image' || msg._localDataUri || msg.resolvedSrc) return
  const proxyUrl = '/visitor/api/image/' + getFilename(msg.content)
  const origUrl = msg.content

  // 尝试 A: new Image() 程序化加载
  try {
    await new Promise((resolve, reject) => {
      const img = new Image()
      img.onload = resolve
      img.onerror = reject
      img.src = proxyUrl
    })
    msg.resolvedSrc = proxyUrl
    console.log('[IMG] A-Image() 加载成功:', proxyUrl)
    return
  } catch (_) {}

  // 尝试 B: fetch + arrayBuffer → 手动转 base64（绕过 blob/URL.createObjectURL）
  try {
    const r = await fetch(origUrl, { cache: 'no-cache' })
    if (r.ok) {
      const buf = await r.arrayBuffer()
      const bytes = new Uint8Array(buf)
      let binary = ''
      for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i])
      const ct = r.headers.get('content-type') || 'image/png'
      msg.resolvedSrc = `data:${ct};base64,${btoa(binary)}`
      console.log('[IMG] B-arrayBuffer 转 base64 成功')
      return
    }
  } catch (_) {}

  // 尝试 C: fetch + blob → createObjectURL
  try {
    const r = await fetch(origUrl, { cache: 'no-cache' })
    if (r.ok) {
      const blob = await r.blob()
      msg.resolvedSrc = URL.createObjectURL(blob)
      console.log('[IMG] C-fetch+blob 成功')
      return
    }
  } catch (_) {}

  // 尝试 D: XHR + blob
  try {
    const blob = await new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('GET', origUrl, true)
      xhr.responseType = 'blob'
      xhr.onload = () => xhr.status === 200 ? resolve(xhr.response) : reject(xhr.status)
      xhr.onerror = reject
      xhr.send()
    })
    msg.resolvedSrc = URL.createObjectURL(blob)
    console.log('[IMG] D-XHR+blob 成功')
    return
  } catch (_) {}

  // 尝试 E: 服务端 base64 代理
  try {
    const r = await fetch('/visitor/api/image-base64/' + getFilename(msg.content))
    const data = await r.json()
    if (data.dataUri) {
      msg.resolvedSrc = data.dataUri
      console.log('[IMG] E-base64代理成功')
      return
    }
  } catch (_) {}

  console.warn('[IMG] 所有加载方案均失败:', proxyUrl)
}

// 对所有图片消息触发异步解析
function resolveAllImages(msgs) {
  msgs.forEach(msg => {
    if (msg.msg_type === 'image' && !msg._localDataUri && !msg.resolvedSrc) {
      resolveImageMsg(msg)
    }
  })
}

// onerror 兜底：触发重新解析
function onImgError(event, msg) {
  const img = event.target
  if (img.dataset.retried) return
  img.dataset.retried = '1'
  console.log('[IMG] onerror触发，重新解析:', msg.content)
  resolveImageMsg(msg).then(() => {
    if (msg.resolvedSrc) img.src = msg.resolvedSrc
  })
}

function scrollToBottom() {
  nextTick(() => {
    if (msgRef.value) {
      msgRef.value.scrollTop = msgRef.value.scrollHeight
    }
  })
}

onUnmounted(() => {
  if (socket) {
    socket.disconnect()
    socket = null
  }
  document.removeEventListener('click', closePopups)
})

// 通知
let titleTimer = null
function notifyNewMessage(content) {
  const origTitle = document.title
  let flash = true
  clearInterval(titleTimer)
  titleTimer = setInterval(() => {
    document.title = flash ? '[新消息] 在线客服' : origTitle
    flash = !flash
  }, 800)
  setTimeout(() => {
    clearInterval(titleTimer)
    document.title = origTitle
  }, 6000)

  // 播放提示音
  try {
    const audio = new Audio('/sounds/msg.wav')
    audio.volume = 0.8
    audio.play().catch(() => {})
  } catch (_) {}

  if ('Notification' in window && Notification.permission === 'granted') {
    new Notification('在线客服', { body: content.substring(0, 50), icon: '/favicon.ico' })
  }
}

if ('Notification' in window && Notification.permission === 'default') {
  Notification.requestPermission()
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden) {
    clearInterval(titleTimer)
    document.title = '在线客服'
  }
})
</script>

<style scoped>
.visitor-page {
  height: var(--app-height, 100vh);
  display: flex;
  justify-content: center;
  align-items: center;
  background: #f0f0f0;
  font-family: -apple-system, "Microsoft YaHei", sans-serif;
}

/* 开始页 */
.start-screen {
  text-align: center;
}
.start-card {
  background: #fff;
  border-radius: 16px;
  padding: 48px 36px;
  width: 380px;
  box-shadow: 0 2px 16px rgba(0,0,0,0.06);
}
.logo {
  font-size: 32px;
  font-weight: 600;
  color: #07c160;
  margin-bottom: 12px;
}
.start-card h3 {
  font-size: 20px;
  color: #333;
  margin-bottom: 8px;
}
.start-card p {
  font-size: 14px;
  color: #888;
  margin-bottom: 24px;
}
.start-card input {
  width: 100%;
  padding: 12px 16px;
  border: 2px solid #e0e0e0;
  border-radius: 8px;
  font-size: 15px;
  outline: none;
  margin-bottom: 14px;
  transition: border-color 0.2s;
  box-sizing: border-box;
}
.start-card input:focus {
  border-color: #07c160;
}
.start-card button {
  width: 100%;
  padding: 12px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 8px;
  font-size: 16px;
  cursor: pointer;
}
.start-card button:disabled {
  background: #ccc;
  cursor: not-allowed;
}

/* 聊天页 */
.chat-screen {
  width: 100%;
  max-width: 480px;
  height: var(--app-height, 100vh);
  display: flex;
  flex-direction: column;
  background: #fff;
  box-shadow: 0 0 20px rgba(0,0,0,0.05);
}
.chat-header {
  padding: 14px 20px;
  background: #07c160;
  color: #fff;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.header-title {
  font-size: 16px;
  font-weight: 500;
}
.header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}
.header-status {
  font-size: 12px;
  opacity: 0.8;
}
.close-btn {
  background: rgba(255,255,255,0.15);
  border: 1px solid rgba(255,255,255,0.3);
  color: #fff;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
}
.close-btn:hover {
  background: rgba(255,255,255,0.25);
}
.messages {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px;
  background: #f9f9f9;
}
.msg {
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
}
.msg.self { align-items: flex-end; }
.msg.other { align-items: flex-start; }
.msg.system { align-items: center; }
.msg.system .msg-bubble {
  background: transparent;
  color: #999;
  font-size: 12px;
  padding: 4px 8px;
  text-align: center;
  width: 100%;
}
.msg-label {
  font-size: 11px;
  color: #888;
  margin-bottom: 4px;
  margin-left: 4px;
}
.v-msg-image {
  max-width: 180px;
  max-height: 180px;
  border-radius: 8px;
  cursor: pointer;
  display: block;
}
.v-preview-overlay {
  position: fixed;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.85);
  display: flex;
  justify-content: center;
  align-items: flex-start;
  z-index: 200;
  overflow: auto;
  -webkit-overflow-scrolling: touch;
}
.v-preview-img {
  display: block;
  margin: auto;
  max-width: 100vw;
  max-height: none;
}
.v-preview-close {
  position: fixed;
  top: 16px;
  right: 16px;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0,0,0,0.4);
  color: #fff;
  border-radius: 50%;
  font-size: 18px;
  z-index: 201;
  cursor: pointer;
}
.msg.self .msg-bubble {
  background: #07c160;
  color: #fff;
  border-radius: 16px 4px 16px 16px;
  padding: 10px 14px;
  max-width: 75%;
  word-break: break-word;
}
.msg.other .msg-bubble {
  background: #fff;
  border: 1px solid #e0e0e0;
  color: #333;
  border-radius: 4px 16px 16px 16px;
  padding: 10px 14px;
  max-width: 75%;
  word-break: break-word;
}
.msg-time {
  font-size: 11px;
  color: #ccc;
  margin-top: 4px;
}
.no-agent-notice {
  text-align: center;
  color: #e6a23c;
  font-size: 12px;
  padding: 8px;
  background: #fff3e0;
  border-radius: 8px;
  margin: 8px 0;
}

/* 表情弹出 */
.v-emoji-popup {
  border-top: 1px solid #e0e0e0;
  max-height: 200px;
  overflow-y: auto;
  background: #fff;
  padding: 8px;
}
.v-emoji-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
}
.v-emoji-item {
  font-size: 22px;
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  line-height: 1;
}
.v-emoji-item:hover {
  background: #f0f0f0;
}
.v-emoji-more {
  font-size: 11px !important;
  color: #999;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 36px;
}

/* 输入区 */
.input-area {
  border-top: 1px solid #e0e0e0;
  padding: 12px 16px;
  display: flex;
  gap: 8px;
  align-items: center;
  background: #fff;
}
.emoji-btn {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  background: #f5f5f5;
  border: 1px solid #e0e0e0;
  border-radius: 18px;
  cursor: pointer;
  font-size: 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}
.emoji-btn:hover {
  background: #e8f8ef;
  border-color: #07c160;
}
.input-area input {
  flex: 1;
  padding: 10px 14px;
  border: 1px solid #ddd;
  border-radius: 24px;
  outline: none;
  font-size: 14px;
}
.input-area input:focus {
  border-color: #07c160;
}
.input-area button {
  padding: 10px 20px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 24px;
  cursor: pointer;
  font-size: 14px;
}
.input-area button:disabled {
  background: #ccc;
  cursor: not-allowed;
}

/* 会话已结束区域 */
.ended-area {
  border-top: 1px solid #e0e0e0;
  padding: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  background: #f5f5f5;
}
.ended-area span {
  font-size: 13px;
  color: #999;
}
.reopen-btn {
  padding: 8px 24px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 20px;
  cursor: pointer;
  font-size: 14px;
}
.reopen-btn:hover {
  background: #06b056;
}
</style>
