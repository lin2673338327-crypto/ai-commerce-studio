<script setup>
/**
 * 记录详情抽屉（FR-TASK-011/012/013，06 §3.3）。
 * 三块：商品信息快照（只读）/ 提示词「原始 vs 优化后」两栏 / 图片网格。
 * 管理员视角：顶部 TXT-ADMIN-001，**无重试按钮**；本人可重试失败图。
 * 无删除入口（FR-TASK-015）。
 */
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { render, taskStatusLabel, ui } from '../texts'
import LightBox from '../components/LightBox.vue'

const props = defineProps({
  visible: { type: Boolean, default: false },
  record: { type: Object, default: null },
  /** admin 模式：结构同 /tasks/{id}，但无重试 */
  admin: { type: Boolean, default: false },
  loading: { type: Boolean, default: false },
  failed: { type: Boolean, default: false },
})
const emit = defineEmits(['update:visible', 'reuse', 'retry'])

const retryingId = ref(null)
const imageErrors = ref([])

const open = computed({
  get: () => props.visible,
  set: (v) => emit('update:visible', v),
})

const detail = computed(() => props.record || null)

const counts = computed(() => {
  const d = detail.value || {}
  if (d.counts) return d.counts
  const succeeded = Number(d.succeeded) || 0
  const failed = Number(d.failed) || 0
  const total = Number(d.total) || succeeded + failed
  return { total, succeeded, failed }
})

const product = computed(() => (detail.value && detail.value.product) || {})

const productRows = computed(() => {
  const p = product.value
  const rows = [
    { key: 'category', label: ui('productCategory'), value: p.category },
    { key: 'subject', label: ui('productSubject'), value: p.subject },
    { key: 'colors', label: ui('productColors'), value: (p.colors || []).join('、') },
    { key: 'material', label: ui('productMaterial'), value: p.material },
    { key: 'parts', label: ui('productParts'), value: (p.parts || []).join('、') },
    { key: 'sellingPoints', label: ui('productSellingPoints'), value: (p.sellingPoints || []).join('、') },
    { key: 'targetUser', label: ui('productTargetUser'), value: p.targetUser },
  ]
  return rows.filter((r) => String(r.value || '').trim() !== '')
})

const hasPromptCompare = computed(() => {
  const d = detail.value || {}
  return !!(d.promptBefore || d.promptAfter)
})

const steps = computed(() => (detail.value && Array.isArray(detail.value.steps) ? detail.value.steps : []))
const images = computed(() => (detail.value && Array.isArray(detail.value.images) ? detail.value.images : []))

/* ── 灯箱（与工作台一致，BUG-006） ─────────────────────────── */
const lightboxVisible = ref(false)
const lightboxImageId = ref('')

/** 详情接口字段名是 url，灯箱读 thumbUrl —— 这里兜底映射 */
const succeededImages = computed(() =>
  images.value
    .filter((img) => img.status === 'succeeded')
    .map((img) => ({
      imageId: img.imageId,
      position: img.position,
      stepName: img.stepName,
      elapsedMs: img.elapsedMs,
      thumbUrl: img.url || img.thumbUrl,
    }))
    .filter((img) => !!img.thumbUrl),
)

function openLightbox(img) {
  if (imageErrors.value.includes(img.imageId)) return
  // 不传 position：灯箱按其 watch 会优先按 position 定位，翻页时会把索引拉回原图，
  // 这里只按 imageId 定位，翻页后改 imageId 即可保持当前位置。
  lightboxImageId.value = img.imageId || ''
  lightboxVisible.value = true
}

function canRetryImage(img) {
  if (props.admin) return false
  if (detail.value && detail.value.canRetry === false) return false
  return img.status === 'failed' || img.status === 'persist_failed'
}

function retryTypeOf(img) {
  if (img.retryType) return img.retryType
  return img.status === 'persist_failed' ? 'persist' : 'regenerate'
}

async function retryImage(img) {
  if (retryTypeOf(img) === 'regenerate' && !window.confirm(ui('confirmRegenerate'))) return
  const taskId = detail.value.taskId || detail.value.id
  retryingId.value = img.imageId
  try {
    await api.post(`/tasks/${taskId}/images/${img.imageId}/retry`, {
      type: retryTypeOf(img),
    })
    if (props.admin) ElMessage.error(render('TXT-ERR-403'))
  } catch (error) {
    if (error && error.textId) ElMessage.error(error.readable)
  } finally {
    retryingId.value = null
  }
}

function markFailedImage(imageId) {
  if (!imageErrors.value.includes(imageId)) imageErrors.value = [...imageErrors.value, imageId]
}

async function reuse() {
  const id = detail.value.taskId || detail.value.id
  try {
    const data = await api.post(`/records/${id}/reuse`, null)
    emit('reuse', data)
    ElMessage.success(ui('detailReuseDone'))
  } catch (error) {
    if (error && error.textId) ElMessage.error(error.readable)
  }
}
</script>

