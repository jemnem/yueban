"""双轨 schema 校验（feature/cloudbase-pg P3）：SQLAlchemy 模型 ↔ cloudbase/migrations。

背景：CloudBase PG SHARED 不支持 TCP 直连，Alembic 无法对它跑 DDL；
schema 由 cloudbase/migrations/*.sql 手工维护，与 backend/alembic（SQLA 模型）形成双轨。
本脚本校验两轨结构一致，防止「模型加了列、CloudBase 建表漏了列」这类漂移。

校验维度（表 → 列）：
- 表集合双向一致
- 列集合双向一致
- 类型兼容（宽松匹配：varchar/text/integer/boolean/jsonb/timestamptz/numeric/serial）
- 可空性、主键归属、外键指向

用法：
    cd backend && .venv/bin/python scripts/check_schema_parity.py
不触网、不连库（只读 SQL 文件 + ORM metadata），可进 CI。
"""
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = BACKEND.parent / "cloudbase" / "migrations"

# SQLA 类型（postgresql 方言编译产物）→ 规范名
_SQLA_TYPE_MAP = {
    "VARCHAR": "varchar", "TEXT": "text", "INTEGER": "integer",
    "BOOLEAN": "boolean", "JSONB": "jsonb", "NUMERIC": "numeric",
    "SERIAL": "serial", "BIGSERIAL": "bigserial",
    "TIMESTAMP WITHOUT TIME ZONE": "timestamp",
    "TIMESTAMP WITH TIME ZONE": "timestamptz",
}
# SQL DDL 类型 → 同一规范名
_SQL_TYPE_MAP = {
    "VARCHAR": "varchar", "TEXT": "text", "INTEGER": "integer", "INT": "integer",
    "BOOLEAN": "boolean", "JSONB": "jsonb", "NUMERIC": "numeric",
    "SERIAL": "serial", "BIGSERIAL": "bigserial",
    "TIMESTAMP": "timestamp", "TIMESTAMPTZ": "timestamptz",
}


def _norm_sqla_type(raw: str) -> str:
    """'VARCHAR(32)' / 'TIMESTAMP WITH TIME ZONE' → 规范名"""
    base = raw.split("(")[0].strip().upper()
    return _SQLA_TYPE_MAP.get(base, base.lower())


def _norm_sql_type(raw: str) -> str:
    base = raw.split("(")[0].strip().upper()
    norm = _SQL_TYPE_MAP.get(base, base.lower())
    return "integer" if norm == "serial" else norm  # serial = integer + 序列默认值，类型等价


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    return sql


def _split_top_level(s: str) -> list[str]:
    """按顶层逗号切分（括号深度归零才切），保留括号内嵌套。"""
    items, depth, cur = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            items.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        items.append("".join(cur).strip())
    return items


