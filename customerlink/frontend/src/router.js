import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', redirect: '/visitor' },
  { path: '/visitor', name: 'visitor', component: () => import('./visitor/VisitorChat.vue') },
  { path: '/agent', name: 'agent', component: () => import('./agent/AgentLogin.vue') },
  { path: '/agent/workspace', name: 'workspace', component: () => import('./agent/AgentWorkspace.vue') },
  { path: '/admin', name: 'admin', component: () => import('./admin/AdminDashboard.vue') }
]

export default createRouter({
  history: createWebHistory(),
  routes
})
