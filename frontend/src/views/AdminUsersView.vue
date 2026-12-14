<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, newIdempotencyKey } from '../api'
import {
  ROLE_LABEL,
  USER_STATUS_LABEL,
  formatCount,
  formatDateTime,
  formatPercent,
  formatSeconds,
  recordTypeLabel,
  render,
  roleLabel,
  taskStatusLabel,
  ui,
  userStatusLabel,
} from '../texts'

/* ── 列表 ─────────────────────────────────────────────────── */
const filters = reactive({ q: '', role: '', status: '' })
const page = ref(1)
const pageSize = ref(20)
const items = ref([])
const total = ref(0)
const loading = ref(false)
const loadFailed = ref(false)

async function loadUsers() {
  loading.value = true
  loadFailed.value = false
  try {
    const params = { page: page.value, pageSize: pageSize.value }
    if (filters.q.trim()) params.q = filters.q.trim()
    if (filters.role) params.role = filters.role
    if (filters.status) params.status = filters.status
    const data = await api.get('/admin/users', { params })
    // 后端结构：{ items, total, page, pageSize }（SPEC-01 §7.5 / §3.3）
    items.value = Array.isArray(data && data.items) ? data.items : []
    total.value = Number(data && data.total) || 0
  } catch {
    // 后端未就绪 / 失败：空列表 + 系统错误文案，绝不填假数据
    items.value = []
    total.value = 0
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

function search() {
  page.value = 1
  loadUsers()
}

function resetFilters() {
  filters.q = ''
  filters.role = ''
  filters.status = ''
  page.value = 1
  loadUsers()
}

function onPageChange(p) {
  page.value = p
  loadUsers()
}

const roleOptions = computed(() =>
  Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label })),
)
const statusOptions = computed(() =>
  Object.entries(USER_STATUS_LABEL).map(([value, label]) => ({ value, label })),
)

/* ── 详情抽屉 ─────────────────────────────────────────────── */
const drawerVisible = ref(false)
const drawerLoading = ref(false)
const detail = ref(null)
const detailFailed = ref(false)

const recentTasks = computed(() => (Array.isArray(detail.value?.recentTasks) ? detail.value.recentTasks : []))

async function openDetail(row) {
  drawerVisible.value = true
  drawerLoading.value = true
  detailFailed.value = false
  detail.value = row || null
  try {
    detail.value = await api.get(`/admin/users/${row.id}`)
  } catch {
    detailFailed.value = true
  } finally {
    drawerLoading.value = false
  }
}

/* ── 新建用户 ─────────────────────────────────────────────── */
const createVisible = ref(false)
const createSubmitting = ref(false)
const createError = ref('')
const createForm = reactive({ username: '', password: '', role: 'user' })
/** 同一次提交（含网络失败后重试）复用同一个幂等键（R6） */
const createIdemKey = ref('')

const USERNAME_RULE = /^[A-Za-z0-9_]{4,32}$/
const PASSWORD_RULE = /^(?=.*[A-Za-z])(?=.*\d).{8,64}$/

function openCreate() {
  createForm.username = ''
  createForm.password = ''
  createForm.role = 'user'
  createError.value = ''
  createVisible.value = true
}

function validateCreate() {
  if (!createForm.username) return ui('usernameRequired')
  if (!USERNAME_RULE.test(createForm.username)) return ui('usernameRule')
  if (!createForm.password) return ui('passwordRequired')
  if (!PASSWORD_RULE.test(createForm.password)) return ui('passwordRule2')
  if (!createForm.role) return ui('roleRequired')
  return ''
}

async function submitCreate() {
  // 防抖：请求在途时忽略后续点击（按钮同时 loading/disabled）
  if (createSubmitting.value) return
  const msg = validateCreate()
  if (msg) {
    createError.value = msg
    return
  }
  createSubmitting.value = true
  createError.value = ''
  // 执行裁决 R6：POST /api/admin/users 必须带 Idempotency-Key；
  // 同一次提交（含网络失败后重试）复用同一个键，避免重复建号。
  if (!createIdemKey.value) createIdemKey.value = newIdempotencyKey()
  try {
    await api.post(
      '/admin/users',
      {
        username: createForm.username.trim(),
        password: createForm.password,
        role: createForm.role,
      },
      { headers: { 'Idempotency-Key': createIdemKey.value } },
    )
    createIdemKey.value = ''
    createVisible.value = false
    ElMessage.success(render('TXT-ADMIN-002'))
    page.value = 1
    await loadUsers()
  } catch (error) {
    // 重名 → TXT-ERR-407；其余错误也在弹窗内红字展示，可改写再试
    createError.value = error && error.readable ? error.readable : ui('createFailed')
    // 参数类错误（400/409）说明这次请求本身有问题，换一个键重试
    if (error && (error.status === 400 || error.status === 409)) createIdemKey.value = ''
  } finally {
    createSubmitting.value = false
  }
}

