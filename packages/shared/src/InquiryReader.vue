<script setup lang="ts">
// 深度探究 · 学生端阅读态（玩家端与管理端审核预览共用）：
// 已生成分析的卡片墙 → 点开读全文。内容由调用方提供（门户按 card_id 拉取，审核页直接用 player_view）。
import { computed, ref } from 'vue'
import { authorityLabel } from './ui-helpers'

const props = defineProps<{
  analyses: any[]
  loadCard?: (cardId: string) => Promise<any>
}>()

const current = ref<any>(null)
const loading = ref(false)
const err = ref('')

async function open(a: any) {
  try {
    loading.value = true
    err.value = ''
    current.value = props.loadCard && !a.content ? await props.loadCard(a.card_id) : a
  } catch (e: any) {
    err.value = e.message
  } finally {
    loading.value = false
  }
}

// 分节：抬头【…】与正文分离，渲染为标题（彩色加粗）+ 段落，节间空行
const sections = computed(() => (current.value?.content || '').split(/(?=【)/).filter((s: string) => s.trim())
  .map((sec: string) => {
    const m = sec.match(/^(【[^】]+】)([\s\S]*)$/)
    return m ? { title: m[1], body: m[2].trim() } : { title: '', body: sec.trim() }
  }))
</script>

<template>
  <div class="ir">
    <div v-if="!current" class="ir-paper">
      <div class="ir-kicker">深 度 分 析</div>
      <h2>不同的历史视角</h2>
      <div class="ir-cards">
        <button v-for="a in analyses" :key="a.card_id" class="ir-acard" @click="open(a)">
          <span class="ir-angle">{{ a.angle }}</span>
          <b>{{ a.title }}</b>
          <span class="ir-go">阅读全文 →</span>
        </button>
      </div>
      <p v-if="!analyses.length" class="ir-note">暂无深度分析。</p>
      <p v-if="err" class="ir-err">{{ err }}</p>
      <p v-if="loading" class="ir-note">展开中…</p>
    </div>

    <article v-else class="ir-paper ir-art">
      <button class="ir-back" @click="current = null">← 返回</button>
      <h2>{{ current?.claim }}</h2>
      <div class="ir-meta">视角：{{ current?.stance }}</div>
      <div v-for="(sec, i) in sections" :key="i" class="ir-sec">
        <div v-if="sec.title" class="ir-sec-title">{{ sec.title }}</div>
        <p class="ir-sec-body">{{ sec.body }}</p>
      </div>
      <div class="ir-cited" v-if="(current?.cited_cards || []).length">
        <span class="ir-cap">引用证据卡</span>
        <span v-for="c in current.cited_cards" :key="c.idx" class="ir-chip">
          №{{ (c.idx ?? 0) + 1 }} {{ c.title }} · 权威{{ authorityLabel(c.authority_level) }}
        </span>
      </div>
    </article>
  </div>
</template>

<style scoped>
/* 门户纸面视觉（变量名做了两端兼容：交所管理端时回退到 camelCase token） */
.ir {
  --p-paper: var(--paper, var(--paper2, #faf7ef));
  --p-paper2: var(--paper-2, var(--paper2, #faf7ef));
  --p-line2: var(--line-2, var(--line2, #c9bfa9));
  --p-ink: var(--ink, #2b241a);
  --p-ink2: var(--ink-2, var(--ink2, #6b5d48));
  --p-ink3: var(--ink-3, var(--ink3, #8c8278));
  --p-primary: var(--primary, #a3241c);
  --p-content: var(--font-content, 'Songti SC', serif);
  color: var(--p-ink);
}
.ir-paper {
  background: var(--p-paper); border-radius: 14px; padding: 22px 20px;
  border: 1px solid rgba(166, 124, 46, .22); box-shadow: 0 10px 30px rgba(0, 0, 0, .18);
}
.ir-kicker { font-size: 12px; color: #a67c2e; letter-spacing: 2px; font-family: var(--p-content); }
.ir-paper h2 { font-family: var(--p-content); font-size: 21px; margin-top: 6px; line-height: 1.45; }
.ir-cards { display: grid; grid-template-columns: 1fr; gap: 10px; margin-top: 14px; }
.ir-acard { text-align: left; border: 1px solid var(--p-line2); background: var(--p-paper2); padding: 14px 16px; cursor: pointer; }
.ir-acard:active { border-color: var(--p-primary); }
.ir-angle { display: inline-block; font-size: 11px; border: 1px solid var(--p-primary); color: var(--p-primary); border-radius: 999px; padding: 1px 10px; margin-bottom: 8px; }
.ir-acard b { display: block; font-family: var(--p-content); font-size: 16px; color: var(--p-ink); line-height: 1.6; margin-bottom: 8px; }
.ir-go { font-size: 11px; color: var(--p-ink3); }
.ir-note { font-size: 12px; color: var(--p-ink3); margin-top: 12px; }
.ir-err { font-size: 12px; color: #9a2c2c; margin-top: 12px; }
.ir-back { display: inline-block; background: none; border: none; padding: 0 0 10px; font-size: 13px; color: var(--p-ink3); cursor: pointer; letter-spacing: .04em; }
.ir-back:hover { color: var(--p-primary); }
.ir-meta { font-size: 11px; color: var(--p-ink3); margin-bottom: 14px; }
.ir-sec-title { font-family: var(--p-content); font-size: 15px; font-weight: 700; color: var(--p-primary); letter-spacing: .04em; margin-bottom: 8px; }
.ir-sec-body { font-family: var(--p-content); font-size: 14px; line-height: 2; color: var(--p-ink2); white-space: pre-wrap; margin: 0; }
.ir-cited { margin-top: 14px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ir-cap { font-size: 10px; color: var(--p-ink3); letter-spacing: .1em; }
.ir-chip { font-size: 10px; border: 1px solid var(--p-line2); border-radius: 999px; padding: 1px 8px; color: var(--p-ink2); }
</style>
