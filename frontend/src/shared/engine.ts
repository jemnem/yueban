// 沙盘结算引擎：纯函数（类型契约 = sandbox_json schema，spec: sandbox-content）
// 渲染无关；正史判定/结局规则与 backend sandbox_checks.py 同语义

export interface SandboxBar { id: string; name: string; v: number; color: string }
export interface SandboxOpt {
  label: string; seal: string; hist: boolean; basis: string; source_idx: number[]
  deltas?: Record<string, number>; scene?: string; end?: string
}
export interface SandboxNode {
  id: string; stage: number; owner: string; ownerName: string; title: string; lead: string; seal: string
  place?: string; anchored?: boolean
  x?: number; y?: number; opts: SandboxOpt[]
}
export interface SandboxEnding { id: string; title: string; sub: string; tone: string; rule: string; real?: boolean }
export interface SandboxSource { id: number; title: string; author: string; excerpt: string; authority_level: number }
export interface SandboxData {
  meta: { title: string; era: string }
  palette: Record<string, string>
  terrain?: { river?: { label: string; y: number } }
  timeLabels: string[]
  intro: string
  src: string
  bars: SandboxBar[]
  realEnd: Record<string, number>
  realEndingId?: string
  nodes: SandboxNode[]
  endings: SandboxEnding[]
  review: string[]
  theme?: string
}

export interface SandboxStep { nodeId: string; optIdx: number; opt: SandboxOpt; snapshot: { bars: Record<string, number>; scene: string | null } }

export const CANVAS = { w: 1240, h: 560 }

/** 节点自动布局：
 * 1. 节点声明了 place（地点名）→ 锚定到地形对应地点坐标（关口发生在哪里，节点就在哪里）
 * 2. 未声明 → 按 stage 均分；有河流时上下岸交错
 * 关口标题统一画在顶部标尺条（渲染层负责），地图中部留给地形与节点 */
export function layoutNodesWith(nodes: SandboxNode[], riverY: number | null = null): SandboxNode[] {
  // 示意图模式：按 stage 顺序均分布局（防御性排序——LLM 输出乱序也不允许关卡乱序显示）
  const ordered = [...nodes].sort((a, b) => (a.stage ?? 0) - (b.stage ?? 0))
  const n = ordered.length
  const laid = ordered.map((nd, i) => ({
    ...nd,
    x: nd.x ?? (n === 1 ? 620 : 220 + (i * 780) / (n - 1)),
    y: nd.y ?? (riverY !== null ? (i % 2 === 0 ? 170 : 400) : 260),
    stage: nd.stage ?? i + 1,
  }))
  // 节点最小间距疏散（示意布局内部一致性；地理语义已随真实投影下线）
  const MIN_GAP = 190
  const byX = [...laid].sort((a, b) => a.x! - b.x!)
  let prev = -Infinity
  for (const nd of byX) { nd.x = Math.max(nd.x!, prev + MIN_GAP); prev = nd.x }
  const dx = byX.reduce((a, nd) => a + nd.x!, 0) / byX.length -
    laid.reduce((a, nd) => a + (nd.x || 0), 0) / laid.length
  for (const nd of laid) nd.x = nd.x! - dx
  return laid
}


export function riverOf(data: SandboxData): number | null {
  return data.terrain?.river?.y ?? null
}

export function barsOf(data: SandboxData): Record<string, number> {
  return Object.fromEntries(data.bars.map((b) => [b.id, b.v]))
}

export function applyDeltas(bars: Record<string, number>, deltas?: Record<string, number>) {
  for (const [id, d] of Object.entries(deltas || {})) if (id in bars) bars[id] = Math.max(0, bars[id] + d)
}

export function judgeEnding(data: SandboxData, values: Record<string, number>): SandboxEnding {
  for (const e of data.endings) {
    if (evalRule(e.rule, values)) return e
  }
  return data.endings[data.endings.length - 1]
}

export function evalRule(expr: string, values: Record<string, number>): boolean {
  if (expr === "always") return true
  if (!expr || !/^[\w\s>=<!&|()+-]*$/.test(expr)) return false
  // JS 原生支持 && ||，与后端 Python 语义一致
  for (const tok of expr.match(/[A-Za-z_]+/g) || []) {
    if (!["and", "or", "not"].includes(tok) && !(tok in values)) return false
  }
  try {
    const fn = new Function(...Object.keys(values), `return (${expr});`)
    return !!fn(...Object.values(values))
  } catch {
    return false
  }
}