onMounted(loadUsers)
</script>

<template>
  <div>
    <h2 class="page-title">{{ ui('usersTitle') }}</h2>

    <section class="page-card">
      <div class="toolbar">
        <el-input
          v-model="filters.q"
          :placeholder="ui('searchUsername')"
          clearable
          style="width: 220px"
          data-field="user-search"
          @keyup.enter="search"
          @clear="search"
        />
        <el-select
          v-model="filters.role"
          :placeholder="ui('roleFilter')"
          clearable
          style="width: 140px"
          data-field="user-role-filter"
          @change="search"
        >
          <el-option
            v-for="opt in roleOptions"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-button data-action="user-search" @click="search">{{ ui('search') }}</el-button>
        <el-button link data-action="user-reset" @click="resetFilters">{{ ui('reset') }}</el-button>
        <div class="toolbar-spacer"></div>
        <el-button type="primary" data-action="create-user" @click="openCreate">
          {{ ui('createUser') }}
        </el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="items"
        border
        size="default"
        row-key="id"
        data-region="user-table"
      >
        <el-table-column :label="ui('username')" prop="username" min-width="150">
          <template #default="{ row }">
            <span data-field="username">{{ row.username }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('role')" width="110">
          <template #default="{ row }">
            <span data-field="role">{{ roleLabel(row.role) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('status')" width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'active' ? 'success' : 'info'"
              size="small"
              disable-transitions
            >
              {{ userStatusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="ui('taskCount')" width="120" align="right">
          <template #default="{ row }">{{ formatCount(row.taskCount) }}</template>
        </el-table-column>
        <el-table-column :label="ui('succeededImageCount')" width="140" align="right">
          <template #default="{ row }">{{ formatCount(row.succeededImageCount) }}</template>
        </el-table-column>
        <el-table-column :label="ui('lastActive')" min-width="170">
          <template #default="{ row }">
            <span data-field="last-login">
              {{ row.lastLoginAt ? formatDateTime(row.lastLoginAt) : ui('never') }}
            </span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('actions')" width="120" fixed="right">
          <template #default="{ row }">
            <!-- 只有「查看详情」；O-1/O-2（重置密码、停用/启用、删除、改角色）已砍 -->
            <el-button link type="primary" data-action="view-user" @click="openDetail(row)">
              {{ ui('viewDetail') }}
            </el-button>
          </template>
        </el-table-column>

        <template #empty>
          <div class="empty-block" data-state="empty">
            <span v-if="loadFailed">{{ render('TXT-ERR-SYS-003') }}</span>
            <span v-else>{{ render('TXT-COMMON-EMPTY') }}</span>
            <el-button
              v-if="loadFailed"
              link
              type="primary"
              data-action="retry-users"
              @click="loadUsers"
            >
              {{ ui('retry') }}
            </el-button>
          </div>
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="total"
          :page-size="pageSize"
          :current-page="page"
          @current-change="onPageChange"
        />
      </div>
    </section>

    <!-- 详情抽屉：基本信息 + 使用概览 + 最近 20 条任务摘要 -->
    <el-drawer v-model="drawerVisible" :title="ui('userDetail')" size="560px">
      <div v-if="drawerLoading" class="text-weak">{{ ui('loading') }}</div>
      <div v-else-if="detailFailed" class="form-error" role="alert">
        {{ render('TXT-ERR-SYS-003') }}
      </div>
      <div v-else-if="detail">
        <h4 class="drawer-section">{{ ui('basicInfo') }}</h4>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item :label="ui('username')">{{ detail.username }}</el-descriptions-item>
          <el-descriptions-item :label="ui('role')">{{ roleLabel(detail.role) }}</el-descriptions-item>
          <el-descriptions-item :label="ui('status')">
            {{ userStatusLabel(detail.status) }}
          </el-descriptions-item>
          <el-descriptions-item :label="ui('createdAt')">
            {{ formatDateTime(detail.createdAt) }}
          </el-descriptions-item>
          <el-descriptions-item :label="ui('lastActive')">
            {{ detail.lastLoginAt ? formatDateTime(detail.lastLoginAt) : ui('never') }}
          </el-descriptions-item>
        </el-descriptions>

        <h4 class="drawer-section">{{ ui('usageOverview') }}</h4>
        <div class="overview-grid">
          <div class="overview-item">
            <div class="label">{{ ui('taskCount') }}</div>
            <div class="value">{{ formatCount(detail.taskCount) }}</div>
          </div>
          <div class="overview-item">
            <div class="label">{{ ui('succeededImageCount') }}</div>
            <div class="value">{{ formatCount(detail.succeededImageCount) }}</div>
          </div>
          <div class="overview-item">
            <div class="label">{{ ui('successRate') }}</div>
            <div class="value">{{ formatPercent(detail.successRate) }}</div>
          </div>
          <div class="overview-item">
            <div class="label">{{ ui('avgSeconds') }}</div>
            <div class="value">{{ formatSeconds(detail.avgSeconds) }}</div>
          </div>
        </div>

        <h4 class="drawer-section">{{ ui('recentMore') }}</h4>
        <div v-if="!recentTasks.length" class="text-weak" data-state="empty">
          {{ ui('noRecentTasks') }}
        </div>
        <el-table v-else :data="recentTasks" size="small" border data-region="recent-tasks">
          <el-table-column :label="ui('time')" min-width="150">
            <template #default="{ row }">{{ formatDateTime(row.submittedAt) }}</template>
          </el-table-column>
          <el-table-column :label="ui('type')" width="110">
            <template #default="{ row }">{{ recordTypeLabel(row.mode, row.totalImages) }}</template>
          </el-table-column>
          <el-table-column :label="ui('filterStatus')" width="100">
            <template #default="{ row }">{{ taskStatusLabel(row.status) }}</template>
          </el-table-column>
          <el-table-column :label="ui('successFail')" width="100">
            <template #default="{ row }">
              {{ formatCount(row.successCount) }} / {{ formatCount(row.failCount) }}
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- 新建用户弹窗 -->
    <el-dialog
      v-model="createVisible"
      :title="ui('createUserDialog')"
      width="460px"
      :close-on-click-modal="false"
      data-region="create-user-dialog"
    >
      <el-form label-width="96px" @submit.prevent="submitCreate">
        <el-form-item :label="ui('username')" required>
          <el-input
            v-model="createForm.username"
            :placeholder="ui('usernameRule')"
            maxlength="32"
            data-field="new-username"
          />
        </el-form-item>
        <el-form-item :label="ui('initialPassword')" required>
          <el-input
            v-model="createForm.password"
            type="password"
            show-password
            :placeholder="ui('passwordRule2')"
            maxlength="64"
            autocomplete="new-password"
            data-field="new-password"
          />
        </el-form-item>
        <el-form-item :label="ui('role')" required>
          <el-radio-group v-model="createForm.role" data-field="new-role">
            <el-radio value="user">{{ roleLabel('user') }}</el-radio>
            <el-radio value="admin">{{ roleLabel('admin') }}</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <div v-if="createError" class="form-error" role="alert" data-region="create-user-error">
        {{ createError }}
      </div>
      <template #footer>
        <el-button data-action="create-user-cancel" @click="createVisible = false">
          {{ ui('cancel') }}
        </el-button>
        <el-button
          type="primary"
          :loading="createSubmitting"
          :disabled="createSubmitting"
          data-action="create-user-submit"
          @click="submitCreate"
        >
          {{ ui('confirm') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.drawer-section {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 600;
}

.drawer-section:first-child {
  margin-top: 0;
}

.overview-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.overview-item {
  border: 1px solid var(--app-border);
  border-radius: 8px;
  padding: 12px;
}

.overview-item .label {
  font-size: 12px;
  color: var(--app-text-weak);
}

.overview-item .value {
  margin-top: 6px;
  font-size: 20px;
  font-weight: 600;
}

.form-error {
  color: var(--app-danger, #f56c6c);
  font-size: 13px;
}
</style>
