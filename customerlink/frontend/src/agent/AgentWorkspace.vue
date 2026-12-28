<template>
  <div class="workspace">
    <!-- 侧边栏：会话列表 -->
    <aside class="sidebar">
      <h3>LinkChat <span class="version-tag" @click="showChangelog = true" title="版本更新说明">v1.0.6</span></h3>
      <div class="sidebar-agent-info">
        <div class="sidebar-agent-name">{{ agent.currentAgent?.name }}</div>
        <div class="sidebar-agent-actions">
          <div class="sound-selector">
            <select v-model="notifySound" @change="saveSoundPref" title="通知音">
              <option value="msg.wav">新消息</option>
              <option value="chat.wav">会话提醒</option>
              <option value="wait.wav">等待提示</option>
              <option value="none">静音</option>
            </select>
          </div>
          <div class="agent-actions">
            <button class="link-btn" @click="showChangePwd = true">密码</button>
            <button class="link-btn" @click="goAdmin" v-if="agent.currentAgent?.role === 'manager' || agent.currentAgent?.role === 'admin'">管理</button>
            <button class="logout-btn" @click="handleLogout">退出</button>
          </div>
        </div>
      </div>

      <div class="session-search">
        <input v-model="searchText" placeholder="搜索访客..." />
      </div>

      <div class="session-tabs">
        <button :class="['tab', tab === 'active' && 'active']" @click="tab = 'active'">
          进行中 ({{ activeSessions.length + waitingSessions.length }})
        </button>
        <button :class="['tab', tab === 'history' && 'active']" @click="tab = 'history'; loadHistory()">
          历史记录 ({{ historySessions.length }})
        </button>
      </div>

      <div class="session-list">
        <div
          v-for="s in filteredSessions"
          :key="s.id"
          :class="['session-item', s.id === currentSession?.id && 'selected', newSessionIds.has(s.id) && 'session-new']"
          @click="selectSession(s, true)"
        >
          <div class="session-name">
            <span :class="['dot', visitorOnline(s) ? 'on' : 'off']"></span>
            {{ s.visitor_name || '匿名访客' }}
            <span class="skill-tag" v-if="s.skill_group_name">{{ s.skill_group_name }}</span>
            <span class="location-tag" v-if="s.province || s.city">{{ displayLocation(s) }}</span>
            <span class="transfer-tag" v-if="transferredFrom[s.id]">由{{ transferredFrom[s.id] }}转接</span>
          </div>
          <div class="session-preview">
            <span class="offline-badge" v-if="s.offline_msg_count > 0 && (!s.unread_count || s.unread_count === 0) && !readOfflineSessions.has(s.id)">{{ s.offline_msg_count }}条离线留言</span>
            <span class="unread" v-if="s.unread_count > 0 && s.id !== currentSession?.id">
              {{ s.unread_count > 99 ? '99+' : s.unread_count }}
            </span>
            <span class="msg-count" v-if="tab === 'history'">{{ s.msg_count || 0 }}条消息</span>
            <button class="delete-btn" v-if="tab === 'history'" @click.stop="deleteHistory(s)" title="删除记录">✕</button>
          </div>
        </div>
        <div v-if="filteredSessions.length === 0" class="empty">
          {{ tab === 'history' ? '暂无历史会话' : '暂无会话' }}
        </div>
      </div>

      <!-- 同事列表 -->
      <div class="colleagues-panel">
        <div class="colleagues-header" @click="showColleagues = !showColleagues">
          <span class="colleagues-title"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg> 同事</span>
          <span class="colleagues-count">{{ allAgents.filter(a => a.status === 'online').length }}在线</span>
          <span class="colleagues-arrow">{{ showColleagues ? '▼' : '▶' }}</span>
        </div>
        <div class="colleagues-list" v-if="showColleagues">
          <div v-for="a in sortedColleagues" :key="a.id" class="colleague-item" :class="{ 'is-me': a.id === agent.currentAgent?.id }">
            <span :class="['colleague-dot', a.status === 'online' ? 'on' : 'off']"></span>
            <span :class="['colleague-name', a.status === 'online' ? 'online' : '']">{{ a.name }}{{ a.id === agent.currentAgent?.id ? '（我）' : '' }}</span>
            <span class="colleague-skills" v-if="a.skill_groups">{{ a.skill_groups }}</span>
          </div>
        </div>
      </div>
    </aside>

    <!-- 主区域：聊天 -->
    <main class="chat-area" v-if="currentSession">
      <!-- 会话头部 -->
      <div class="chat-header">
        <span class="chat-visitor-name">
          {{ currentVisitorName }}
          <span :class="['online-dot', visitorOnline(currentSession) ? 'on' : 'off']"></span>
          <span class="location-tag" v-if="currentSession?.province || currentSession?.city">{{ displayLocation(currentSession) }}</span>
        </span>
        <div class="chat-actions">
          <button class="action-btn transfer" @click="showTransfer = true" v-if="currentSession?.status !== 'closed'">转接</button>
          <button class="action-btn close" @click="closeSession" v-if="currentSession?.status === 'active'">结束会话</button>
          <span class="closed-tag" v-if="currentSession?.status === 'closed'">已结束</span>
        </div>
      </div>

      <!-- 消息列表 -->
      <div class="messages" ref="msgRef">
        <div
          v-for="msg in chatMessages"
          :key="msg.id"
          :class="['msg', msg.direction === 'visitor' ? 'other' : (msg.sender_name && msg.sender_name !== agent.currentAgent?.name ? 'other' : 'self'), (msg.direction === 'system' || msg.recalled) ? 'system' : '']"
        >
          <div class="msg-label" v-if="msg.direction === 'agent' && msg.sender_name && !msg.recalled">
            {{ msg.sender_name === '客服' ? '系统' : (msg.sender_name === agent.currentAgent?.name ? '我' : msg.sender_name) }}
          </div>
          <!-- 已撤回的消息 -->
          <div class="msg-system" v-if="msg.recalled">
            {{ msg.sender_name === agent.currentAgent?.name ? '你撤回了一条消息' : (msg.sender_name || '客服') + '撤回了一条消息' }}
          </div>
          <!-- 图片消息 -->
          <div class="msg-bubble" v-else-if="msg.msg_type === 'image'">
            <img :src="safeImgSrc(msg)" class="msg-image" @click="previewImage(safeImgSrc(msg))" @error="onImgError($event, msg)" />
          </div>
          <!-- 文本消息（非系统消息） -->
          <div class="msg-bubble" v-else-if="msg.direction !== 'system'">{{ msg.content }}</div>
          <!-- 系统消息 -->
          <div class="msg-system" v-else>{{ msg.content }}</div>
          <div class="msg-time">
            {{ formatTime(msg.created_at) }}
            <span class="read-tag" v-if="msg.direction === 'agent' && msg.sender_name === agent.currentAgent?.name && !msg.recalled">
              {{ msg.status === 'read' ? ' ✓✓' : ' ✓' }}
            </span>
            <span class="recall-btn" v-if="recallableIds.has(msg.id)" @click.stop="recallMessage(msg)">撤回</span>
          </div>
        </div>
      </div>

      <!-- 输入区 + 快捷回复弹出 -->
      <div class="input-wrapper">
        <!-- 表情选择弹出面板 -->
        <div class="emoji-popup" v-if="showEmojiPicker" @click.stop>
          <div class="emoji-grid">
            <span v-for="e in (showAllEmoji ? emojiList : defaultEmojis)" :key="e" class="emoji-item" @click="insertEmoji(e)">{{ e }}</span>
            <span v-if="!showAllEmoji" class="emoji-item emoji-more" @click="showAllEmoji = true">更多</span>
          </div>
        </div>

        <!-- 快捷回复弹出面板 -->
        <div class="qr-popup" v-if="showQuickReplies" @click.stop>
          <div class="qr-popup-header">
            <span>快捷回复</span>
            <button class="qr-popup-close" @click="showQuickReplies = false">&times;</button>
          </div>
          <div class="qr-popup-tabs">
            <button
              v-for="g in replyGroups"
              :key="g.id"
              :class="['qr-popup-tab', g.id === currentGroupId && 'active']"
              @click="switchReplyGroup(g.id)"
            >
              {{ g.name }}
            </button>
          </div>
          <div class="qr-popup-list">
            <div
              v-for="r in currentReplies"
              :key="r.id"
              class="qr-popup-item"
              @click="insertReplyAndClose(r.content)"
            >
              <div class="qr-popup-item-title">{{ r.title }}</div>
              <div class="qr-popup-item-preview">{{ r.content }}</div>
            </div>
            <div class="qr-popup-empty" v-if="currentReplies.length === 0">暂无快捷回复</div>
          </div>
        </div>

        <div class="input-area" v-if="!sessionClosed && currentSession?.status !== 'closed'">
          <button class="qr-toggle" @click.stop="showEmojiPicker = !showEmojiPicker; showQuickReplies = false" title="表情">😊</button>
          <button class="qr-toggle" @click="triggerImageUpload" title="图片">🖼️</button>
          <button class="qr-toggle" @click.stop="toggleQuickReplies" title="快捷回复">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>
              <line x1="9" y1="10" x2="15" y2="10"/>
              <line x1="12" y1="7" x2="12" y2="13"/>
            </svg>
          </button>
          <textarea
            v-model="inputText"
            @keydown.enter.exact.prevent="sendMessage"
            placeholder="输入消息，Enter发送"
            rows="2"
          ></textarea>
          <button class="send-btn" @click="sendMessage" :disabled="!inputText.trim()">发送</button>
        </div>
        <div class="input-disabled" v-if="sessionClosed || currentSession?.status === 'closed'">
          <span>{{ sessionClosed ? '访客已结束会话，无法发送消息' : '历史会话，仅可查看' }}</span>
        </div>
      </div>
    </main>

    <!-- 无会话选中 -->
    <main class="chat-area empty-state" v-else>
      <div class="empty-hint">
        <img src="/logo-empty.png" class="empty-logo" alt="LinkChat">
        <div class="empty-text">请从左侧选择一个会话</div>
      </div>
    </main>

    <!-- 转接弹窗 -->
    <div class="modal-overlay" v-if="showTransfer" @click.self="showTransfer = false">
      <div class="modal">
        <h4>转接给</h4>
        <div
          v-for="a in onlineAgents.filter(a => a.id !== agent.currentAgent?.id)"
          :key="a.id"
          class="agent-option"
          @click="transferTo(a.id)"
        >
          <span class="transfer-agent-name">{{ a.name }}</span>
          <span class="transfer-agent-skills" v-if="a.skill_groups">{{ a.skill_groups }}</span>
        </div>
        <div v-if="onlineAgents.length <= 1" class="empty-hint">没有其他在线客服</div>
        <button class="cancel-btn" @click="showTransfer = false">取消</button>
      </div>
    </div>

    <!-- 修改密码弹窗 -->
    <div class="modal-overlay" v-if="showChangePwd" @click.self="showChangePwd = false">
      <div class="modal">
        <h4>修改密码</h4>
        <div v-if="pwdError" class="pwd-error">{{ pwdError }}</div>
        <div v-if="pwdSuccess" class="pwd-success">{{ pwdSuccess }}</div>
        <input v-model="pwdForm.oldPassword" type="password" placeholder="当前密码" />
        <input v-model="pwdForm.newPassword" type="password" placeholder="新密码" />
        <input v-model="pwdForm.confirmPassword" type="password" placeholder="确认新密码" />
        <button class="action-btn" @click="changePassword" :disabled="pwdLoading" style="width:100%;margin-top:8px;">{{ pwdLoading ? '修改中...' : '确认修改' }}</button>
        <button class="cancel-btn" @click="showChangePwd = false">取消</button>
      </div>
    </div>

    <!-- Toast 通知容器 -->
    <div class="toast-container">
      <div
        v-for="t in toasts"
        :key="t.id"
        class="toast-item"
        @click="selectSessionById(t.sessionId)"
      >
        <div class="toast-name">{{ t.name }}</div>
        <div class="toast-preview">{{ t.preview }}</div>
      </div>
    </div>
    <!-- 版本更新说明弹窗 -->
    <div class="modal-overlay" v-if="showChangelog" @click.self="showChangelog = false">
      <div class="modal changelog-modal">
        <h4>版本更新说明</h4>
        <div class="changelog-list">
          <div class="changelog-version" v-for="ver in changelog" :key="ver.version">
            <div class="changelog-version-title">{{ ver.version }}<template v-if="ver.date">（{{ ver.date }}）</template><template v-else>（{{ ver.label }}）</template></div>
            <ul class="changelog-items">
              <li v-for="item in ver.items" :key="item.text">
                <span :class="['changelog-tag', item.type]">{{ typeLabel(item.type) }}</span> {{ item.text }}
              </li>
            </ul>
          </div>
        </div>
        <button class="cancel-btn" @click="showChangelog = false">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '../stores/agent'
