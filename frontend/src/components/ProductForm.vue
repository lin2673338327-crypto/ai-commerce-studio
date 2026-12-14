<script setup>
/**
 * 商品信息表单（FR-INFO-014/016，06 §2.1）：字段级校验 + 来源标记（自动/手动/文本）。
 * 校验失败通过 `validate()` 暴露给父组件（「下一步」按钮不做静默禁用）。
 */
import { computed, ref } from 'vue'
import { render, ui } from '../texts'

const props = defineProps({
  modelValue: { type: Object, required: true },
  loading: { type: Boolean, default: false },
  /** 后端 messages[] 里的提示 ID（TXT-EXTRACT-004/005） */
  messageIds: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'change', 'import-text', 're-extract'])

const errors = ref({})
const tagInputs = ref({ colors: '', parts: '', sellingPoints: '' })

const FIELDS = [
  { key: 'category', labelKey: 'productCategory', type: 'text', max: 50, required: true },
  { key: 'subject', labelKey: 'productSubject', type: 'textarea', max: 500, required: true },
  { key: 'colors', labelKey: 'productColors', type: 'tags', maxItems: 5, maxItem: 20 },
  { key: 'material', labelKey: 'productMaterial', type: 'text', max: 50 },
  { key: 'parts', labelKey: 'productParts', type: 'tags', maxItems: 10, maxItem: 20 },
  { key: 'sellingPoints', labelKey: 'productSellingPoints', type: 'tags', maxItems: 10, maxItem: 30 },
  { key: 'targetUser', labelKey: 'productTargetUser', type: 'text', max: 50 },
]

function setField(key, value) {
  const next = { ...props.modelValue, [key]: value }
  next.fieldSources = { ...(props.modelValue.fieldSources || {}), [key]: 'manual' }
  emit('update:modelValue', next)
  emit('change', { key, value })
  if (errors.value[key]) {
    const copy = { ...errors.value }
    delete copy[key]
    errors.value = copy
  }
}

function sourceOf(key) {
  const s = (props.modelValue.fieldSources || {})[key]
  if (s === 'auto') return ui('productAuto')
  if (s === 'text') return ui('productText')
  if (s === 'manual') return ui('productManual')
  return ''
}

function addTag(key, input) {
  const raw = String(input || '').trim()
  if (!raw) return
  const list = Array.isArray(props.modelValue[key]) ? [...props.modelValue[key]] : []
  const field = FIELDS.find((f) => f.key === key)
  const maxItems = field ? field.maxItems : 10
  if (list.length >= maxItems) {
    errors.value = { ...errors.value, [key]: ui('fieldTooMany', { field: fieldLabel(key), max: maxItems }) }
    return
  }
  if (field && field.maxItem && raw.length > field.maxItem) {
    errors.value = {
      ...errors.value,
      [key]: ui('fieldItemTooLong', { field: fieldLabel(key), max: field.maxItem }),
    }
    return
  }
  if (!list.includes(raw)) list.push(raw)
  setField(key, list)
  tagInputs.value[key] = ''
}

function removeTag(key, index) {
  const list = (props.modelValue[key] || []).filter((_, i) => i !== index)
  setField(key, list)
}

function fieldLabel(key) {
  const f = FIELDS.find((x) => x.key === key)
  return f ? ui(f.labelKey) : key
}

function onInput(key, event) {
  setField(key, event.target.value)
}

/** 字段级校验（FR-INFO-014）；返回是否通过，并把错误挂在对应字段下 */
function validate() {
  const next = {}
  const p = props.modelValue
  FIELDS.forEach((f) => {
    const label = ui(f.labelKey)
    const v = p[f.key]
    if (f.required && (!v || String(v).trim() === '')) {
      next[f.key] = ui('fieldRequired', { field: label })
      return
    }
    if ((f.type === 'text' || f.type === 'textarea') && v && String(v).length > f.max) {
      next[f.key] = ui('fieldTooLong', { field: label, max: f.max })
    }
    if (f.type === 'tags' && Array.isArray(v)) {
      if (f.maxItems && v.length > f.maxItems) {
        next[f.key] = ui('fieldTooMany', { field: label, max: f.maxItems })
      } else if (f.maxItem && v.some((t) => String(t).length > f.maxItem)) {
        next[f.key] = ui('fieldItemTooLong', { field: label, max: f.maxItem })
      }
    }
  })
  errors.value = next
  return Object.keys(next).length === 0
}

