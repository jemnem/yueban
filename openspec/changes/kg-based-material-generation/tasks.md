# Tasks: kg-based-material-generation

## 1. KG 抽取与回验（后端核心）

- [x] 1.1 `roles.py` 新增 `extract_kg(course, sources)`：LLM 抽取 entities + triples（强制 source_idx、规范全名，中文谓词），输出 `{"entities": [...], "triples": [...]}`
- [x] 1.2 `checks.py` 新增 `audit_kg(triples, sources) -> (valid_triples, dropped)`：代码回验（source_idx 空/越界丢弃、全部来源 authority < 3 丢弃）；有效数 < 5 置 degraded
- [x] 1.3 `lesson_schema.py` 的 `Lesson` 增加可选字段 `kg: dict = {}`（pydantic 校验不因缺 kg 拒绝）

## 2. 确定性图形投影

- [x] 2.1 `checks.py` 新增纯函数 `project_relation_map(kg) -> dict`：中心取度数最高人物（并列取权威更高者），nodes 取相连实体与谓词，dashed 恒 false；中心度数 < 2 或无有效人物三元组返回 None
- [x] 2.2 `roles.py` 的 `plan_figures`：「人物」维度先尝试 `project_relation_map`，成功则跳过 LLM 填参；失败回退现有 LLM 路径（保留加固后的占位符示例），并在返回中带 `degraded` 标记
- [x] 2.3 回退投影时 `runner.py` 落库前把标注写入 `review_marks`（「人物屏图形为 LLM 生成，未经 KG 校验」）

## 3. fact_check 三元组交叉核对

- [x] 3.1 `roles.py` 的 `fact_check` 增加 `kg=None` 参数：提示词注入有效三元组表，重点检测人物-事件错配与年代错配；返回结构不变
- [x] 3.2 `runner.py` 与 `regenerate_section` 调用点传入 kg；kg 缺失/降级时行为与现状一致（不失败）

## 4. 流水线编排与阶段重编号

- [x] 4.1 `runner.py` 插入「KG 抽取」为新阶段 4（重试 1 次，失败 fail closed），原阶段 4-9 重编号为 5-10；KG 产物存 stages_out 并最终写入 content_json["kg"]
- [x] 4.2 核对 `runner.py` 全部 `_stage_ctx` 调用的阶段号与重编号一致（含 era 过滤借道 stage 记录处）

## 5. 单屏重生成适配

- [x] 5.1 `api/lessons.py` 的 `regenerate_section`：「人物」屏图形从 `content_json["kg"]` 投影（kg 缺失或投影失败沿用旧图）；其余维度维持现状

## 6. 前端与契约

- [x] 6.1 `frontend/src/App.vue` 的 `STAGE_NAMES` 插入「知识图谱抽取」（位置对应阶段 4）
- [x] 6.2 确认渲染器对无 kg 字段的旧 lesson 正常工作（不加代码，仅验证）

## 7. 测试与实测

- [x] 7.1 `project_relation_map` 与 `audit_kg` 单测（纯函数：正常投影、并列中心、降级、无出处三元组丢弃）
- [ ] 7.2 端到端实测课题「公车上书」与「辛亥革命」：人物屏中心无材料外人物、SSE 进度 11 阶段正常、KG 抽取失败路径可降级
- [ ] 7.3 依据实测结果调整三元组有效数阈值（design.md Open Questions），必要时更新 spec 数字
