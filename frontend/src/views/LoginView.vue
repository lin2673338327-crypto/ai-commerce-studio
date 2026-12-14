<script setup>
import { nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSessionStore } from '../store'
import { APP, render, ui } from '../texts'

const session = useSessionStore()
const router = useRouter()
const route = useRoute()

const form = reactive({ username: '', password: '' })
const passwordInput = ref(null)
const usernameInput = ref(null)
const showPassword = ref(false)
const submitting = ref(false)
const errorText = ref('')

onMounted(() => {
  usernameInput.value && usernameInput.value.focus()
})

function safeRedirect(value) {
  if (typeof value !== 'string') return ''
  if (!value.startsWith('/') || value.startsWith('//')) return ''
  if (value.startsWith('/login')) return ''
  return value
}

async function submit() {
  if (submitting.value) return
  errorText.value = ''

  if (!form.username.trim() || !form.password) {
    // 空表单不打扰后端：直接给可读提示（文案仍来自 texts.js）
    errorText.value = form.username.trim() ? render('TXT-LOGIN-002') : render('TXT-LOGIN-001')
    return
  }

  submitting.value = true
  try {
    await session.login(form.username.trim(), form.password)
    const target = safeRedirect(route.query.redirect) || '/workbench'
    // 清空密码框内存后再跳转（06 §1.3）
    form.password = ''
    await router.replace(target)
    await nextTick()
    if (passwordInput.value) passwordInput.value.clear()
  } catch (error) {
    // api.js 已把任何失败归一化为 textId + vars；这里只负责展示红字
    errorText.value = error && error.readable ? error.readable : render('TXT-ERR-SYS-003')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <section class="studio-panel" aria-label="商品视觉创作">
      <div class="studio-art">
        <div class="studio-brand"><i aria-hidden="true">✦</i> COMMERCE　STUDIO</div>
        <img src="/studio.svg" alt="紫色护肤品套装的商品摄影示意图">
        <div class="studio-caption"><b>商品视觉创作</b><span>商品信息提取　 /　主图生成　 /　系列套图</span></div>
      </div>
    <div class="login-card">
      <div class="login-head">
        <div class="login-kicker">STUDIO　 /　登录</div>
        <h1>{{ APP.title }}</h1>
        <p>{{ APP.subtitle }}</p>
      </div>

      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="用户名">
          <el-input
            ref="usernameInput"
            v-model="form.username"
            :placeholder="render('TXT-LOGIN-001')"
            :readonly="submitting"
            autocomplete="username"
            name="username"
            data-field="username"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            ref="passwordInput"
            v-model="form.password"
            :type="showPassword ? 'text' : 'password'"
            :placeholder="render('TXT-LOGIN-002')"
            :readonly="submitting"
            autocomplete="current-password"
            name="password"
            data-field="password"
            @keyup.enter="submit"
          >
            <template #suffix>
              <span
                class="password-toggle"
                role="button"
                tabindex="0"
                :aria-label="showPassword ? ui('hidePassword') : ui('showPassword')"
                data-action="toggle-password"
                @click="showPassword = !showPassword"
                @keydown.enter.prevent="showPassword = !showPassword"
              >
                {{ showPassword ? ui('hidePassword') : ui('showPassword') }}
              </span>
            </template>
          </el-input>
        </el-form-item>

        <el-button
          type="primary"
          class="login-submit"
          :loading="submitting"
          data-action="login-submit"
          @click="submit"
        >
          {{ submitting ? render('TXT-LOGIN-004') : render('TXT-LOGIN-003') }}
        </el-button>
      </el-form>

      <!-- 错误提示区：红字，只显示后端 textId 渲染出的中文（06 §1.2） -->
      <div class="login-error" role="alert" data-region="login-error">{{ errorText }}</div>
    </div>
    </section>
  </div>
</template>

<style scoped>
.password-toggle {
  cursor: pointer;
  font-size: 12px;
  color: var(--app-text-weak, #909399);
  user-select: none;
}

.password-toggle:hover {
  color: var(--app-primary, #3370ff);
}

:deep(.el-form-item) {
  margin-bottom: 16px;
}
</style>
