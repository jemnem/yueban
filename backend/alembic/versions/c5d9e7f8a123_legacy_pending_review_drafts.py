"""legacy pending_review drafts for product-review-gate

Revision ID: c5d9e7f8a123
Revises: b3e8f6a21c47
Create Date: 2026-11-29

存量缺口修复（spec: product-review-gate）：旧模型下 AI 初稿直接写在 lessons 的正式 JSON 列上
（script_status='pending_review'）。新模型要求"在途草稿必须存在于 content_drafts 表"——
为这些存量初稿合成草稿行，使其能进入新审核面板流转（保持人工审核语义，不自动通过）。
幂等：仅当该产物无在途草稿时插入。
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c5d9e7f8a123'
down_revision: Union[str, Sequence[str], None] = 'b3e8f6a21c47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SYNTH_SQL = """
INSERT INTO content_drafts (lesson_id, product, draft_json, status, feedback_note, created_at)
SELECT l.id, p.product, j.js, 'pending_review', '存量 pending_review 迁移', now()
FROM lessons l
CROSS JOIN LATERAL (VALUES
    ('content',  l.status),
    ('sandbox',  l.sandbox_status),
    ('script',   l.script_status),
    ('inquiry',  l.inquiry_status)
) AS p(product, st)
CROSS JOIN LATERAL (VALUES
    ('content',  l.content_json),
    ('sandbox',  l.sandbox_json),
    ('script',   l.script_json),
    ('inquiry',  l.inquiry_json)
) AS j(product, js)
WHERE p.product = j.product
  AND p.st = 'pending_review'
  AND NOT EXISTS (
      SELECT 1 FROM content_drafts d
      WHERE d.lesson_id = l.id AND d.product = p.product AND d.status = 'pending_review'
  )
"""


def upgrade() -> None:
    op.execute(_SYNTH_SQL)


def downgrade() -> None:
    # 合成的存量草稿（标记文案可识别）随 downgrade 删除；人工新建的草稿不受影响
    op.execute("DELETE FROM content_drafts WHERE feedback_note = '存量 pending_review 迁移'")
