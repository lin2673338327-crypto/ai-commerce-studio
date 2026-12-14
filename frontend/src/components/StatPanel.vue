<script setup>
/**
 * 统计面板（SPEC-03 §6.3 / §7）：`/my-stats` 与 `/admin/stats` 共用。
 *  - 卡片：任务数 / 出图张数 / 成功率 / 平均耗时（+ admin 额外「活跃用户数」）
 *  - 趋势：ECharts 双折线（任务数 + 出图张数，两条线必须分开 FR-STAT-005）
 *  - 分布：成功 / 失败堆叠条；admin 额外「失败原因分布」（errorCode → textId → 中文）
 *  - 空态：卡片 0 / —，图表区 TXT-STAT-001 + TXT-STAT-002，不报错不白屏
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart, LineChart } from 'echarts/charts'
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from 'echarts/components'
import { api } from '../api'
import {
  formatCount,
  formatPercent,
  formatSeconds,
  lastDaysRange,
  render,
  ui,
} from '../texts'

use([CanvasRenderer, LineChart, BarChart, GridComponent, TooltipComponent, LegendComponent])

const props = defineProps({
  scope: {
    type: String,
    default: 'self', // self | admin
    validator: (v) => ['self', 'admin'].includes(v),
  },
})

const isAdmin = computed(() => props.scope === 'admin')

const filters = reactive({ granularity: 'day', range: 7 })
const data = ref(null)
const loading = ref(false)
const loadFailed = ref(false)

const GRANULARITY = [
  { value: 'day', key: 'day' },
  { value: 'week', key: 'week' },
  { value: 'month', key: 'month' },
]

async function load() {
  loading.value = true
  loadFailed.value = false
  const { from, to } = lastDaysRange(filters.range)
  try {
    const url = isAdmin.value ? '/admin/stats' : '/stats/me'
    data.value = await api.get(url, {
      params: { from, to, granularity: filters.granularity },
    })
  } catch (error) {
    data.value = null
    // 范围超限由后端裁定（400 E-API-002 + vars.maxDays）→ TXT-STAT-003；
    // 其余（含后端未就绪）走系统错误文案与空态，不白屏、不写假数据。
    if (error && error.vars && error.vars.maxDays) {
      ElMessage.error(render('TXT-STAT-003'))
    } else {
      loadFailed.value = true
    }
  } finally {
    loading.value = false
  }
}

/* ── 指标卡 ───────────────────────────────────────────────── */
const metrics = computed(() => data.value?.metrics || {})
const cards = computed(() => {
  const m = metrics.value
  const base = [
    { key: 'taskCount', label: ui('taskCountCard'), value: formatCount(m.taskCount) },
    { key: 'imageCount', label: ui('imageCountCard'), value: formatCount(m.imageCount) },
    { key: 'successRate', label: ui('successRateCard'), value: formatPercent(m.successRate) },
    { key: 'avgSeconds', label: ui('avgSecondsCard'), value: formatSeconds(m.avgSeconds) },
  ]
  if (isAdmin.value) {
    base.push({
      key: 'activeUsers',
      label: ui('activeUsersCard'),
      value: formatCount(m.activeUsers),
    })
  }
  return base
})

/* ── 趋势（双折线） ───────────────────────────────────────── */
const trend = computed(() => (Array.isArray(data.value?.trend) ? data.value.trend : []))
const hasTrend = computed(() => trend.value.length > 0)

const trendOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  legend: { data: [ui('trendSeriesTasks'), ui('trendSeriesImages')], top: 0 },
  grid: { left: 40, right: 20, top: 40, bottom: 30 },
  xAxis: { type: 'category', data: trend.value.map((t) => t.bucket) },
  yAxis: { type: 'value', minInterval: 1 },
  series: [
    {
      name: ui('trendSeriesTasks'),
      type: 'line',
      data: trend.value.map((t) => formatCount(t.taskCount)),
      smooth: false,
    },
    {
      name: ui('trendSeriesImages'),
      type: 'line',
      data: trend.value.map((t) => formatCount(t.imageCount)),
      smooth: false,
    },
  ],
}))

/* ── 成功 / 失败分布 ─────────────────────────────────────── */
const distributionOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  legend: { data: [ui('successCount'), ui('failCount')], top: 0 },
  grid: { left: 40, right: 20, top: 40, bottom: 30 },
  xAxis: { type: 'category', data: trend.value.map((t) => t.bucket) },
  yAxis: { type: 'value', minInterval: 1 },
  series: [
    {
      name: ui('successCount'),
      type: 'bar',
      stack: 'total',
      data: trend.value.map((t) => formatCount(t.successCount)),
    },
    {
      name: ui('failCount'),
      type: 'bar',
      stack: 'total',
      data: trend.value.map((t) => formatCount(t.failCount)),
    },
  ],
}))

