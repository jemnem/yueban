<script setup lang="ts">
/** 「更多朝代」弹层（双端单组件，CSS 断点切换外壳）：
 *  <768px 底部抽屉（上滑进场、拖拽条），≥768px 居中模态（淡入、✕ 关闭）。
 *  内部为按大时期分组的全量朝代网：空朝代弱化可点，点击 toast 提示。
 *  单选语义：点击已选中项 = 复位为全部（与胶囊条一致）。 */
import { computed, onBeforeUnmount, watch } from 'vue'
import { DYNASTIES } from '@xueban/shared'
import { notify } from '../ui'

const props = defineProps<{ open: boolean; modelValue: string; counts: Record<string, number> }>()
// 关闭统一走 update:open=false（配合父组件 v-model:open）；此前 emit('close') 无人监听导致弹层关不掉
const emit = defineEmits<{ select: [id: string]; 'update:open': [v: boolean] }>()
const close = () => emit('update:open', false)

// 大时期分组 → 组内朝代（保持 DYNASTIES 时间顺序）
const groups = computed(() => {
  const out: { name: string; items: typeof DYNASTIES }[] = []
  for (const d of DYNASTIES) {
    const g = out.find((x) => x.name === d.group)
    if (g) g.items.push(d)
    else out.push({ name: d.group, items: [d] })
  }
  return out
})

function onPick(id: string) {
  if (!(props.counts[id] || 0)) {
    notify('该朝代暂无卷宗，先看看其他时代吧')
    return
  }
  emit('select', props.modelValue === id ? '' : id) // 再点一次复位
  close()
}

const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
watch(() => props.open, (v) => {
  document.body.style.overflow = v ? 'hidden' : '' // 弹层打开锁页面滚动
  if (v) window.addEventListener('keydown', onKey)
  else window.removeEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  document.body.style.overflow = ''
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="ds-overlay" @click.self="close">
      <div class="ds-panel" role="dialog" aria-modal="true" aria-label="选择朝代">
        <div class="ds-grab"></div>
        <div class="ds-head">
          <b>选择朝代</b>
          <button class="ds-close" @click="close">收起</button>
          <button class="ds-x" aria-label="关闭" @click="close">✕</button>
        </div>
        <div class="ds-body">
          <template v-for="g in groups" :key="g.name">
            <div class="ds-group">{{ g.name }}</div>
            <div class="ds-pills">
              <button v-for="d in g.items" :key="d.id" class="ds-pill"
                :class="{ on: modelValue === d.id, empty: !(counts[d.id] || 0) }" @click="onPick(d.id)">
                {{ d.label }} {{ counts[d.id] || 0 }}
              </button>
            </div>
          </template>
        </div>
      </div>
    </div>
  </Teleport>
</template>
