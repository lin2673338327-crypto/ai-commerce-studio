<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'
import { useSessionStore } from '../store'
import {
  formatDateTime,
  render,
  roleLabel,
  ui,
  userStatusLabel,
} from '../texts'

const session = useSessionStore()
const router = useRouter()

/**
 * 系统信息区是否渲染：由后端下发的权限清单决定（FR-AUTH-018），
 * 前端不写 `user.role === 'admin'` 这种硬编码判断。
 */
const showSystemInfo = computed(() => session.hasMenu('menu.users'))

const profile = computed(() => {
  const u = session.user || {}
  return {
    username: u.username || '',
    role: roleLabel(u.role),
    status: userStatusLabel(u.status || 'active'),
    createdAt: formatDateTime(u.createdAt),
    lastLoginAt: u.lastLoginAt ? formatDateTime(u.lastLoginAt) : ui('never'),
  }
})

/* ── 系统信息（只读，GET /api/system/info，仅 admin） ─────── */
const systemInfo = ref(null)
const systemLoading = ref(false)
const systemFailed = ref(false)

const normText = (v) => (v === true || v === 'ok' ? ui('normOk') : ui('normBad'))

const systemRows = computed(() => {
  const s = systemInfo.value
  if (!s) return []
  return [
    { key: 'version', label: ui('version'), value: s.version || ui('dash') },
    { key: 'textModel', label: ui('textModel'), value: s.textModel || ui('dash') },
    { key: 'imageModel', label: ui('imageModel'), value: s.imageModel || ui('dash') },
    {
      key: 'defaultSize',
      label: ui('defaultSizeTier'),
      value: [s.defaultSizeTier, s.defaultAspect].filter(Boolean).join(' · ') || ui('dash'),
    },
    { key: 'taskConcurrency', label: ui('taskConcurrency'), value: s.taskConcurrency ?? ui('dash') },
    {
      key: 'globalConcurrency',
      label: ui('globalConcurrency'),
      value: s.globalConcurrency ?? ui('dash'),
    },
    { key: 'bucket', label: ui('bucket'), value: s.bucket || ui('dash') },
    { key: 'db', label: ui('db'), value: normText(s.db) },
    { key: 'storage', label: ui('storage'), value: normText(s.storage) },
    {
      key: 'arkKey',
      label: ui('arkKey'),
      value: s.arkKeyConfigured ? ui('configured') : ui('notConfigured'),
    },
  ]
})

async function loadSystemInfo() {
  if (!showSystemInfo.value) return
  systemLoading.value = true
  systemFailed.value = false
  try {
    systemInfo.value = await api.get('/system/info')
  } catch {
    // 后端未就绪 / 失败：显示空态与系统错误文案，绝不写死假数据
    systemInfo.value = null
    systemFailed.value = true
  } finally {
    systemLoading.value = false
  }
}

/* ── 修改密码 ─────────────────────────────────────────────── */
const pwd = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })
const pwdError = ref('')
const pwdSubmitting = ref(false)
const pwdFormRef = ref(null)

const passwordRule = /^(?=.*[A-Za-z])(?=.*\d).{8,64}$/

function resetPasswordForm() {
  pwd.oldPassword = ''
  pwd.newPassword = ''
  pwd.confirmPassword = ''
}

async function submitPassword() {
  if (pwdSubmitting.value) return
  pwdError.value = ''
  if (!pwd.oldPassword || !pwd.newPassword) {
    pwdError.value = ui('passwordRule')
    return
  }
  if (!passwordRule.test(pwd.newPassword)) {
    pwdError.value = ui('passwordRule')
    return
  }
  if (pwd.newPassword !== pwd.confirmPassword) {
    pwdError.value = ui('passwordMismatch')
    return
  }

  pwdSubmitting.value = true
  try {
    await api.post('/auth/password', {
      oldPassword: pwd.oldPassword,
      newPassword: pwd.newPassword,
    })
    pwdError.value = ''
    resetPasswordForm()
    ElMessage.success(ui('passwordChanged'))
  } catch (error) {
    // 旧密码错 → 后端 textId = TXT-ERR-406；其他错误同样是可读中文
    pwdError.value = error && error.readable ? error.readable : render('TXT-ERR-SYS-003')
  } finally {
    pwdSubmitting.value = false
  }
}

