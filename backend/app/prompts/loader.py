"""Prompt 模板加载：prompts/<agent>.md 为主模板；缺失时回退到代码内联（防新 agent 漏建文件）。"""
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def load(agent: str) -> str:
    p = _DIR / f"{agent}.md"
    return p.read_text(encoding="utf-8") if p.is_file() else ""
