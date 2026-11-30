# 知乎学伴 · 全面代码评审

> 评审日期：2026-11-21
> 范围：全项目（后端 ~2600 行 / 前端 ~1900 行，共约 4500 行）
> 维度：UI 风格一致性 / 代码架构 / 代码组织 / AI 编排 / AI 兜底策略
> 背景：三件套产品（课前导读 → 沙盘演练 → 深度探究）已端到端跑通并经真实知乎数据验证

---

## 一、代码架构与组织

### 后端：分层清晰，是项目最强的部分 ✅

```
api/lessons.py    → HTTP 层（556 行）
pipeline/         → 编排层（runner / sandbox_runner / inquiry_runner / checks）
agents/roles.py   → AI 角色层（15 个 agent 函数，纯函数式，不碰 DB）
tools/            → llm_client / zhihu_client（基础设施）
models.py / db.py → SQLAlchemy
```

**做得好的**：三层职责分明——roles 是纯函数（输入 prompt 依赖，输出 dict），流水线负责工序/落库，API 只做 HTTP 适配；`_stage_ctx`/`_set` 把工序状态写进 GenerationTask，进度可观测可恢复。这个分层是能撑到产品化的。

**问题**：

1. **`api/lessons.py` 556 行塞了全部端点**（课件 CRUD、生成、进度 SSE、沙盘、深度探究、重命名、单卡读取）——已出现 inquiry_router / share_router / lessons_router 三个 router 混在一个文件里的情况。应按领域拆 `api/lessons.py`、`api/sandbox.py`、`api/inquiry.py`。
2. **`App.vue` 605 行 + 手写 pathname 路由**：创作向导、课件库表格、重命名/删除/分享、课题联想全部内联在一个组件里，`location.href` 跳转是整页刷新（和 SPA 体验割裂，也是状态怪象的温床）。建议引 vue-router + 拆 pages/Create/Library。
3. **全局样式污染**（踩过真坑）：`ShareViewer.vue` 的 `<style>` 没有 scoped，`.exit / .stage / .play / .home` 是全局的，曾把课件出口屏顶到右边（已用改名规避，污染源仍在）。全部组件样式应统一加 scoped。
4. **无 DB 迁移机制**：schema 演进靠 `init_db` 建表，改列要手工。引入 Alembic 的时机快到了。
5. **无日志体系**：LlmUsage 记了 token 用量（好），但流水线异常只有 GenerationTask.error，没有结构化日志，排障靠猜。
6. **顶层 `design-system/` 目录应拆散合并（部署隐患）**：目录里混着两类东西——前端消费的 `themes/*.json` + `tokens.css` + `resolver/`，后端消费的 `pipeline/lesson_schema.py` + `pipeline/theme_selection.py`。现状靠跨目录 hack 粘合，埋了三个坑：
   - 后端用 `importlib` 按文件路径加载包外模块（`pipeline/ds.py` 整个是加载 hack），且 `runner.py` 在运行时按相对路径 glob `../design-system/themes/`——**一旦 Docker build context 只含 `backend/`、或后端目录被单独拷贝部署，启动即崩**；
   - 前端 import 逃出 `src/`（`../../design-system/tokens.css`、`../../../design-system/...`），构建靠相对路径侥幸工作，tsc 类型声明（`theme-resolver.d.ts`）也指向包外；
   - 一个目录两种语言无归属，改主题必动两侧。

   关键事实：后端并不需要主题 JSON 的内容——`runner.py` 只 glob 文件名拿 5 个 theme_id，`theme_selection.py` 只消费 `{"id": ...}` 列表。唯一真正共享的契约是 5 个 id 字符串。

   **调整方案（纯机械搬移 + 改 import，不动逻辑）**：
   1. `themes/*.json`、`tokens.css`、`resolver/theme-resolver.mjs` → 搬入 `frontend/src/design-system/`，`LessonRenderer.vue` / `SandboxBoard.vue` / `App.vue` 改为正常相对 import，`theme-resolver.d.ts` 随迁；
   2. `pipeline/lesson_schema.py` → 搬入 `backend/app/design/lesson_schema.py`；`checks.py` 与 `pipeline/ds.py` 的 hack 加载改为正常 import；
   3. `pipeline/theme_selection.py` → 搬入 `backend/app/design/theme_selection.py`，`agents/roles.py` 改 import；
   4. 删除 `pipeline/ds.py`；`runner.py` 的 theme_ids 改为模块内常量（5 个 id，新增主题时同步一行），消除对目录结构的运行时依赖；
   5. `scripts/validate_theme.py` 跟随 JSON 迁入前端（或直接删除，属开发期工具）；
   6. 验证：跑现有 pytest（test_kg / test_sandbox_checks）+ `frontend` build + 手测一次课件渲染主题透传。

