<script setup>
/**
 * 「从文本导入」确认弹窗（FR-INFO-020/021/022/023，SPEC-03 §4.2.2）。
 * 关键约束：
 *  - 识别结果**先预览**，表单此时不被修改；逐项勾选后只写勾选项（请求体不含未勾选的键）。
 *  - 链接为主时给引导文案，关闭后焦点移到上传区；全程不对 URL 发任何请求。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { render, ui } from '../texts'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'apply', 'focus-upload'])

const MAX_CHARS = 2000

const text = ref('')
const recognizing = ref(false)
const preview = ref(null) // { imageId, profileId, fields, messages }
const selected = ref({})
const errorText = ref('')
const linkOnly = ref(false)

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const FIELD_LABELS = {
  category: 'productCategory',
  subject: 'productSubject',
  colors: 'productColors',
  material: 'productMaterial',
  parts: 'productParts',
  sellingPoints: 'productSellingPoints',
  targetUser: 'productTargetUser',
}

const charCount = computed(() => text.value.length)
const tooLong = computed(() => charCount.value > MAX_CHARS)
const canRecognize = computed(
  () => !recognizing.value && text.value.trim().length > 0 && !tooLong.value,
)

const previewRows = computed(() => {
  if (!preview.value || !preview.value.fields) return []
  return Object.keys(FIELD_LABELS)
    .filter((key) => {
      const v = preview.value.fields[key]
      return Array.isArray(v) ? v.length > 0 : String(v || '').trim() !== ''
    })
    .map((key) => ({
      key,
      label: ui(FIELD_LABELS[key]),
      value: Array.isArray(preview.value.fields[key])
        ? preview.value.fields[key].join('、')
        : String(preview.value.fields[key]),
    }))
})

watch(visible, (open) => {
  if (open) {
    preview.value = null
    selected.value = {}
    errorText.value = ''
    linkOnly.value = false
  }
})

async function recognize() {
  if (!canRecognize.value) return
  errorText.value = ''
  linkOnly.value = false
  recognizing.value = true
  try {
    const data = await api.post('/extract/text', { text: text.value })
    preview.value = data
    const next = {}
    Object.keys(FIELD_LABELS).forEach((key) => {
      const v = data && data.fields ? data.fields[key] : null
      const has = Array.isArray(v) ? v.length > 0 : String(v || '').trim() !== ''
      next[key] = has // 默认全勾
    })
    selected.value = next
  } catch (error) {
    const textId = error && error.textId
    if (textId === 'TXT-ERR-INFO-006') {
      // 链接为主：引导到上传区，不当成抽取失败
      linkOnly.value = error.vars && error.vars.reason === 'link_only'
      errorText.value = render('TXT-ERR-INFO-006')
    } else if (textId === 'TXT-ERR-INFO-007') {
      errorText.value = render('TXT-ERR-INFO-007')
    } else if (textId) {
      errorText.value = render(textId)
    } else {
      errorText.value = render('TXT-ERR-SYS-003')
    }
  } finally {
    recognizing.value = false
  }
}

function close() {
  const wasLinkOnly = linkOnly.value
  visible.value = false
  if (wasLinkOnly) {
    nextTick(() => emit('focus-upload'))
  }
}

/** 只把勾选项交给父组件写表单（未勾选的键根本不出现） */
function confirm() {
  if (!preview.value) return
  const payload = {}
  Object.keys(selected.value).forEach((key) => {
    if (selected.value[key]) payload[key] = preview.value.fields[key]
  })
  emit('apply', payload)
  visible.value = false
}

function onPasteText(event) {
  // 直接使用粘贴内容（不二次读剪贴板）
  const pasted = event.clipboardData ? event.clipboardData.getData('text') : ''
  if (pasted) {
    event.preventDefault()
    text.value = (text.value + pasted).slice(0, MAX_CHARS + 1)
  }
}

function retryAfterError() {
  preview.value = null
  errorText.value = ''
  linkOnly.value = false
  ElMessage.closeAll()
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="ui('importTitle')"
    width="640px"
    :close-on-click-modal="false"
    data-region="import-text-dialog"
    @close="close"
  >
    <div class="import-body">
      <el-input
        v-model="text"
        type="textarea"
        :rows="6"
        :readonly="recognizing || !!preview"
        :placeholder="ui('importPlaceholder')"
        data-field="import-textarea"
        @paste="onPasteText"
      />
      <div class="char-count" :class="{ 'is-error': tooLong }">
        {{ ui('importChars', { n: charCount }) }}
      </div>

      <div v-if="errorText" class="import-error" role="alert" data-region="import-error">
        <div>{{ errorText }}</div>
        <div v-if="linkOnly" class="import-link-tip">{{ ui('importLinkOnly') }}</div>
        <el-button v-if="!linkOnly" link type="primary" @click="retryAfterError">
          {{ ui('retry') }}
        </el-button>
      </div>

      <!-- 预览：识别的字段 + 采用勾选（此时表单未被修改） -->
      <div v-if="preview" class="preview-block" data-region="import-preview">
        <div class="preview-hint">{{ ui('importAdoptHint') }}</div>
        <div v-if="!previewRows.length" class="preview-empty">{{ ui('importNoFields') }}</div>
        <div v-for="row in previewRows" :key="row.key" class="preview-row" :data-preview="row.key">
          <el-checkbox v-model="selected[row.key]" class="preview-check" />
          <span class="preview-label">{{ row.label }}</span>
          <span class="preview-value">{{ row.value }}</span>
        </div>
      </div>
    </div>

    <template #footer>
      <el-button data-action="import-cancel" @click="close">{{ ui('cancel') }}</el-button>
      <el-button
        v-if="!preview"
        type="primary"
        :loading="recognizing"
        :disabled="!canRecognize"
        data-action="import-recognize"
        @click="recognize"
      >
        {{ recognizing ? ui('importRecognizing') : ui('importRecognize') }}
      </el-button>
      <el-button v-else type="primary" data-action="import-apply" @click="confirm">
        {{ ui('confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.char-count {
  margin-top: 6px;
  text-align: right;
  font-size: 12px;
  color: var(--app-text-weak);
}

.char-count.is-error {
  color: #f56c6c;
}

.import-error {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 6px;
  background: #fef0f0;
  color: #f56c6c;
  font-size: 13px;
}

.import-link-tip {
  margin-top: 6px;
  color: #b88230;
}

.preview-block {
  margin-top: 12px;
  border: 1px solid var(--app-border);
  border-radius: 8px;
  padding: 12px;
}

.preview-hint {
  font-size: 12px;
  color: var(--app-text-weak);
  margin-bottom: 8px;
}

.preview-empty {
  font-size: 13px;
  color: var(--app-text-weak);
}

.preview-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 0;
  border-bottom: 1px dashed #f0f0f0;
  font-size: 13px;
}

.preview-row:last-child {
  border-bottom: none;
}

.preview-label {
  flex: 0 0 80px;
  color: var(--app-text-weak);
}

.preview-value {
  flex: 1 1 auto;
  word-break: break-word;
}
</style>
