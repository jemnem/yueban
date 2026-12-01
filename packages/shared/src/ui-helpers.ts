/** 界面工具单一来源：权威标签、剪贴板复制。
 * 管理端与门户（经 @shared 别名）共同依赖；改这里 = 两端同时生效。 */

// 权威等级标签：0 未评/缺失回落「低」（与后端 authority_level 1-4 对应）
export const AUTHORITY_LABELS = ['', '低', '中', '高', '超'] as const

export function authorityLabel(n?: number | null): string {
  return AUTHORITY_LABELS[n ?? 0] ?? '低'
}

/** 复制文本到剪贴板：优先 Clipboard API（安全上下文），
 * 非安全上下文（http 内网/老 WebView）回落 execCommand。返回是否成功。 */
export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    // fallback: execCommand 需要一个选中态的输入元素
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      ta.remove()
      return true
    } catch {
      return false
    }
  }
}
