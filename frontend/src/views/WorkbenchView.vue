<script setup>
/**
 * 工作台三步向导（SPEC-03 §4 / 06 §2）。
 * 1 放商品图 → 2 确认卖点 → 3 生成。所有后端错误统一经 texts.js 渲染，
 * 接口未就绪时显示空态/错误文案，**不写任何假数据**。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { api, newIdempotencyKey } from '../api'
import { useWorkbenchStore } from '../store'
import {
  ASPECTS,
  OUTPUT_FORMATS,
  PROMPT_USAGE_MAIN,
  SIZE_TIERS,
  STEP_ORDER,
  render,
  ui,
} from '../texts'
import UploadZone from '../components/UploadZone.vue'
import ProductForm from '../components/ProductForm.vue'
import ImportTextDialog from '../components/ImportTextDialog.vue'
import StepCards from '../components/StepCards.vue'
import ProgressGrid from '../components/ProgressGrid.vue'
import LightBox from '../components/LightBox.vue'

const wb = useWorkbenchStore()
const route = useRoute()
const router = useRouter()

const uploadZoneRef = ref(null)
const productFormRef = ref(null)
const stepCardsRef = ref(null)
const progressGridRef = ref(null)
const importVisible = ref(false)
const bootstrapFailed = ref(false)
const bootstrapping = ref(false)
const extractBanner = ref('') // TXT-EXTRACT-003 / TXT-EXTRACT-002
const lightboxVisible = ref(false)
const lightboxImageId = ref('')
const lightboxPosition = ref(0)
const rerunning = ref(false)

/* ── 初始化：草稿 + 断线续查（FR-TASK-005） ───────────────── */
async function bootstrap({ refill = false } = {}) {
  bootstrapping.value = true
  bootstrapFailed.value = false
  try {
    const data = await wb.loadProfile()
    if (data && data.references) wb.setUploads(data.references, data.planInputs)
    if (refill) {
      // 以此为基础再生成：回到第 1 步，草稿已由后端写入，卡片需重新策划
      wb.stopPolling()
      wb.taskId = null
      wb.taskStatus = null
      wb.progress = null
      wb.previousTask = null
      wb.cards = []
      wb.current = 1
    }
  } catch {
    bootstrapFailed.value = true
  } finally {
    bootstrapping.value = false
  }

  try {
    const data = await api.get('/records', {
      params: { status: 'queued,running', pageSize: 1 },
    })
    const items = Array.isArray(data && data.items) ? data.items : []
    if (items.length) {
      // 有进行中任务：回到第 3 步并恢复轮询
      wb.startTask(items[0].id, items[0].status, null)
      wb.current = 3
      wb.startPolling(onProgress)
    }
  } catch {
    // 后端未就绪：停在第 1 步，不填假数据
  }
}

function onProgress() {
  // 终态时把卡片数量补进进度（外壳状态条由 AppShell 自行刷新）
}

/* ── 上传 ─────────────────────────────────────────────────── */
const uploadsModel = computed({
  get: () => wb.uploads,
  set: (v) => {
    wb.uploads = v
  },
})

async function onAccepted(accepted) {
  wb.addAccepted(accepted)
  const screenshot = accepted.find((a) => a.isScreenshot)
  if (screenshot) {
    wb.screenshotNotice = true
    await nextTick()
    uploadZoneRef.value && uploadZoneRef.value.focus()
    return
  }
  // 首张纯商品图 → 自动抽取（FR-INFO-010）
  const first = accepted.find((a) => !a.isScreenshot)
  if (first && wb.extractState === 'idle') await extract(first.id)
}

