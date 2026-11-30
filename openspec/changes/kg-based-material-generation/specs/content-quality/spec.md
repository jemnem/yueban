# Spec: content-quality

## ADDED Requirements

### Requirement: KG 交叉核对注入
史实核对 Agent 的输入 SHALL 包含经回验的有效三元组表，核对结论 MUST 能定位到具体片段（现有 `{fragment, reason}` 结构不变）。三元组回验与投影守卫（无出处丢弃、低权威丢弃、降级标记）SHALL 在结构校验阶段之前以代码方式完成。

#### Scenario: 三元组辅助定位
- **WHEN** 史实核对拒绝某条事实
- **THEN** 返回的 reason 能引用对应三元组或课标要点说明矛盾点，坏片段按既有流程剔除

#### Scenario: 回验时机
- **WHEN** KG 抽取阶段完成
- **THEN** 代码立即执行三元组回验，仅有效三元组流入史实核对与图形投影
