<template>
  <div class="login-page">
    <div class="login-box">
      <h2>客服工作台</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <input v-model="username" type="text" placeholder="账号" @keyup.enter="doLogin" />
      <input v-model="password" type="password" placeholder="密码" @keyup.enter="doLogin" />
      <label class="remember-row">
        <input type="checkbox" v-model="remember" />
        <span>记住密码</span>
      </label>
      <button @click="doLogin" :disabled="loading">
        {{ loading ? '登录中...' : '登录' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAgentStore } from '../stores/agent'

const router = useRouter()
const route = useRoute()
const agent = useAgentStore()

const username = ref('')
const password = ref('')
const remember = ref(false)
const error = ref('')
const loading = ref(false)

const REMEMBER_KEY = 'linkchat_remember'

onMounted(() => {
  // 被管理员清退后跳转至此，显示提示
  if (route.query.kicked === '1') {
    error.value = '你已被管理员清退'
  }
  try {
    const saved = JSON.parse(localStorage.getItem(REMEMBER_KEY))
    if (saved) {
      username.value = saved.username || ''
      password.value = saved.password || ''
      remember.value = true
    }
  } catch (_) {}
})

async function doLogin() {
  if (!username.value || !password.value) return
  loading.value = true
  error.value = ''
  try {
    await agent.login(username.value, password.value)
    // 登录成功后保存或清除记住的密码
    if (remember.value) {
      localStorage.setItem(REMEMBER_KEY, JSON.stringify({
        username: username.value,
        password: password.value
      }))
    } else {
      localStorage.removeItem(REMEMBER_KEY)
    }
    router.push('/agent/workspace')
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  height: 100vh;
  display: flex;
  justify-content: center;
  align-items: center;
  background: #f0f0f0;
}
.login-box {
  background: #fff;
  border-radius: 12px;
  padding: 40px;
  width: 360px;
  box-shadow: 0 2px 12px rgba(0,0,0,0.08);
}
.login-box h2 {
  text-align: center;
  margin-bottom: 24px;
  color: #333;
  font-size: 22px;
}
.error {
  background: #fcebeb;
  color: #a32d2d;
  padding: 10px;
  border-radius: 6px;
  margin-bottom: 12px;
  font-size: 14px;
  text-align: center;
}
input[type="text"], input[type="password"] {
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
input:focus {
  border-color: #07c160;
}
.remember-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 16px;
  cursor: pointer;
  font-size: 14px;
  color: #666;
  user-select: none;
}
.remember-row input[type="checkbox"] {
  width: 16px;
  height: 16px;
  cursor: pointer;
  margin: 0;
}
button {
  width: 100%;
  padding: 12px;
  background: #07c160;
  color: #fff;
  border: none;
  border-radius: 8px;
  font-size: 16px;
  cursor: pointer;
}
button:disabled {
  background: #ccc;
  cursor: not-allowed;
}
</style>