export function timeLabel(labels: string[], v: number): string {
  return (labels || ["", "", "", ""])[Math.min(3, Math.max(0, Math.floor(v / 25)))]
}

export function deltasText(data: SandboxData, opt: SandboxOpt): string {
  return Object.entries(opt.deltas || {})
    .filter(([, d]) => d)
    .map(([id, d]) => {
      const b = data.bars.find((x) => x.id === id)
      if (!b) return ""
      return `${b.name.slice(0, 2)}${d > 0 ? "▲" : "▼"}${Math.abs(d)}`
    })
    .join("　")
}

/** 复盘三问：事件专属 + 按学生行为动态生成的第三问 */
export function buildReview(data: SandboxData, path: SandboxStep[]): string[] {
  const nonHist = path.filter((p) => !p.opt.hist).length
  const third = nonHist
    ? `你改写了 ${nonHist} 处正史选择。这些「更稳妥」的选项，为什么历史上的当事人没有选？`
    : "你全程走了正史之路。若你是当时的当事人，哪一步最让你犹豫？"
  return [...(data.review || []), third]
}

// ---------- 剧本杀播放引擎（单语义来源，spec: add-script-branch-canvas D3）----------
// 幕推进（goto 跳转/缺省顺序后继）与结局结算（goto 指定结局优先 → fate 规则兜底）只在这里实现，
// portal 游玩页与管理端演练页同源消费；与 backend script_checks.py 的 act_id/goto 语义一致。

export interface ScriptChoice {
  label: string; seal: string; plausible: boolean; outcome_hint?: string; source_idx?: number[]
  deltas?: Record<string, number>; goto?: string
}
export interface ScriptAct {
  id?: string; character_id: string; no: number; title?: string; scene?: string
  anchor_year?: string; choices: ScriptChoice[]
}
export interface ScriptEnding {
  id: string; character_id: string; title: string; sub?: string; tone?: string; rule: string; real?: boolean
}
export interface ScriptData {
  meta?: Record<string, string>; timeline?: { no: number; year: string; event: string; source_idx?: number[] }[]
  characters?: { id: string; name: string; identity?: string; situation?: string; knows?: string; real_choice?: string }[]
  acts: ScriptAct[]; branches?: Record<string, string>; endings: ScriptEnding[]
}

/** 幕稳定节点 id：显式 id 优先，缺省 {character_id}-a{no}（与后端 script_checks.act_id 同推导） */
export function actId(a: { id?: string; character_id: string; no: number }): string {
  return a.id?.trim() || `${a.character_id}-a${a.no}`
}

/** 该角色的专属剧情线（按 no 升序） */
export function myActsOf(script: ScriptData, charId: string): ScriptAct[] {
  return (script.acts || []).filter((a) => a.character_id === charId).sort((a, b) => (a.no || 0) - (b.no || 0))
}

export type Advance =
  | { kind: "act"; act: ScriptAct; index: number }  // index：目标幕在该角色线内的 1-based 序（跨线/游离幕为 0）
  | { kind: "ending"; ending: ScriptEnding }        // goto 指定结局（老师编排优先于 fate 规则）
  | { kind: "settle" }                              // 线尾缺省 → 按 fate 结算

/** 幕推进：当前幕选择 choiceIdx 后的下一站。goto 目标幕 / 提前终局 / 缺省顺序后继；
 * 缺省且已是线尾 → settle（fate 结算）。悬空 goto 按缺省后继兜底（后端校验 fail-closed，前端不硬崩）。 */
export function advance(script: ScriptData, charId: string, cur: ScriptAct, choiceIdx: number): Advance {
  const mine = myActsOf(script, charId)
  const goto = script ? (cur.choices?.[choiceIdx]?.goto || "").trim() : ""
  if (goto.startsWith("ending:")) {
    const ending = (script.endings || []).find((e) => e.id === goto.slice("ending:".length))
    if (ending) return { kind: "ending", ending }
  } else if (goto) {
    const target = (script.acts || []).find((a) => actId(a) === goto)
    if (target) return { kind: "act", act: target, index: mine.findIndex((a) => actId(a) === goto) + 1 }
  }
  const i = mine.findIndex((a) => actId(a) === actId(cur))
  if (i >= 0 && i + 1 < mine.length) return { kind: "act", act: mine[i + 1], index: i + 2 }
  return { kind: "settle" }
}

