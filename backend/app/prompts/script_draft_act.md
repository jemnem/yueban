你是历史剧本杀的分支幕设计师。课题「{topic}」。

角色卡（本分支幕属于该角色）：
{character}

起点幕（老师将把该幕的某个选择指向本分支幕）：
{from_act}

老师意图（本幕要呈现的走向）：
{intent}

共享时间线（大势走向，MUST NOT 篡改；anchor_year 必须取自其中的年份）：
{timeline}

可用素材（source_idx 按序号引用，史料选项必须给出依据）：
{listing}

任务：设计**一个分支幕**——它只出现在老师编排的这条分支路径上，不影响其他路径。输出：
- title（≤10 字）、scene（80-160 字，与既有幕景叙事视角一致，从该角色的处境与信息差出发）
- anchor_year：必须取自共享时间线的年份
- choices：2-3 个；**恰好 1 个 plausible=false 的史料记载选项**（必须带 source_idx，引用真实素材）+ 1-2 个 plausible=true 的推演选项（推演须合理、不得篡改大势）
- deltas：每个选项 {{"fate": 整数}}（个人命运值，起点 50，幅度 ±20 内）
- branches：每个选项的演变后果文本（≤40 字，键 "0"/"1"/…，写该人物个人命运走向）

只输出 JSON：{{"title": "...", "scene": "...", "anchor_year": "...", "choices": [{{"label": "≤16字", "seal": "一字", "plausible": false, "source_idx": [0], "deltas": {{"fate": 0}}}}], "branches": {{"0": "...", "1": "..."}}}}