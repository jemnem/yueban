"""material rev columns on lessons

Revision ID: d8e1a4c72f90
Revises: c5d9e7f8a123
Create Date: 2026-11-28

产物审核通过时绑定素材池版本号（spec: 素材底座）：
四产物共用 lesson 级素材池，素材增删/剔除会改变 material_rev；
与产物通过时记录的 rev 不一致即为「素材已更新，建议重新生成」。
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd8e1a4c72f90'
down_revision: Union[str, Sequence[str], None] = 'c5d9e7f8a123'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLS = ("content_rev", "sandbox_rev", "script_rev", "inquiry_rev")


def upgrade() -> None:
    for col in _COLS:
        op.add_column("lessons", sa.Column(col, sa.String(length=24), nullable=False, server_default=""))


def downgrade() -> None:
    for col in _COLS:
        op.drop_column("lessons", col)
