<script setup lang="ts">
// 产物审核操作条（spec: product-review-gate 重整模型）：
// 紧凑单行：状态徽标 + 操作按钮；"重新生成"点击弹出对话框填提示词，确认后才生成。
// 内嵌在各产物页面原有预览之上——pending：通过/重新生成；approved：撤回/重新生成。
import { ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { approveProduct, regenerateProduct, rejectProduct, withdrawProduct } from '../api'

const props = defineProps<{ lessonId: string; product: string; status: string }>()
const emit = defineEmits<{ (e: 'changed'): void }>()

const dialogOpen = ref(false)
const note = ref('')
const mode = ref<'patch' | 'rewrite'>('patch')
const busy = ref(false)

const STATUS_TAG: Record<string, string> = {
  pending_review: '待审核',
  approved: '已通过',
  generating: '生成中…',
}

async function run(fn: () => Promise<any>, okMsg: string) {
  if (busy.value) return
  busy.value = true
  try {
    await fn()
    ElMessage.success(okMsg)
    note.value = ''; dialogOpen.value = false
    emit('changed')
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onApprove = () => run(async () => {
  await approveProduct(props.lessonId, props.product)
}, '已通过审核')

const onRegenerate = () => {
  const n = note.value.trim()
  if (!n) { ElMessage.warning('请填写重新生成的提示词'); return }
  run(async () => {
    await regenerateProduct(props.lessonId, props.product, n,
      props.product === 'content' ? 'rewrite' : mode.value)
  }, '已发起重新生成')
}

const onWithdraw = async () => {
  if (busy.value) return
  try {
    await ElMessageBox.confirm('确认撤回？产物将回到待审核状态，对用户立即隐藏（内容保留）。', '撤回产物',
      { confirmButtonText: '撤回', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  run(async () => { await withdrawProduct(props.lessonId, props.product) }, '已撤回，回到待审核')
}
</script>
<template>
  <div class="pra">
    <span class="pra-status" :data-status="status">{{ STATUS_TAG[status] || '' }}</span>
    <div class="pra-btns">
      <el-button v-if="status === 'pending_review'" type="primary" size="small"
        @click="onApprove" :disabled="busy">审核通过</el-button>
      <el-button size="small" @click="dialogOpen = true"
        :disabled="busy || status === 'generating'">重新生成…</el-button>
      <el-button v-if="status === 'approved'" size="small" @click="onWithdraw" :disabled="busy">撤回</el-button>
    </div>

    <!-- 重新生成对话框：填提示词 → 确认后才生成 -->
    <el-dialog v-model="dialogOpen" title="重新生成" width="520px" append-to-body class="pra-dialog">
      <el-radio-group v-if="product !== 'content'" v-model="mode" style="margin-bottom:12px">
        <el-radio value="patch">局部调整</el-radio>
        <el-radio value="rewrite">重新生成</el-radio>
      </el-radio-group>
      <p v-if="product !== 'content'" class="pra-hint" style="margin:0 0 10px">
        {{ mode === 'patch'
          ? '以当前内容为基底，只改提示词点名的部分，其余尽量保持原样。'
          : '丢弃当前内容结构，基于素材底座重新生成。' }}
      </p>
      <el-input v-model="note" type="textarea" :rows="4" maxlength="300" show-word-limit
        placeholder="修改指令（选填）：填了会作为全局提示词贯穿本次生成的每个环节；不填按默认方式重做" />
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :disabled="busy || !note.trim()" @click="onRegenerate">确认生成</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* 与页面主题同源：纸色底、墨色字、金色点缀；宽度对齐导航内容边界（--content-max） */
.pra {
  --el-color-primary: var(--gold, #a86b1d);
  max-width: var(--content-max, 1200px);
  margin: 0 auto 14px;
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  background: var(--paper2, #faf7ef);
  border: 1px solid var(--line2, #c9bfa9);
  border-radius: 10px;
  padding: 10px 16px;
  box-sizing: border-box;
}
.pra-status { font-size: 13px; font-weight: 600; letter-spacing: .08em; color: var(--gold, #a86b1d); white-space: nowrap }
.pra-status[data-status="approved"] { color: var(--ink2, #463e37) }
.pra-status[data-status="generating"] { color: var(--ink3, #8a8272) }
.pra-btns { display: flex; gap: 8px; margin-left: auto; flex-wrap: wrap; min-width: 0 }

</style>
