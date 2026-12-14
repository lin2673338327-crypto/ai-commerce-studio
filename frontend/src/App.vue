<script setup>
/**
 * 全局骨架开关（06 §0.1）。
 *
 * 关键：**首次导航解析完成前不挂载任何骨架**。
 * 否则初始路由的 `meta.blank` 还是 undefined，`isBlank` 为 false，
 * 登录页会先渲染出 AppShell → 触发 AppShell 的 onMounted 请求
 * （BUG-001：登录页在已登录前就发 /api/records）。
 */
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppShell from './components/AppShell.vue'

const route = useRoute()
const router = useRouter()

const ready = ref(false)
router.isReady().then(() => {
  ready.value = true
})

const isBlank = computed(() => !!route.meta.blank)

/**
 * 是否挂载 AppShell。
 * 非 blank 路由在前置守卫里已确保已登录（未登录会被重定向到 /login），
 * 所以这里只需等首次导航解析完 + 当前不是登录页。
 */
const showShell = computed(() => ready.value && !isBlank.value && route.name !== 'login')
</script>

<template>
  <template v-if="ready">
    <router-view v-if="!showShell" />
    <AppShell v-else>
      <router-view />
    </AppShell>
  </template>
</template>
