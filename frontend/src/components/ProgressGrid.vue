<script setup>
/**
 * 套图占位框（七态，FR-GEN-043/050/052，SPEC-03 §4.4）。
 * 位置固定、先完成先回填；`failed` 与 `persist_failed` 必须是两种不同视觉与按钮
 * （前者重试要重新画，花钱；后者只重新保存，不花钱）。
 */
import { computed, ref } from 'vue'
import { render, ui } from '../texts'

const props = defineProps({
  images: { type: Array, default: () => [] },
  retryingImageId: { type: [String, null], default: null },
  canRetry: { type: Boolean, default: true },
})
const emit = defineEmits(['open', 'retry', 'image-error'])

const failedLoads = ref([])

/** 位置固定：始终按 position 升序渲染，避免后端返回顺序变化导致占位框跳动 */
const orderedImages = computed(() =>
  [...props.images].sort((a, b) => (Number(a.position) || 0) - (Number(b.position) || 0)),
)

function label(index) {
  const symbols = ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩']
  return symbols[index] || String(index + 1)
}

function statusText(img) {
  switch (img.status) {
    case 'queued':
      return render('TXT-GEN-011')
    case 'generating':
      return render('TXT-GEN-012')
    case 'uploading':
      return render('TXT-GEN-013')
    case 'cancelled':
      return render('TXT-GEN-017')
    default:
      return ''
  }
}

function retryTypeOf(img) {
  if (img.retryType) return img.retryType
  if (img.status === 'failed') return 'regenerate'
  if (img.status === 'persist_failed') return 'persist'
  return null
}

function retryLabel(img) {
  return retryTypeOf(img) === 'persist' ? ui('retryPersist') : ui('retryThis')
}

function isBusy(img) {
  return props.retryingImageId === img.imageId
}

function onRetry(img) {
  const type = retryTypeOf(img)
  if (!type || (type === 'regenerate' && !window.confirm(ui('confirmRegenerate')))) return
  emit('retry', { imageId: img.imageId, type })
}

function markFailedLoad(imageId) {
  if (!failedLoads.value.includes(imageId)) failedLoads.value = [...failedLoads.value, imageId]
}

const hasRetryable = computed(() =>
  props.images.some((i) => i.status === 'failed' || i.status === 'persist_failed'),
)

function retryAll() {
  if (props.images.some(i => retryTypeOf(i) === 'regenerate') && !window.confirm(ui('confirmRegenerate'))) return
  props.images
    .filter((i) => i.status === 'failed' || i.status === 'persist_failed')
    .forEach((i) => emit('retry', { imageId: i.imageId, type: retryTypeOf(i) }))
}

defineExpose({ hasRetryable, retryAll })
</script>

