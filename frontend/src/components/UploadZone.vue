<script setup>
/**
 * 上传区（FR-INFO-001~005/008、030）：拖 / 点 / Ctrl+V 三入口等价，
 * 逐张提交，前端预校验（白名单 + 10MB），10 张上限，拖拽排序 + 删除。
 * 粘贴只用 paste 事件自带的 clipboardData，绝不调用 navigator.clipboard.read*。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { render, ui } from '../texts'

const props = defineProps({
  modelValue: { type: Array, default: () => [] },
  planInputs: { type: Array, default: () => [] },
  profileId: { type: String, default: null },
  max: { type: Number, default: 10 },
  maxMb: { type: Number, default: 10 },
})
const emit = defineEmits(['update:modelValue', 'accepted', 'removed', 'reordered'])

const zoneRef = ref(null)
const fileInputRef = ref(null)
const draggingOver = ref(false)
const uploadingCount = ref(0)
const dragFromIndex = ref(-1)
const dragOverIndex = ref(-1)
const failedIds = ref([])

const ALLOWED_EXT = ['jpg', 'jpeg', 'png', 'webp', 'bmp', 'tif', 'tiff', 'gif', 'heic', 'heif']

const totalCount = computed(() => props.modelValue.length + props.planInputs.length)
const hasImages = computed(() => totalCount.value > 0)

function extOf(name) {
  const i = String(name || '').lastIndexOf('.')
  return i < 0 ? '' : String(name).slice(i + 1).toLowerCase()
}

/** 前端预校验：只用于提前反馈，后端为准（不合法直接用 toast 拦下，不发请求） */
function precheck(file) {
  if (!ALLOWED_EXT.includes(extOf(file.name))) {
    ElMessage.error(render('TXT-ERR-INFO-001'))
    return false
  }
  if (file.size > props.maxMb * 1024 * 1024) {
    ElMessage.error(render('TXT-ERR-INFO-002'))
    return false
  }
  return true
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []).filter(precheck)
  if (!files.length) return

  const remaining = props.max - totalCount.value
  if (remaining <= 0) {
    ElMessage.error(render('TXT-ERR-INFO-003'))
    return
  }
  let queue = files
  if (files.length > remaining) {
    ElMessage.error(render('TXT-ERR-INFO-003'))
    queue = files.slice(0, remaining)
  }

  uploadingCount.value = queue.length
  // 逐张提交：单张失败不影响其他张（避免整批 413）
  for (const file of queue) {
    const form = new FormData()
    form.append('files', file)
    if (props.profileId) form.append('profileId', props.profileId)
    try {
      const data = await api.post('/uploads', form)
      const accepted = Array.isArray(data && data.accepted) ? data.accepted : []
      const rejected = Array.isArray(data && data.rejected) ? data.rejected : []
      rejected.forEach((r) => {
        if (r && r.textId) ElMessage.error(render(r.textId))
      })
      if (accepted.length) emit('accepted', accepted)
    } catch {
      // api.js 已 toast 出可读文案；本张失败不影响后续
    } finally {
      uploadingCount.value -= 1
    }
  }
}

/* ── 入口 1：点击 ─────────────────────────────────────────── */
function openFilePicker() {
  fileInputRef.value && fileInputRef.value.click()
}

function onFilePicked(event) {
  const files = event.target.files
  uploadFiles(files)
  event.target.value = ''
}

/* ── 入口 2：拖拽 ─────────────────────────────────────────── */
function onDragOver(event) {
  event.preventDefault()
  draggingOver.value = true
}

function onDragLeave() {
  draggingOver.value = false
}

function onDrop(event) {
  event.preventDefault()
  draggingOver.value = false
  const files = event.dataTransfer && event.dataTransfer.files
  if (files && files.length) uploadFiles(files)
}