### 测试覆盖：偏薄 ⚠️

17 个测试只覆盖 KG 审计 + 沙盘校验（`test_kg.py` / `test_sandbox_checks.py`）。核心资产——runner 的工序编排、roles 的闸门逻辑、进度 SSE、深度探究落库——全靠浏览器手测。建议优先给 runner 加工序级单测（mock LLM），给闸门函数加边界用例。

---

## 二、AI 编排

### 做得好的 ✅

1. **编排结构合理**：11 道工序线性流水线，每道工序职责单一（锚点→采集→审核→抽取→图谱→核对→聚类→问题→图形→适宜性→落库），工序状态落库可恢复。深挖分析、沙盘各自独立 runner，职责不混。
2. **「生成→校验→自愈→再校验」闭环**：
   - `extract_facts` → `fact_check` 剔坏事实 → 维度缺失自愈补抽再核对 → 不足才 fail-closed
   - `generate_questions` → `suitability_check` 拒绝 → 带反馈重问一次 → 再拒才 fail
   - KG 抽取 → `audit_kg` 代码回验三元组
3. **Fail-closed 哲学贯穿**：宁可不产出，不给老师喂幻觉物料。教学产品的正确选择。

### 缺口 ⚠️

1. **单一模型通吃**：`settings.llm_model` 一个模型跑全部 15 个 agent。判别类任务（审核/核对/校验）和生成类任务（撰写/规划）成本/质量都不是最优。建议 llm_client 加 per-agent 模型映射。
2. **Prompt 全部内联 f-string**，无模板化、无版本概念。prompt 迭代是产品核心竞争力，建议抽 `prompts/` 目录。
3. **JSON 输出无 schema 校验**：`chat_json` 只保证「是合法 JSON」，字段缺失/类型错全靠下游 `.get()` 兜。建议用 structured output / json_schema。
4. **删除锚点后遗留行为回归（P0）**：runner 里 `low = (not open_mode) and ...`——低权威来源的 `zhihu_ext` 事实只在教材模式下丢弃；锚点删除后所有课件都是 open 模式，**这条防幻觉防线实际失效**。需去掉 `not open_mode` 条件或明确接受并注释。
5. **额度计量是进程内计数器**（`_used["count"]`，代码自标 POC）：后端重启归零、多 worker 各算各的。额度是硬成本，应落库。

---

## 三、AI 兜底策略盘点

| 场景 | 兜底 | 评价 |
|---|---|---|
| LLM 调用失败 | client 层重试 2 次 → pipeline 层再试 2 次 | ✅ 双层 |
| JSON 解析失败 | 错误回喂再试一次 | ✅ |
| 直答（zhida）失败 | 退化纯证据卡生成 | ✅ 合理 |
| 问题生成失败 | `fallback_questions` 模板兜底 | ✅ |
| 适宜性审核拒绝 | 带反馈重问一次 → fail-closed | ✅ |
| 史实核对后维度不足 | 自愈补抽 2 次 → fail-closed | ✅ |
| 沙盘推演数值 | `calibrate_to_real` 确定性校准 | ✅ |
| 进度 SSE 断流 | 看门狗 4s 轮询课件状态 | ✅ |
| 知乎额度耗尽 | `QuotaExceeded` 明确报错 | ✅ |
| **深挖分析内容闸门** | 内容流式直出后落库，没有过适宜性审核 | ⚠️ 唯一裸奔的生成路径 |
| **LLM 超时** | 60s 硬超时抛异常靠重试 | ⚠️ 长文本生成偏紧，偶发 flake |
| **生成中断恢复** | startup 把 running 标 failed，靠老师手动重试 | ✅ 明确，可接受 |

**结论**：兜底覆盖面在同类项目里算好的。最大的洞：深度探究分析文没有闸门（直接给学生看），以及 chat_stream 路径无重试。

---

## 四、UI 风格一致性

**做得好的** ✅：绢本主题体系——5 套主题 JSON（tang/song/republic/late-qing/default）+ resolver + CSS 变量透传，课件渲染器完全吃 token；档案编辑部视觉语言（红编号块、左红线事实行、衬线大字）辨识度高且已统一。通用进度浮层（ProgressOverlay 横向步进器）已被创作/深度探究共用。

