import { createRouter as _createRouter, createWebHistory, type RouteLocationNormalized } from 'vue-router'
import DashboardHome from '../views/DashboardHome.vue'
import DirectChat from '../views/DirectChat.vue'
import MultiChat from '../views/MultiChat.vue'
import Login from '../views/Login.vue'
import SignUp from '../views/SignUp.vue'
import DocumentsCenter from '../views/DocumentsCenter.vue'
import KnowledgeBaseChat from '../views/KnowledgeBaseChat.vue'

/**
 * 标题: createRouter - Vue Router 实例（对齐 Next /dashboard/* 路由结构）
 *
 * Input:
 *  - 无
 *
 * Output:
 *  - return (Router): Vue Router instance
 *
 * Why:
 *  - 迁移期保持 URL 结构类似：/dashboard/chat、/dashboard/multi-chat、/dashboard
 *
 * References:
 *  - Vue Router - https://router.vuejs.org/
 */
export function createRouter() {
  const router = _createRouter({
    history: createWebHistory(),
    routes: [
      { path: '/', redirect: '/dashboard' },
      { path: '/login', component: Login },
      { path: '/signup', component: SignUp },
      { path: '/dashboard', component: DashboardHome },
      { path: '/dashboard/chat', component: DirectChat },
      { path: '/dashboard/documents', component: DocumentsCenter },
      { path: '/dashboard/multi-chat', component: MultiChat },
      { path: '/dashboard/knowledge-base/:id', component: KnowledgeBaseChat },
    ],
  })

  router.beforeEach((to: RouteLocationNormalized) => {
    const token = typeof window !== 'undefined' ? window.localStorage.getItem('token') || '' : ''
    const needsAuth = to.path.startsWith('/dashboard')
    if (needsAuth && !token) {
      return { path: '/login' }
    }
    if ((to.path === '/login' || to.path === '/signup') && token) {
      return { path: '/dashboard' }
    }
    return true
  })

  return router
}