<template>
  <el-drawer v-model="open" :title="ui('detailTitle')" size="720px" data-region="record-detail">
    <div v-if="admin" class="admin-notice" data-region="admin-notice">
      {{ render('TXT-ADMIN-001') }}
    </div>

    <div v-if="loading" class="text-weak">{{ ui('loading') }}</div>
    <div v-else-if="failed" class="detail-error" role="alert" data-state="error">
      {{ render('TXT-ERR-SYS-003') }}
      <el-button link type="primary" data-action="retry-detail" @click="emit('retry')">
        {{ ui('retry') }}
      </el-button>
    </div>
    <div v-else-if="detail">
      <h4 class="drawer-section">{{ ui('detailBasic') }}</h4>
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="ui('time')">{{ detail.submittedAt ? detail.submittedAt.replace('T', ' ').slice(0, 16) : ui('dash') }}</el-descriptions-item>
        <el-descriptions-item :label="ui('filterStatus')">{{ taskStatusLabel(detail.status) }}</el-descriptions-item>
        <el-descriptions-item :label="ui('successFail')">
          {{ counts.succeeded }} / {{ counts.failed }}
        </el-descriptions-item>
        <el-descriptions-item :label="ui('paramSize')">{{ detail.sizeTier || ui('dash') }}</el-descriptions-item>
        <el-descriptions-item :label="ui('paramAspect')">{{ detail.aspect || ui('dash') }}</el-descriptions-item>
        <el-descriptions-item :label="ui('paramFormat')">{{ detail.outputFormat || ui('dash') }}</el-descriptions-item>
      </el-descriptions>

      <h4 class="drawer-section">{{ ui('detailProduct') }}</h4>
      <el-descriptions v-if="productRows.length" :column="1" border size="small">
        <el-descriptions-item v-for="row in productRows" :key="row.key" :label="row.label">
          {{ row.value }}
        </el-descriptions-item>
      </el-descriptions>
      <p v-else class="text-weak">{{ ui('detailNoPrompt') }}</p>

      <!-- 提示词：原始 vs 优化后（两栏对比，FR-TASK-012） -->
      <h4 class="drawer-section">{{ ui('detailPrompt') }}</h4>
      <div v-if="hasPromptCompare" class="prompt-compare" data-region="prompt-compare">
        <div class="prompt-col">
          <div class="prompt-col-head">{{ ui('detailPromptBefore') }}</div>
          <pre class="prompt-text">{{ detail.promptBefore || ui('dash') }}</pre>
        </div>
        <div class="prompt-col">
          <div class="prompt-col-head">{{ ui('detailPromptAfter') }}</div>
          <pre class="prompt-text">{{ detail.promptAfter || ui('dash') }}</pre>
        </div>
      </div>
      <div v-else-if="steps.length" class="step-prompts">
        <div v-for="step in steps" :key="step.position || step.stepCode" class="step-prompt">
          <div class="step-prompt-head">
            <span>{{ step.stepName || step.title }}</span>
            <el-tag v-if="step.trimmed" size="small" type="warning" disable-transitions>
              {{ ui('detailTagTrimmed') }}
            </el-tag>
          </div>
          <pre class="prompt-text">{{ step.prompt }}</pre>
        </div>
      </div>
      <p v-else class="text-weak">{{ ui('detailNoPrompt') }}</p>

      <!-- 图片网格：失败显示原因与（本人的）重试按钮 -->
      <h4 class="drawer-section">{{ ui('detailImages') }}</h4>
      <div v-if="images.length" class="image-grid" data-region="detail-images">
        <figure
          v-for="img in images"
          :key="img.imageId"
          class="image-cell"
          :data-image-id="img.imageId"
          :data-status="img.status"
        >
          <img
            v-if="img.status === 'succeeded' && !imageErrors.includes(img.imageId)"
            :src="img.url"
            alt=""
            class="result-img"
            @error="markFailedImage(img.imageId)"
            @click="openLightbox(img)"
          />
          <div v-else class="result-placeholder">
            <span>{{ img.status === 'succeeded' ? ui('uploadImageFailed') : taskStatusLabel(img.status) }}</span>
          </div>
          <figcaption class="image-caption">
            <div class="caption-title">{{ img.stepName || ui('dash') }}</div>
            <div v-if="img.status !== 'succeeded'" class="caption-reason">
              {{ img.status === 'persist_failed' && retryTypeOf(img) !== 'persist' ? ui('savedExpired') : img.errorTextId ? render(img.errorTextId) : taskStatusLabel(img.status) }}
            </div>
            <el-button
              v-if="canRetryImage(img)"
              link
              type="primary"
              size="small"
              :loading="retryingId === img.imageId"
              :disabled="!!retryingId"
              data-action="detail-retry"
              @click="retryImage(img)"
            >
              {{ retryTypeOf(img) === 'persist' ? ui('retryPersist') : ui('regeneratePaid') }}
            </el-button>
          </figcaption>
        </figure>
      </div>
      <p v-else class="text-weak">{{ ui('detailNoImages') }}</p>
    </div>

    <template #footer>
      <el-button data-action="detail-close" @click="open = false">{{ ui('cancel') }}</el-button>
      <el-button
        v-if="detail && !admin"
        type="primary"
        data-action="reuse-record"
        @click="reuse"
      >
        {{ ui('detailReuse') }}
      </el-button>
    </template>
  </el-drawer>

  <LightBox
    v-model:visible="lightboxVisible"
    :images="succeededImages"
    :image-id="lightboxImageId"
    :total="images.length"
    @change="(id) => (lightboxImageId = id)"
  />
</template>

<style scoped>
.admin-notice {
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #fdf6ec;
  color: #b88230;
  font-size: 13px;
}

.detail-error {
  color: #f56c6c;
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

.prompt-compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.prompt-col-head {
  font-size: 12px;
  color: var(--app-text-weak);
  margin-bottom: 4px;
}

.prompt-text {
  margin: 0;
  padding: 10px;
  background: #f7f8fa;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 220px;
  overflow: auto;
}

.step-prompt + .step-prompt {
  margin-top: 8px;
}

.step-prompt-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--app-text-weak);
  margin-bottom: 4px;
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
  background: #fff;
}

.result-img {
  width: 100%;
  aspect-ratio: 3 / 4;
  object-fit: cover;
  display: block;
  cursor: zoom-in;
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
}

.caption-title {
  color: var(--app-text);
}

.caption-reason {
  margin-top: 2px;
  color: #f56c6c;
}
</style>
