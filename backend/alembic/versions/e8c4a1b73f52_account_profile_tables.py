"""账号化进度：admin_sessions.external_id 列 + user_profiles 表（spec: add-account-profile-progress D1/D4）

纯增量迁移：既有 admin_sessions 行 external_id 回填空串（匿名会话语义不变），user_profiles 新表无历史数据。

Revision ID: e8c4a1b73f52
Revises: d6b2c8e41a97
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e8c4a1b73f52'
down_revision: Union[str, Sequence[str], None] = 'd6b2c8e41a97'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('admin_sessions',
                  sa.Column('external_id', sa.String(length=64), nullable=False, server_default=''))
    op.create_table(
        'user_profiles',
        sa.Column('user_key', sa.String(length=64), primary_key=True),
        sa.Column('nickname', sa.String(length=64), nullable=False, server_default=''),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('user_profiles')
    op.drop_column('admin_sessions', 'external_id')
