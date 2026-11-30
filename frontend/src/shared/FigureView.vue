<script setup lang="ts">
// 事实屏四类图形渲染器（spec: lesson-figures）——纯 CSS/SVG + 主题 token，零依赖
// 全字段容错：数据非对象/条目畸形跳过、未知类型/空数据渲染 null（文字屏兜底）
import { computed } from 'vue'

const props = defineProps<{ type: string; data: unknown }>()

const MAX = { nodes: 6, steps: 6, places: 6, relation: 8 } // 超长截断，防御 LLM 超发

const obj = computed<Record<string, any> | null>(() =>
  props.data && typeof props.data === 'object' && !Array.isArray(props.data) ? props.data : null)
const arr = (v: unknown, max: number) =>
  Array.isArray(v) ? v.filter((x: any) => x && typeof x === 'object').slice(0, max) : []
const str = (v: unknown) => (typeof v === 'string' && v ? v : '')

const nodes = computed(() => arr(obj.value?.nodes, MAX.nodes).filter((n: any) => str(n.text)))
const steps = computed(() => arr(obj.value?.steps, MAX.steps).filter((s: any) => str(s.text)))
const center = computed(() => {
  const c = obj.value?.center
  return c && typeof c === 'object' && str(c.name) ? (c as Record<string, any>) : null
})
const sat = computed(() => arr(obj.value?.nodes, MAX.relation).filter((n: any) => str(n.name)))
const places = computed(() => arr(obj.value?.places, MAX.places).filter((p: any) => str(p.name)))

const ok = computed(() => {
  switch (props.type) {
    case 'timeline-stagger': return nodes.value.length > 0
    case 'event-flow': return steps.value.length > 0
    case 'relation-map': return !!center.value && sat.value.length > 0
    case 'map-schematic': return places.value.length > 0
    default: return false
  }
})

// relation-map 卫星椭圆坐标：viewBox 600x320，中心 (300,160)，从正上方起顺时针均匀分布
const satXY = (i: number, total: number) => {
  const a = (Math.PI * 2 * i) / total - Math.PI / 2
  return { x: Math.round(300 + 205 * Math.cos(a)), y: Math.round(160 + 92 * Math.sin(a)) }
}
</script>

<template>
  <div v-if="ok" class="fig">
    <!-- 时间轴：左轴 + 年份圆点 + 事实文本（按数据序，不重排） -->
    <ol v-if="type === 'timeline-stagger'" class="tl">
      <li v-for="(n, i) in nodes" :key="i">
        <span class="tl-dot" />
        <span class="tl-yr">{{ str(n.year) || '—' }}</span>
        <span class="tl-txt">{{ n.text }}</span>
      </li>
    </ol>

    <!-- 事件流：横向步进条，缺 time 只显示 text -->
    <ol v-else-if="type === 'event-flow'" class="flow">
      <li v-for="(s, i) in steps" :key="i" class="flow-step">
        <span v-if="str(s.time)" class="flow-tm">{{ s.time }}</span>
        <span class="flow-txt">{{ s.text }}</span>
        <span v-if="i < steps.length - 1" class="ar" aria-hidden="true">→</span>
      </li>
    </ol>

    <!-- 关系图：SVG 中心 + 卫星椭圆布局，dashed 虚线 + 关系词标线中点 -->
    <svg v-else-if="type === 'relation-map'" class="rel" viewBox="0 0 600 320" role="img">
      <g v-for="(n, i) in sat" :key="i">
        <line :x1="300" :y1="160" :x2="satXY(i, sat.length).x" :y2="satXY(i, sat.length).y"
          :stroke-dasharray="n.dashed ? '6 5' : undefined"
          :class="['rel-line', { dashed: n.dashed }]" />
        <text :x="(300 + satXY(i, sat.length).x) / 2" :y="(160 + satXY(i, sat.length).y) / 2 - 6"
          class="rel-word">{{ str(n.relation) || '关联' }}</text>
        <ellipse :cx="satXY(i, sat.length).x" :cy="satXY(i, sat.length).y" rx="52" ry="22"
          class="rel-node" :class="{ dashed: n.dashed }" />
        <text :x="satXY(i, sat.length).x" :y="satXY(i, sat.length).y + 1" class="rel-name">{{ n.name }}</text>
      </g>
      <circle cx="300" cy="160" r="38" class="rel-center" />
      <text x="300" y="162" class="rel-center-name">{{ center?.name }}</text>
      <text v-if="str(center?.role)" x="300" y="214" class="rel-role">{{ center?.role }}</text>
    </svg>

    <!-- 示意地图：横向地点链，note 小字，箭头指向下一地点 -->
    <ol v-else-if="type === 'map-schematic'" class="map">
      <li v-for="(p, i) in places" :key="i" class="map-place">
        <span class="map-name">{{ p.name }}</span>
        <span v-if="str(p.note)" class="map-note">{{ p.note }}</span>
        <span v-if="i < places.length - 1" class="ar" aria-hidden="true">→</span>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.fig { margin: 4px 0 6px; }