import { useSocketStore } from '../stores/socket'
import changelog from '../changelog'
function typeLabel(t) { return { fix: '修复', add: '新增', opt: '优化' }[t] || t }

const router = useRouter()
const agent = useAgentStore()
const ws = useSocketStore()

// 当前 Tab
const tab = ref('active')

// 会话列表
const activeSessions = ref([])
const waitingSessions = ref([])
const historySessions = ref([])
const currentSession = ref(null)
const searchText = ref('')

// 消息
const chatMessages = ref([])
const inputText = ref('')
const msgRef = ref(null)

// 图片上传
function triggerImageUpload() {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = 'image/*'
  input.onchange = () => uploadImage(input)
  input.click()
}
async function uploadImage(input) {
  const file = input?.files?.[0]
  if (!file) return
  const form = new FormData()
  form.append('file', file)
  try {
    const [res, dataUri] = await Promise.all([
      fetch('/visitor/api/upload', { method: 'POST', body: form }),
      new Promise((resolve) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = () => resolve(null)
        reader.readAsDataURL(file)
      })
    ])
    const data = await res.json()
    if (data.url) {
      ws.emit('agent:send', {
        sessionId: currentSession.value.id,
        content: data.url,
        msgType: 'image'
      })
      chatMessages.value.push({
        id: Date.now(),
        content: data.url,
        _localDataUri: dataUri,
        status: 'sent',
        msg_type: 'image',
        direction: 'agent',
        session_id: currentSession.value?.id,
        sender_name: agent.currentAgent?.name,
        created_at: new Date().toISOString()
      })
      scrollToBottom()
    }
  } catch (e) {
    console.error('上传图片失败:', e)
  }
}
const imagePreview = ref(null)
// 图片预览：直接在新窗口打开原图，手机上触发系统图片查看器
function previewImage(url) {
  if (!url) return
  window.open(url, '_blank')
}

