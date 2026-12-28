import { defineStore } from 'pinia'
import { io } from 'socket.io-client'
import { ref } from 'vue'

export const useSocketStore = defineStore('socket', () => {
  const socket = ref(null)
  const connected = ref(false)
  const listeners = new Map()

  // ====== 全局通知（跨页面持久） ======
  let notifyTimer = null

  // 客服离开工作台的时间戳，用于回来自动高亮新会话
  let workspaceDepartureTime = null
  function markDeparture() {
    workspaceDepartureTime = Date.now()
  }
  function getDepartureTime() {
    return workspaceDepartureTime
  }

  function startNotify() {
    // 标题闪烁（一直闪到调用 stopNotify）
    clearInterval(notifyTimer)
    let flash = true
    notifyTimer = setInterval(() => {
      document.title = flash ? '🔴 [新消息] 客服工作台' : '客服工作台'
      flash = !flash
    }, 800)
    // 提示音
    playNotifySound()
  }

  function stopNotify() {
    clearInterval(notifyTimer)
    notifyTimer = null
    document.title = '客服工作台'
  }

  function playNotifySound() {
    try {
      const sound = localStorage.getItem('notifySound') || 'msg.wav'
      if (sound === 'none') return
      const audio = new Audio('/sounds/' + sound)
      audio.volume = 0.8
      audio.play().catch(() => {})
    } catch (e) { /* 静默失败 */ }
  }

  // 页面可见时停止闪烁
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) stopNotify()
  })

  // ====== 连接管理 ======

  function connect(token) {
    if (socket.value?.connected) return

    socket.value = io({
      auth: { token },
      transports: ['websocket', 'polling'],
      path: '/visitor/socket.io'
    })

    socket.value.on('connect', () => {
      connected.value = true
      console.log('[WS] 已连接')
    })

    socket.value.on('disconnect', () => {
      connected.value = false
      console.log('[WS] 已断开')
    })

    socket.value.on('connect_error', (err) => {
      console.error('[WS] 连接错误:', err.message)
    })

    // 自动转发事件到 map 中的监听器
    socket.value.onAny((event, ...args) => {
      const handlers = listeners.get(event)
      if (handlers) {
        handlers.forEach(fn => fn(...args))
      }
      // 全局通知：无论哪个页面，访客消息都触发闪烁+提示音
      if (event === 'message' && args[0]?.direction === 'visitor') {
        startNotify()
      }
      if (event === 'new:session') {
        startNotify()
      }
    })
  }

  function on(event, handler) {
    if (!listeners.has(event)) {
      listeners.set(event, new Set())
    }
    listeners.get(event).add(handler)
  }

  function off(event, handler) {
    if (!listeners.has(event)) return
    if (handler) {
      listeners.get(event).delete(handler)
    } else {
      listeners.delete(event)
    }
  }

  function emit(event, data) {
    socket.value?.emit(event, data)
  }

  function disconnect() {
    socket.value?.disconnect()
    socket.value = null
    connected.value = false
    listeners.clear()
    stopNotify()
  }

  return { socket, connected, connect, on, off, emit, disconnect, startNotify, stopNotify, markDeparture, getDepartureTime }
})
