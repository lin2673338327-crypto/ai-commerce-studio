<script setup>
/**
 * 卖点卡片（FR-GEN-020/021/022/023，06 §2.2）。
 * 卡片上**没有**完整提示词输入框：用户只改「卖点标题」「画面意图」。
 * 顺序可变、集合不可变（5 个 stepCode 各出现且仅一次）—— 拖拽只换顺序，图名随卡片走。
 */
import { computed, ref } from 'vue'
import { render, ui } from '../texts'

const props = defineProps({
  cards: { type: Array, default: () => [] },
  promptLabel: { type: String, default: '' },
})
const emit = defineEmits(['update:cards', 'remove', 'move', 'regen'])

const errors = ref({})
const dragFrom = ref(-1)
const dragOver = ref(-1)

function labelOf(index) {
  const symbols = ['①', '②', '③', '④', '⑤', '⑥']
  return symbols[index] || String(index + 1)
}

function patchCard(stepCode, key, value) {
  emit(
    'update:cards',
    props.cards.map((c) => (c.stepCode === stepCode ? { ...c, [key]: value } : c)),
  )
  if (key === 'title' && value.trim()) {
    const copy = { ...errors.value }
    delete copy[stepCode]
    errors.value = copy
  }
}

function removeCard(stepCode) {
  emit('remove', stepCode)
}

function onDragStart(index) {
  dragFrom.value = index
}

function onDragOver(index) {
  dragOver.value = index
}

function onDrop(index) {
  if (dragFrom.value >= 0 && dragFrom.value !== index) emit('move', { from: dragFrom.value, to: index })
  dragFrom.value = -1
  dragOver.value = -1
}

/** 字段级校验：标题不可为空（TXT-GEN-018） */
function validate() {
  const next = {}
  props.cards.forEach((c) => {
    if (!String(c.title || '').trim()) next[c.stepCode] = 'TXT-GEN-018'
  })
  errors.value = next
  return Object.keys(next).length === 0
}

const onlyOneLeft = computed(() => props.cards.length === 1)

defineExpose({ validate })
</script>

<template>
  <div class="step-cards" data-region="step-cards">
    <div class="cards-head">
      <span class="cards-intro">{{ promptLabel || render('TXT-GEN-001') }}</span>
      <el-button data-action="regen-plan" @click="emit('regen')">{{ ui('regenPlan') }}</el-button>
    </div>

    <div class="cards-grid">
      <div
        v-for="(card, index) in cards"
        :key="card.stepCode"
        class="step-card"
        :class="{ 'is-dragover': dragOver === index }"
        :data-step="card.stepCode"
        draggable="true"
        @dragstart="onDragStart(index)"
        @dragover.prevent="onDragOver(index)"
        @drop.prevent="onDrop(index)"
      >
        <div class="card-head">
          <span class="card-index">{{ labelOf(index) }}</span>
          <span class="card-name" :data-step-name="card.stepCode">{{ card.stepName }}</span>
          <span class="card-handle" :title="ui('uploadDragHandle')">⋮⋮</span>
          <el-button
            link
            type="danger"
            size="small"
            data-action="delete-card"
            @click="removeCard(card.stepCode)"
          >
            {{ ui('cardDelete') }}
          </el-button>
        </div>

        <div class="card-body">
          <el-input
            :model-value="card.title"
            :maxlength="20"
            show-word-limit
            :placeholder="ui('cardTitlePlaceholder')"
            :data-title="card.stepCode"
            @input="patchCard(card.stepCode, 'title', $event)"
          />
          <div v-if="errors[card.stepCode]" class="card-error" :data-error="card.stepCode">
            {{ render(errors[card.stepCode]) }}
          </div>

          <el-input
            type="textarea"
            :rows="3"
            :model-value="card.intent"
            :maxlength="60"
            show-word-limit
            :placeholder="ui('cardIntentPlaceholder')"
            :data-intent="card.stepCode"
            @input="patchCard(card.stepCode, 'intent', $event)"
          />
          <div v-if="card.note" class="card-note">{{ card.note }}</div>
        </div>
      </div>
    </div>

    <div v-if="onlyOneLeft" class="cards-warning" data-region="cards-warning">
      {{ render('TXT-GEN-002', { n: cards.length }) }}
    </div>
  </div>
</template>

<style scoped>
.cards-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.cards-intro {
  font-size: 14px;
  color: var(--app-text);
}

.cards-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}

.step-card {
  border: 1px solid var(--app-border);
  border-radius: 8px;
  background: #fff;
  display: flex;
  flex-direction: column;
  min-width: 0;
  cursor: grab;
}

.step-card.is-dragover {
  border-color: var(--app-primary);
  box-shadow: 0 0 0 2px rgba(51, 112, 255, 0.15);
}

.card-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--app-border);
  font-size: 13px;
}

.card-index {
  font-weight: 600;
  color: var(--app-primary);
}

.card-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}

.card-handle {
  color: #c0c4cc;
  font-size: 12px;
  cursor: grab;
}

.card-body {
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.card-error {
  color: #f56c6c;
  font-size: 12px;
}

.card-note {
  font-size: 12px;
  color: #e6a23c;
}

.cards-warning {
  margin-top: 12px;
  color: #b88230;
  font-size: 13px;
}
</style>
