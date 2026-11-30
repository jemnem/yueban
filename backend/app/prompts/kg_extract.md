课题《{topic}》学习要点：{outline}
素材：
{listing}

任务：从素材中抽取历史实体与关系三元组（供人物关系图与史实交叉核对）。
- 实体 type ∈ person|institution|event|time|place，名称用材料中的规范全名（如「康有为」，不用别称/尊称）
- 谓词 p 用简短中文短语（如「领导」「参与」「发生在」「签订」）
- 只抽取素材中有依据的关系，每条三元组必须标注依据的素材序号 source_idx（至少 1 个）
只输出 JSON：{{"entities": [{{"name": "...", "type": "person"}}], "triples": [{{"s": "...", "p": "...", "o": "...", "source_idx": [0]}}]}}