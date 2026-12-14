<script setup>
/**
 * 记录列表（SPEC-03 §5 / §6.2）：`/records` 与 `/admin/records` 共用。
 *  - admin 模式：额外「所属用户」列与用户搜索框。
 *  - 详情里**没有**重试按钮（管理员视角，FR-TASK-023）。
 *  - 后端未就绪时显示空态 TXT-RECORD-001，不报错、不白屏、无假数据。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import RecordDetail from './RecordDetail.vue'
import {
  TASK_STATUS_LABEL,
  formatCount,
  formatDateTime,
  lastDaysRange,
  recordTypeLabel,
  render,
  taskStatusLabel,
  ui,
} from '../texts'

const props = defineProps({
  mode: {
    type: String,
    default: 'self', // self | admin
    validator: (v) => ['self', 'admin'].includes(v),
  },
})

const isAdmin = computed(() => props.mode === 'admin')
const router = useRouter()

const STATUS_OPTIONS = Object.entries(TASK_STATUS_LABEL).map(([value, label]) => ({ value, label }))

const filters = reactive({ status: '', range: '7', from: '', to: '', q: '', ownerId: '' })
const page = ref(1)
const pageSize = ref(20)
const items = ref([])
const total = ref(0)
const loading = ref(false)
const loadFailed = ref(false)

function buildParams() {
  const params = { page: page.value, pageSize: pageSize.value }
  if (filters.status) params.status = filters.status
  if (filters.range === 'custom') {
    if (filters.from) params.from = filters.from
    if (filters.to) params.to = filters.to
  } else {
    const { from, to } = lastDaysRange(Number(filters.range) || 7)
    params.from = from
    params.to = to
  }
  if (isAdmin.value) {
    if (filters.q.trim()) params.q = filters.q.trim()
    if (filters.ownerId) params.ownerId = filters.ownerId
  }
  return params
}

async function load() {
  loading.value = true
  loadFailed.value = false
  try {
    const url = isAdmin.value ? '/admin/records' : '/records'
    const data = await api.get(url, { params: buildParams() })
    items.value = Array.isArray(data && data.items) ? data.items : []
    total.value = Number(data && data.total) || 0
  } catch {
    // 后端未就绪 / 失败：空列表 + 空态文案，绝不填假数据
    items.value = []
    total.value = 0
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  load()
}

function resetFilters() {
  filters.status = ''
  filters.range = '7'
  filters.from = ''
  filters.to = ''
  filters.q = ''
  filters.ownerId = ''
  applyFilters()
}

function onPageChange(p) {
  page.value = p
  load()
}

/** 点击「所属用户」筛到该用户（06 §6） */
function filterByOwner(row) {
  if (!row.ownerId) return
  filters.ownerId = row.ownerId
  filters.q = row.ownerUsername || ''
  applyFilters()
}

/* ── 详情抽屉（结构见 SPEC-02 §6.2） ─────────────────────── */
const drawerVisible = ref(false)
const drawerLoading = ref(false)
const drawerFailed = ref(false)
const detail = ref(null)

let lastDetailRow = null

async function openDetail(row) {
  lastDetailRow = row
  drawerVisible.value = true
  drawerLoading.value = true
  drawerFailed.value = false
  detail.value = null
  try {
    const url = isAdmin.value ? `/admin/records/${row.id}` : `/tasks/${row.id}`
    detail.value = await api.get(url)
  } catch {
    drawerFailed.value = true
  } finally {
    drawerLoading.value = false
  }
}

/**
 * 「以此为基础再生成」：后端已把快照写进当前用户草稿，
 * 工作台需要**重新拉一次草稿并回到第 1 步**（不能停在上次的向导状态）。
 */
function onReuse() {
  drawerVisible.value = false
  router.push({ name: 'workbench', query: { reuse: String(Date.now()) } })
}

onMounted(load)
</script>