// 表情选择
const emojiList = ['😀','😁','😂','🤣','😃','😄','😅','😆','😉','😊','😋','😎','😍','😘','🥰','😗','😙','😚','🙂','🤗','🤩','🤔','😮','😯','😌','😛','😜','😝','🤤','👍','👊','✊','🤛','🤜','👏','🙌','👐','🤲','🤝','🙏','✌️','🤘','🤙','💪','✋','👋','🤟','❤️','🧡','💛','💚','💙','💜','🖤','💔','❣️','💕','💞','💓','💗','💖','💘','💝','💟','🎉','🎊','🎈','🎁','🎀','💡','🔥','⭐','🌟','✨','💯','✅','❌','❓','❗','➕','➖','✔️','👌','👎']
const defaultEmojis = ['😀','😂','😊','😍','👍','❤️']
const showEmojiPicker = ref(false)
const showAllEmoji = ref(false)
function insertEmoji(e) {
  inputText.value += e
  showEmojiPicker.value = false
  nextTick(() => document.querySelector('.chat-area textarea')?.focus())
}

// 点击页面其他位置关闭弹出面板
function closePopups(e) {
  showEmojiPicker.value = false
  showQuickReplies.value = false
  showAllEmoji.value = false
}
document.addEventListener('click', closePopups)

// 快捷回复
const showQuickReplies = ref(false)
const replyGroups = ref([])
const currentGroupId = ref(null)
const currentReplies = ref([])

// 消息撤回 - 定时检查时间限制
const now = ref(Date.now())
let recallTimerId = null
const recallableIds = computed(() => {
  const ids = new Set()
  for (const msg of chatMessages.value) {
    if (msg.recalled) continue
    if (msg.direction !== 'agent') continue
    if (msg.sender_name !== agent.currentAgent?.name) continue
    const created = new Date(msg.created_at).getTime()
    if ((now.value - created) <= 120000) {
      ids.add(msg.id)
    }
  }
  return ids
})

// 转接
const showTransfer = ref(false)
const onlineAgents = ref([])
const allAgents = ref([])
const showColleagues = ref(false)

// 当前会话是否已结束（访客关闭）
const sessionClosed = ref(false)

// 修改密码
const showChangePwd = ref(false)
const pwdLoading = ref(false)
const pwdError = ref('')
const pwdSuccess = ref('')
const pwdForm = ref({ oldPassword: '', newPassword: '', confirmPassword: '' })

// 版本更新说明
const showChangelog = ref(false)

// 新会话高亮
const newSessionIds = ref(new Set())
function highlightSession(sessionId) {
  newSessionIds.value = new Set([...newSessionIds.value, sessionId])
}

// 转接来源跟踪 <sessionId, agentName>
const transferredFrom = ref({})

// 访客在线状态 <visitorId, boolean>
const visitorOnlineStatus = ref({})

function visitorOnline(session) {
  if (!session) return false
  // 优先使用 WebSocket 实时更新的状态（visitor:status / message 事件）
  if (visitorOnlineStatus.value[session.visitor_id] !== undefined) {
    return visitorOnlineStatus.value[session.visitor_id]
  }
  // 无实时状态时，回退到 HTTP 加载时的快照
  return !!session.visitor_online
}

// 显示访客定位（省市相同时去重，如"北京北京" → "北京"）
function displayLocation(session) {
  if (!session) return ''
  const p = session.province || ''
  const c = session.city || ''
  if (p && c && p === c) return p
  return p + c
}

// 已查看离线留言的会话（橙标标记已阅后消失），刷新后保持持久化
function loadReadOfflineSessions() {
  try {
    const saved = sessionStorage.getItem('readOfflineSessions')
    return saved ? new Set(JSON.parse(saved)) : new Set()
  } catch { return new Set() }
}
function saveReadOfflineSessions(set) {
  sessionStorage.setItem('readOfflineSessions', JSON.stringify([...set]))
}
const readOfflineSessions = ref(loadReadOfflineSessions())

// Toast 通知
const toasts = ref([])
let toastId = 0
function addToast(name, preview, sessionId) {
  const id = ++toastId
  toasts.value.push({ id, name, preview: preview.substring(0, 60), sessionId })
  // 4 秒后自动消除
  setTimeout(() => {
    toasts.value = toasts.value.filter(t => t.id !== id)
  }, 4000)
}

const filteredSessions = computed(() => {
  let list = []
  if (tab.value === 'active') list = [...activeSessions.value, ...waitingSessions.value]
  else if (tab.value === 'history') list = historySessions.value
  if (!searchText.value) return list
  const kw = searchText.value.toLowerCase()
  return list.filter(s => (s.visitor_name || '').toLowerCase().includes(kw))
})

const currentVisitorName = computed(() => {
  return currentSession.value?.visitor_name || '未知访客'
})

// 同事排序：本人 → 在线 → 离线
const sortedColleagues = computed(() => {
  const me = agent.currentAgent
  return [...allAgents.value].sort((a, b) => {
    // 本人排最前
    if (me && a.id === me.id) return -1
    if (me && b.id === me.id) return 1
    // 在线排前面
    if (a.status === 'online' && b.status !== 'online') return -1
    if (a.status !== 'online' && b.status === 'online') return 1
    return 0
  })
})

