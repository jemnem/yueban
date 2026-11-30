#!/usr/bin/env python3
"""主题包入库校验（spec: theme-library · 入库校验场景）
用法：python3 validate_theme.py [themes 目录，默认 ../src/design-system/themes]
检查：5 个 token 完整 + hex 格式 + ornament 文件存在 + 正文/底色对比度 >= 4.5:1
"""
import json, re, sys
from pathlib import Path

REQUIRED = ["bg", "primary", "secondary", "ink", "ornament"]
COLOR_KEYS = ["bg", "primary", "secondary", "ink"]
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def lum(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i+2], 16) / 255 for i in (1, 3, 5))
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def validate(theme_path: Path) -> list[str]:
    errors = []
    data = json.loads(theme_path.read_text(encoding="utf-8"))
    if not data.get("id"):
        errors.append("缺少 id")
    tokens = data.get("tokens", {})
    missing = [k for k in REQUIRED if k not in tokens]
    if missing:
        errors.append(f"缺少 token: {missing}")
        return errors
    for k in COLOR_KEYS:
        if not HEX_RE.match(tokens[k]):
            errors.append(f"{k} 非法 hex: {tokens[k]}")
    orn = theme_path.parent / tokens["ornament"]
    if not orn.is_file():
        errors.append(f"ornament 文件不存在: {tokens['ornament']}")
    c_ink = contrast(tokens["ink"], tokens["bg"])
    if c_ink < 4.5:
        errors.append(f"正文/底色对比度不足: {c_ink:.2f} < 4.5")
    c_pri = contrast(tokens["primary"], tokens["bg"])
    if c_pri < 3.0:
        errors.append(f"主色/底色对比度不足(强调文字最低 3:1): {c_pri:.2f}")
    else:
        print(f"  info: {theme_path.name} 主色对比度 {c_pri:.2f}")
    return errors


def main() -> int:
    themes_dir = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "../src/design-system/themes")
    failed = False
    for p in sorted(themes_dir.glob("*.json")):
        errors = validate(p)
        status = "PASS" if not errors else "FAIL"
        print(f"[{status}] {p.name}")
        for e in errors:
            print(f"  - {e}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
