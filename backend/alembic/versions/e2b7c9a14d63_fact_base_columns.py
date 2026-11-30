"""fact base columns on lessons

Revision ID: e2b7c9a14d63
Revises: d8e1a4c72f90
Create Date: 2026-11-28

事实基座下沉：采集时同步抽取 7 维事实，独立存 lesson 级 facts_json / facts_rev。
工作台只显示一张素材底座卡（素材摘要 + 事实摘要），不出现第二层可见结构。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'e2b7c9a14d63'
down_revision: Union[str, Sequence[str], None] = 'd8e1a4c72f90'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("lessons", sa.Column("facts_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("lessons", sa.Column("facts_rev", sa.String(length=24), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("lessons", "facts_rev")
    op.drop_column("lessons", "facts_json")
