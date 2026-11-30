# Spec: zhihu-ingestion

## ADDED Requirements

### Requirement: 官方 API 检索与 AuthorityLevel 记录
素材采集 SHALL 调用知乎开放平台搜索 API，解析并落库：标题、作者、URL、摘要、赞数、AuthorityLevel（1-4）。缺失或非法的 AuthorityLevel MUST 按最低档（1）处理。

#### Scenario: 正常检索
- **WHEN** 输入课题「辛亥革命」执行素材采集
- **THEN** 返回的每条素材均含 authority_level 字段并落 sources 表

#### Scenario: 无等级结果
- **WHEN** API 返回的某条结果无 AuthorityLevel
- **THEN** 该条按 authority_level=1 落库

### Requirement: 去重落库
素材落库 MUST 以 content_hash 唯一约束去重。重复素材 SHALL 跳过且不重复计数额度。

#### Scenario: 跨次检索去重
- **WHEN** 同一课题两次检索返回相同内容
- **THEN** sources 表中该内容仅存在一条记录

### Requirement: 空结果与素材不足处理
检索无结果时 SHALL 提示老师更换关键词，且 MUST NOT 消耗任何 LLM 调用。素材少于 8 条时 SHALL 提示补充，或提供宽松检索（降低匹配阈值）重试一次。

#### Scenario: 检索无结果
- **WHEN** 某课题检索返回空列表
- **THEN** 流水线终止于素材采集阶段，提示换关键词，llm_usage 无新增记录

#### Scenario: 素材不足
- **WHEN** 检索结果少于 8 条
- **THEN** 前端提示素材不足，老师可选择宽松检索重试一次或手动补充

### Requirement: 额度计数
知乎调用 SHALL 计数（含缓存未命中时的真实调用），达到配置上限后 MUST 拒绝新的检索并提示。

#### Scenario: 额度超限
- **WHEN** 累计调用达到 ZHIHU_QUOTA 上限
- **THEN** 新检索请求被拒绝并返回额度提示
