"""lesson JSON schema（spec: lesson-content · schema / theme 引用；含双轨事实）
契约要点：fact 必须带 track 与非空 sources；theme 缺省 default；
Agent 只产出数据（类型+参数），不产出 SVG/CSS/HTML。
"""
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Track(str, Enum):
    textbook = "textbook"
    zhihu_ext = "zhihu_ext"


class Fact(BaseModel):
    text: str = Field(max_length=90)   # 每屏事实文字 <= 90 字
    track: Track
    sources: list[int] = Field(min_length=1)  # 每事实挂 >=1 来源


class Figure(BaseModel):
    type: str                          # 组件库类型名，SVG 由代码渲染
    data: dict[str, Any]


class Section(BaseModel):
    no: str                            # "01".."0N"（按实际成屏数重编）
    dim: str                           # 时间/地点/人物/事件
    fact: list[Fact]                   # 事件屏为 []（纯叙事屏）；旧数据有事实行兼容
    # 图形层已移除（旧课件含 figure 的兼容渲染由前端守卫处理）；可复用回填
    figure: Figure | None = None
    caption: str = Field(default="", max_length=30)
    sources: list[int] = Field(default_factory=list)
    # 叙事三维折叠：仅事件屏且有命中的起因/经过/结果时写入（旧数据无此键兼容）
    narrative: list[dict[str, Any]] | None = None


class Meta(BaseModel):
    title: str
    subtitle: str = ""
    four: list[dict[str, str]]         # [{k, v}] 四要素速览


class Lesson(BaseModel):
    topic: str
    meta: Meta
    sections: list[Section]
    theme: str = "default"
    mode: str = "textbook"  # textbook=教材锚点 / open=课外拓展（纯知乎）
    kg: dict = {}  # 可选：{"entities": [...], "triples": [...]}，旧数据无此字段兼容