/* ── 失败原因分布（仅 admin）：按 errorCode 升序、次数降序 ── */
const failures = computed(() => {
  const list = Array.isArray(data.value?.failures) ? data.value.failures : []
  return [...list].sort((a, b) => {
    const byCount = formatCount(b.count) - formatCount(a.count)
    if (byCount !== 0) return byCount
    return String(a.errorCode || '').localeCompare(String(b.errorCode || ''))
  })
})

/**
 * 失败原因中文：后端给 textId，前端渲染（C-FE-06）。
 * textId 缺失 / 未登记 → 兜底 TXT-ERR-SYS-003，绝不显示英文错误码原文。
 */
function failureReason(row) {
  if (!row || !row.textId) return render('TXT-ERR-SYS-003')
  try {
    return render(row.textId, row.vars || {})
  } catch {
    return render('TXT-ERR-SYS-003')
  }
}

watch(
  () => [filters.granularity, filters.range],
  () => load(),
)

onMounted(load)
</script>

<template>
  <div>
    <h2 class="page-title">
      {{ isAdmin ? ui('adminStatsTitle') : ui('myStatsTitle') }}
    </h2>

    <section class="page-card">
      <div class="toolbar">
        <span class="filter-label">{{ ui('granularity') }}</span>
        <el-radio-group v-model="filters.granularity" data-field="stats-granularity">
          <el-radio-button
            v-for="g in GRANULARITY"
            :key="g.value"
            :value="g.value"
          >
            {{ ui(g.key) }}
          </el-radio-button>
        </el-radio-group>

        <span class="filter-label">{{ ui('range') }}</span>
        <el-radio-group v-model="filters.range" data-field="stats-range">
          <el-radio-button :value="7">{{ ui('last7') }}</el-radio-button>
          <el-radio-button :value="30">{{ ui('last30') }}</el-radio-button>
        </el-radio-group>

        <div class="toolbar-spacer"></div>
        <el-button data-action="stats-refresh" @click="load">{{ ui('refresh') }}</el-button>
      </div>

      <div v-if="loadFailed" class="form-error" role="alert" data-region="stats-error">
        {{ render('TXT-ERR-SYS-003') }}
        <el-button link type="primary" data-action="retry-stats" @click="load">
          {{ ui('retry') }}
        </el-button>
      </div>

      <!-- 指标卡：加载中显示骨架；无数据时显示 0 / — -->
      <div v-if="loading && !data" class="stat-grid" :class="{ 'is-4': !isAdmin }" data-state="loading">
        <div v-for="n in (isAdmin ? 5 : 4)" :key="n" class="stat-card">
          <el-skeleton :rows="2" animated />
        </div>
      </div>
      <div v-else class="stat-grid" :class="{ 'is-4': !isAdmin }" data-region="stat-cards">
        <div v-for="card in cards" :key="card.key" class="stat-card" :data-card="card.key">
          <div class="label">{{ card.label }}</div>
          <div class="value">{{ card.value }}</div>
        </div>
      </div>
    </section>

    <section class="page-card" data-region="stat-trend">
      <h3 class="section-title">{{ ui('trend') }}</h3>
      <el-skeleton v-if="loading && !data" :rows="5" animated data-state="loading" />
      <VChart
        v-else-if="hasTrend"
        :option="trendOption"
        class="stat-chart"
        autoresize
      />
      <div v-else class="empty-block" data-state="empty">
        <div>{{ render('TXT-STAT-001') }}</div>
        <div class="text-weak">{{ render('TXT-STAT-002') }}</div>
        <div class="text-weak hint">{{ ui('statsChartEmptyHint') }}</div>
      </div>
    </section>

    <section class="page-card" data-region="stat-distribution">
      <h3 class="section-title">{{ ui('successFailDistribution') }}</h3>
      <el-skeleton v-if="loading && !data" :rows="4" animated data-state="loading" />
      <VChart
        v-else-if="hasTrend"
        :option="distributionOption"
        class="stat-chart"
        autoresize
      />
      <div v-else class="empty-block" data-state="empty">{{ render('TXT-STAT-001') }}</div>
    </section>

    <!-- 失败原因分布：仅数据统计页 -->
    <section v-if="isAdmin" class="page-card" data-region="stat-failures">
      <h3 class="section-title">{{ ui('failureDistribution') }}</h3>
      <el-table :data="failures" border size="small" data-region="failure-table">
        <el-table-column :label="ui('failureReason')" min-width="280">
          <template #default="{ row }">
            <span data-field="failure-reason">{{ failureReason(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="ui('failureCount')" width="120" align="right">
          <template #default="{ row }">{{ formatCount(row.count) }}</template>
        </el-table-column>
        <template #empty>
          <div class="empty-block" data-state="empty">{{ render('TXT-STAT-001') }}</div>
        </template>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.filter-label {
  font-size: 13px;
  color: var(--app-text-weak);
}

.hint {
  margin-top: 8px;
}

.form-error {
  color: var(--app-danger, #f56c6c);
  font-size: 13px;
  margin-bottom: 12px;
}
</style>