**不统一的** ⚠️：

1. **Element Plus 默认蓝 vs 主题红**——最刺眼。「开始创作」「检索知乎素材」「用勾选的素材生成」等按钮全是默认蓝 `#409EFF`，和绢本红主题打架。修法便宜：CSS 变量覆盖 `--el-color-primary: var(--primary)`。
2. **沙盘生成进度仍是旧式竖排工序列表**——最后一个没换横向步进器的浮层。
3. **字体气质混用**：el 对话框/输入框的系统 UI 字体与课件宋体系衬线并存；el-message-box、el-dialog 的圆角阴影与绢本风直角硬边框气质不一致，值得出一套 el 主题覆盖。
4. **内部概念文案残留**：「跳过勾选，自动选择」、错误文案里的「自愈重问失败」等工序术语，应过一遍用户语言。
5. **响应式**：课件库表格窄屏无适配（操作列会挤），移动端基本不可用。

---

## 五、已修复的典型问题存档（本次评审周期内）

| 问题 | 根因 | 修复 |
|---|---|---|
| 深度探究自定义角度敲字即跳页 | `angle` 同时当输入值与状态标志，输入触发区块卸载 | 显示条件与输入解耦（`generating`/`current`） |
| 分享论证卡空白 | 分享功能整体下线（用户决策） | 前后端删除，读单卡端点保留 |
| 创作进度浮层冻结 | SSE 长静默半开断流，complete 事件不达 | 看门狗 4s 轮询课件状态兜底 |
| 出口屏内容偏右 | 全局 `.exit` 样式（分享页退出按钮）污染课件出口屏 | 类名改名 `exitkind` 避让 + 记入污染源清单 |
| 课题重名重复生成 | 角度/课题无去重，rail 堆重复条目 | 同角度命中即打开持久化结果 |

---

## 六、整改优先级（2026-11-23 执行完毕，状态见状态列）

| 优先级 | 事项 | 状态 | 备注 |
|---|---|---|---|
| P0 | 恢复 open 模式的低权威事实防线（删掉 `not open_mode` 条件） | ✅ | 闸门抽为 `checks.is_low_authority_ext` 纯函数 + 5 单测 + runner E2E 用例 |
| P0 | 深挖分析文落库前过适宜性闸门 | ✅ | `inquiry_runner.save_deep_analysis` fail-closed + 单测；残留：流式内容在拦截前已推给学生（流式架构固有时序，根治需改先生成后推送） |
| P1 | Element Plus 主题色统一（CSS 变量覆盖） | ✅ | `element-theme.css` + color-mix 派生，截图验证 |
| P1 | 额度计数落库 | ✅ | `quota_counters` 表 + 原子 upsert；首次部署后额度从 0 重计 |
| P1 | 给 runner / 闸门补单测（mock LLM） | ✅ | 17 → 55 测试：runner 全链路 5 用例 + 闸门边界 11 用例 + 路由/模板/流式重试/额度回归 |
| P2 | 拆 lessons.py 为三个 router | ✅ | 拆为 lessons/sandbox/inquiry/share 四模块，路由快照 diff 零漂移 |
| P2 | App.vue 引路由拆页 | ✅ | 605 → 108 行壳 + 5 页面，vue-router@4，URL 逐字兼容，真实数据端到端截图验证 |
| P2 | Prompt 模板化 + per-agent 模型映射 | ✅ | 16 个模板迁 `app/prompts/`（逐字节一致性测试锁死）；`LLM_MODELS_JSON` per-agent 映射 |
| P2 | 拆散顶层 `design-system/` 目录（方案见 一.6） | ✅ | 前端 → `src/design-system/`，后端 → `app/design/`，删 ds.py hack，theme_ids 常量化 |
| P2 | chat_stream 加重试 / 超时调优 | ✅ | 未产出增量前失败重试 1 次；超时改 `LLM_TIMEOUT`/`LLM_STREAM_TIMEOUT` 可配 |
| P3 | 全局样式 scoped 化（ShareViewer）+ 沙盘进度换 stepper + figcaption 修正 | ✅ | 沙盘进度浮层真实触发截图验证；App.vue 遗留 .stages 死样式已清 |
| P3 | 教材锚点回归（结构化目录配置，见 curriculum.json） | ⏭️ 后期 | 属功能开发，按原计划配置项路径重启 |
