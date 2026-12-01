"""lessons.dynasty：门户朝代归类字段

Revision ID: a9f4e2c71b85
Revises: f3d5b7c91e42
Create Date: 2026-12-01

门户按朝代筛选内容（运营决策）：Lesson 加结构化 dynasty 列（枚举见 app/dynasty.py），
管理后台下拉选定；为空时目录接口按 era_note/topic 关键词兜底归类（人工值优先）。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a9f4e2c71b85'
down_revision: Union[str, Sequence[str], None] = 'f3d5b7c91e42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("lessons", sa.Column("dynasty", sa.String(length=16), nullable=False,
                                       server_default="", comment="门户朝代归类枚举（app/dynasty.py），空=未人工归类"))


def downgrade() -> None:
    op.drop_column("lessons", "dynasty")