/* ── 退出登录 ─────────────────────────────────────────────── */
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

onMounted(loadSystemInfo)
</script>

<template>
  <div>
    <h2 class="page-title">{{ ui('settings') }}</h2>

    <!-- 个人资料（全部角色） -->
    <section class="page-card" data-region="profile">
      <h3 class="section-title">{{ ui('profileSection') }}</h3>
      <el-descriptions :column="2" border size="default">
        <el-descriptions-item :label="ui('username')">
          <span data-field="profile-username">{{ profile.username }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="ui('role')">
          <span data-field="profile-role">{{ profile.role }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="ui('status')">{{ profile.status }}</el-descriptions-item>
        <el-descriptions-item :label="ui('createdAt')">
          <span data-field="profile-created-at">{{ profile.createdAt }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="ui('lastLoginAt')" :span="2">
          <span data-field="profile-last-login">{{ profile.lastLoginAt }}</span>
        </el-descriptions-item>
      </el-descriptions>
    </section>

    <!-- 修改密码（全部角色） -->
    <section class="page-card" data-region="password">
      <h3 class="section-title">{{ ui('passwordSection') }}</h3>
      <el-form
        ref="pwdFormRef"
        label-width="120px"
        class="password-form"
        @submit.prevent="submitPassword"
      >
        <el-form-item :label="ui('oldPassword')" required>
          <el-input
            v-model="pwd.oldPassword"
            type="password"
            show-password
            autocomplete="current-password"
            :placeholder="ui('oldPasswordPlaceholder')"
            data-field="old-password"
          />
        </el-form-item>
        <el-form-item :label="ui('newPassword')" required>
          <el-input
            v-model="pwd.newPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="ui('newPasswordPlaceholder')"
            data-field="new-password"
          />
        </el-form-item>
        <el-form-item :label="ui('confirmPassword')" required>
          <el-input
            v-model="pwd.confirmPassword"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="ui('confirmPasswordPlaceholder')"
            data-field="confirm-password"
            @keyup.enter="submitPassword"
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            native-type="submit"
            :loading="pwdSubmitting"
            :disabled="pwdSubmitting"
            data-action="change-password"
          >
            {{ ui('changePassword') }}
          </el-button>
        </el-form-item>
      </el-form>
      <div v-if="pwdError" class="form-error" role="alert" data-region="password-error">
        {{ pwdError }}
      </div>
    </section>

    <!-- 退出登录（全部角色） -->
    <section class="page-card" data-region="logout">
      <h3 class="section-title">{{ ui('logoutSection') }}</h3>
      <p class="text-weak">{{ ui('logoutHint') }}</p>
      <el-button data-action="logout" @click="handleLogout">{{ ui('logout') }}</el-button>
    </section>

    <!--
      系统信息：仅 admin 渲染（权限里有 menu.users 才出现）。
      硬性要求：全部只读文本，无输入框、无保存按钮；Key 只显示「已配置」。
    -->
    <section v-if="showSystemInfo" class="page-card" data-region="system-info">
      <h3 class="section-title">{{ ui('systemSection') }}</h3>
      <p class="text-weak hint-line">{{ ui('systemInfoHint') }}</p>

      <div v-if="systemLoading" class="text-weak" data-state="loading">
        {{ ui('loading') }}
      </div>
      <div v-else-if="systemFailed" class="form-error" role="alert" data-state="error">
        {{ render('TXT-ERR-SYS-003') }}
        <el-button link type="primary" data-action="retry-system-info" @click="loadSystemInfo">
          {{ ui('retry') }}
        </el-button>
      </div>
      <el-descriptions v-else :column="2" border size="small" data-state="ready">
        <el-descriptions-item
          v-for="row in systemRows"
          :key="row.key"
          :label="row.label"
          :data-field="`system-${row.key}`"
        >
          <span class="system-value">{{ row.value }}</span>
        </el-descriptions-item>
      </el-descriptions>
    </section>
  </div>
</template>

<style scoped>
.password-form {
  max-width: 520px;
}

.form-error {
  color: var(--app-danger, #f56c6c);
  font-size: 13px;
  margin-top: 4px;
}

.hint-line {
  margin: 0 0 12px;
  font-size: 12px;
}

.system-value {
  font-variant-numeric: tabular-nums;
  word-break: break-all;
}
</style>