async function extract(imageId, force = false) {
  wb.extractState = 'loading'
  extractBanner.value = render('TXT-EXTRACT-001')
  try {
    const data = await api.post(`/uploads/${imageId}/extract`, force ? { force: true } : {})
    if (data.profileId) wb.profileId = data.profileId
    // 字段值写入 + 来源标记为「自动」（FR-INFO-016）
    wb.applyExtractFields(data.fields)
    wb.extractMessageIds = Array.isArray(data.messages) ? data.messages : []
    wb.extractState = data.confidence === 'low' ? 'low' : 'done'
    extractBanner.value = render('TXT-EXTRACT-002')
    setTimeout(() => {
      if (extractBanner.value === render('TXT-EXTRACT-002')) extractBanner.value = ''
    }, 3000)
    if (data.isScreenshot) {
      wb.screenshotNotice = true
      await nextTick()
      uploadZoneRef.value && uploadZoneRef.value.focus()
    }
  } catch (error) {
    wb.extractState = 'failed'
    extractBanner.value = render('TXT-EXTRACT-003')
    if (error && error.textId && error.textId !== 'TXT-ERR-SYS-003') {
      ElMessage.error(error.readable)
    }
  }
}

function onRemoved(id) {
  wb.removeUpload(id)
}

function onReordered() {
  wb.reindexUploads()
}

/* ── 文本导入 ─────────────────────────────────────────────── */
async function onImportApply(payload) {
  // 只提交勾选字段；未勾选的键根本不出现在请求体中（AC-INFO-21）
  if (!Object.keys(payload).length) return
  try {
    await wb.patchProfile(payload)
    Object.keys(payload).forEach((k) => {
      wb.profile.fieldSources = { ...wb.profile.fieldSources, [k]: 'text' }
    })
  } catch {
    // api.js 已提示；表单不变
  }
}

/* ── 第 1 步 → 第 2 步 ───────────────────────────────────── */
async function nextStep() {
  const ok = productFormRef.value ? productFormRef.value.validate() : false
  if (!ok) return
  if (!wb.uploads.length) {
    ElMessage.error(render('TXT-ERR-GEN-001'))
    return
  }
  try {
    await wb.patchProfile({})
  } catch {
    // 草稿已经拉过，PATCH 失败不阻塞进入第 2 步
  }
  if (!wb.cards.length) await loadPlan()
  else wb.current = 2
}

async function loadPlan() {
  wb.planLoading = true
  try {
    const data = await api.post('/plan', { profileId: wb.profileId })
    wb.setCards(data && data.steps ? data.steps : [], data && data.fallback)
    wb.current = 2
  } catch (error) {
    // 策划失败：给出兜底 5 卡（图名固定，标题/意图留空由用户填），不白屏
    wb.fallbackCards()
    wb.current = 2
    if (error && error.textId) ElMessage.error(error.readable)
  } finally {
    wb.planLoading = false
  }
}

async function regeneratePlan() {
  try {
    await ElMessageBox.confirm(render('TXT-GEN-003'), ui('regenPlanTitle'), {
      confirmButtonText: ui('confirm'),
      cancelButtonText: ui('cancel'),
      type: 'warning',
    })
  } catch {
    return
  }
  await loadPlan()
}

/* ── 第 2 步 → 第 3 步（提交） ───────────────────────────── */
const canSubmit = computed(() => {
  if (wb.mode === 'single') return wb.singlePrompt.trim().length > 0
  return wb.cards.length > 0 && wb.cards.length <= 5
})

function buildTaskBody() {
  const base = {
    mode: wb.mode,
    sizeTier: wb.sizeTier,
    aspect: wb.aspect,
    outputFormat: wb.outputFormat,
  }
  if (wb.profileId) base.profileId = wb.profileId
  const refIds = wb.uploads.map((u) => u.id)
  base.referenceImageIds = refIds
  if (wb.mode === 'single') {
    base.promptText = wb.singlePrompt
    if (wb.optimizedPromptId) base.optimizedPromptId = wb.optimizedPromptId
  } else {
    base.cards = wb.cards.map((c) => ({
      stepCode: c.stepCode,
      title: c.title,
      intent: c.intent,
    }))
  }
  return base
}

