"""inquiry card origin/review status

Revision ID: b7e4c2a91f30
Revises: e2b7c9a14d63
Create Date: 2026-11-29

深度探究改为「视角卡 → 逐篇观点独立审核」：
- origin 区分学生论证卡（student）与 AI 深度观点（ai）；
- status 为观点独立状态（pending_review/approved/rejected）；
- 存量 AI 分析回填为 ai + approved，避免已上架内容消失。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'b7e4c2a91f30'
down_revision: Union[str, Sequence[str], None] = 'e2b7c9a14d63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("inquiry_cards", sa.Column("origin", sa.String(length=10), nullable=False, server_default="student"))
    op.add_column("inquiry_cards", sa.Column("status", sa.String(length=20), nullable=False, server_default="approved"))
    op.add_column("inquiry_cards", sa.Column("feedback_note", sa.Text(), nullable=False, server_default=""))
    op.add_column("inquiry_cards", sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True))
    # 存量 AI 深度分析：识别并纳入新状态机（历史内容默认已通过，保持线上可见）
    op.execute("UPDATE inquiry_cards SET origin = 'ai' WHERE student_name = 'AI 深度推演'")
    op.create_check_constraint("ck_inquiry_cards_origin", "inquiry_cards", "origin IN ('student','ai')")
    op.create_check_constraint("ck_inquiry_cards_status", "inquiry_cards",
                               "status IN ('pending_review','approved','rejected')")


def downgrade() -> None:
    op.drop_constraint("ck_inquiry_cards_status", "inquiry_cards", type_="check")
    op.drop_constraint("ck_inquiry_cards_origin", "inquiry_cards", type_="check")
    op.drop_column("inquiry_cards", "decided_at")
    op.drop_column("inquiry_cards", "feedback_note")
    op.drop_column("inquiry_cards", "status")
    op.drop_column("inquiry_cards", "origin")
