/** 跨页会话传递：游玩页 → 结局页（内存优先，localStorage 兜底刷新场景） */
export interface LastEnding {
  lessonId: string
  title: string
  charName: string
  endingId: string
  endingTitle: string
  endingSub: string
  tone: string
  real: boolean
  fate: number
  decisions: { no: number; title: string }[]
}

const KEY = 'sb_last_ending'

const keyOf = (lessonId: string) => {
  // 绑定匿名身份：同设备换 uuid（或他人使用）读不到上一个人的结局卡（P2 泄漏修复）
  let u = ''
  try { u = localStorage.getItem('sb_uuid') || '' } catch { /* 私密模式 */ }
  return `${KEY}:${u}`
}

export function setLastEnding(e: LastEnding) {
  last = e
  try { localStorage.setItem(keyOf(e.lessonId), JSON.stringify(e)) } catch { /* 私密模式静默 */ }
}

export function takeLastEnding(lessonId: string): LastEnding | null {
  if (last && last.lessonId === lessonId) return last
  try {
    const key = keyOf(lessonId)
    const raw = localStorage.getItem(key)
    if (raw) {
      const e = JSON.parse(raw) as LastEnding
      if (e.lessonId === lessonId) {
        // 读后即焚：结局卡属一次性会话数据，残留会让换剧本后直达 /end 显示旧结局
        try { localStorage.removeItem(key) } catch { /* 忽略 */ }
        return e
      }
    }
  } catch { /* 损坏数据忽略 */ }
  return null
}

let last: LastEnding | null = null