def parse_sql_migrations() -> dict[str, dict]:
    """按版本号顺序应用 migrations/*.sql 中的 CREATE TABLE（叠加），返回 表 → 结构。"""
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    tables: dict[str, dict] = {}
    for path in files:
        sql = _strip_comments(path.read_text())
        for m in re.finditer(
                r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\(", sql, re.I):
            name = m.group(1).lower()
            # 提取平衡括号内的列定义体
            depth, start = 1, m.end()
            i = start
            while depth and i < len(sql):
                if sql[i] == "(":
                    depth += 1
                elif sql[i] == ")":
                    depth -= 1
                i += 1
            body = sql[start:i - 1]
            cols: dict[str, dict] = tables.get(name, {}).get("columns", {})
            table_pk: list[str] = tables.get(name, {}).get("pk", [])
            fks: dict[str, str] = tables.get(name, {}).get("fks", {})
            for item in _split_top_level(body):
                head = item.split()[0].upper() if item.split() else ""
                if head in ("CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "EXCLUDE"):
                    # 表级主键：PRIMARY KEY (a, b)
                    pm = re.match(r"PRIMARY\s+KEY\s*\(([^)]+)\)", item, re.I)
                    if pm:
                        table_pk += [c.strip().strip('"').lower()
                                     for c in pm.group(1).split(",")]
                    # 表级外键：FOREIGN KEY (col) REFERENCES t(c)
                    fm = re.match(r"FOREIGN\s+KEY\s*\((\w+)\)\s*REFERENCES\s+(\w+)", item, re.I)
                    if fm:
                        fks[fm.group(1).lower()] = fm.group(2).lower()
                    continue
                cm = re.match(r'"?(\w+)"?\s+(\w+(?:\s*\(\s*[\d,\s]*\s*\))?'
                              r'(?:\s+WITH(?:OUT)?\s+TIME\s+ZONE)?)', item, re.I)
                if not cm:
                    continue
                col = cm.group(1).lower()
                type_str = cm.group(2)
                nullable = not re.search(r"\bNOT\s+NULL\b", item, re.I)
                is_pk = bool(re.search(r"\bPRIMARY\s+KEY\b", item, re.I))
                if is_pk and col not in table_pk:
                    table_pk.append(col)
                # 主键隐含 NOT NULL（PG 语义），SQLA 侧 primary_key=True 也非空
                nullable = nullable and not is_pk
                rm = re.search(r"\bREFERENCES\s+(\w+)", item, re.I)
                if rm:
                    fks[col] = rm.group(1).lower()
                cols[col] = {"type": _norm_sql_type(type_str),
                             "nullable": nullable, "pk": is_pk}
            tables[name] = {"columns": cols, "pk": table_pk, "fks": fks}
        # ALTER TABLE ... ADD COLUMN（增量迁移加列；仅叠加到已建表）
        for m in re.finditer(
                r"ALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(\w+)\s+ADD\s+COLUMN\s+"
                r"(?:IF\s+NOT\s+EXISTS\s+)?\"?(\w+)\"?\s+([^;\n]+)", sql, re.I):
            name = m.group(1).lower()
            if name not in tables:
                continue
            col, defn = m.group(2).lower(), m.group(3)
            type_str = defn.split()[0]
            tm = re.match(r"^(VARCHAR|NUMERIC|TIMESTAMP|TIMESTAMPTZ)\s*\([^)]*\)",
                          defn, re.I)
            if tm:  # 带长度/精度类型补齐括号段（如 VARCHAR(64)）
                type_str = tm.group(0)
            tables[name]["columns"][col] = {
                "type": _norm_sql_type(type_str),
                "nullable": not re.search(r"\bNOT\s+NULL\b", defn, re.I),
                "pk": False,
            }
    return tables


def parse_sqla_models() -> dict[str, dict]:
    """app.models.Base.metadata → 表 → 结构（列类型按 postgresql 方言编译）。"""
    from sqlalchemy import create_engine  # noqa: F401  仅触发方言注册
    from sqlalchemy.dialects import postgresql

    sys.path.insert(0, str(BACKEND))
    from app.models import Base

    tables: dict[str, dict] = {}
    for name, table in Base.metadata.tables.items():
        cols, pk, fks = {}, [], {}
        for col in table.columns:
            raw = str(col.type.compile(dialect=postgresql.dialect()))
            cols[col.name.lower()] = {"type": _norm_sqla_type(raw),
                                      "nullable": bool(col.nullable),
                                      "pk": col.primary_key}
            if col.primary_key:
                pk.append(col.name.lower())
            for fk in col.foreign_keys:
                fks[col.name.lower()] = fk.constraint.referred_table.name.lower()
        tables[name.lower()] = {"columns": cols, "pk": pk, "fks": fks}
    return tables


def compare(sqla: dict, cb: dict) -> tuple[list[str], list[str]]:
    """返回 (errors, warnings)。"""
    errors, warnings = [], []
    only_sqla = sorted(set(sqla) - set(cb))
    only_cb = sorted(set(cb) - set(sqla))
    if only_sqla:
        errors.append(f"表缺失（CloudBase 迁移未建）: {', '.join(only_sqla)}")
    if only_cb:
        errors.append(f"表多余（SQLA 模型不存在）: {', '.join(only_cb)}")
    for t in sorted(set(sqla) & set(cb)):
        a, b = sqla[t], cb[t]
        a_cols, b_cols = a["columns"], b["columns"]
        only_a = sorted(set(a_cols) - set(b_cols))
        only_b = sorted(set(b_cols) - set(a_cols))
        if only_a:
            errors.append(f"[{t}] 列缺失（CloudBase 未建）: {', '.join(only_a)}")
        if only_b:
            errors.append(f"[{t}] 列多余（SQLA 模型无）: {', '.join(only_b)}")
        for c in sorted(set(a_cols) & set(b_cols)):
            ca, cbx = a_cols[c], b_cols[c]
            if ca["type"] != cbx["type"]:
                errors.append(f"[{t}.{c}] 类型不一致: SQLA={ca['type']} SQL={cbx['type']}")
            if ca["nullable"] != cbx["nullable"]:
                errors.append(f"[{t}.{c}] 可空性不一致: SQLA={ca['nullable']} SQL={cbx['nullable']}")
            if ca["pk"] != (c in b["pk"]):
                errors.append(f"[{t}.{c}] 主键归属不一致")
        for col, target in sorted(a["fks"].items()):
            if col not in b_cols:
                continue
            if b["fks"].get(col) != target:
                errors.append(f"[{t}.{col}] 外键指向不一致: SQLA→{target} SQL→{b['fks'].get(col)}")
        if set(a["pk"]) != set(b["pk"]):
            errors.append(f"[{t}] 主键集合不一致: SQLA={a['pk']} SQL={b['pk']}")
    return errors, warnings


def main() -> int:
    sqla = parse_sqla_models()
    cb = parse_sql_migrations()
    errors, warnings = compare(sqla, cb)
    print(f"SQLA 模型表: {len(sqla)} | CloudBase 迁移表: {len(cb)}")
    print(f"比对维度: 表集合 / 列集合 / 类型 / 可空性 / 主键 / 外键指向")
    for w in warnings:
        print(f"WARN  {w}")
    if errors:
        print(f"\n❌ 双轨漂移 {len(errors)} 处：")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("\n✅ 双轨一致：CloudBase migrations 与 SQLAlchemy 模型结构完全对齐")
    return 0


if __name__ == "__main__":
    sys.exit(main())
