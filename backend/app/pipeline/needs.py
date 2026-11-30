"""需求清单 = 代码内静态契约（design D1）：四件套对素材池的硬性需求项。
采集 completeness 按清单逐项判定，不凭感觉；runner 与覆盖度 Agent 均以本清单为准。
missing_query 模板含 {topic} 占位符，由调用方（coverage_check / 编排器）格式化。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Need:
    id: str
    desc: str            # 清单项描述（同时注入直答研读与覆盖度 prompt）
    products: tuple[str, ...]   # 隶属产物：guide 导读 / sandbox 沙盘 / inquiry 深度探究 / script 剧本杀
    criteria: str        # 覆盖度裁决要点（prompt 用）
    missing_query: str   # 缺失时定向检索 query 模板


NEEDS: list[Need] = [
    Need("dims_basic", "时间/地点/人物/事件基础事实", ("guide",),
         "素材能否支撑时间、地点、核心人物、核心事件四要素的准确陈述",
         "{topic} 时间 地点 人物 经过 结果"),
    Need("causation", "起因/经过/结果完整因果链", ("guide",),
         "素材是否覆盖结构性背景、直接导火索、直接后果与深远影响",
         "{topic} 起因 导火索 结果 影响"),
    Need("decision_points", "≥3 个真实决策关口及当时真实选项", ("sandbox",),
         "素材能否提炼出至少 3 个当时真实面临选择、选项有据可查的关口",
         "{topic} 关键抉择 决策 争议 选择"),
    Need("factions", "阵营/势力划分与对立", ("sandbox",),
         "素材能否还原主要阵营、其立场与相互冲突",
         "{topic} 阵营 派系 对立 冲突"),
    Need("stances", "≥2 个可辩护对立立场及证据", ("inquiry",),
         "素材能否支撑至少 2 个各有依据、可辩护的对立评价立场",
         "{topic} 评价 争议 功过 争论"),
    Need("minor_figures", "≥3 个有据角色（处境/选择/结局有据）", ("script",),
         "素材是否记载关键历史人物的具体处境、选择与结局",
         "{topic} 关键人物 选择 结局"),
    Need("timeline_nodes", "时间线关键节点（年份+事件）", ("script", "guide"),
         "素材是否提供带年份的标志性事件节点（4-6 个）",
         "{topic} 时间线 大事年表 年份"),
    Need("concrete_details", "含数字/日期/金额的具体细节", ("script", "guide"),
         "素材是否含具体数字、日期、金额、人数等可做线索卡的细节",
         "{topic} 细节 数字 军费 伤亡"),
    Need("controversy", "社区争议点与分歧焦点", ("inquiry", "script"),
         "素材是否呈现社区/史学界对该课题的真实分歧焦点",
         "{topic} 争论 分歧 争议焦点"),
]

_BY_ID = {n.id: n for n in NEEDS}


def get(need_id: str) -> Need:
    return _BY_ID[need_id]


def missing_query_for(need: Need, topic: str) -> str:
    return need.missing_query.replace("{topic}", topic)
