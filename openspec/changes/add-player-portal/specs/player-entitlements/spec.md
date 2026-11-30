# player-entitlements · 玩家权益模型

## ADDED Requirements

### Requirement: 权益表预留
系统 SHALL 提供 `entitlements(user_key, lesson_id, source, granted_at)` 表，支持 source ∈ {free, payment, membership, redeem}。数据期（支付接入前）所有已上架包对全部玩家隐式免费：校验规则为"包上架即默认免费，存在权益行则按行"。表结构 MUST 使 V0.2 支付以"插行"方式接入，不引发门户代码重构。

#### Scenario: 数据期免费畅玩
- **WHEN** 任意玩家（匿名或登录）访问已上架包的游玩数据
- **THEN** 无权益行也放行（隐式免费），无任何付费拦截

#### Scenario: 权益行优先生效
- **WHEN** 某包存在针对某 user_key 的权益行（如兑换码发放）
- **THEN** 该行授权优先生效；无行玩家回落隐式免费规则

#### Scenario: 为支付预留零重构
- **WHEN** V0.2 将某包切换为付费（source=payment 行校验启用）
- **THEN** 门户与 API 不需结构性改动，仅授权判定逻辑按行取数

### Requirement: 管理端权益可见性
管理端课件库 SHALL 显示每个上架包的权益模式（数据期=免费），并预留权益查询入口（按包列出已发放权益行）。V0.2 支付接入前 MUST NOT 出现面向玩家的任何付费 UI。

#### Scenario: 管理端权益状态
- **WHEN** 管理员查看课件库上架包
- **THEN** 该包显示"免费（数据期）"权益标识，权益行列表入口可用

#### Scenario: 无付费 UI 泄漏
- **WHEN** 玩家浏览门户任意页面
- **THEN** 不出现支付、价格、会员购买入口（数据期约束）