async function startGenerate() {
  // 防抖：请求在途时直接忽略后续点击（按钮同时 disabled，双保险）
  if (wb.submitting) return
  if (wb.mode === 'set') {
    const ok = stepCardsRef.value ? stepCardsRef.value.validate() : false
    if (!ok) return
  }
  if (!wb.uploads.length) {
    ElMessage.error(render('TXT-ERR-GEN-001'))
    return
  }
  if (!canSubmit.value) return

  // 网络失败重试时复用同一个键（C-API-06）
  if (!wb.idemKey) wb.idemKey = newIdempotencyKey()
  wb.submitting = true
  try {
    const data = await api.post('/tasks', buildTaskBody(), {
      headers: { 'Idempotency-Key': wb.idemKey },
    })
    wb.idemKey = ''
    wb.startTask(data.taskId, data.status, null)
    wb.current = 3
    wb.startPolling(onProgress)
  } catch (error) {
    // 400/422 说明请求本身有问题，换键重试；网络/5xx 保留原键
    if (error && [400, 409, 422].includes(error.status)) wb.idemKey = ''
    if (error && error.textId) ElMessage.error(error.readable)
  } finally {
    wb.submitting = false
  }
}

/* ── 提示词优化四动作 ───────────────────────────────────── */
async function optimizePrompt() {
  const text = wb.singlePrompt.trim()
  if (!text || wb.optimizing) return
  wb.optimizing = true
  const before = wb.singlePrompt
  try {
    const data = await api.post('/prompts/optimize', {
      text: before,
      usage: PROMPT_USAGE_MAIN,
      aspect: wb.aspect,
      taskId: wb.taskId || null,
    })
    wb.promptPrev = before // 采用：原文暂存，可恢复
    wb.singlePrompt = data.text || wb.singlePrompt
    wb.optimizedPromptId = data.optimizationId || null
    ElMessage.success(render('TXT-PROMPT-003'))
  } catch (error) {
    // 失败绝不清空原文（FR-PROMPT-004）
    wb.singlePrompt = before
    if (error && error.textId) ElMessage.error(error.readable)
  } finally {
    wb.optimizing = false
  }
}

function restorePrompt() {
  if (!wb.promptPrev) return
  wb.singlePrompt = wb.promptPrev
  wb.promptPrev = ''
  wb.optimizedPromptId = null
}

/* ── 第 3 步：单张重试 / 取消 / 再来一套 ─────────────────── */
async function retryImage({ imageId, type }) {
  if (wb.retryingImageId) return
  wb.retryingImageId = imageId
  try {
    await api.post(`/tasks/${wb.taskId}/images/${imageId}/retry`, { type }, {
      silentAuth: true,
    })
    // 202 后无条件重启轮询（C-API-03）
    wb.startPolling(onProgress)
  } catch (error) {
    if (error && error.status === 409) ElMessage.error(render('TXT-ERR-GEN-010'))
    else if (error && error.textId) ElMessage.error(error.readable)
    // 校准按钮语义：立刻拉一次进度
    wb.startPolling(onProgress)
  } finally {
    wb.retryingImageId = null
  }
}

let cancelling = false
async function cancelTask() {
  if (cancelling) return
  cancelling = true
  try {
    await api.post(`/tasks/${wb.taskId}/cancel`, null, { silentAuth: true })
    wb.startPolling(onProgress)
  } catch (error) {
    if (error && (error.status === 409 || error.textId === 'TXT-ERR-GEN-010')) {
      ElMessage.error(render('TXT-GEN-015'))
    } else if (error && error.textId) {
      ElMessage.error(error.readable)
    }
  } finally {
    cancelling = false
  }
}

const canCancel = computed(() => wb.taskStatus === 'queued')

async function rerun() {
  // 防抖：再来一套同样是一次写操作，防止连点重复建任务
  if (!wb.taskId || rerunning.value) return
  rerunning.value = true
  const previous = {
    taskId: wb.taskId,
    status: wb.taskStatus,
    progress: wb.progress,
  }
  const key = newIdempotencyKey()
  try {
    const data = await api.post(`/tasks/${wb.taskId}/rerun`, null, {
      headers: { 'Idempotency-Key': key },
    })
    wb.stopPolling()
    wb.startTask(data.taskId, data.status, previous)
    wb.startPolling(onProgress)
  } catch (error) {
    if (error && error.textId) ElMessage.error(error.readable)
  } finally {
    rerunning.value = false
  }
}