<template>
  <div class="progress-grid" :class="{ 'is-single': images.length === 1 }" data-region="progress-grid">
    <div
      v-for="(img, index) in orderedImages"
      :key="img.imageId"
      class="slot"
      :class="`is-${img.status}`"
      :data-image-id="img.imageId"
      :data-status="img.status"
    >
      <div class="slot-head">
        <span class="slot-index">{{ label(index) }}</span>
        <span class="slot-name">{{ img.stepName || img.title || ui('dash') }}</span>
      </div>

      <!-- 成功：实图 + 耗时，hover 显示「查看大图」 -->
      <div v-if="img.status === 'succeeded'" class="slot-body is-image">
        <img
          v-if="!failedLoads.includes(img.imageId)"
          :src="img.thumbUrl"
          class="slot-img fade-in"
          alt=""
          data-field="result-image"
          @error="markFailedLoad(img.imageId)"
          @click="emit('open', img)"
        />
        <div v-else class="slot-placeholder">{{ ui('uploadImageFailed') }}</div>
        <button type="button" class="view-large" data-action="view-large" @click="emit('open', img)">
          {{ ui('viewLarge') }}
        </button>
        <span v-if="img.elapsedMs" class="slot-elapsed">
          {{ ui('elapsed', { s: Math.round(img.elapsedMs / 1000) }) }}
        </span>
      </div>

      <!-- 排队/生成中/转存中：骨架扫光 -->
      <div
        v-else-if="['queued', 'generating', 'uploading'].includes(img.status)"
        class="slot-body is-skeleton"
        :class="{ 'is-scanning': img.status !== 'queued' }"
      >
        <span v-if="img.status === 'uploading'" class="slot-spinner" aria-hidden="true"></span>
        <span class="slot-status">{{ statusText(img) }}</span>
      </div>

      <!-- 生成失败：警告 + 原因 + [重试这张]（计费） -->
      <div v-else-if="img.status === 'failed'" class="slot-body is-failed">
        <span class="slot-icon" aria-hidden="true">!</span>
        <div class="slot-fail-title">{{ render('TXT-GEN-014') }}</div>
        <div class="slot-fail-reason">{{ render('TXT-GEN-024') }}</div>
        <div v-if="img.errorTextId" class="slot-fail-code">{{ render(img.errorTextId) }}</div>
        <el-tooltip v-if="!canRetry" :content="ui('noPermissionHint')" placement="top">
          <span>
            <el-button size="small" disabled>{{ ui('retryThis') }}</el-button>
          </span>
        </el-tooltip>
        <el-button
          v-else
          size="small"
          type="primary"
          :loading="isBusy(img)"
          :disabled="isBusy(img)"
          data-action="retry-regenerate"
          @click="onRetry(img)"
        >
          {{ ui('retryThis') }}
        </el-button>
      </div>

      <!-- 保存失败：图占位 + [重试保存]（不计费） -->
      <div v-else-if="img.status === 'persist_failed'" class="slot-body is-persist-failed">
        <span class="slot-icon" aria-hidden="true">⤓</span>
        <div class="slot-fail-title">{{ render('TXT-GEN-016') }}</div>
        <div class="slot-fail-reason">{{ retryTypeOf(img) === 'persist' ? render('TXT-GEN-019') : ui('savedExpired') }}</div>
        <el-button
          v-if="canRetry"
          size="small"
          :loading="isBusy(img)"
          :disabled="isBusy(img)"
          :data-action="retryTypeOf(img) === 'persist' ? 'retry-persist' : 'retry-regenerate'" 
          @click="onRetry(img)"
        >
          {{ retryTypeOf(img) === 'persist' ? ui('retryPersist') : ui('regeneratePaid') }}
        </el-button>
      </div>

      <!-- 已取消：灰底 + 斜线 -->
      <div v-else class="slot-body is-cancelled">
        <span class="slot-status">{{ statusText(img) }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.progress-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}

.progress-grid.is-single {
  grid-template-columns: minmax(0, 1fr);
  max-width: 460px;
}

.slot {
  border: 1px solid var(--app-border);
  border-radius: 8px;
  background: #fff;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.slot-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--app-border);
  font-size: 13px;
}

.slot-index {
  color: var(--app-primary);
  font-weight: 600;
}

.slot-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--app-text-weak);
}

.slot-body {
  flex: 1 1 auto;
  aspect-ratio: 3 / 4;
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px;
  font-size: 13px;
}

.slot-body.is-image {
  padding: 0;
  aspect-ratio: 3 / 4;
}

.slot-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  cursor: zoom-in;
}

.fade-in {
  animation: fade-in 0.2s ease-in;
}

@keyframes fade-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.view-large {
  position: absolute;
  left: 50%;
  bottom: 10px;
  transform: translateX(-50%);
  border: none;
  border-radius: 4px;
  padding: 4px 10px;
  font-size: 12px;
  background: rgba(0, 0, 0, 0.6);
  color: #fff;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s;
}

.slot-body.is-image:hover .view-large {
  opacity: 1;
}

.slot-elapsed {
  position: absolute;
  right: 6px;
  top: 6px;
  font-size: 11px;
  color: #fff;
  background: rgba(0, 0, 0, 0.45);
  border-radius: 3px;
  padding: 0 4px;
}

.slot-body.is-skeleton {
  background: #f5f7fa;
  color: var(--app-text-weak);
  overflow: hidden;
}

.slot-body.is-skeleton.is-scanning::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.85), transparent);
  animation: scan 1.4s linear infinite;
}

@keyframes scan {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(100%);
  }
}

.slot-spinner {
  width: 18px;
  height: 18px;
  border: 2px solid #dcdfe6;
  border-top-color: var(--app-primary);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.slot-body.is-failed {
  background: #fef0f0;
  border-color: #fbc4c4;
}

.slot-body.is-persist-failed {
  background: #fdf6ec;
}

.slot-body.is-cancelled {
  background: #f5f7fa;
  background-image: linear-gradient(135deg, transparent 48%, #dcdfe6 49%, #dcdfe6 51%, transparent 52%);
  color: var(--app-text-weak);
}

.slot-icon {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  color: #fff;
  background: #f56c6c;
}

.is-persist-failed .slot-icon {
  background: #e6a23c;
}

.slot-fail-title {
  font-weight: 500;
}

.slot-fail-reason,
.slot-fail-code {
  font-size: 12px;
  color: var(--app-text-weak);
  text-align: center;
}

.slot-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  font-size: 12px;
  color: var(--app-text-weak);
}
</style>
