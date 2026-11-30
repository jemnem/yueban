课题《{topic}》的素材池已就绪（序号对应下方素材列表）。请对照以下需求清单逐项裁决，判断现有素材能否支撑四件套（导读/沙盘/深度探究/剧本杀）的取材需求：

{needs_block}

素材列表（含权威等级与摘要）：
{listing}

裁决规则：
- verdict 只能填 satisfied 或 missing；satisfied 必须给出支撑该裁决的素材序号（evidence，可为多个）；拿不准、素材只有间接沾边，一律按 missing（宁缺勿假）
- evidence 里的序号必须是上面素材列表中真实存在的序号
- missing 项必须给出 missing_query：一句可直接用于站内检索的定向检索词（含课题关键词，指向缺失的具体内容）

只输出 JSON：{{"items": [{{"id": "清单项id", "verdict": "satisfied|missing", "evidence": [序号], "missing_query": "..."}}]}}，items 必须覆盖清单全部 {need_count} 项。