function backToStep2() {
  wb.current = 2
}

/* ── 灯箱 ─────────────────────────────────────────────────── */
const succeededImages = computed(() => wb.succeededImages)

/** 点击的可能是当前任务图，也可能是「再来一套」之前保留的旧任务图 */
function openLightbox(img) {
  const target = typeof img === 'string' ? { imageId: img } : img || {}
  lightboxImageId.value = target.imageId || ''
  lightboxPosition.value = Number(target.position) || 0
  lightboxVisible.value = true
}

/* ── 进度相关派生 ─────────────────────────────────────────── */
const finishTextId = computed(() => (wb.allDone ? wb.finishTextId : ''))
const finishVars = computed(() => ({ n: succeededImages.value.length }))

const isTaskView = computed(() => wb.current === 3 && !!wb.taskId)

/* ── 离页提示（FR-GEN-025） ─────────────────────────────── */
function warnLeave(event) {
  if (!wb.polling) return
  event.preventDefault()
  event.returnValue = ui('leaveConfirm')
}

watch(
  () => route.query.reuse,
  (v) => {
    if (v) bootstrap({ refill: true })
  },
)

onMounted(() => {
  bootstrap({ refill: !!route.query.reuse })
  window.addEventListener('beforeunload', warnLeave)
})

onBeforeUnmount(() => {
  wb.stopPolling()
  window.removeEventListener('beforeunload', warnLeave)
  if (router.currentRoute.value.name !== 'workbench') {
    // 离页保留状态，回来还能看到（FR-TASK-005）
  }
})
</script>

