"""进程内重跑剧本管线（后端 apply_deltas 对 LLM 返回的 int 型 deltas 值裸崩，本进程内归一化兜底；不改后端文件）。
成功后 script_json 直写 DB，API 侧 status=pending_review。"""
import sys

import app.pipeline.script_checks as kc

_orig_apply = kc.apply_deltas
def _apply_safe(acts, deltas):
    deltas = {k: ({"fate": v} if isinstance(v, (int, float)) else v) for k, v in (deltas or {}).items()}
    return _orig_apply(acts, deltas)
kc.apply_deltas = _apply_safe

import app.pipeline.script_runner as runner
runner.kc = kc

runner.run_script_pipeline('9411b920e5c24f018f363a6c6752a600', None, False)
print('PIPELINE-OK')
