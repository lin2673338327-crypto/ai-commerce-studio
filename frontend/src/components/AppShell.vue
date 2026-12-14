<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { api } from '../api'
import { useSessionStore, useWorkbenchStore } from '../store'
import { APP, MENU, T, fill, menuLabel, ui } from '../texts'

const session = useSessionStore()
const wb = useWorkbenchStore()
const router = useRouter()
const route = useRoute()

const ROUTE_OF_MENU = {
  'menu.workbench': '/workbench',
  'menu.records': '/records',
  'menu.my-stats': '/my-stats',
  'menu.users': '/admin/users',
  'menu.all-records': '/admin/records',
  'menu.stats': '/admin/stats',
  'menu.settings': '/settings',
}

/**
 * 侧栏菜单：完全由 store.permittedMenus（后端 /auth/me 下发）派生。
 * 权限里没有的菜单项**不产生 DOM 节点**（不是 display:none）—— AC4 靠这里。
 * 顺序：04 §3 菜单树。管理三项聚在「后台管理」分组里，设置排在分组之后。
 */
const navItems = computed(() =>
  session.permittedMenus.map((id) => ({
    id,
    label: menuLabel(id),
    path: ROUTE_OF_MENU[id],
    isAdmin: MENU.adminMenus.includes(id),
  })),
)

const adminItems = computed(() => navItems.value.filter((i) => i.isAdmin))
const basicItems = computed(() => navItems.value.filter((i) => !i.isAdmin && i.id !== 'menu.settings'))
const settingsItem = computed(() => navItems.value.find((i) => i.id === 'menu.settings') || null)

function go(path) {
  if (path && route.path !== path) router.push(path)
}

/* ── 全局状态条（06 §0.3 / SPEC-03 §2.1）：无进行中任务时不出现 ── */
const activeTasks = ref([])

const statusBar = computed(() => {
  const items = activeTasks.value
  if (!items.length) return null
  const tpl = T['TXT-GLOBAL-001']
  if (items.length > 1) {
    return { text: fill(tpl.multiple, { n: items.length }, 'TXT-GLOBAL-001'), to: '/records' }
  }
  const it = items[0]
  if (it.mode === 'set') {
    return {
      text: fill(
        tpl.set,
        { category: it.productCategory || ui('dash'), done: it.succeeded ?? 0, total: it.total ?? 0 },
        'TXT-GLOBAL-001',
      ),
      to: '/records',
    }
  }
  return { text: fill(tpl.image, { n: it.total ?? 1 }, 'TXT-GLOBAL-001'), to: '/records' }
})

/* 节流：同一会话内 60 秒最多查一次（BUG-001 修复项之一） */
const ACTIVE_TASKS_THROTTLE_MS = 60 * 1000
let lastActiveTasksAt = 0

async function loadActiveTasks({ force = false } = {}) {
  // 未登录时绝不发请求：登录页/未初始化状态下 AppShell 不应产生任何 /api/records 调用
  if (!session.isLoggedIn) {
    activeTasks.value = []
    return
  }
  const now = Date.now()
  if (!force && now - lastActiveTasksAt < ACTIVE_TASKS_THROTTLE_MS) return
  lastActiveTasksAt = now
  try {
    const data = await api.get('/records', {
      params: { status: 'queued,running', pageSize: 5 },
      silentAuth: true,
    })
    activeTasks.value = Array.isArray(data && data.items) ? data.items : []
  } catch {
    // 后端未就绪 / 请求失败：状态条不出现，绝不填假数据
    activeTasks.value = []
  }
}

/* ── 心跳点（06 §0.4：仅轮询中显示） ─────────────────────── */
const heartbeatState = computed(() => wb.heartbeat || 'ok')
const heartbeatLabel = computed(() => T['TXT-GLOBAL-002'][heartbeatState.value] || '')

async function handleLogout() {
  try {
    await ElMessageBox.confirm(ui('logoutHint'), ui('logout'), {
      confirmButtonText: ui('logout'),
      cancelButtonText: ui('cancel'),
      type: 'warning',
    })
  } catch {
    return
  }
  await session.logout()
  router.replace({ name: 'login' })
}

onMounted(() => loadActiveTasks({ force: true }))
</script>

<template>
  <div class="app-layout">
    <header class="app-header">
      <div class="app-logo" aria-hidden="true"></div>
      <div class="app-title">{{ APP.title }}</div>
      <div class="app-header-spacer"></div>
      <div
        v-if="statusBar"
        class="global-status-bar"
        role="button"
        tabindex="0"
        @click="go(statusBar.to)"
        @keydown.enter="go(statusBar.to)"
      >
        {{ statusBar.text }}
      </div>
      <el-dropdown trigger="click">
        <span class="app-user-trigger" role="button" tabindex="0">
          {{ session.user ? session.user.username : '' }} ▾
        </span>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item @click="go('/settings')">{{ ui('settings') }}</el-dropdown-item>
            <el-dropdown-item divided @click="handleLogout">{{ ui('logout') }}</el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </header>

    <div class="app-main">
      <aside class="app-sidebar">
        <div
          v-for="item in basicItems"
          :key="item.id"
          :data-menu="item.id"
          class="app-nav-item"
          :class="{ 'is-active': route.path === item.path }"
          role="button"
          tabindex="0"
          @click="go(item.path)"
          @keydown.enter="go(item.path)"
        >
          {{ item.label }}
        </div>

        <template v-if="adminItems.length">
          <div class="app-nav-group">{{ MENU.groupAdminLabel }}</div>
          <div
            v-for="item in adminItems"
            :key="item.id"
            :data-menu="item.id"
            class="app-nav-item"
            :class="{ 'is-active': route.path === item.path }"
            role="button"
            tabindex="0"
            @click="go(item.path)"
            @keydown.enter="go(item.path)"
          >
            {{ item.label }}
          </div>
        </template>

        <div
          v-if="settingsItem"
          :data-menu="settingsItem.id"
          class="app-nav-item app-nav-item--settings"
          :class="{ 'is-active': route.path === settingsItem.path }"
          role="button"
          tabindex="0"
          @click="go(settingsItem.path)"
          @keydown.enter="go(settingsItem.path)"
        >
          {{ settingsItem.label }}
        </div>
      </aside>

      <main class="app-content">
        <div class="app-content-inner">
          <slot />
        </div>
      </main>
    </div>

    <footer class="app-footer">
      <template v-if="wb.polling">
        <el-tooltip :content="heartbeatLabel" placement="top">
          <span
            class="heartbeat-dot"
            :class="{
              'is-retry': heartbeatState === 'retry',
              'is-down': heartbeatState === 'down',
            }"
          ></span>
        </el-tooltip>
        <span>{{ heartbeatLabel }}</span>
      </template>
    </footer>
  </div>
</template>

<style scoped>
.app-user-trigger {
  cursor: pointer;
  padding: 4px 10px;
  border-radius: 6px;
  color: var(--app-text);
  outline: none;
}

.app-user-trigger:hover {
  background: #f2f6ff;
}
</style>
