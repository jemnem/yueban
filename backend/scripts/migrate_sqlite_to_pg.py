"""一次性迁移脚本：SQLite（backend/data/app.db）→ PostgreSQL。

用法（停写窗口内执行）：
    cd backend
    docker compose -f ../docker-compose.yml up -d db
    DATABASE_URL="postgresql+psycopg://xueban:xueban_dev_password@localhost:5432/xueban" \
        .venv/bin/python scripts/migrate_sqlite_to_pg.py

行为：
- 目标表先清空（幂等，可重跑）
- ISO 字符串时间戳规范化为 aware datetime；空串 → NULL（published_at/started_at/finished_at）
- 孤儿行（lesson_id 不在 lessons 表）清除——FK 级联的前提
- app_settings 不搬：密钥列由 SETTINGS_SECRET 加密，旧 key 已失效，配置需在系统配置页重填
- admin_sessions 不搬：会话过期机制下重登即可
完成后输出每表行数对账。
"""
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (  # noqa: E402
    Artifact, Entitlement, GenerationTask, InquiryCard,
    Lesson, LlmUsage, PlaySession, QuotaCounter, Source, UserIdentity,
)

SQLITE_PATH = str(Path(__file__).resolve().parents[1] / "data" / "app.db")  # 退役前的源库（固定路径，与当前 DATABASE_URL 无关）
# admin_sessions 不搬（会话过期机制下重登即可）；app_settings 不搬（密文由旧 SETTINGS_SECRET 加密，新 key 解不开）
TABLES = [Lesson, Source, GenerationTask, Artifact, LlmUsage, InquiryCard,
          UserIdentity, Entitlement, PlaySession, QuotaCounter]

TIME_FIELDS = {  # 表名 → 需要时间规范化的字段（'' → None，ISO → aware datetime）
    "lessons": {"created_at", "updated_at", "published_at"},
    "sources": {"fetched_at"},
    "generation_tasks": {"started_at", "finished_at"},
    "artifacts": {"created_at"},
    "llm_usage": {"created_at"},
    "inquiry_cards": {"created_at"},
    "user_identities": {"bound_at"},
    "entitlements": {"granted_at"},
    "play_sessions": {"created_at"},
}

JSON_FIELDS = {  # 表名 → JSONB 列：源 SQLite 里是序列化字符串，必须 loads 后再入库（否则双重编码成 JSON 字符串标量）
    "lessons": {"content_json", "sandbox_json", "inquiry_json", "script_json", "acquisition_json"},
    "generation_tasks": {"output_json"},
    "inquiry_cards": {"evidence_json"},
    "play_sessions": {"decision_seq"},
}


def norm_json(v):
    if isinstance(v, str):
        import json
        return json.loads(v)
    return v


def norm_time(v):
    """ISO 字符串 → aware UTC datetime（''/None → NULL；无时区串按 UTC 解释）"""
    if v in ("", None):
        return None
    dt = v if isinstance(v, datetime) else datetime.fromisoformat(v)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def main():
    src = sqlite3.connect(SQLITE_PATH)
    src.row_factory = sqlite3.Row
    pg = engine

    lesson_ids = {r["id"] for r in src.execute("SELECT id FROM lessons")}
    orphan_removed = {}

    with pg.begin() as conn:
        # 目标清空（幂等）
        for model in reversed(TABLES):
            conn.execute(model.__table__.delete())

        for model in TABLES:
            table = model.__tablename__
            cols = [c.name for c in model.__table__.columns]
            rows = [dict(r) for r in src.execute(f"SELECT {','.join(cols)} FROM {table}")]
            # 孤儿清除（有 lesson_id 且非 lessons 表自身）
            if "lesson_id" in cols and table != "lessons":
                before = len(rows)
                rows = [r for r in rows if r["lesson_id"] in lesson_ids]
                if before != len(rows):
                    orphan_removed[table] = before - len(rows)
            # 时间规范化（字符串 → aware datetime）
            for field in TIME_FIELDS.get(table, set()):
                for r in rows:
                    if field in r:
                        r[field] = norm_time(r[field])
            # JSONB 列反序列化（防双重编码）
            for field in JSON_FIELDS.get(table, set()):
                for r in rows:
                    if field in r:
                        r[field] = norm_json(r[field])
            if rows:
                conn.execute(model.__table__.insert(), rows)
            print(f"{table:16s} {len(rows):5d} 行")

    print("---")
    # 整型自增序列同步：搬运保留了源库显式 id，序列必须推到 max(id)+1（否则新插入撞 pkey）
    with engine.connect() as conn:
        for t in ("generation_tasks", "sources", "llm_usage", "artifacts"):
            conn.execute(text(
                f"SELECT setval(pg_get_serial_sequence('{t}','id'), "
                f"COALESCE((SELECT MAX(id) FROM {t}),0)+1, false)"))
        conn.commit()
    print("自增序列已同步")
    if orphan_removed:
        print("孤儿行清除:", orphan_removed)
    # 行数对账
    src_count = {m.__tablename__: src.execute(f"SELECT COUNT(*) FROM {m.__tablename__}").fetchone()[0]
                 for m in TABLES}
    from sqlalchemy import func, select
    with engine.connect() as conn:
        for model in TABLES:
            t = model.__tablename__
            n = conn.execute(select(func.count()).select_from(model.__table__)).scalar()
            flag = "OK" if n == src_count[t] else f"!! 源 {src_count[t]}"
            print(f"{t:16s} 目标 {n:5d}  {flag}")


if __name__ == "__main__":
    if "postgresql" not in settings.database_url:
        sys.exit("DATABASE_URL 未指向 PostgreSQL（检查 backend/.env）")
    if not Path(SQLITE_PATH).exists():
        sys.exit(f"SQLite 源文件不存在: {SQLITE_PATH}")
    main()