/* 时间轴 */
.tl { list-style: none; margin: 0; padding: 0; max-width: 720px; position: relative; }
.tl::before { content: ''; position: absolute; left: 5px; top: 10px; bottom: 10px; width: 2px; background: var(--line, #dcd3c1); }
.tl li { position: relative; display: flex; align-items: baseline; gap: 14px; padding: 7px 0 7px 30px; }
.tl-dot { position: absolute; left: 0; top: 14px; width: 12px; height: 12px; border-radius: 50%; background: var(--primary); box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary) 18%, transparent); }
.tl-yr { flex: 0 0 auto; font-family: Georgia, serif; font-size: 17px; font-weight: 700; color: var(--primary); min-width: 52px; }
.tl-txt { font-family: var(--font-content); font-size: 14.5px; color: var(--ink2, #463e37); line-height: 1.8; }

/* 事件流 */
.flow { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; align-items: stretch; gap: 4px; }
.flow-step { display: flex; align-items: center; gap: 4px; flex: 1 1 0; min-width: 170px; }
.flow-txt { flex: 1; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-top: 3px solid var(--primary); padding: 10px 14px; font-family: var(--font-content); font-size: 13.5px; color: var(--ink, #2b2420); line-height: 1.75; display: flex; flex-direction: column; }
.flow-tm { display: block; font-family: var(--font-ui); font-size: 11px; letter-spacing: .08em; color: var(--primary); margin-bottom: 5px; font-weight: 700; }
.ar { color: var(--primary); font-size: 17px; font-weight: 700; padding: 0 6px; font-family: var(--font-ui); }

/* 关系图 */
.rel { width: 100%; max-width: 640px; display: block; margin: 0 auto; }
.rel-line { stroke: var(--line2, #c9bfa9); stroke-width: 1.5; }
.rel-line.dashed { stroke: var(--ink3, #8c8278); }
.rel-word { font-family: var(--font-ui); font-size: 11px; fill: var(--ink3, #8c8278); text-anchor: middle; paint-order: stroke; stroke: var(--bg); stroke-width: 4px; }
.rel-node { fill: var(--paper2, #faf7ef); stroke: var(--line2, #c9bfa9); stroke-width: 1.5; }
.rel-node.dashed { stroke-dasharray: 5 4; stroke: var(--ink3, #8c8278); }
.rel-name { font-family: var(--font-content); font-size: 13px; fill: var(--ink); text-anchor: middle; dominant-baseline: middle; font-weight: 600; }
.rel-center { fill: var(--primary); }
.rel-center-name { font-family: var(--font-content); font-size: 15px; fill: #fff; text-anchor: middle; dominant-baseline: middle; font-weight: 700; }
.rel-role { font-family: var(--font-ui); font-size: 11px; fill: var(--ink3, #8c8278); text-anchor: middle; letter-spacing: .1em; }

/* 示意地图 */
.map { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.map-place { display: flex; align-items: center; gap: 4px; }
.map-place:not(:last-child) .map-name { flex: 1 1 auto; }
.map-name { display: block; background: var(--primary); color: #fff; font-family: var(--font-content); font-size: 15px; font-weight: 700; letter-spacing: .1em; padding: 10px 18px; min-width: 96px; text-align: center; }
.map-note { display: block; font-family: var(--font-ui); font-size: 11.5px; color: var(--ink3, #8c8278); max-width: 120px; line-height: 1.6; }
</style>