// 登录检查
onMounted(async () => {
  if (!agent.isLoggedIn) {
    router.push('/agent')
    return
  }

  // 先注册所有 WebSocket 事件处理器（必须在 connect 之前，避免错过初始 agents:online 等事件）
  ws.on('message', (msg) => {
    // 更新访客在线状态（消息中携带）
    if (msg.visitorId != null && msg.visitorOnline !== undefined) {
      visitorOnlineStatus.value = { ...visitorOnlineStatus.value, [msg.visitorId]: msg.visitorOnline }
    }
    // 如果消息属于当前会话，追加并停止标题闪烁
    if (currentSession.value && msg.session_id === currentSession.value.id) {
      chatMessages.value.push(msg)
      scrollToBottom()
      ws.stopNotify()
      // 消息进入当前会话时切回「进行中」Tab
      if (tab.value !== 'active') tab.value = 'active'
      // 仅在"进行中"标签下才标记已读，避免切到历史记录时误清未读数
      if (tab.value === 'active') {
        ws.emit('agent:mark-read', currentSession.value.id)
      }
      // 主动解析图片消息
      if (msg.msg_type === 'image') resolveImageMsg(msg)
    }
    loadSessions(true)  // 收到消息时不自动选中，保留标题闪烁
    if (msg.direction === 'visitor') {
      // 非当前会话时弹出 Toast
      if (currentSession.value?.id !== msg.session_id) {
        const name = msg.visitorName || '访客'
        addToast(name, msg.content, msg.session_id)
      }
    }
  })

  ws.on('new:session', (data) => {
    loadSessions()  // 无当前会话时自动选中，有会话时保留原标题闪烁
    if (data.sessionId) {
      highlightSession(data.sessionId)
      // 记录转接来源
      if (data.transferredFrom) {
        transferredFrom.value = { ...transferredFrom.value, [data.sessionId]: data.transferredFrom }
      }
    }
    // 全局通知（标题闪烁+提示音）由 socket store 自动处理
    addToast(data.visitorName || '新访客', '进入了客服系统', data.sessionId)
  })

  ws.on('message:error', (data) => {
    // 会话已结束等错误，移除刚刚乐观添加的消息
    if (data.sessionId === currentSession.value?.id && chatMessages.value.length > 0) {
      chatMessages.value.pop()
    }
  })

  // 访客已读客服消息
  ws.on('message:read', (data) => {
    // 访客已读某条客服消息，只标记该条（不标记全部，避免访客未读的消息被误标为已读）
    if (data.sessionId && data.messageId) {
      const msg = chatMessages.value.find(m => m.id === data.messageId)
      if (msg) msg.status = 'read'
    }
  })

  // 消息被撤回
  ws.on('message:recalled', (data) => {
    if (data.sessionId && data.messageId) {
      const msg = chatMessages.value.find(m => m.id === data.messageId)
      if (msg) msg.recalled = true
    }
  })

  // 被管理员强制清退
  ws.on('force:logout', (data) => {
    ws.disconnect()
    agent.logout()
    router.push('/agent?kicked=1')
  })

  // 服务端确认消息已入库，更新本地消息ID为数据库ID（确保后续 message:read 能匹配）
  ws.on('message:sent', (serverMsg) => {
    if (!serverMsg || !serverMsg.id || !serverMsg.session_id) return
    const local = chatMessages.value.find(m =>
      m.session_id === serverMsg.session_id &&
      m.content === serverMsg.content &&
      m.direction === serverMsg.direction &&
      typeof m.id === 'number' && m.id > 1000000000000  // Date.now() 风格 ID
    )
    if (local) {
      local.id = serverMsg.id
      local.status = serverMsg.status || 'sent'
    }
  })

  // 访客上线/离线状态变化
  ws.on('visitor:status', (data) => {
    if (data.visitorId) {
      const wasOnline = visitorOnlineStatus.value[data.visitorId]
      visitorOnlineStatus.value = { ...visitorOnlineStatus.value, [data.visitorId]: data.online }
      // 如果当前正在查看该访客的会话，插入状态提示
      if (currentSession.value && currentSession.value.visitor_id === data.visitorId) {
        const visitorName = currentSession.value.visitor_name || '访客'
        if (data.online === false && wasOnline !== false) {
          // 仅当之前是在线状态才提示"已离开"，避免重复
          chatMessages.value.push({
            id: Date.now() + Math.random(),
            content: `—— ${visitorName} 已离开 ——`,
            direction: 'system',
            created_at: new Date().toISOString()
          })
          scrollToBottom()
        } else if (data.online === true && wasOnline !== true) {
          // 重新上线
          chatMessages.value.push({
            id: Date.now() + Math.random(),
            content: `—— ${visitorName} 回来了 ——`,
            direction: 'system',
            created_at: new Date().toISOString()
          })
          scrollToBottom()
        }
      }
    }
  })

  ws.on('agents:online', (agents) => {
    onlineAgents.value = agents
    // 同步更新同事列表中的在线状态
    const onlineIds = new Set(agents.map(a => a.id))
    allAgents.value.forEach(a => {
      a.status = onlineIds.has(a.id) ? 'online' : 'offline'
    })
  })

  ws.on('session:closed', (data) => {
    // 访客结束会话时，保留聊天记录，刷新列表（从活跃移到历史）
    if (data.closedBy === 'visitor' && currentSession.value && currentSession.value.id === data.sessionId) {
      ws.stopNotify()
      currentSession.value.status = 'closed'
      // 自动切换到下一个活跃/等待会话，或回到空状态
      const next = [...activeSessions.value, ...waitingSessions.value].find(s => s.id !== data.sessionId)
      if (next) {
        selectSession(next)
      } else {
        currentSession.value = null
        chatMessages.value = []
      }
      reloadCurrentMessages()
      loadSessions()
      return
    }
    loadSessions()
  })

  // 然后连接 WebSocket
  ws.connect(agent.token)
  await loadSessions()
  // 高亮客服离开期间新来的会话
  const departTime = ws.getDepartureTime()
  ;[...activeSessions.value, ...waitingSessions.value].forEach(s => {
    if (!departTime || new Date(s.created_at).getTime() > departTime) {
      highlightSession(s.id)
    }
  })
  loadOnlineAgents()
  loadAllAgents()
  await loadQuickReplies()

  // 启动撤回计时器（每秒更新，使超过2分钟的消息撤回按钮自动隐藏）
  recallTimerId = setInterval(() => {
    now.value = Date.now()
  }, 5000)
})

onUnmounted(() => {
  ws.markDeparture()
  ws.off('message')
  ws.off('new:session')
  ws.off('agents:online')
  ws.off('session:closed')
  document.removeEventListener('click', closePopups)
  if (recallTimerId) clearInterval(recallTimerId)
})