/* ── 入口 3：Ctrl+V（只用事件自带数据，不读剪贴板 API） ───── */
function onPaste(event) {
  const items = event.clipboardData && event.clipboardData.items
  if (!items) return
  const files = []
  for (const item of items) {
    if (item.kind === 'file' && String(item.type).startsWith('image/')) {
      const f = item.getAsFile()
      if (f) files.push(f)
    }
  }
  if (files.length) {
    event.preventDefault()
    uploadFiles(files)
  }
}

/* ── 删除 / 排序 ──────────────────────────────────────────── */
async function removeImage(item) {
  try {
    await api.delete(`/uploads/${item.id}`)
    emit('removed', item.id)
  } catch {
    // 删除失败：本地不动，api.js 已提示
  }
}

function onCardDragStart(index) {
  dragFromIndex.value = index
}

function onCardDragOver(index) {
  dragOverIndex.value = index
}

async function onCardDrop(index) {
  const from = dragFromIndex.value
  dragFromIndex.value = -1
  dragOverIndex.value = -1
  if (from < 0 || from === index) return
  const list = [...props.modelValue]
  const [moved] = list.splice(from, 1)
  list.splice(index, 0, moved)
  const reindexed = list.map((u, i) => ({ ...u, position: i + 1 }))
  emit('update:modelValue', reindexed)
  try {
    await api.patch('/uploads/order', {
      profileId: props.profileId,
      orderedIds: reindexed.map((u) => u.id),
    })
    emit('reordered', reindexed)
  } catch {
    // 排序失败 → 本地回滚 + 提示（TXT-ERR-SYS-003 由 api.js 统一提示）
    emit('update:modelValue', props.modelValue)
    ElMessage.error(render('TXT-ERR-SYS-003'))
  }
}

function markFailed(id) {
  if (!failedIds.value.includes(id)) failedIds.value = [...failedIds.value, id]
}

/* 上传区聚合拖拽/粘贴：把整个区域当投放目标 */
onMounted(() => {
  const el = zoneRef.value
  if (el) el.addEventListener('paste', onPaste)
})
onBeforeUnmount(() => {
  const el = zoneRef.value
  if (el) el.removeEventListener('paste', onPaste)
})

defineExpose({ focus: () => zoneRef.value && zoneRef.value.focus() })
</script>

<template>
  <div
    ref="zoneRef"
    class="upload-zone"
    :class="{ 'is-hover': draggingOver, 'is-compact': hasImages }"
    tabindex="0"
    data-region="upload-zone"
    @dragover="onDragOver"
    @dragleave="onDragLeave"
    @drop="onDrop"
    @click="openFilePicker"
  >
    <input
      ref="fileInputRef"
      type="file"
      accept="image/*"
      multiple
      class="hidden-input"
      data-field="upload-input"
      @change="onFilePicked"
    />

    <template v-if="!hasImages">
      <div class="upload-icon" aria-hidden="true">＋</div>
      <div class="upload-title">
        {{ draggingOver ? ui('uploadHover') : render('TXT-UPLOAD-001') }}
      </div>
      <div class="upload-sub">{{ render('TXT-UPLOAD-002') }}</div>
    </template>
    <template v-else>
      <span class="upload-add">{{ render('TXT-UPLOAD-004') }}</span>
    </template>

    <span v-if="uploadingCount > 0" class="upload-progress">{{ ui('uploadUploading') }}</span>
  </div>

  <div v-if="hasImages" class="thumb-grid" data-region="thumb-grid">
    <div
      v-for="(item, index) in modelValue"
      :key="item.id"
      class="thumb-card"
      :class="{ 'is-dragover': dragOverIndex === index }"
      draggable="true"
      :data-upload-id="item.id"
      @dragstart="onCardDragStart(index)"
      @dragover.prevent="onCardDragOver(index)"
      @drop.prevent.stop="onCardDrop(index)"
    >
      <span class="badge-index">{{ index + 1 }}</span>
      <span class="drag-handle" :title="ui('uploadDragHandle')">⋮⋮</span>
      <img
        v-if="!failedIds.includes(item.id)"
        :src="item.url"
        class="thumb-img"
        alt=""
        @error="markFailed(item.id)"
      />
      <div v-else class="thumb-failed">{{ ui('uploadImageFailed') }}</div>
      <button type="button" class="thumb-remove" :title="ui('uploadRemove')" @click.stop="removeImage(item)">
        ×
      </button>
      <span v-if="item.width && item.height" class="thumb-size">
        {{ ui('uploadSize', { w: item.width, h: item.height }) }}
      </span>
    </div>

    <div
      v-for="item in planInputs"
      :key="item.id"
      class="thumb-card is-plan-input"
      :data-upload-id="item.id"
    >
      <span class="badge-index">·</span>
      <el-tooltip :content="render('TXT-UPLOAD-010')" placement="top">
        <span class="badge-screenshot">{{ ui('uploadScreenshotBadge') }}</span>
      </el-tooltip>
      <img :src="item.url" class="thumb-img" alt="" />
      <button type="button" class="thumb-remove" :title="ui('uploadRemove')" @click.stop="removeImage(item)">
        ×
      </button>
    </div>
  </div>
