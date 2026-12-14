/**
 * 路由表 + 守卫（SPEC-03 §2.2）。
 * 守卫只读 store.permittedMenus（后端下发），不硬编码角色判断（FR-AUTH-018 / 04 §3）。
 */
import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from './store'

const LoginView = () => import('./views/LoginView.vue')
const WorkbenchView = () => import('./views/WorkbenchView.vue')
const RecordsView = () => import('./views/RecordsView.vue')
const MyStatsView = () => import('./views/MyStatsView.vue')
const SettingsView = () => import('./views/SettingsView.vue')
const AdminUsersView = () => import('./views/AdminUsersView.vue')
const AdminRecordsView = () => import('./views/AdminRecordsView.vue')
const AdminStatsView = () => import('./views/AdminStatsView.vue')

export const routes = [
  {
    path: '/login',
    name: 'login',
    component: LoginView,
    meta: { blank: true, title: '登录' },
  },
  { path: '/', redirect: '/workbench' },
  {
    path: '/workbench',
    name: 'workbench',
    component: WorkbenchView,
    meta: { menu: 'menu.workbench' },
  },
  {
    path: '/records',
    name: 'records',
    component: RecordsView,
    meta: { menu: 'menu.records' },
  },
  {
    path: '/my-stats',
    name: 'my-stats',
    component: MyStatsView,
    meta: { menu: 'menu.my-stats' },
  },
  {
    path: '/admin/users',
    name: 'admin-users',
    component: AdminUsersView,
    meta: { menu: 'menu.users' },
  },
  {
    path: '/admin/records',
    name: 'admin-records',
    component: AdminRecordsView,
    meta: { menu: 'menu.all-records' },
  },
  {
    path: '/admin/stats',
    name: 'admin-stats',
    component: AdminStatsView,
    meta: { menu: 'menu.stats' },
  },
  {
    path: '/settings',
    name: 'settings',
    component: SettingsView,
    meta: { menu: 'menu.settings' },
  },
  { path: '/:pathMatch(.*)*', redirect: '/workbench' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

/** 只接受站内绝对路径，防止 ?redirect= 被拿来做开放跳转 */
function safeRedirect(value) {
  if (typeof value !== 'string') return ''
  if (!value.startsWith('/') || value.startsWith('//')) return ''
  if (value.startsWith('/login')) return ''
  return value
}

router.beforeEach(async (to) => {
  const session = useSessionStore()
  const redirectTarget = safeRedirect(to.query.redirect)

  /*
   * 登录页：**无 redirect 时直接放行**，不探测会话。
   * 否则每次打开 /login 都会打一条 GET /api/auth/me（未登录必 401），
   * 在控制台留一条与用户无关的红色报错（BUG-001 收尾项）。
   * 带 redirect 时说明是从受保护页被踢过来的，需要知道是否已登录才能决定
   * 直接跳回目标页还是留在登录页。
   */
  if (to.meta.blank && !redirectTarget) {
    // 已确认登录（例如本次会话内刚登录过）：直接回工作台，无需再探测
    if (session.initialized && session.isLoggedIn) return '/workbench'
    return true
  }

  if (!session.initialized) {
    await session.ensureLoaded()
  }

  if (to.meta.blank) {
    if (session.isLoggedIn) {
      return redirectTarget || '/workbench'
    }
    return true
  }

  if (!session.isLoggedIn) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  const requiredMenu = to.meta.menu
  if (requiredMenu && !session.hasMenu(requiredMenu)) {
    // 不改 URL 提示、不暴露后台页面骨架（04 §3 裁剪规则）
    return { name: 'workbench' }
  }

  return true
})

export default router