/** fate 结算：该角色结局池按序首条命中（与后端 judge_ending 同语义），空池返回 null */
export function settleEnding(script: ScriptData, charId: string, fate: number): ScriptEnding | null {
  const es = (script.endings || []).filter((e) => e.character_id === charId)
  if (!es.length) return null
  return es.find((e) => evalRule(e.rule || "always", { fate })) || es[es.length - 1]
}

/** 选择后果文案（branches 键 {character_id}:{幕no}:{选项序号}；portal 曾因键错位恒显兜底文案） */
export function branchText(script: ScriptData, act: ScriptAct, choiceIdx: number): string {
  return (script.branches || {})[`${act.character_id}:${act.no}:${choiceIdx}`] || ""
}

export interface BranchCheck { issues: string[]; warnings: string[] }

/** 分支结构校验（画布实时面板用，与 backend script_checks.check_branches 同语义）：
 * fail-closed：幕 id 重复 / goto 悬空 / 出边成环（死路）；警告：孤儿幕、跨线跳转、跨角色结局。 */
export function branchIssues(script: ScriptData): BranchCheck {
  const acts = script.acts || []
  const endings = script.endings || []
  const issues: string[] = []
  const warnings: string[] = []
  const ids = acts.map((a) => actId(a))
  const dups = ids.filter((i, k) => ids.indexOf(i) !== k)
  if (dups.length) issues.push(`幕 id 重复: ${[...new Set(dups)]}`)
  const idSet = new Set(ids)
  const charOf = new Map(acts.map((a) => [actId(a), a.character_id]))
  const endingIds = new Set(endings.map((e) => e.id))
  const endingChar = new Map(endings.map((e) => [e.id, e.character_id]))

  const edges = new Map<string, Array<{ kind: "act" | "ending"; id: string } | null>>()
  const lines = new Map<string, ScriptAct[]>()
  for (const a of acts) {
    const arr = lines.get(a.character_id) || []
    arr.push(a)
    lines.set(a.character_id, arr)
  }
  for (const [cid, alist] of lines) {
    const seq = [...alist].sort((a, b) => (a.no || 0) - (b.no || 0))
    seq.forEach((a, k) => {
      const out: Array<{ kind: "act" | "ending"; id: string } | null> = []
      for (const o of a.choices || []) {
        const g = (o.goto || "").trim()
        if (!g) {
          out.push(k + 1 < seq.length ? { kind: "act", id: actId(seq[k + 1]) } : null)
        } else if (g.startsWith("ending:")) {
          const eid = g.slice("ending:".length)
          if (!endingIds.has(eid)) issues.push(`幕${actId(a)} 选择 goto 悬空结局: ${g}`)
          else if (endingChar.get(eid) && endingChar.get(eid) !== cid) warnings.push(`幕${actId(a)} goto 指向他角色结局: ${g}`)
          out.push(null)
        } else if (idSet.has(g)) {
          if (charOf.get(g) !== cid) warnings.push(`幕${actId(a)} goto 跨角色线跳转 → ${g}`)
          out.push({ kind: "act", id: g })
        } else {
          issues.push(`幕${actId(a)} 选择 goto 目标不存在: ${g}`)
          out.push(null)
        }
      }
      edges.set(actId(a), out)
    })
  }
  // 死路：act→act 出边成环
  const color = new Map<string, number>()
  const dfs = (u: string): string | null => {
    color.set(u, 1)
    for (const t of edges.get(u) || []) {
      if (!t || t.kind !== "act") continue
      const c = color.get(t.id) || 0
      if (c === 1) return t.id
      if (c === 0) {
        const cyc = dfs(t.id)
        if (cyc) return cyc
      }
    }
    color.set(u, 2)
    return null
  }
  for (const aid of edges.keys()) {
    if ((color.get(aid) || 0) === 0) {
      const cyc = dfs(aid)
      if (cyc) { issues.push(`死路：出边成环于幕${cyc}（存在永不抵达结局的路径）`); break }
    }
  }
  // 孤儿幕：从各线首幕出发不可达
  const seen = new Set<string>()
  const stack = [...lines.values()].map((alist) => actId([...alist].sort((a, b) => (a.no || 0) - (b.no || 0))[0]))
  while (stack.length) {
    const u = stack.pop()!
    if (seen.has(u)) continue
    seen.add(u)
    for (const t of edges.get(u) || []) if (t && t.kind === "act" && !seen.has(t.id)) stack.push(t.id)
  }
  const orphans = ids.filter((i) => !seen.has(i))
  if (orphans.length) warnings.push(`孤儿幕（不可达，仅提示不阻断）: ${orphans}`)
  return { issues, warnings }
}