</template>

<style scoped>
.upload-zone {
  border: 1px dashed #c0c4cc;
  border-radius: 8px;
  background: #fafbfc;
  padding: 40px 16px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
  outline: none;
  position: relative;
}

.upload-zone:focus-visible {
  border-color: var(--app-primary);
}

.upload-zone.is-hover {
  border-color: var(--app-primary);
  background: #f2f6ff;
}

.upload-zone.is-compact {
  padding: 12px 16px;
  text-align: center;
}

.upload-icon {
  font-size: 28px;
  color: #c0c4cc;
  line-height: 1;
  margin-bottom: 8px;
}

.upload-title {
  font-size: 15px;
  color: var(--app-text);
}

.upload-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--app-text-weak);
}

.upload-add {
  color: var(--app-primary);
  font-size: 13px;
}

.upload-progress {
  position: absolute;
  right: 12px;
  top: 12px;
  font-size: 12px;
  color: var(--app-primary);
}

.hidden-input {
  display: none;
}

.thumb-grid {
  margin-top: 12px;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.thumb-card {
  position: relative;
  border: 1px solid var(--app-border);
  border-radius: 8px;
  overflow: hidden;
  background: #fff;
  aspect-ratio: 3 / 4;
  cursor: grab;
}

.thumb-card.is-dragover {
  border-color: var(--app-primary);
  box-shadow: 0 0 0 2px rgba(51, 112, 255, 0.2);
}

.thumb-card.is-plan-input {
  border-style: dashed;
  border-color: #e6a23c;
}

.thumb-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.thumb-failed {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--app-text-weak);
  padding: 8px;
  text-align: center;
}

.badge-index {
  position: absolute;
  left: 6px;
  top: 6px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2;
}

.badge-screenshot {
  position: absolute;
  right: 6px;
  top: 6px;
  padding: 1px 6px;
  border-radius: 4px;
  background: #fdf6ec;
  color: #b88230;
  font-size: 11px;
  z-index: 2;
}

.drag-handle {
  position: absolute;
  left: 6px;
  top: 28px;
  color: rgba(255, 255, 255, 0.9);
  text-shadow: 0 0 3px rgba(0, 0, 0, 0.6);
  font-size: 12px;
  z-index: 2;
}

.thumb-remove {
  position: absolute;
  right: 6px;
  bottom: 6px;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: none;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  cursor: pointer;
  line-height: 1;
  font-size: 14px;
  opacity: 0;
  transition: opacity 0.15s;
}

.thumb-card:hover .thumb-remove {
  opacity: 1;
}

.thumb-size {
  position: absolute;
  left: 6px;
  bottom: 6px;
  font-size: 11px;
  color: #fff;
  background: rgba(0, 0, 0, 0.45);
  padding: 0 4px;
  border-radius: 3px;
}
</style>
