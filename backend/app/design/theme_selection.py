"""主题选择动作（spec: theme-library · LLM 只从主题库选择）
MVP 变更的 Stage 5 引用：llm 为注入的可调用（OpenAI 兼容 client 封装），
本模块只负责 prompt 约束 + 输出校验 + 降级，不关心具体 LLM 实现。
规则：输出库外 id / 解析失败 -> default；MUST NOT 生成颜色或样式。
"""
import json

from ..prompts import loader


def select_theme(topic: str, outline: str, themes: list[dict], llm) -> str:
    valid = {t["id"] for t in themes if t.get("id")}
    prompt = loader.load("theme_select").format(
        topic=topic,
        outline=outline,
        candidates=", ".join(sorted(valid)),
    )
    try:
        data = json.loads(llm(prompt))
        theme_id = data.get("theme_id")
        return theme_id if theme_id in valid else "default"
    except Exception:
        return "default"
