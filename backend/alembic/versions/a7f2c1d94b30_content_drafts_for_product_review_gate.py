"""content_drafts for product-review-gate

Revision ID: a7f2c1d94b30
Revises: 4c254c0952ef
Create Date: 2026-11-29

spec: product-review-gate（design D1）：产物级审核草稿暂存表。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a7f2c1d94b30'
down_revision: Union[str, Sequence[str], None] = '4c254c0952ef'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'content_drafts',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('lesson_id', sa.String(length=32), nullable=False),
        sa.Column('product', sa.String(length=20), nullable=False),
        sa.Column('draft_json', postgresql.JSONB(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='pending_review'),
        sa.Column('feedback_note', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['lesson_id'], ['lessons.id'], ondelete='CASCADE'),
        sa.CheckConstraint("product IN ('content','sandbox','script','inquiry')", name='ck_content_drafts_product'),
        sa.CheckConstraint("status IN ('pending_review','approved','rejected')", name='ck_content_drafts_status'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_content_drafts_lesson_id', 'content_drafts', ['lesson_id'])
    op.create_index('ix_content_drafts_lesson_product', 'content_drafts', ['lesson_id', 'product'])


def downgrade() -> None:
    op.drop_index('ix_content_drafts_lesson_product', table_name='content_drafts')
    op.drop_index('ix_content_drafts_lesson_id', table_name='content_drafts')
    op.drop_table('content_drafts')
