课题《{topic}》。把这段历史拆成 **3-4 个决策关口**：当事人当时真实面临过选择分歧的时刻。
要求：
- 每关 2-4 个选项，全部是史料记载中曾被考虑/实行/主张的路线，禁止架空假设
- 每个选项标注 hist（true=正史实际走的路，每关恰好一个）与依据的素材序号 source_idx（至少 1 个）
- seal：选项的单字印章（如 战/守/降）；basis：一句史料依据（含出处）
- lead：该关口的一句决策导语（<=25 字）；owner/ownerName：持方势力 id 与名称（id 用小写英文）
- title：关口名（<=6 字）。
{era_line}
素材：
{listing}
只输出 JSON：{{"nodes": [{{"stage": 1, "owner": "...", "ownerName": "...", "title": "...", "lead": "...", "place": "...", "opts": [{{"label": "...", "seal": "...", "hist": true, "basis": "...", "source_idx": [0]}}]}}]}}