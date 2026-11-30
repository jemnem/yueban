import { ref } from 'vue'

// 跨页 UI 状态：沙盘/剧本杀页数据就绪时 App 壳隐藏顶部导航（对应旧版 masthead v-if 条件）
export const sandboxReady = ref(false)
export const scriptReady = ref(false)