async function loadSessions(skipAutoSelect) {
  try {
    const [active, waiting] = await Promise.all([
      fetch('/visitor/api/sessions/active', { headers: agent.getHeaders() }).then(r => r.json()),
      fetch('/visitor/api/sessions/waiting', { headers: agent.getHeaders() }).then(r => r.json())
    ])
    // 校验响应类型，防止 API 返回错误对象被误赋值导致 NaN
    activeSessions.value = Array.isArray(active) ? active : []
    waitingSessions.value = Array.isArray(waiting) ? waiting : []
    // 自动填充已读会话到离线已阅集合（解决 sessionStorage 失效时 badge 复现问题）
    const allSessions = [...active, ...waiting]
    const currentIds = new Set(allSessions.map(s => s.id))
    const stale = new Set([...readOfflineSessions.value].filter(id => !currentIds.has(id)))
    const newlyRead = allSessions.filter(s => !s.unread_count || s.unread_count === 0).map(s => s.id)
    const merged = new Set([...stale, ...newlyRead, ...readOfflineSessions.value])
    readOfflineSessions.value = merged
    saveReadOfflineSessions(merged)
    // 更新访客在线状态映射
    const statusMap = {}
    ;[...active, ...waiting].forEach(s => {
      if (s.visitor_id != null) statusMap[s.visitor_id] = !!s.visitor_online
    })
    visitorOnlineStatus.value = statusMap
    // 如果当前有选中的会话，用新数据更新其动态字段（如 visitor_online）
    if (currentSession.value) {
      const allSessions = [...active, ...waiting]
      const updated = allSessions.find(s => s.id === currentSession.value.id)
      if (updated) {
        currentSession.value = { ...currentSession.value, ...updated }
      }
    }
    // 如果当前没有选中会话，或选中的会话已不在列表中，自动选中第一个（skipAutoSelect 时跳过，如转接等场景，避免抢走标题闪烁）
    if (!skipAutoSelect) {
      const allSessions = [...active, ...waiting]
      if (!currentSession.value || !allSessions.find(s => s.id === currentSession.value.id)) {
        const first = active[0] || waiting[0]
        if (first) selectSession(first)
      }
    }
  } catch (e) {
    console.error('加载会话列表失败:', e)
  }
  // 会话变动时同步刷新历史记录数
  loadHistory()
}

async function loadHistory() {
  try {
    const res = await fetch('/visitor/api/sessions/closed', { headers: agent.getHeaders() })
    const data = await res.json()
    historySessions.value = Array.isArray(data) ? data : []
  } catch (e) {
    console.error('加载历史会话失败:', e)
  }
}

async function deleteHistory(session) {
  if (!confirm(`确定要删除与「${session.visitor_name || '匿名访客'}」的历史会话记录吗？`)) return
  try {
    await fetch(`/visitor/api/sessions/${session.id}`, {
      method: 'DELETE',
      headers: agent.getHeaders()
    })
    if (currentSession.value?.id === session.id) {
      currentSession.value = null
      chatMessages.value = []
    }
    await loadHistory()
  } catch (e) {
    console.error('删除历史会话失败:', e)
  }
}

async function reloadCurrentMessages() {
  if (!currentSession.value) return
  try {
    const res = await fetch(`/visitor/api/sessions/${currentSession.value.id}/messages`, {
      headers: agent.getHeaders()
    })
    chatMessages.value = await res.json()
    resolveAllImages(chatMessages.value)
    scrollToBottom()
  } catch (e) {
    console.error('加载消息失败:', e)
  }
}

// Toast 点击 → 跳转到对应会话（支持活跃、等待和历史）
function selectSessionById(sessionId) {
  const session = [...activeSessions.value, ...waitingSessions.value, ...historySessions.value].find(s => s.id === sessionId)
  if (session) {
    selectSession(session, true)
  }
}

async function selectSession(session, fromUserClick) {
  currentSession.value = session
  sessionClosed.value = false
  if (fromUserClick) ws.stopNotify()
  // 如果选中的是活跃/等待会话，自动切到「进行中」Tab
  if (activeSessions.value.some(s => s.id === session.id) || waitingSessions.value.some(s => s.id === session.id)) {
    tab.value = 'active'
  }
  // 标记该会话的离线留言已阅（橙标消失），刷新后保持持久化
  const newSet = new Set([...readOfflineSessions.value, session.id])
  readOfflineSessions.value = newSet
  saveReadOfflineSessions(newSet)
  // 点击会话后去除新会话高亮
  const s = new Set(newSessionIds.value)
  s.delete(session.id)
  newSessionIds.value = s
  showQuickReplies.value = false

  // 标记已读（同时更新本地角标）
  session.unread_count = 0
  ws.emit('agent:mark-read', session.id)

  // 如果会话是 waiting 状态，自动接起（管理员不可接起会话）
  if (session.status === 'waiting' && agent.currentAgent?.role !== 'admin') {
    ws.emit('agent:take', session.id)
    session.status = 'active'
  }

  // 加载历史消息
  try {
    const res = await fetch(`/visitor/api/sessions/${session.id}/messages`, {
      headers: agent.getHeaders()
    })
    chatMessages.value = await res.json()
    resolveAllImages(chatMessages.value)
    scrollToBottom()
  } catch (e) {
    console.error('加载消息失败:', e)
  }
}

function sendMessage() {
  const text = inputText.value.trim()
  if (!text || !currentSession.value) return
  ws.stopNotify()

  ws.emit('agent:send', {
    sessionId: currentSession.value.id,
    content: text
  })

  chatMessages.value.push({
    id: Date.now(),
    content: text,
    status: 'sent',
    direction: 'agent',
    session_id: currentSession.value?.id,
    sender_name: agent.currentAgent?.name,
    created_at: new Date().toISOString()
  })

  inputText.value = ''
  scrollToBottom()
}

async function closeSession() {
  if (!currentSession.value) return
  ws.stopNotify()
  ws.emit('agent:close', currentSession.value.id)
  currentSession.value = null
  chatMessages.value = []
  loadSessions()
}

function transferTo(targetAgentId) {
  ws.emit('agent:transfer', {
    sessionId: currentSession.value.id,
    targetAgentId
  })
  // 监听转接成功后清理
  const onDone = () => {
    ws.off('transfer:done', onDone)
    showTransfer.value = false
    currentSession.value = null
    chatMessages.value = []
    loadSessions()
  }
  ws.on('transfer:done', onDone)
}

async function loadQuickReplies() {
  try {
    const res = await fetch('/visitor/api/quick-replies/groups', {
      headers: agent.getHeaders()
    })
    replyGroups.value = await res.json()
    if (Array.isArray(replyGroups.value) && replyGroups.value.length > 0) {
      currentGroupId.value = replyGroups.value[0].id
      const res2 = await fetch(`/visitor/api/quick-replies/groups/${replyGroups.value[0].id}/replies`, {
        headers: agent.getHeaders()
      })
      currentReplies.value = await res2.json()
    }
  } catch (e) {
    console.error('加载快捷回复失败:', e)
  }
}

async function switchReplyGroup(groupId) {
  if (currentGroupId.value === groupId) return
  currentGroupId.value = groupId
  try {
    const res = await fetch(`/visitor/api/quick-replies/groups/${groupId}/replies`, {
      headers: agent.getHeaders()
    })
    currentReplies.value = await res.json()
  } catch (e) {
    console.error('加载快捷回复失败:', e)
  }
}

function toggleQuickReplies() {
  showQuickReplies.value = !showQuickReplies.value
  showEmojiPicker.value = false
  if (showQuickReplies.value) {
    loadQuickReplies()
  }
}

async function loadOnlineAgents() {
  try {
    const res = await fetch('/visitor/api/auth/online', { headers: agent.getHeaders() })
    onlineAgents.value = await res.json()
  } catch (e) {
    console.error('加载在线客服失败:', e)
  }
}

