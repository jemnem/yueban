# 任务：清单驱动的素材采集层升级

## 1. 需求清单契约
- [ ] 1.1 新建 `backend/app/pipeline/needs.py`：9 项需求清单常量（id/描述/隶属产物/判定要点/missing_query 模板）
- [ ] 1.2 单测：清单项字段完整性、id 唯一、隶属产物枚举合法

## 2. 直答研读 Agent
- [ ] 2.1 `zhihu_client.py`：`zhida_brief(topic, needs, model)` 封装（prompt 按 needs 逐项 + 【】分节 + 引用列表要求；文本解析综述分节与标题/URL 引用，容错容忍）
- [ ] 2.2 新增 `app/prompts/zhida_brief.md` 模板（清单动态注入）
- [ ] 2.3 单测：解析器对样例文本（含正常/缺节/无引用/带杂讯）的分节与引用抽取；fast/thinking 两模型参数透传

## 3. 引用反查与候选池合并
- [ ] 3.1 `pipeline/`：URL 归一化函数（剥 utm；zhuanlan/answer id 全等）
- [ ] 3.2 反查编排：标题关键词批量检索（≤2 次）→ 引用匹配 → 命中并入候选（origin=zhida_verified）+ 去重
- [ ] 3.3 单测：归一化等价类（utm 变体/大小写）、命中/未命中分流、未验证引用不进候选

## 4. 覆盖度检查 Agent
- [ ] 4.1 `agents/roles.py`：`coverage_check(needs, sources)`——逐项裁决 satisfied/missing + evidence idx + missing_query；verdict 校验（非法按 missing）、evidence 越界剔除
- [ ] 4.2 新增 `app/prompts/coverage_check.md` 模板
- [ ] 4.3 单测：合法裁决、非法 verdict fail 方向、越界 evidence 剔除、全缺失路径

## 5. 采集编排器
- [ ] 5.1 `pipeline/acquisition_runner.py`：编排 研读 → 反查合并 → 候选池 → 覆盖度检查 → 补采（≤2 轮）→ 报告；全程 stage 落库（GenerationTask stage 300+ 段）与失败兜底（沿用现有 runner 模式）
- [ ] 5.2 直答失败降级路径（纯检索）与「带缺口继续」白名单（dims_basic 劝阻）
- [ ] 5.3 API：`POST /api/lessons/{id}/acquire`（body: model 模式）+ `GET /api/lessons/{id}/acquire/progress`；结果落 `lesson.acquisition_json`（models.py 加字段 + init_db 轻量迁移）；路由快照测试同步
- [ ] 5.4 单测：happy path（研读→命中→裁决 satisfied）、研读失败降级、补采 2 轮封顶、dims_basic 缺失劝阻（mock 直答/检索/覆盖度）

## 6. 前端
- [ ] 6.1 api.ts：acquire 端点封装
- [ ] 6.2 Create.vue 采集步骤：模式切换（fast/thinking）、弹窗进度（ProgressOverlay）、覆盖度报告（清单勾叉 + 缺失建议 + 研读综述展开 + 引用验证徽标）
- [ ] 6.3 候选卡来源徽标（检索 / 直答验证）与既有复制链接、自定义素材并存
- [ ] 6.4 build + E2E 截图（真实课题走一次完整采集，记录覆盖度报告实况）

## 7. 需求项关联审阅与剔除（用户确认的交互定型）
- [ ] 7.1 models.py：Source.excluded（bool 默认 false）+ init_db 迁移；acquisition_json.coverage[].evidence 固化为 Source 行 id（303/304 阶段 idx→id 映射）
- [ ] 7.2 API：POST acquire/recheck（对未剔除素材重跑覆盖度检查并更新报告）；generate source_ids 可选（缺省=全部未剔除素材，runner Stage 1 兼容 None 路径，≥1 守卫）
- [ ] 7.3 单测：剔除后 recheck 更新裁决、缺省生成取全部未剔除、剔除素材不进流水线、快照路由同步
- [ ] 7.4 前端：覆盖度报告升级为审阅中心——每需求项可展开关联素材卡（标题/赞数/权威/复制链接/剔除），剔除后「重新核查」按钮，报告下方【直接生成】主按钮（勾选复选框交互退役）
- [ ] 7.5 build + E2E 截图：展开关联素材 → 剔除一条 → 重新核查裁决更新 → 直接生成受理

## 8. 验收
- [ ] 8.1 全量 pytest 绿；路由快照同步
- [ ] 8.2 实测 2 个课题（1 简单 1 深度模式）：采集时长、额度消耗、清单覆盖情况记录进变更归档
