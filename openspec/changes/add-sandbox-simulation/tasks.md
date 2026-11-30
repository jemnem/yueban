## 1. 后端：数据模型与 API
- [x] 1.1 models.py：lessons 表新增 sandbox_json / sandbox_status 字段（可空，旧数据兼容）
- [x] 1.2 api/lessons.py：POST /api/lessons/{id}/sandbox（触发生成，校验 lesson ready）、GET /api/lessons/{id}/sandbox（状态+数据）

## 2. 后端：沙盘生成流水线
- [x] 2.1 agents/roles.py：S1 决策点抽取 Agent（3-4 关口 × 2-4 真实选项，强制 source_idx；prompt 含反虚构约束）
- [x] 2.2 agents/roles.py：S2 态势与分支 Agent（bars/realEnd/deltas/endings/scene 文本，结局 rule 用可校验的比较表达式）
- [x] 2.3 agents/roles.py：S3 复盘问题生成（事件专属两问）+ suitability_check 扩展沙盘 payload
- [x] 2.4 pipeline/sandbox_checks.py（纯函数）：溯源守卫（source_idx 越界剔除、关口/选项下限 fail closed）、结局 rule 解析与数值空间覆盖校验、正史路径回归校验（不命中★真实历史则重问一次再 fail）
- [x] 2.5 pipeline/sandbox_runner.py：按 runner 模式串 S1-S3 + 守卫 + 审核 + 落库（sandbox_json/sandbox_status），失败保留产物
- [x] 2.6 单测：sandbox_checks 纯函数（溯源剔除、正史校验命中/偏离、结局兜底覆盖）

## 3. 前端：SandboxBoard 组件化
- [x] 3.1 renderer/sandbox/engine.ts：从 demo sandbox-map.js/sandbox-app.js 迁移结算与判定为纯函数（applyDeltas/judgeEnding/rewind 快照），TS 类型定义 sandbox_json
- [x] 3.2 renderer/SandboxBoard.vue：棋盘 SVG（节点/路径/卫星/涟漪/浮动数字/相机飞行）+ 态势栏 + 选项卡 + 终局面板，状态收敛为 ref，接入 resolveTheme（lesson.theme）
- [x] 3.3 交互规则：键盘 1/2/3、Esc、Backspace；教师模式开关（localStorage 持久）；溯源徽标点击展示素材标题/作者/等级；结局收集徽记；「推演·非史实」水印
- [x] 3.4 节点自动布局：数据缺省 x/y 时按 stage 均分布局（两行上下交错）

## 4. 前端：入口与路由
- [x] 4.1 App.vue：/sandbox pathname 分支 + 生成进度轮询态（工序列表样式）+ 失败重试
- [x] 4.2 课件库卡片：ready 课件三态按钮（生成/推演中/进入），轮询刷新
- [x] 4.3 LessonRenderer 三问屏 CTA（emit 出口，App 生成/进入沙盘）
- [x] 4.4 ShareViewer：底部沙盘入口（就绪时）

## 5. 数据集迁移与视觉校准
- [x] 5.1 demo 两数据集转为种子数据（backend seed 或测试夹具），验证渲染器对新契约的兼容
- [x] 5.2 对照 sandbox-demo.html 视觉走查：布局、动画、终局对比与复盘一致性

## 6. 验收
- [x] 6.1 端到端：课件库生成沙盘 → 进度 → 进入 → 完整走通正史路径落「★ 真实历史」结局 → 回溯改写 → 键盘全操作
- [ ] 6.2 回归：既有课前导读生成、课件库、分享页不受影响（sandbox 字段为空时零变化）——列表/分享入口已验证；完整课前导读生成回归需真实额度，待跑

## 7. 评审修订（2026-11-20）
- [x] 7.1 移除教师模式（态势增减与正史/改写标签常显）
- [x] 7.2 地形图：契约新增 terrain.places（地理要点），S2 Agent 生成 + 代码守卫（坐标收拢/上限 6），渲染菱形标注 + hover 意义说明
- [x] 7.3 导读出口屏：三问屏后新增专门交接屏（课已导读 + 主 CTA），替代三问屏内嵌 CTA；修复 ShareViewer 全局 .exit 类名冲突导致的偏移
- [x] 7.4 节点印章兜底：Agent 未产 seal 时取势力名首字（真实流水线数据暴露）
- [x] 7.5 正史路径校验强化：重试反馈携带实测数值与目标 rule、重试 1→2 次、新增确定性 deltas 自动校准兜底（calibrate_to_real，真实流水线洋务运动数据暴露）