// 加载所有同事（含离线），用于"同事"面板
async function loadAllAgents() {
  try {
    const res = await fetch('/visitor/api/auth/list', { headers: agent.getHeaders() })
    allAgents.value = await res.json()
  } catch (e) {
    console.error('加载同事列表失败:', e)
  }
}

function insertReply(content) {
  inputText.value += content
}

function insertReplyAndClose(content) {
  inputText.value += content
  showQuickReplies.value = false
  nextTick(() => document.querySelector('.chat-area textarea')?.focus())
}

// 判断消息是否可撤回：本人的、非已撤回的、2分钟内的
function canRecall(msg) {
  if (msg.recalled) return false
  if (msg.direction !== 'agent') return false
  if (msg.sender_name !== agent.currentAgent?.name) return false
  const now = Date.now()
  const created = new Date(msg.created_at).getTime()
  return (now - created) <= 120000
}

// 撤回消息
function recallMessage(msg) {
  if (!ws || !msg.id || !currentSession.value) return
  ws.emit('agent:recall', { messageId: msg.id, sessionId: currentSession.value.id })
}

function handleLogout() {
  // 通知服务端主动离线（跳过断线重连宽限期），等待确认后再断连
  ws.emit('agent:logout', () => {
    ws.disconnect()
    agent.logout()
    router.push('/agent')
  })
  // 兜底：5秒后强制断连（防止回调一直不触发）
  setTimeout(() => {
    if (agent.isLoggedIn) {
      ws.disconnect()
      agent.logout()
      router.push('/agent')
    }
  }, 5000)
}

function goAdmin() {
  router.push('/admin')
}

async function changePassword() {
  pwdError.value = ''
  pwdSuccess.value = ''
  if (!pwdForm.value.oldPassword || !pwdForm.value.newPassword) {
    pwdError.value = '请填写完整'
    return
  }
  if (pwdForm.value.newPassword !== pwdForm.value.confirmPassword) {
    pwdError.value = '两次密码不一致'
    return
  }
  pwdLoading.value = true
  try {
    const res = await fetch('/visitor/api/auth/change-password', {
      method: 'PUT',
      headers: agent.getHeaders(),
      body: JSON.stringify({
        oldPassword: pwdForm.value.oldPassword,
        newPassword: pwdForm.value.newPassword
      })
    })
    const data = await res.json()
    if (!res.ok) throw new Error(data.error || '修改失败')
    pwdSuccess.value = '密码修改成功'
    pwdForm.value = { oldPassword: '', newPassword: '', confirmPassword: '' }
    setTimeout(() => { showChangePwd.value = false; pwdSuccess.value = '' }, 1500)
  } catch (e) {
    pwdError.value = e.message
  } finally {
    pwdLoading.value = false
  }
}

// 通知音偏好
// 通知音偏好（仅控制存储，播放逻辑已移至 socket store）
const notifySound = ref(localStorage.getItem('notifySound') || 'msg.wav')
function saveSoundPref() {
  localStorage.setItem('notifySound', notifySound.value)
}

// 请求通知权限
if ('Notification' in window && Notification.permission === 'default') {
  Notification.requestPermission()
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

  // A: new Image() 程序化加载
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

  // B: fetch + arrayBuffer → 手动转 base64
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

  // C: fetch + blob → createObjectURL
  try {
    const r = await fetch(origUrl, { cache: 'no-cache' })
    if (r.ok) {
      const blob = await r.blob()
      msg.resolvedSrc = URL.createObjectURL(blob)
      console.log('[IMG] C-fetch+blob 成功')
      return
    }
  } catch (_) {}

  // D: XHR + blob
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

  // E: 服务端 base64 代理
  try {
    const r = await fetch('/visitor/api/image-base64/' + getFilename(msg.content))
    const data = await r.json()
    if (data.dataUri) {
      msg.resolvedSrc = data.dataUri
      console.log('[IMG] E-base64代理成功')
    }
  } catch (_) {
    console.warn('[IMG] 所有方案均失败:', proxyUrl)
  }
}

function resolveAllImages(msgs) {
  msgs.forEach(msg => {
    if (msg.msg_type === 'image' && !msg._localDataUri && !msg.resolvedSrc) {
      resolveImageMsg(msg)
    }
  })
}

