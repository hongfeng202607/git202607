import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAgentStore = defineStore('agent', () => {
  // 使用 sessionStorage（各标签页隔离，刷新页面不丢失，不影响其他标签页的登录态）
  const token = ref(sessionStorage.getItem('token') || '')

  // 从 sessionStorage 恢复登录信息
  function loadAgent() {
    const saved = sessionStorage.getItem('agent')
    if (saved) {
      try { return JSON.parse(saved) } catch (e) { /* ignore */ }
    }
    return null
  }
  const currentAgent = ref(loadAgent())

  const isLoggedIn = computed(() => !!token.value && !!currentAgent.value)

  async function login(username, password) {
    const res = await fetch('/visitor/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    })
    if (!res.ok) {
      const err = await res.json()
      throw new Error(err.error || '登录失败')
    }
    const data = await res.json()
    token.value = data.token
    currentAgent.value = data.agent
    sessionStorage.setItem('token', data.token)
    sessionStorage.setItem('agent', JSON.stringify(data.agent))
    return data
  }

  function logout() {
    token.value = ''
    currentAgent.value = null
    sessionStorage.removeItem('token')
    sessionStorage.removeItem('agent')
  }

  function getHeaders() {
    return {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token.value}`
    }
  }

  return { token, currentAgent, isLoggedIn, login, logout, getHeaders }
})
