## Why

三件套（课前导读/沙盘演练/深度探究）只剩最后一环。深度探究在课后训练「论从史出」：学生把前两环形成的立场，用真实知乎史料构建「观点—证据—回应反面」的论证。验证指标：学生课后完成率。前两环的素材库、溯源、分享、卡片渲染可直接复用，工程量是三件套中最轻的。

## What Changes

- 新增「深度探究」生成：从课件已审核素材 + 观点聚类组装「立场分组的证据卡包」（1 次轻量 LLM 调用 + 纯组装），挂 lesson（inquiry_json）
- 新增学生作业页 `/inquiry?lesson=<id>`：立场选择 → 双栏论证构建（证据卡堆 + 三段式脚手架：主张/支持证据/必须回应的反证）→ 论证卡生成
- 教学红线 UI 硬性卡住：必须纳入 ≥1 条反对证据并填写回应，否则不能生成论证卡
- 证据-观点匹配提示：Agent 轻量校验学生所选证据是否支持其主张，产出提示而非分数；不评分
- 学生提交表 `inquiry_cards`（POC 无身份体系，学生名手填）+ 分享页批阅/查看
- 入口：课件库按钮、沙盘终局面板 CTA、分享页入口

## Capabilities

### New Capabilities
- `inquiry-content`：深度探究数据契约（立场分组的证据卡包）、生成流水线（轻量 Agent + 溯源守卫 + 适宜性审核）、学生论证卡提交与存储
- `inquiry-ui`：学生作业页交互（立场选择、证据卡堆、三段式脚手架、匹配提示、论证卡生成/分享）、移动端适配

### Modified Capabilities
- `sandbox-ui`：终局面板新增深度探究 CTA（三件套串联）

## Impact

- 后端：models.py（inquiry_json/inquiry_status 字段 + inquiry_cards 表）、api/lessons.py（inquiry 端点）、agents/roles.py（evidence_package / argument_check）、pipeline/inquiry_runner.py
- 前端：pages/InquiryBoard.vue、renderer/InquiryCard.vue、App.vue 路由与入口、SandboxBoard.vue 终局 CTA、ShareViewer 入口
- 顺带收尾：移除 SandboxBoard 中的诊断 console.log
