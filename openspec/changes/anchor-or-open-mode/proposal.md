# Proposal: anchor-or-open-mode

## Why
锚点库仅 4 个课目，课标外课题（如「王猛新政」）在 Stage 0 即失败，用户无法用知乎素材生成任何课件。需要双模式：教材锚点（现状强闸门）/ 纯知乎课外拓展（弱化闸门 + 明确标注）。

## What Changes
- 课题匹配不出时创作页提示并提供「课外拓展」模式；命中的课目也可手动切课外拓展
- `POST /api/lessons/{id}/anchor` 锚点预检；generate 接口接收 `mode`（textbook/open），lesson 落 `mode` 列（轻量迁移）
- open 模式流水线：Stage 0 旁路锚点、事实全部 zhihu_ext、era 过滤与低权威剔除放宽、史实核对以历史常识+多源互证为基准
- 课件封面标注「课外拓展 · 纯知乎素材 · 非教材口径」（渲染器读 `content_json.mode`）
- anchor_match 提示词允许输出 null（修复误匹配：曾把「王猛新政」强行匹配到《戊戌变法》）

## Capabilities
### New Capabilities
- `open-mode`: 课外拓展生成模式——模式选择交互、open 流水线降级语义、课件标注
### Modified Capabilities
- `content-quality`: 双轨事实与权威规则在 open 模式下的放宽语义
- `teacher-workflow`: 创作页模式提示与选择
