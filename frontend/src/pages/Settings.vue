<script setup lang="ts">
// 系统配置（任务 3）：三组档案卡（LLM/知乎/运行），逐字段 PUT 只发改过的；密钥只写不读
// 视觉：纸面排印设计系统——卷宗卡片 + 红编号块 + 底纹线输入 + 朱印保存
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getSettings, testLlmConfig, testZhihuConfig, updateSetting } from '../api'

interface Item { value: string | number; is_secret: boolean; db_override: boolean; env_override: boolean; masked: boolean; has_value: boolean }
interface Meta { label: string; secret?: boolean; int?: boolean; tip?: string }

const GROUPS: { key: string; no: string; title: string; note: string; fields: Record<string, Meta> }[] = [
  {
    key: 'llm', no: '壹', title: '大语言模型', note: 'OpenAI 兼容协议 · 生成管线的心脏',
    fields: {
      llm_base_url: { label: 'API 端点', tip: 'OpenAI 兼容协议端点' },
      llm_api_key: { label: 'API Key', secret: true },
      llm_model: { label: '默认模型', tip: '全部 agent 的默认模型' },
      llm_models_json: { label: 'Per-agent 覆盖', tip: 'JSON；键 = agent 名，未映射走默认模型' },
      llm_thinking: { label: '思考模式', tip: 'enabled / disabled / auto；其他端点留空忽略' },
      llm_timeout: { label: '超时（秒）', int: true, tip: 'JSON 非流式调用' },
      llm_stream_timeout: { label: '流式超时（秒）', int: true, tip: '长文本流式生成' },
    },
  },
  {
    key: 'zhihu', no: '贰', title: '知乎开放平台', note: '素材采集 · 额度与密钥',
    fields: {
      zhihu_api_base_url: { label: 'API 端点' },
      zhihu_access_secret: { label: 'Access Secret', secret: true },
      zhihu_quota: { label: '额度上限', int: true, tip: '站内检索次数上限' },
    },
  },
  {
    key: 'run', no: '叁', title: '运行', note: '并发与稳定性',
    fields: {
      max_concurrent_generations: { label: '最大并发生成数', int: true, tip: '同时进行的生成任务数' },
    },
  },
]

const groups = ref<Record<string, Record<string, Item>>>({})
// 表单值（一律字符串便于编辑）；orig 记载入时的值，保存时只发改过的
const form = reactive<Record<string, string>>({})
const orig = reactive<Record<string, string>>({})
const saving = ref(false)
const loading = ref(false)
const reveal = reactive<Record<string, boolean>>({}) // 密钥明文切换（只影响新输入，服务端永不回显）

async function load() {
  loading.value = true
  try {
    const d = await getSettings()
    groups.value = d.groups
    for (const g of GROUPS) {
      for (const key of Object.keys(g.fields)) {
        const item: Item | undefined = d.groups[g.key]?.[key]
        if (!item) continue
        form[key] = item.is_secret ? '' : String(item.value ?? '') // 密钥不回显，留空=不修改
        orig[key] = form[key]
      }
    }
  } catch { /* 401 已由 api.ts 踢回登录页；其余静默 */ }
  loading.value = false
}

const isInt = (key: string) => GROUPS.some(g => g.fields[key]?.int)
const isDirty = (gkey: string, key: string) => {
  const it = groups.value[gkey]?.[key]
  if (!it) return false
  if (it.is_secret) return !!form[key].trim() // 密钥：填了新值即视为改动
  return form[key] !== orig[key]
}
const dirtyCount = computed(() => GROUPS.reduce((n, g) =>
  n + Object.keys(g.fields).filter(k => isDirty(g.key, k)).length, 0))

