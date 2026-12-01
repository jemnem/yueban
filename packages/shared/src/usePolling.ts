/** 轮询 composable（单一来源）：统一「setInterval + 组件卸载自动清理」。
 *
 * 收编原先散落各页面的 8 处手写轮询，根治「离页忘清定时器」这类泄漏
 * （如 InquiryBoard 曾有的 2s 轮询离页仍打接口）。
 *
 * 用法：
 *   const { start, stop } = usePolling()
 *   start(async () => {
 *     const r = await getXxx(id)
 *     if (done(r)) { stop(); await afterDone() }
 *   }, 2000)
 *
 * tick 返回 true 也会停止轮询；tick 抛错不中断轮询（沿用各页「轮询容错」语义）；
 * 组件卸载自动 stop，无需每页手写 onBeforeUnmount。
 */
import { onBeforeUnmount } from 'vue'

export function usePolling() {
  let timer: ReturnType<typeof setInterval> | null = null

  function stop() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  function start(tick: () => Promise<boolean | void> | boolean | void, ms = 2000) {
    stop()
    timer = setInterval(async () => {
      try {
        if ((await tick()) === true) stop()
      } catch { /* 轮询容错，下次再取 */ }
    }, ms)
  }

  onBeforeUnmount(stop)
  return { start, stop }
}
