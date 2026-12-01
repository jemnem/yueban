// 主题解析器：渲染器唯一取 token 的入口（spec: theme-library · 渲染器消费 token / 旧数据兼容）
// 用法：const tokens = resolveTheme(lesson, THEMES); 然后逐项写入 CSS 变量。
// 规则：lesson.theme.id 缺失 / 库外 id / 解析异常 -> 回退 default；渲染器不感知课题名。

export type ThemeTokens = Record<string, string>
export type Theme = { id: string; tokens: ThemeTokens; [k: string]: unknown }

export function loadThemes(themeJsons: Theme[]): Record<string, Theme> {
  // themeJsons: [{ id, tokens, ... }] -> { id: theme }
  return Object.fromEntries(themeJsons.map((t) => [t.id, t]))
}

export function applyTheme(tokens: ThemeTokens, root: HTMLElement = document.documentElement): ThemeTokens {
  root.style.setProperty('--bg', tokens.bg)
  root.style.setProperty('--primary', tokens.primary)
  root.style.setProperty('--secondary', tokens.secondary)
  root.style.setProperty('--ink', tokens.ink)
  // ornament 由渲染组件按路径加载 SVG 母题，不设颜色变量
  return tokens
}

export function resolveTheme(lesson: { theme?: { id?: string } } | null | undefined,
                             themes: Record<string, Theme>): ThemeTokens {
  const id = lesson && lesson.theme && lesson.theme.id
  if (id && themes[id] && themes[id].tokens) return themes[id].tokens
  return themes['default'].tokens // 缺省/无效 -> default（旧数据兼容）
}
