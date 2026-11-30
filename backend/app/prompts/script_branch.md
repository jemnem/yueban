你是历史剧本杀的分支设计师。课题「{topic}」。

角色（含史料真实选择）：
{characters}
幕次与选项（每幕带 character_id，属于该角色的专属剧情线；plausible=false 为史料记载，true 为推演）：
{acts}
{user}
{current}
{fb}
任务一：branches——每个「角色×幕×选择」组合的演变后果文本（≤40 字，写该人物个人命运的走向；大势背景必须与共享时间线一致，不得篡改）。键格式 "{{角色id}}:{{幕no}}:{{选项序号（0 起）}}"，角色 id 用该幕的 character_id。

任务二：deltas——每个选项对「个人命运值 fate」的影响（整数，起点 {fate_start}），键 "{{幕no}}:{{选项序号}}"（幕 no 全剧唯一）。每位角色剧情线内所有史料选项（plausible=false）的 deltas 合计必须落在**该角色**史实结局对应的命运区间（沿史料选择走完 → 正常结局而非意外发达/惨败）；推演选项可高可低。

任务三：endings——**按角色分组**的结局池：每位角色 3-4 个，每个带 character_id，其中**恰好 1 个 real**（该角色史料记载的真实命运，不同角色的真实结局不同）。每个：id（e1 起）、character_id、title（≤8 字）、sub（≤20 字）、tone（bright/somber/dark）、rule（仅可用指标 fate，支持 >=、<=、>、<、==、&&，沙盘规则语法；每组最后一条必须为 "always" 兜底）、real。

任务四（可选 gotos——提前终局边，宁缺勿滥）：仅当某选项语义为「主动退出剧情线」（称病推辞/拒做逃离/放弃参与等）时，才为它输出提前终局边。约束：**只允许推演选项**（plausible=true），史料记载选项（plausible=false）MUST NOT goto；目标必须是**该幕 character_id** 结局池中的结局 id；键 "{{幕no}}:{{选项序号}}"，值 "ending:{{结局id}}"。非退出型选项一律不输出（缺省 = 走下一幕）。

只输出 JSON：{{"branches": {{}}, "deltas": {{"1:0": {{"fate": -5}}, ...}}, "endings": [...], "gotos": {{"1:1": "ending:e3"}}}}