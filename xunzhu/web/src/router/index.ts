import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'
import { authState, clearAuth, currentRole, isAuthed, roleHome } from '@/stores/auth'
import { meApi } from '@/api'
import { ApiError } from '@/api/client'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/pages/LoginPage.vue'),
    meta: { public: true, title: '登录' }
  },
  {
    path: '/',
    name: 'home',
    component: () => import('@/pages/HomePage.vue'),
    meta: { tabbar: true, title: '首页' }
  },
  {
    path: '/qa',
    name: 'qa',
    component: () => import('@/pages/QaPage.vue'),
    meta: { roles: ['student'], tabbar: true, title: '教材问答' }
  },
  {
    path: '/exercise/new',
    name: 'exercise-new',
    component: () => import('@/pages/ExerciseNewPage.vue'),
    meta: { roles: ['student'], title: '拍作业' }
  },
  {
    path: '/exercise/:id/confirm',
    name: 'exercise-confirm',
    component: () => import('@/pages/ExerciseConfirmPage.vue'),
    meta: { roles: ['student'], title: '确认识别结果' }
  },
  {
    path: '/exercise/:id/result',
    name: 'exercise-result',
    component: () => import('@/pages/ExerciseResultPage.vue'),
    meta: { roles: ['student'], title: '分步讲解' }
  },
  {
    path: '/mistakes',
    name: 'mistakes',
    component: () => import('@/pages/MistakesPage.vue'),
    meta: { roles: ['student'], tabbar: true, title: '错题本' }
  },
  {
    path: '/mistakes/review',
    name: 'mistakes-review',
    component: () => import('@/pages/MistakesReviewPage.vue'),
    meta: { roles: ['student'], title: '错题复习' }
  },
  {
    path: '/me',
    name: 'me',
    component: () => import('@/pages/MePage.vue'),
    meta: { tabbar: true, title: '我的' }
  },
  {
    path: '/parent',
    name: 'parent-home',
    component: () => import('@/pages/ParentHomePage.vue'),
    meta: { roles: ['parent'], tabbar: true, title: '孩子' }
  },
  {
    path: '/parent/child/:sid',
    name: 'parent-child',
    component: () => import('@/pages/ParentChildPage.vue'),
    meta: { roles: ['parent'], title: '孩子详情' }
  },
  {
    path: '/parent/child/:sid/weekly',
    name: 'parent-weekly',
    component: () => import('@/pages/ParentWeeklyPage.vue'),
    meta: { roles: ['parent'], title: '学习周报' }
  },
  {
    path: '/admin',
    name: 'admin-dashboard',
    component: () => import('@/pages/AdminDashboardPage.vue'),
    meta: { roles: ['admin'], tabbar: true, title: '管理看板' }
  },
  {
    path: '/admin/textbooks',
    name: 'admin-textbooks',
    component: () => import('@/pages/AdminTextbooksPage.vue'),
    meta: { roles: ['admin'], title: '教材管理' }
  },
  {
    path: '/admin/users',
    name: 'admin-users',
    component: () => import('@/pages/AdminUsersPage.vue'),
    meta: { roles: ['admin'], title: '用户与年级' }
  },
  {
    path: '/admin/invites',
    name: 'admin-invites',
    component: () => import('@/pages/AdminInvitesPage.vue'),
    meta: { roles: ['admin'], title: '邀请码' }
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    redirect: '/'
  }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior() {
    return { top: 0 }
  }
})

let mePromise: Promise<boolean> | null = null

async function ensureMe(): Promise<boolean> {
  if (authState.loaded && authState.user) return true
  if (!mePromise) {
    mePromise = meApi
      .get()
      .then(() => true)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          clearAuth()
          return false
        }
        // 离线/后端 5xx：保留登录态，交给页面展示错误态
        return true
      })
      .finally(() => {
        mePromise = null
      })
  }
  return mePromise
}

router.beforeEach(async (to) => {
  if (to.meta.public) {
    // 带 code/state 的飞书回跳即使本地有旧 token 也要交给登录页消费
    if (to.path === '/login' && isAuthed.value && !to.query.code) {
      return roleHome(currentRole.value)
    }
    return true
  }

  if (!isAuthed.value) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }

  if (!authState.loaded || !authState.user) {
    const ok = await ensureMe()
    if (!ok) return { path: '/login', query: { redirect: to.fullPath } }
  }

  const role = currentRole.value
  const roles = (to.meta.roles as string[] | undefined) || undefined
  if (roles && role && !roles.includes(role)) {
    return { path: '/' }
  }

  // 学生首页只给学生；家长/管理员登录后直接落到自己的工作台
  if (to.path === '/' && role && role !== 'student') {
    return roleHome(role)
  }

  if (to.meta.title) {
    // 由 afterEach 统一设置
  }
  return true
})

router.afterEach((to) => {
  const title = (to.meta.title as string) || ''
  document.title = title ? `${title} · 教材问答` : '教材问答 · 作业辅导'
})

export default router
