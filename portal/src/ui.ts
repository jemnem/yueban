import { ref } from 'vue'

// 全局轻提示（跨页面共用，避免每个页面自持一份）
export const toast = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
export function notify(msg: string) {
  toast.value = msg
  clearTimeout(timer)
  timer = setTimeout(() => (toast.value = ''), 2200)
}
