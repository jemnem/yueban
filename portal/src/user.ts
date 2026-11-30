/** 匿名身份（spec: zhihu-oauth）：uuid 存 localStorage，与共享 beacon.ts 共用同一 key（进度口径一致） */
const KEY = 'sb_uuid'

export function getAnonUuid(): string {
  let v = localStorage.getItem(KEY)
  if (!v) {
    v = crypto.randomUUID().replace(/-/g, '')
    localStorage.setItem(KEY, v)
  }
  return v
}