async function save() {
  const changed: { key: string; value: string }[] = []
  for (const g of GROUPS) {
    for (const key of Object.keys(g.fields)) {
      if (!isDirty(g.key, key)) continue
      if (g.fields[key].secret && !form[key].trim()) continue // 密钥留空=不修改
      changed.push({ key, value: form[key] })
    }
  }
  if (!changed.length) { ElMessage.info('没有修改'); return }
  saving.value = true
  try {
    for (const { key, value } of changed) {
      if (isInt(key)) {
        if (!/^-?\d+$/.test(value.trim())) {
          ElMessage.error(`${key} 必须是整数`); return
        }
        await updateSetting(key, parseInt(value, 10))
      } else {
        await updateSetting(key, value)
      }
    }
    ElMessage.success('已保存，配置即时生效')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

// 连通性测试（大模型 / 知乎）：用生效配置发最小请求，结果就地显示
const testing = ref('')
const testResult = ref<Record<string, { ok: boolean; message: string; latency_ms?: number }>>({})

async function runTest(group: string) {
  testing.value = group
  testResult.value[group] = { ok: false, message: '' }
  try {
    const r = group === 'llm' ? await testLlmConfig() : await testZhihuConfig()
    testResult.value[group] = r
  } catch (e: any) {
    testResult.value[group] = { ok: false, message: e?.message || '请求失败' }
  } finally {
    testing.value = ''
  }
}

onMounted(load)
</script>

<template>
  <section class="cfg">
    <header class="cfg-head">
      <p class="kicker">卷宗 · 系统配置</p>
      <h2 class="title">运行参数</h2>
    </header>

    <div v-loading="loading" class="cfg-body">
      <section v-for="g in GROUPS" :key="g.key" class="dossier">
        <div class="dossier-head">
          <span class="no">{{ g.no }}</span>
          <div class="dossier-cap">
            <h3 class="dossier-title">{{ g.title }}</h3>
            <span class="dossier-note">{{ g.note }}</span>
          </div>
          <button
            v-if="g.key === 'llm' || g.key === 'zhihu'" class="test-btn" type="button"
            :disabled="testing === g.key" @click="runTest(g.key)"
          >{{ testing === g.key ? '测试中…' : '测试连接' }}</button>
        </div>
        <p v-if="testResult[g.key]" class="test-result" :data-ok="testResult[g.key].ok ? '' : undefined">
          {{ testResult[g.key].ok ? '✓' : '✗' }} {{ testResult[g.key].message }}
          <span v-if="testResult[g.key].latency_ms != null" class="test-latency">{{ testResult[g.key].latency_ms }}ms</span>
        </p>

        <div class="rows">
          <div v-for="(meta, key) in g.fields" :key="key" class="row" :data-dirty="isDirty(g.key, key) ? '' : undefined">
            <div class="row-label">
              <span class="lbl">{{ meta.label }}</span>
              <span v-if="meta.secret" class="chip secret">密</span>
              <span v-if="groups[g.key]?.[key]?.env_override" class="chip env">env 覆盖中</span>
              <span v-else-if="groups[g.key]?.[key]?.db_override" class="chip custom">自定义</span>
            </div>

            <div class="row-input">
              <input
                v-if="!meta.secret"
                v-model="form[key]"
                :class="{ num: meta.int }"
                :placeholder="meta.tip || ''"
                autocomplete="off"
                spellcheck="false"
              />
              <div v-else class="secret-wrap">
                <input
                  v-model="form[key]"
                  :type="reveal[key] ? 'text' : 'password'"
                  placeholder="留空不修改"
                  autocomplete="new-password"
                  spellcheck="false"
                />
                <button class="eye" type="button" @click="reveal[key] = !reveal[key]">{{ reveal[key] ? '隐' : '视' }}</button>
              </div>
            </div>

            <div class="row-meta">
              <span v-if="meta.secret && groups[g.key]?.[key]?.has_value" class="mask-hint">
                已配置 · {{ groups[g.key][key].value }}
              </span>
            </div>
          </div>
        </div>
      </section>

      <footer class="cfg-foot">
        <span class="dirty-note">
          {{ dirtyCount ? `已改动 ${dirtyCount} 项，待保存` : '与生效配置一致' }}
        </span>
        <button class="save-seal" :disabled="saving || !dirtyCount" @click="save">
          {{ saving ? '保存中…' : '保存修改' }}
        </button>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.cfg { width: min(880px, 94%); margin: 0 auto; padding: var(--space-5) 0 var(--space-7); }
.cfg-head { margin-bottom: var(--space-4); }
.kicker { margin: 0; font-size: var(--text-xs); letter-spacing: 0.3em; color: var(--ink3); }
.title { margin: var(--space-1) 0 var(--space-2); font-family: var(--font-content); font-size: var(--text-xl); font-weight: 900; color: var(--ink); letter-spacing: 0.08em; }
.title::after { content: ''; display: block; width: 56px; height: 3px; margin-top: var(--space-2); background: var(--primary); }

/* —— 卷宗卡 —— */
.dossier {
  background: var(--paper2);
  border: 1px solid var(--line);
  border-top: 3px solid var(--primary);
  padding: var(--space-4) var(--space-5) var(--space-3);
  margin-bottom: var(--space-4);
  box-shadow: 0 1px 0 var(--line);
}
.dossier-head { display: flex; align-items: baseline; gap: var(--space-3); padding-bottom: var(--space-3); border-bottom: 1px dashed var(--line2); margin-bottom: var(--space-2); }
.no {
  flex: 0 0 auto; width: 34px; height: 34px; display: flex; align-items: center; justify-content: center;
  background: var(--primary); color: #fff; font-family: var(--font-content); font-size: 16px; font-weight: 700;
  border-radius: 3px; transform: translateY(4px);
}
.dossier-cap { display: flex; align-items: baseline; gap: var(--space-3); flex-wrap: wrap; }
.dossier-title { margin: 0; font-family: var(--font-content); font-size: var(--text-lg); font-weight: 700; color: var(--ink); }
.dossier-note { font-size: var(--text-xs); color: var(--ink3); letter-spacing: 0.08em; }

/* —— 字段行：三栏（标签 / 输入 / 旁注）—— */
.rows { display: flex; flex-direction: column; }
.row {
  display: grid; grid-template-columns: 180px 1fr auto; align-items: center; gap: var(--space-3);
  padding: var(--space-2) var(--space-1);
  border-bottom: 1px solid color-mix(in srgb, var(--line) 60%, transparent);
  border-left: 3px solid transparent;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.row:last-child { border-bottom: none; }
.row[data-dirty] { border-left-color: var(--gold); background: color-mix(in srgb, var(--gold) 6%, transparent); }
.row-label { display: flex; align-items: center; gap: var(--space-2); }
.lbl { font-family: var(--font-content); font-size: var(--text-base); font-weight: 600; color: var(--ink); }
.chip { font-size: 11px; padding: 1px 6px; border-radius: 2px; letter-spacing: 0.1em; flex: 0 0 auto; }
.chip.secret { color: #fff; background: var(--secondary); }
.chip.custom { color: var(--primary); border: 1px solid var(--primary); background: transparent; }

.row-input input {
  width: 100%; box-sizing: border-box;
  background: transparent; border: none; border-bottom: 1px solid var(--line2);
  padding: 6px 2px; font-family: var(--font-ui); font-size: var(--text-base); color: var(--ink);
  transition: border-color var(--transition-fast);
}
.row-input input.num { font-variant-numeric: tabular-nums; }
.row-input input::placeholder { color: var(--ink3); opacity: 0.7; font-size: var(--text-sm); }
.row-input input:focus { outline: none; border-bottom-color: var(--primary); }
.secret-wrap { position: relative; }
.secret-wrap input { padding-right: 44px; letter-spacing: 0.12em; }
.eye {
  position: absolute; right: 0; top: 50%; transform: translateY(-50%);
  border: 1px solid var(--line2); background: transparent; color: var(--ink3);
  font-size: 12px; padding: 1px 7px; cursor: pointer; border-radius: 2px;
  transition: color var(--transition-fast), border-color var(--transition-fast);
}
.eye:hover { color: var(--primary); border-color: var(--primary); }

.row-meta { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; min-width: 130px; }
.mask-hint { font-size: 12px; color: var(--ink3); font-variant-numeric: tabular-nums; }
.test-btn { border: 1px solid var(--primary); background: transparent; color: var(--primary); font-size: 12px; padding: 4px 12px; cursor: pointer; letter-spacing: .08em; transition: background .2s; }
.test-btn:hover:not(:disabled) { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.test-btn:disabled { opacity: .5; cursor: wait; }
.test-result { margin: -4px 0 10px; font-size: 12px; color: var(--ink3, #8c8278); }
.test-result[data-ok] { color: #2e7d43; }
.test-result:not([data-ok]) { color: #c0392b; }
.test-latency { opacity: .6; margin-left: 6px; }
.chip.env { border-color: #b8860b; color: #b8860b; }
.env-hint { color: #b8860b; }

/* —— 页脚：改动计数 + 朱印保存 —— */
.cfg-foot {
  position: sticky; bottom: var(--space-3); display: flex; align-items: center; justify-content: space-between;
  background: color-mix(in srgb, var(--bg) 92%, transparent); backdrop-filter: blur(4px);
  border: 1px solid var(--line); padding: var(--space-2) var(--space-4);
}
.dirty-note { font-size: var(--text-sm); color: var(--ink2); }
.save-seal {
  border: none; cursor: pointer; padding: 10px 28px;
  background: var(--primary); color: #fff;
  font-family: var(--font-content); font-size: var(--text-base); font-weight: 700; letter-spacing: 0.2em;
  border-radius: 3px; box-shadow: 2px 2px 0 color-mix(in srgb, var(--primary) 40%, transparent);
  transition: transform var(--transition-fast), box-shadow var(--transition-fast), opacity var(--transition-fast);
}
.save-seal:hover:not(:disabled) { transform: translate(-1px, -1px); box-shadow: 3px 3px 0 color-mix(in srgb, var(--primary) 40%, transparent); }
.save-seal:active:not(:disabled) { transform: translate(1px, 1px); box-shadow: 1px 1px 0 color-mix(in srgb, var(--primary) 40%, transparent); }
.save-seal:disabled { opacity: 0.45; cursor: not-allowed; }

/* —— 窄屏：三栏改竖排 —— */
@media (max-width: 720px) {
  .row { grid-template-columns: 1fr; gap: var(--space-1); }
  .row-meta { align-items: flex-start; flex-direction: row; gap: var(--space-3); }
  .dossier { padding: var(--space-3); }
}
</style>

