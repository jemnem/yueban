"""存量数据回填（spec: product-review-gate，design 迁移计划）。幂等，可重复执行：
① ready → approved 值域换名（迁移 b3e8f6a21c47 已做，此为旧库/异常路径兜底）
② 为存量 pending_review 产物合成草稿行（迁移 c5d9e7f8a123 已做，此为兜底）

用法：cd backend && .venv/bin/python scripts/backfill_product_status.py
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, init_db  # noqa: E402

STATUS_COLS = ("status", "sandbox_status", "script_status", "inquiry_status")

_SYNTH_SQL = """
INSERT INTO content_drafts (lesson_id, product, draft_json, status, feedback_note, created_at)
SELECT l.id, p.product, j.js, 'pending_review', '存量 pending_review 迁移', :now
FROM lessons l
CROSS JOIN LATERAL (VALUES
    ('content',  l.status), ('sandbox',  l.sandbox_status),
    ('script',   l.script_status), ('inquiry',  l.inquiry_status)
) AS p(product, st)
CROSS JOIN LATERAL (VALUES
    ('content',  l.content_json), ('sandbox',  l.sandbox_json),
    ('script',   l.script_json), ('inquiry',  l.inquiry_json)
) AS j(product, js)
WHERE p.product = j.product AND p.st = 'pending_review' AND j.js IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM content_drafts d
                  WHERE d.lesson_id = l.id AND d.product = p.product AND d.status = 'pending_review')
"""


def migrate_ready_to_approved(s) -> int:
    total = 0
    for col in STATUS_COLS:
        res = s.execute(text(f"UPDATE lessons SET {col} = 'approved' WHERE {col} = 'ready'"))
        total += res.rowcount or 0
    return total


def synthesize_legacy_drafts(s) -> int:
    res = s.execute(text(_SYNTH_SQL), {"now": datetime.now(timezone.utc)})
    return res.rowcount or 0


def main() -> None:
    init_db()
    with SessionLocal() as s:
        n1 = migrate_ready_to_approved(s)
        n2 = synthesize_legacy_drafts(s)
        s.commit()
    print(f"ready→approved x{n1}；存量 pending_review 合成草稿 x{n2}")


if __name__ == "__main__":
    main()
