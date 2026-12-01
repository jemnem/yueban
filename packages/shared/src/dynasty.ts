// 朝代归类元数据（门户筛选轴）：与后端 app/dynasty.py 的枚举保持同序同值。
// catalog 下发的 dynasty 为枚举 id；本表负责 id → 显示名/分组 的映射与展示顺序。
export interface DynastyMeta { id: string; label: string; group: string }

export const DYNASTIES: DynastyMeta[] = [
  { id: 'xianqin', label: '先秦', group: '上古至秦汉' },
  { id: 'qinhan', label: '秦汉', group: '上古至秦汉' },
  { id: 'sanguo', label: '三国两晋', group: '上古至秦汉' },
  { id: 'nanbei', label: '南北朝', group: '中古' },
  { id: 'suitang', label: '隋唐', group: '中古' },
  { id: 'wudai', label: '五代十国', group: '中古' },
  { id: 'song', label: '宋', group: '近世' },
  { id: 'yuan', label: '元', group: '近世' },
  { id: 'ming', label: '明', group: '近世' },
  { id: 'qing', label: '清', group: '近世' },
  { id: 'modern', label: '近现代', group: '近现代' },
  { id: 'other', label: '其他', group: '其他' }, // 人工兜底项，不参与自动归类
]

const DYNASTY_LABELS = new Map(DYNASTIES.map((d) => [d.id, d.label]))

export const dynastyLabel = (id: string): string => DYNASTY_LABELS.get(id) || id