<template>
  <div class="workbench" data-region="workbench">
    <el-steps :active="wb.current - 1" align-center finish-status="success" class="wb-steps">
      <el-step :title="`1 ${ui('step1')}`" />
      <el-step :title="`2 ${ui('step2')}`" />
      <el-step :title="`3 ${ui('step3')}`" />
    </el-steps>

    <div v-if="bootstrapFailed" class="wb-banner is-error" data-region="bootstrap-error">
      {{ render('TXT-ERR-SYS-003') }}
      <el-button link type="primary" @click="bootstrap">{{ ui('retry') }}</el-button>
    </div>

    <!-- ═══ 第 1 步 ═══ -->
    <template v-if="wb.current === 1">
      <div v-if="wb.screenshotNotice" class="wb-banner is-warning" data-region="screenshot-notice">
        {{ render('TXT-UPLOAD-011') }}
      </div>
      <div v-if="extractBanner" class="wb-banner" :class="wb.extractState === 'failed' ? 'is-warning' : 'is-info'" data-region="extract-banner">
        <span>{{ extractBanner }}</span>
        <el-button
          v-if="wb.extractState === 'failed' && wb.uploads.length"
          link
          type="primary"
          @click="extract(wb.uploads[0].id, true)"
        >
          {{ ui('retry') }}
        </el-button>
      </div>

      <div class="step1-layout">
        <div class="step1-left">
          <UploadZone
            ref="uploadZoneRef"
            v-model="uploadsModel"
            :plan-inputs="wb.planInputs"
            :profile-id="wb.profileId"
            @accepted="onAccepted"
            @removed="onRemoved"
            @reordered="onReordered"
          />
        </div>
        <ProductForm
          ref="productFormRef"
          v-model="wb.profile"
          :loading="wb.extractState === 'loading'"
          :message-ids="wb.extractMessageIds"
          @import-text="importVisible = true"
          @re-extract="wb.uploads.length && extract(wb.uploads[0].id, true)"
        />
      </div>

      <div class="step-actions">
        <el-button
          type="primary"
          :loading="wb.planLoading"
          data-action="next-step"
          @click="nextStep"
        >
          {{ ui('stepNext') }}
        </el-button>
      </div>
    </template>

    <!-- ═══ 第 2 步 ═══ -->
    <template v-else-if="wb.current === 2">
      <div class="mode-switch">
        <el-radio-group v-model="wb.mode" data-field="mode">
          <el-radio-button value="set">{{ ui('modeSet') }}</el-radio-button>
          <el-radio-button value="single">{{ ui('modeSingle') }}</el-radio-button>
        </el-radio-group>
      </div>

      <section v-if="wb.mode === 'set'" class="page-card">
        <StepCards
          ref="stepCardsRef"
          v-model:cards="wb.cards"
          @remove="wb.removeCard"
          @move="({ from, to }) => wb.moveCard(from, to)"
          @regen="regeneratePlan"
        />
      </section>

      <section v-else class="page-card prompt-panel" data-region="single-prompt">
        <div class="prompt-label">{{ ui('promptLabel') }}</div>
        <el-input
          v-model="wb.singlePrompt"
          type="textarea"
          :rows="5"
          :maxlength="2000"
          :readonly="wb.optimizing"
          :placeholder="ui('promptPlaceholder')"
          data-field="single-prompt"
        />
        <div class="prompt-foot">
          <span class="char-count">{{ ui('promptChars', { n: wb.singlePrompt.length }) }}</span>
          <div class="prompt-actions">
            <el-button
              v-if="wb.promptPrev"
              link
              data-action="restore-prompt"
              @click="restorePrompt"
            >
              {{ ui('promptRestore') }}
            </el-button>
            <el-button
              type="primary"
              :loading="wb.optimizing"
              :disabled="!wb.singlePrompt.trim() || wb.optimizing"
              data-action="optimize-prompt"
              @click="optimizePrompt"
            >
              {{ wb.optimizing ? ui('promptOptimizing') : wb.promptPrev ? ui('promptAgain') : ui('promptOptimize') }}
            </el-button>
          </div>
        </div>
      </section>

      <section class="page-card params" data-region="params">
        <div class="param-row">
          <span class="param-label">{{ ui('paramSize') }}</span>
          <el-radio-group v-model="wb.sizeTier" size="small" data-field="size-tier">
            <el-radio-button v-for="s in SIZE_TIERS" :key="s" :value="s">{{ s }}</el-radio-button>
          </el-radio-group>

          <span class="param-label">{{ ui('paramAspect') }}</span>
          <el-radio-group v-model="wb.aspect" size="small" data-field="aspect">
            <el-radio-button v-for="a in ASPECTS" :key="a" :value="a">{{ a }}</el-radio-button>
          </el-radio-group>

          <span class="param-label">{{ ui('paramFormat') }}</span>
          <el-radio-group v-model="wb.outputFormat" size="small" data-field="output-format">
            <el-radio-button v-for="f in OUTPUT_FORMATS" :key="f" :value="f">{{ f }}</el-radio-button>
          </el-radio-group>
        </div>
        <div class="param-hint">{{ render('TXT-GEN-005') }}</div>
      </section>

      <div class="step-actions">
        <el-button data-action="prev-step" @click="wb.current = 1">{{ ui('stepPrev') }}</el-button>
        <el-button
          type="primary"
          :loading="wb.submitting"
          :disabled="wb.submitting"
          data-action="start-generate"
          @click="startGenerate"
        >
          {{ ui('startGenerate', { n: wb.cardCount }) }}
        </el-button>
      </div>
    </template>

    <!-- ═══ 第 3 步 ═══ -->
    <template v-else>
      <section class="page-card">
        <div class="task-head">
          <span class="task-title">{{ render('TXT-GEN-010') }}</span>
          <el-tooltip v-if="!canCancel" :content="render('TXT-GEN-015')" placement="top">
            <span>
              <el-button size="small" disabled data-action="cancel-task">
                {{ ui('cancelTask') }}
              </el-button>
            </span>
          </el-tooltip>
          <el-button
            v-else
            size="small"
            data-action="cancel-task"
            @click="cancelTask"
          >
            {{ ui('cancelTask') }}
          </el-button>
        </div>

        <div v-if="wb.previousTask" class="previous-task" data-region="previous-task">
          <div class="previous-head">
            <span>{{ render('TXT-GEN-010') }}</span>
          </div>
          <ProgressGrid
            :images="wb.previousTask.progress ? wb.previousTask.progress.images || [] : []"
            :can-retry="false"
            @open="openLightbox"
          />
        </div>

        <ProgressGrid
          v-if="wb.images.length"
          ref="progressGridRef"
          :images="wb.images"
          :retrying-image-id="wb.retryingImageId"
          :can-retry="true"
          @open="openLightbox"
          @retry="retryImage"
        />
        <div v-else class="empty-block" data-state="waiting">
          <el-skeleton :rows="4" animated />
        </div>

        <div v-if="finishTextId" class="finish-banner" data-region="finish-banner">
          <span>{{ render(finishTextId, finishVars) }}</span>
          <el-button
            v-if="progressGridRef && wb.hasFailed"
            link
            type="primary"
            data-action="retry-all"
            @click="progressGridRef.retryAll()"
          >
            {{ ui('retryAllFailed') }}
          </el-button>
        </div>

        <div class="task-actions">
          <el-button
            v-if="wb.allDone"
            :loading="rerunning"
            :disabled="rerunning"
            data-action="rerun"
            @click="rerun"
          >
            {{ ui('rerun') }}
          </el-button>
          <el-button
            v-if="wb.allDone"
            data-action="back-step2"
            @click="backToStep2"
          >
            {{ ui('backToStep2') }}
          </el-button>
        </div>
      </section>
    </template>

    <ImportTextDialog v-model="importVisible" @apply="onImportApply" @focus-upload="uploadZoneRef && uploadZoneRef.focus()" />

    <LightBox
      v-model:visible="lightboxVisible"
      :images="succeededImages"
      :image-id="lightboxImageId"
      :position="lightboxPosition"
      :total="wb.images.length"
      @change="(id) => (lightboxImageId = id)"
    />
  </div>
