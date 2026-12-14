<script setup>
/**
 * 大图灯箱（FR-GEN-054/055，SPEC-03 §4.4.4）。
 * 硬性负需求：**无下载按钮、无 download 属性、无 blob 导出**。
 * 只在同一任务的 succeeded 图之间循环；仅预加载左右各 1 张。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ui } from '../texts'

const props = defineProps({
  visible: { type: Boolean, default: false },
  images: { type: Array, default: () => [] }, // 仅 succeeded
  imageId: { type: String, default: '' },
  /** 被点击的图在任务内的 position（SPEC：打开时索引 = position） */
  position: { type: Number, default: 0 },
  /** 本任务总张数（含失败/进行中），用于底部 `3 / 5` 的「5」 */
  total: { type: Number, default: 0 },
})
const emit = defineEmits(['update:visible', 'change'])

const currentIndex = ref(0)

watch(
  () => [props.visible, props.imageId],
  () => {
    if (!props.visible) return
    // SPEC §4.4.4：索引 = 该图 position（不是成功图数组下标）
    const byPosition = props.images.findIndex((x) => Number(x.position) === Number(props.position))
    if (byPosition >= 0) {
      currentIndex.value = byPosition
      return
    }
    const i = props.images.findIndex((x) => x.imageId === props.imageId)
    currentIndex.value = i >= 0 ? i : 0
  },
)

const current = computed(() => props.images[currentIndex.value] || null)

function go(delta) {
  const n = props.images.length
  if (!n) return
  currentIndex.value = (currentIndex.value + delta + n) % n
  emit('change', props.images[currentIndex.value].imageId)
}

function close() {
  emit('update:visible', false)
}

function onKey(event) {
  if (!props.visible) return
  if (event.key === 'Escape') close()
  else if (event.key === 'ArrowLeft') go(-1)
  else if (event.key === 'ArrowRight') go(1)
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

/** 仅预取左右各 1 张（不一次性加载全部大图） */
const preloadUrls = computed(() => {
  const n = props.images.length
  if (n < 2) return []
  const prev = props.images[(currentIndex.value - 1 + n) % n]
  const next = props.images[(currentIndex.value + 1) % n]
  return [prev, next].filter(Boolean).map((x) => x.thumbUrl).filter(Boolean)
})
</script>

<template>
  <el-dialog
    :model-value="visible"
    fullscreen
    :show-close="false"
    class="lightbox-dialog"
    data-region="lightbox"
    @update:model-value="emit('update:visible', $event)"
  >
    <div class="lightbox" @click.self="close">
      <button type="button" class="lb-close" :title="ui('lightboxClose')" data-action="lightbox-close" @click="close">
        ×
      </button>

      <button
        v-if="images.length > 1"
        type="button"
        class="lb-arrow lb-prev"
        :title="ui('lightboxPrev')"
        data-action="lightbox-prev"
        @click.stop="go(-1)"
      >
        ‹
      </button>

      <img v-if="current" :src="current.thumbUrl" class="lb-img" alt="" data-field="lightbox-image" />

      <button
        v-if="images.length > 1"
        type="button"
        class="lb-arrow lb-next"
        :title="ui('lightboxNext')"
        data-action="lightbox-next"
        @click.stop="go(1)"
      >
        ›
      </button>

      <div class="lb-footer">
        <span class="lb-counter" data-field="lightbox-counter">
          {{ ui('lightboxCounter', { index: currentIndex + 1, total: total || images.length }) }}
        </span>
        <span class="lb-name">{{ current ? current.stepName || '' : '' }}</span>
        <span v-if="current && current.elapsedMs" class="lb-elapsed">
          {{ ui('elapsed', { s: Math.round(current.elapsedMs / 1000) }) }}
        </span>
      </div>
    </div>

    <!-- 预取左右各 1 张，不可见、不参与布局 -->
    <img
      v-for="url in preloadUrls"
      :key="url"
      :src="url"
      class="lb-preload"
      alt=""
      aria-hidden="true"
    />
  </el-dialog>
</template>

<style scoped>
.lightbox {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.82);
  display: flex;
  align-items: center;
  justify-content: center;
}

.lb-img {
  max-width: 82vw;
  max-height: 82vh;
  object-fit: contain;
  background: #111;
}

.lb-close {
  position: absolute;
  right: 24px;
  top: 16px;
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.15);
  color: #fff;
  font-size: 22px;
  cursor: pointer;
  line-height: 1;
}

.lb-arrow {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 44px;
  height: 44px;
  border: none;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.15);
  color: #fff;
  font-size: 26px;
  cursor: pointer;
  line-height: 1;
}

.lb-prev {
  left: 24px;
}

.lb-next {
  right: 24px;
}

.lb-footer {
  position: absolute;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  color: #fff;
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 13px;
  background: rgba(0, 0, 0, 0.45);
  padding: 6px 14px;
  border-radius: 16px;
}

.lb-counter {
  font-variant-numeric: tabular-nums;
}

.lb-preload {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
  overflow: hidden;
}
</style>