<template>
  <div>
    <h2 class="page-title">
      {{ isAdmin ? ui('adminRecordsTitle') : ui('recordsTitle') }}
    </h2>

    <section class="page-card">
      <div class="toolbar">
        <el-select
          v-model="filters.status"
          :placeholder="ui('filterStatus')"
          clearable
          style="width: 150px"
          data-field="record-status"
          @change="applyFilters"
        >
          <el-option
            v-for="opt in STATUS_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>

        <el-select
          v-model="filters.range"
          style="width: 130px"
          data-field="record-range"
          @change="applyFilters"
        >
          <el-option :label="ui('last7')" value="7" />
          <el-option :label="ui('last30')" value="30" />
          <el-option :label="ui('custom')" value="custom" />
        </el-select>

        <el-date-picker
          v-if="filters.range === 'custom'"
          v-model="filters.from"
          type="date"
          value-format="YYYY-MM-DD"
          :placeholder="ui('timeRange')"
          data-field="record-from"
          @change="applyFilters"
        />
        <el-date-picker
          v-if="filters.range === 'custom'"
          v-model="filters.to"
          type="date"
          value-format="YYYY-MM-DD"
          :placeholder="ui('timeRange')"
          data-field="record-to"
          @change="applyFilters"
        />

        <el-input
          v-if="isAdmin"
          v-model="filters.q"
          :placeholder="ui('searchOwner')"
          clearable
          style="width: 200px"
          data-field="record-owner-search"
          @keyup.enter="applyFilters"
          @clear="applyFilters"
        />
        <el-button v-if="isAdmin" data-action="record-owner-search" @click="applyFilters">
          {{ ui('search') }}
        </el-button>

        <div class="toolbar-spacer"></div>
        <el-button link data-action="record-reset" @click="resetFilters">{{ ui('reset') }}</el-button>
        <el-button data-action="record-refresh" @click="load">{{ ui('refresh') }}</el-button>
      </div>

      <el-table
        v-loading="loading"
        :data="items"
        border
        row-key="id"
        data-region="record-table"
      >
        <el-table-column :label="ui('time')" min-width="160">
          <template #default="{ row }">
            <span data-field="submitted-at">{{ formatDateTime(row.submittedAt) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="isAdmin" :label="ui('owner')" min-width="140">
          <template #default="{ row }">
            <el-button link type="primary" data-field="owner-username" @click="filterByOwner(row)">
              {{ row.ownerUsername || ui('dash') }}
            </el-button>
          </template>
        </el-table-column>
        <el-table-column :label="ui('type')" min-width="130">
          <template #default="{ row }">
            <span data-field="record-type">{{ recordTypeLabel(row.mode, row.total) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('filterStatus')" width="120">
          <template #default="{ row }">
            <el-tag size="small" disable-transitions :type="row.status === 'succeeded' ? 'success' : row.status === 'failed' ? 'danger' : 'info'">
              {{ taskStatusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="ui('imageCount')" width="90" align="right">
          <template #default="{ row }">{{ formatCount(row.total) }}</template>
        </el-table-column>
        <el-table-column :label="ui('successFail')" width="120" align="center">
          <template #default="{ row }">
            {{ formatCount(row.succeeded) }} / {{ formatCount(row.failed) }}
          </template>
        </el-table-column>
        <el-table-column :label="ui('thumbnail')" width="110" align="center">
          <template #default="{ row }">
            <img
              v-if="row.thumbnailUrl"
              :src="row.thumbnailUrl"
              class="thumb"
              alt=""
              :aria-label="ui('thumbnail')"
            />
            <span v-else class="thumb placeholder">{{ ui('noThumb') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('actions')" width="100" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" data-action="view-record" @click="openDetail(row)">
              {{ ui('view') }}
            </el-button>
          </template>
        </el-table-column>

        <template #empty>
          <div class="empty-block" data-state="empty">
            <div>{{ render('TXT-RECORD-001') }}</div>
            <div v-if="loadFailed" class="text-weak">{{ render('TXT-ERR-SYS-003') }}</div>
            <el-button
              v-if="loadFailed"
              link
              type="primary"
              data-action="retry-records"
              @click="load"
            >
              {{ ui('retry') }}
            </el-button>
            <el-button
              v-else
              link
              type="primary"
              data-action="goto-workbench"
              @click="router.push('/workbench')"
            >
              {{ ui('goWorkbench') }}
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

    <RecordDetail
      v-model:visible="drawerVisible"
      :record="detail"
      :admin="isAdmin"
      :loading="drawerLoading"
      :failed="drawerFailed"
      @reuse="onReuse"
      @retry="lastDetailRow && openDetail(lastDetailRow)"
    />
  </div>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.thumb {
  width: 48px;
  height: 48px;
  object-fit: cover;
  border-radius: 4px;
  background: #f2f3f5;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: var(--app-text-weak);
}

.thumb.placeholder {
  width: auto;
  padding: 0 6px;
  font-size: 12px;
}

.admin-notice {
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #fdf6ec;
  color: #b88230;
  font-size: 13px;
}

.drawer-section {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 600;
}

.drawer-section:first-child {
  margin-top: 0;
}

.prompt-block {
  margin: 0;
  padding: 12px;
  background: #f7f8fa;
  border-radius: 6px;
  font-size: 13px;
  white-space: pre-wrap;
  word-break: break-word;
}

.step-list {
  margin: 0;
  padding-left: 20px;
  font-size: 13px;
}

.image-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.image-cell {
  margin: 0;
  border: 1px solid var(--app-border);
  border-radius: 6px;
  overflow: hidden;
}

.result-img {
  width: 100%;
  aspect-ratio: 3 / 4;
  object-fit: cover;
  display: block;
}

.result-placeholder {
  aspect-ratio: 3 / 4;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f2f3f5;
  color: var(--app-text-weak);
  font-size: 12px;
}

.image-caption {
  padding: 6px 8px;
  font-size: 12px;
  color: var(--app-text-weak);
}

.form-error {
  color: var(--app-danger, #f56c6c);
  font-size: 13px;
}
</style>
