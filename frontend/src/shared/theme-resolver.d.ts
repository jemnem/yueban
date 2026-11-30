declare module '*theme-resolver.mjs' {
  export function resolveTheme(lesson: any, themes: Record<string, any>): Record<string, string>
  export function loadThemes(themeJsons: any[]): Record<string, any>
  export function applyTheme(tokens: Record<string, string>, root?: HTMLElement): Record<string, string>
}
