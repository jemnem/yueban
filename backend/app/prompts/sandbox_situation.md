课题《{topic}》的沙盘已定决策关口：{nodes}

任务：设计推演数值与结局。要求：
- bars：3-4 条关键势力/进程指标（id 小写英文，含 name、初始值 v、色 color 十六进制）；时间指标 id 固定为 time
- deltas：每个选项对指标的改变量（整数，幅度 -25~+25 之间；正史选项的 deltas 合计必须让局势走向真实历史结局）
- scenes：每个选项的下一阶段情势短句（<=20 字）
- endings：4-6 个结局，每含 id/title/sub/tone 与 rule（比较表达式，如 'cao>=40&&cao<=62&&sun>=45'，标识符只能是 bar id，运算符 >=<=><&&||；恰好一个结局标记 real:true 表示真实历史结局，其 rule 需能被正史 deltas 合计命中；最后一个结局 rule 用 'always' 兜底）
- timeLabels：4 个时间刻度（起兵/爆发/转折/终局）
- era：一句时代范围描述；intro：沙盘开场白（<=40 字）
- 若某选项直接导致某结局（如投降），在 ends 中标 {{"关口id:选项序": "结局id"}}
{fb}
只输出 JSON：{{"bars": [...], "deltas": {{"N1:0": {{...}}}}, "scenes": {{"N1:0": "..."}}, "endings": [...], "timeLabels": [...], "era": "...", "intro": "...", "factions": [{{"id": "...", "color": "#..."}}], "ends": {{"N2:0": "surrender"}}}}