## ADDED Requirements

### Requirement: 证据卡包生成
系统 MUST 从课件已审核素材生成深度探究证据卡包（inquiry_json）：立场列表（2-4 个，含描述）、每素材的立场归属、每素材一句话证据摘要。生成 MUST 仅使用已审核素材，1 次 LLM 调用。

#### Scenario: 生成完成落库
- WHEN 证据卡包通过守卫与审核
- THEN lesson.inquiry_status 置为 ready 且 inquiry_json 含立场、素材归属、摘要

#### Scenario: 素材归属校验
- WHEN Agent 返回的素材归属不属于立场列表
- THEN 该素材归入「未分组」，仍可选为学生证据（不丢弃素材）

### Requirement: 学生论证卡提交
学生 MUST 提交：学生名（非空）、立场、主张文本、证据选择列表（每条含素材引用、side=support|against、支持理由/回应文本）。系统 MUST 强制：至少 1 条 side=against 的证据且其回应非空（后端校验，不通过返回 400）；学生自由文本过适宜性闸门（reject 拒绝提交并返回原因）。

#### Scenario: 缺少反证被拒
- WHEN 学生提交的论证不含反对证据或回应为空
- THEN 返回 400 与原因，论证卡不生成

#### Scenario: 学生文本适宜性
- WHEN 学生输入包含侮辱性等硬性不当内容
- THEN 拒绝提交并返回原因（fail closed）

### Requirement: 证据-观点匹配提示
系统 MUST 对学生所选证据与主张做关联性校验（1 次轻量调用），产出提示（如「该素材讨论 X，与主张关联较弱」）；提示为非阻塞，不评分、不阻止提交。

#### Scenario: 证据与主张弱相关
- WHEN 学生所选证据与主张关联弱
- THEN 论证卡上呈现提示条，学生仍可提交

### Requirement: 论证卡与分享
论证卡 MUST 呈现：立场、主张、支持证据（带溯源与权威等级）、反对证据与回应、引用清单；通过现有 export 机制可生成分享链接供老师批阅查看。

#### Scenario: 学生分享论证卡
- WHEN 学生生成论证卡
- THEN 卡片可导出分享，老师打开链接可查看完整论证与引用清单（含权威等级）