// onerror 兜底
function onImgError(event, msg) {
  const img = event.target
  if (img.dataset.retried) return
  img.dataset.retried = '1'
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
</script>

<style scoped>
.workspace {
  height: var(--app-height, 100vh);
  width: 100%;
  display: flex;
  overflow-x: hidden;
}

/* 侧边栏 */
.sidebar {
  width: 300px;
  background: #2c2c2c;
  color: #fff;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.sidebar {
  width: 300px;
  background: #2c2c2c;
  color: #fff;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.sidebar h3 {
  padding: 20px 20px 16px;
  font-size: 18px;
  font-weight: 500;
}
.sidebar-agent-info {
  padding: 0 20px 16px;
  border-bottom: 1px solid #444;
  margin-bottom: 8px;
}
.sidebar-agent-name {
  font-size: 15px;
  font-weight: 500;
  color: #fff;
  margin-bottom: 8px;
}
.sidebar-agent-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.sidebar-agent-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.sound-selector select {
  background: #3a3a3a;
  color: #ccc;
  border: 1px solid #555;
  border-radius: 4px;
  padding: 2px 6px;
  font-size: 11px;
  cursor: pointer;
  outline: none;
}
.sound-selector select:hover {
  border-color: #07c160;
}
.logout-btn {
  background: none;
  border: 1px solid #666;
  color: #aaa;
  padding: 2px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}
.logout-btn:hover {
  border-color: #e74c3c;
  color: #e74c3c;
}
.link-btn {
  background: none;
  border: 1px solid #666;
  color: #aaa;
  padding: 2px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}
.link-btn:hover {
  border-color: #07c160;
  color: #07c160;
}
.session-search {
  padding: 12px 16px;
}
.session-search input {
  width: 100%;
  padding: 8px 12px;
  border: none;
  border-radius: 6px;
  background: #3a3a3a;
  color: #fff;
  font-size: 13px;
  outline: none;
}
.session-search input::placeholder {
  color: #888;
}
.session-tabs {
  display: flex;
  padding: 0 16px 8px;
  gap: 4px;
}
.tab {
  flex: 1;
  padding: 6px;
  background: none;
  border: none;
  color: #888;
  cursor: pointer;
  font-size: 12px;
  border-radius: 4px;
  transition: all 0.2s;
}
.tab.active {
  background: #07c160;
  color: #fff;
}
.session-list {
  flex: 1;
  overflow-y: auto;
}
.session-item {
  padding: 12px 16px;
  cursor: pointer;
  border-bottom: 1px solid #3a3a3a;
  transition: background 0.15s;
}
.session-item:hover {
  background: #3a3a3a;
}
.session-item.selected {
  background: #07c16022;
  border-left: 3px solid #07c160;
}
.session-item.session-new {
  background: #ff333355 !important;
}
.session-name {
  font-size: 14px;
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 6px;
}
.session-channel {
  font-size: 10px;
  background: #444;
  padding: 1px 6px;
  border-radius: 8px;
  color: #aaa;
}
.location-tag {
  font-size: 10px;
  background: #3a3a3a;
  padding: 1px 6px;
  border-radius: 8px;
  color: #fff;
}
.transfer-tag {
  font-size: 10px;
  background: #e67e22;
  padding: 1px 6px;
  border-radius: 8px;
  color: #fff;
  margin-left: 4px;
}
.skill-tag {
  font-size: 10px;
  background: #534AB7;
  padding: 1px 6px;
  border-radius: 8px;
  color: #fff;
  margin-left: 4px;
}

/* 同事面板 */
.colleagues-panel {
  border-top: 1px solid #444;
  margin-top: auto;
}
.colleagues-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 16px;
  cursor: pointer;
  font-size: 13px;
  color: #aaa;
  user-select: none;
}
.colleagues-header:hover {
  background: #3a3a3a;
}
.colleagues-title {
  font-weight: 500;
  color: #ccc;
}
.colleagues-count {
  font-size: 11px;
  color: #07c160;
  margin-left: auto;
}
.colleagues-arrow {
  font-size: 10px;
  color: #888;
}
.colleagues-list {
  padding: 0 16px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.colleague-item {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #ccc;
  padding: 2px 0;
}
.colleague-item.is-me {
  color: #07c160;
}
.colleague-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.colleague-dot.on {
  background: #07c160;
  box-shadow: 0 0 3px #07c16088;
}
.colleague-dot.off {
  background: #555;
}
.colleague-name {
  font-weight: 500;
}
.colleague-name.online {
  color: #07c160;
}
.colleague-skills {
  font-size: 10px;
  color: #888;
  background: #3a3a3a;
  padding: 1px 6px;
  border-radius: 8px;
  margin-left: auto;
}
.session-preview {
  display: flex;
  justify-content: flex-end;
}
.unread {
  background: #e74c3c;
  color: #fff;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 10px;
  min-width: 20px;
  text-align: center;
}
.offline-badge {
  background: #e6a23c;
  color: #fff;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 10px;
  white-space: nowrap;
}
.msg-count {
  color: #888;
  font-size: 11px;
  white-space: nowrap;
}
.closed-tag {
  color: #999;
  font-size: 12px;
  padding: 4px 10px;
  border: 1px solid #555;
  border-radius: 4px;
}
.delete-btn {
  background: none;
  border: none;
  color: #e74c3c;
  cursor: pointer;
  font-size: 13px;
  padding: 0 2px;
  opacity: 0.6;
  line-height: 1;
}
.delete-btn:hover {
  opacity: 1;
}
.empty {
  text-align: center;
  padding: 40px;
  color: #666;
  font-size: 13px;
}

/* 聊天区 */
.chat-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #fff;
}
.chat-area.empty-state {
  justify-content: center;
  align-items: center;
}
.empty-hint {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  color: #ccc;
  font-size: 16px;
  height: 100%;
}
.empty-logo { width: auto; height: auto; max-width: 60%; max-height: 50vh; opacity: 0.5; object-fit: contain; }
.empty-text { color: #999; font-size: 15px; }
.chat-header {
  padding: 14px 20px;
  border-bottom: 1px solid #e0e0e0;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.chat-visitor-name {
  font-size: 16px;
  font-weight: 500;
}
.channel-tag {
  font-size: 11px;
  background: #e6f1fb;
  color: #185fa5;
  padding: 2px 8px;
  border-radius: 10px;
  margin-left: 6px;
}

/* 访客在线状态点 */
.dot, .online-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-right: 6px;
  flex-shrink: 0;
}
.dot.on, .online-dot.on {
  background: #07c160;
  box-shadow: 0 0 4px #07c16088;
}
.dot.off, .online-dot.off {
  background: #ccc;
}
.session-name .dot {
  vertical-align: middle;
  margin-top: -2px;
}
.chat-actions {
  display: flex;
  gap: 8px;
}
.action-btn {
  padding: 6px 14px;
  border: 1px solid #ddd;
  background: #fff;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
  color: #555;
  transition: all 0.15s;
}
.action-btn:hover {
  background: #f5f5f5;
}
.action-btn.close { color: #e74c3c; border-color: #e74c3c44; }
.action-btn.close:hover { background: #fcebeb; }
.messages {
  flex: 1;
  overflow-y: auto;
  padding: 16px 20px;
  background: #f9f9f9;
}
.msg {
  margin-bottom: 16px;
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
  text-align: left;
}
.msg-system {
  max-width: 60%;
  padding: 6px 14px;
  background: transparent;
  color: #999;
  font-size: 12px;
  text-align: center;
  line-height: 1.5;
}
.msg-image {
  max-width: 240px;
  max-height: 240px;
  border-radius: 8px;
  cursor: pointer;
  display: block;
}
.msg.self .msg-bubble {
  background: #07c160;
  color: #fff;
  border-radius: 16px 4px 16px 16px;
  padding: 10px 14px;
  max-width: 60%;
  word-break: break-word;
}
.msg.other .msg-bubble {
  background: #fff;
  border: 1px solid #e0e0e0;
  color: #333;
  border-radius: 4px 16px 16px 16px;
  padding: 10px 14px;
  max-width: 60%;
  word-break: break-word;
}
.msg-time {
  font-size: 11px;
  color: #bbb;
  margin-top: 4px;
}
.recall-btn {
  display: none;
  margin-left: 8px;
  color: #07c160;
  cursor: pointer;
  font-size: 11px;
}
.msg.self .msg-bubble:hover ~ .msg-time .recall-btn,
.msg.self .msg-time:hover .recall-btn {
  display: inline;
}
.recall-btn:hover {
  color: #06b056;
  text-decoration: underline;
}
.msg-label {
  font-size: 11px;
  color: #888;
  margin-bottom: 3px;
  padding-left: 4px;
}

/* 表情选择弹出面板 */
.emoji-popup {
  position: absolute;
  bottom: 100%;
  left: 8px;
  right: 8px;
  max-height: 200px;
  background: #fff;
  border: 1px solid #e0e0e0;
  border-radius: 10px 10px 0 0;
  overflow-y: auto;
  box-shadow: 0 -2px 12px rgba(0,0,0,0.06);
  z-index: 10;
  padding: 8px;
}
.emoji-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
}
.emoji-item {
  font-size: 22px;
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  line-height: 1;
  transition: background 0.1s;
}
.emoji-item:hover {
  background: #f0f0f0;
}
.emoji-more {
  font-size: 11px !important;
  color: #999;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 36px;
}

/* 快捷回复弹出面板 */
.qr-popup {
  position: absolute;
  bottom: 100%;           /* 紧贴输入框上方 */
  left: 8px;
  right: 8px;
  max-height: 220px;
  background: #fff;
  border: 1px solid #e0e0e0;
  border-radius: 10px 10px 0 0;
  display: flex;
  flex-direction: column;
  box-shadow: 0 -2px 12px rgba(0,0,0,0.06);
  z-index: 10;
}
.qr-popup-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 14px;
  font-size: 13px;
  color: #666;
  border-bottom: 1px solid #f0f0f0;
}
.qr-popup-close {
  background: none;
  border: none;
  font-size: 18px;
  cursor: pointer;
  color: #999;
  padding: 0 4px;
  line-height: 1;
}
.qr-popup-close:hover { color: #333; }
.qr-popup-tabs {
  display: flex;
  padding: 6px 10px 0;
  gap: 4px;
  border-bottom: 1px solid #f0f0f0;
}
.qr-popup-tab {
  padding: 4px 12px;
  border: none;
  background: none;
  cursor: pointer;
  font-size: 12px;
  color: #888;
  border-radius: 4px 4px 0 0;
}
.qr-popup-tab.active {
  background: #e8f8ef;
  color: #07c160;
}
.qr-popup-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px 8px;
}
.qr-popup-item {
  padding: 7px 10px;
  cursor: pointer;
  border-radius: 6px;
  margin: 1px 0;
}
.qr-popup-item:hover {
  background: #e6f1fb;
}
.qr-popup-item-title {
  font-size: 13px;
  font-weight: 500;
  color: #333;
}
.qr-popup-item-preview {
  font-size: 11px;
  color: #999;
  margin-top: 1px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.qr-popup-empty {
  text-align: center;
  padding: 16px;
  color: #ccc;
  font-size: 12px;
}

/* 输入区外层容器（供绝对定位参考） */
.input-wrapper {
  position: relative;
}

/* 输入区 */
.input-area {
  border-top: 1px solid #e0e0e0;
  padding: 8px 10px 10px;
  display: flex;
  gap: 6px;
  align-items: center;
  background: #fff;
}
.qr-toggle {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  background: #f5f5f5;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #666;
  transition: all 0.15s;
}
.qr-toggle:hover {
  background: #e8f8ef;
  border-color: #07c160;
  color: #07c160;
}
.input-area textarea {
  flex: 1;
  padding: 8px 12px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  outline: none;
  font-size: 14px;
  resize: none;
  line-height: 1.5;
  font-family: inherit;
}
.input-area textarea:focus {
  border-color: #07c160;
}
.send-btn {
  padding: 8px 20px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
  height: 36px;
  flex-shrink: 0;
}
.send-btn:disabled {
  background: #ccc;
  cursor: not-allowed;
}

/* 会话已结束 — 输入区置灰 */
.input-disabled {
  border-top: 1px solid #e0e0e0;
  padding: 24px 20px;
  text-align: center;
  background: #f5f5f5;
}
.input-disabled span {
  font-size: 13px;
  color: #aaa;
}

/* 转接弹窗与密码弹窗 */
.modal-overlay {
  position: fixed;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(0,0,0,0.4);
  display: flex;
  justify-content: center;
  align-items: center;
  z-index: 100;
}
.modal-overlay .preview-img {
  max-width: 95vw;
  max-height: 95vh;
  border-radius: 8px;
  cursor: zoom-out;
  object-fit: contain;
}
.modal {
  background: #fff;
  border-radius: 12px;
  padding: 24px;
  width: 320px;
}
.modal h4 {
  margin-bottom: 16px;
  font-size: 16px;
}
.modal input {
  width: 100%;
  padding: 10px 14px;
  border: 1px solid #ddd;
  border-radius: 6px;
  margin-bottom: 10px;
  font-size: 14px;
  outline: none;
  box-sizing: border-box;
}
.modal input:focus { border-color: #07c160; }
.pwd-error {
  background: #fcebeb;
  color: #a32d2d;
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 13px;
  margin-bottom: 10px;
  text-align: center;
}
.pwd-success {
  background: #e8f8ef;
  color: #07c160;
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 13px;
  margin-bottom: 10px;
  text-align: center;
}
.agent-option {
  display: flex;
  align-items: center;
  padding: 10px 14px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  margin-bottom: 8px;
  cursor: pointer;
  transition: background 0.15s;
}
.agent-option:hover { background: #f5f5f5; }
.transfer-agent-name { font-weight: 500; color: #333; }
.transfer-agent-skills {
  font-size: 11px;
  color: #888;
  background: #f0f0f0;
  padding: 1px 8px;
  border-radius: 8px;
  margin-left: auto;
}

.cancel-btn {
  width: 100%;
  padding: 10px;
  background: none;
  border: 1px solid #ddd;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
  color: #888;
  margin-top: 8px;
}

/* 版本号标签 */
.version-tag {
  font-size: 11px;
  color: #888;
  cursor: pointer;
  margin-left: 4px;
  font-weight: 400;
}
.version-tag:hover {
  color: #07c160;
}

/* 版本更新说明弹窗 */
.changelog-modal {
  max-width: 680px !important;
  width: 90vw !important;
  max-height: 70vh;
  display: flex;
  flex-direction: column;
}
.changelog-list {
  flex: 1;
  overflow-y: auto;
  margin: 12px 0;
  padding-right: 4px;
}
.changelog-version {
  margin-bottom: 16px;
}
.changelog-version:last-child {
  margin-bottom: 0;
}
.changelog-version-title {
  font-size: 14px;
  font-weight: 600;
  color: #333;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid #f0f0f0;
}
.changelog-items {
  list-style: none;
  padding: 0;
  margin: 0;
}
.changelog-items li {
  font-size: 13px;
  color: #555;
  padding: 4px 0;
  line-height: 1.5;
  display: flex;
  align-items: flex-start;
  gap: 6px;
}
.changelog-tag {
  display: inline-block;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  white-space: nowrap;
  flex-shrink: 0;
  margin-top: 2px;
}
.changelog-tag.add { background: #e8f8ef; color: #07c160; }
.changelog-tag.fix { background: #fef0f0; color: #e74c3c; }
.changelog-tag.opt { background: #e6f1fb; color: #185fa5; }

/* Toast 通知 */
.toast-container {
  position: fixed;
  bottom: 20px;
  right: 20px;
  z-index: 1000;
  display: flex;
  flex-direction: column;
  gap: 8px;
  pointer-events: none;
}
.toast-item {
  background: #07c160;
  color: #fff;
  padding: 10px 16px;
  border-radius: 10px;
  max-width: 280px;
  cursor: pointer;
  pointer-events: auto;
  box-shadow: 0 4px 12px rgba(0,0,0,0.3);
  animation: toastIn 0.3s ease-out;
  transition: opacity 0.3s;
}
.toast-item:hover {
  background: #06ad56;
}
.toast-name {
  font-size: 13px;
  font-weight: 500;
  margin-bottom: 3px;
}
.toast-preview {
  font-size: 12px;
  opacity: 0.9;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@keyframes toastIn {
  from { transform: translateX(40px); opacity: 0; }
  to   { transform: translateX(0); opacity: 1; }
}
</style>