const showLowConfidence = computed(() => props.messageIds.includes('TXT-EXTRACT-005'))
const showNoPoints = computed(() => props.messageIds.includes('TXT-EXTRACT-004'))

defineExpose({ validate })
</script>

<template>
  <div class="product-form" data-region="product-form">
    <div class="form-head">
      <span class="form-title">{{ ui('productTitle') }}</span>
      <span class="form-actions">
        <el-button link type="primary" data-action="import-text" @click="emit('import-text')">
          {{ ui('importText') }}
        </el-button>
        <el-button link type="primary" data-action="re-extract" @click="emit('re-extract')">
          {{ ui('reExtract') }}
        </el-button>
      </span>
    </div>

    <div v-if="loading" class="skeleton-block" data-state="extracting">
      <el-skeleton :rows="5" animated />
      <div class="skeleton-text">{{ ui('loading') }}</div>
    </div>

    <template v-else>
      <div v-for="f in FIELDS" :key="f.key" class="field" :data-field="f.key">
        <div class="field-label">
          <span>
            {{ ui(f.labelKey) }}
            <em v-if="f.required" class="required">*</em>
          </span>
          <span v-if="sourceOf(f.key)" class="source-tag" :data-source="f.key">{{ sourceOf(f.key) }}</span>
        </div>

        <el-input
          v-if="f.type === 'text'"
          :model-value="modelValue[f.key]"
          :maxlength="f.max"
          :placeholder="ui(`productPlaceholder${f.labelKey.replace('product', '')}`)"
          @input="onInput(f.key, $event)"
        />

        <el-input
          v-else-if="f.type === 'textarea'"
          type="textarea"
          :rows="3"
          :model-value="modelValue[f.key]"
          :maxlength="f.max"
          :placeholder="ui('productPlaceholderSubject')"
          @input="onInput(f.key, $event)"
        />

        <div v-else class="tag-box">
          <el-tag
            v-for="(tag, i) in modelValue[f.key] || []"
            :key="`${tag}-${i}`"
            closable
            size="small"
            class="tag-item"
            @close="removeTag(f.key, i)"
          >
            {{ tag }}
          </el-tag>
          <input
            v-model="tagInputs[f.key]"
            class="tag-input"
            :data-input="f.key"
            :placeholder="ui(`productPlaceholder${f.labelKey.replace('product', '')}`)"
            @keydown.enter.prevent="addTag(f.key, tagInputs[f.key])"
          />
        </div>

        <div v-if="errors[f.key]" class="field-error" :data-error="f.key" role="alert">
          {{ errors[f.key] }}
        </div>
        <div v-if="f.key === 'sellingPoints' && showNoPoints" class="field-hint">
          {{ render('TXT-EXTRACT-004') }}
        </div>
      </div>

      <div v-if="showLowConfidence" class="field-hint" data-hint="low-confidence">
        {{ render('TXT-EXTRACT-005') }}
      </div>
    </template>
  </div>
</template>

<style scoped>
.product-form {
  border: 1px solid var(--app-border);
  border-radius: 8px;
  background: #fff;
  padding: 16px;
  width: 340px;
  flex: 0 0 340px;
}

.form-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.form-title {
  font-weight: 600;
  font-size: 14px;
}

.field {
  margin-bottom: 12px;
}

.field-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--app-text-weak);
  margin-bottom: 4px;
}

.required {
  color: #f56c6c;
  font-style: normal;
}

.source-tag {
  font-size: 11px;
  color: #909399;
  background: #f4f4f5;
  border-radius: 3px;
  padding: 0 4px;
}

.tag-box {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  padding: 4px 6px;
  min-height: 32px;
  align-items: center;
}

.tag-input {
  border: none;
  outline: none;
  flex: 1 1 80px;
  min-width: 80px;
  font-size: 13px;
  padding: 2px 0;
  background: transparent;
}

.field-error {
  color: #f56c6c;
  font-size: 12px;
  margin-top: 4px;
}

.field-hint {
  color: #909399;
  font-size: 12px;
  margin-top: 4px;
}

.skeleton-text {
  margin-top: 8px;
  font-size: 12px;
  color: var(--app-text-weak);
}
</style>