</template>

<style scoped>
.workbench {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.wb-steps {
  padding: 4px 0 8px;
}

.wb-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 6px;
  font-size: 13px;
}

.wb-banner.is-warning {
  background: #fdf6ec;
  color: #b88230;
}

.wb-banner.is-error {
  background: #fef0f0;
  color: #f56c6c;
}

.wb-banner.is-info {
  background: #f2f6ff;
  color: var(--app-primary);
}

.step1-layout {
  display: flex;
  gap: 16px;
  align-items: flex-start;
}

.step1-left {
  flex: 1 1 auto;
  min-width: 0;
}

.step-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}

.mode-switch {
  display: flex;
  justify-content: flex-start;
}

.param-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.param-label {
  font-size: 13px;
  color: var(--app-text-weak);
}

.param-hint {
  margin-top: 10px;
  font-size: 12px;
  color: var(--app-text-weak);
}

.prompt-panel .prompt-label {
  font-size: 13px;
  color: var(--app-text-weak);
  margin-bottom: 6px;
}

.prompt-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 8px;
}

.char-count {
  font-size: 12px;
  color: var(--app-text-weak);
}

.prompt-actions {
  display: flex;
  gap: 8px;
}

.task-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.task-title {
  font-weight: 600;
}

.finish-banner {
  margin-top: 16px;
  padding: 10px 14px;
  border-radius: 6px;
  background: #f0f9eb;
  color: #529b2e;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 13px;
}

.task-actions {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}

.previous-task {
  margin-bottom: 16px;
  padding: 12px;
  border: 1px dashed var(--app-border);
  border-radius: 8px;
}

.previous-head {
  font-size: 12px;
  color: var(--app-text-weak);
  margin-bottom: 8px;
}
</style>
