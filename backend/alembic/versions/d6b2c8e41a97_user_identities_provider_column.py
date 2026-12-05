"""user_identities provider column（spec: email-otp-login，design D2）

既有数据零变更：provider 全部回填默认 'zhihu'，唯一约束替换前后行集不变。

Revision ID: d6b2c8e41a97
Revises: b8f3a7d21e94
Create Date: 2026-12-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd6b2c8e41a97'
down_revision: Union[str, Sequence[str], None] = 'b8f3a7d21e94'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """加列（默认 zhihu，既有行自动回填）→ 替换唯一约束 → 加外部身份查询索引"""
    op.add_column('user_identities',
                  sa.Column('provider', sa.String(length=16), nullable=False, server_default='zhihu'))
    op.drop_constraint('uq_user_identities_pair', 'user_identities', type_='unique')
    op.create_unique_constraint('uq_user_identities_pair', 'user_identities',
                                ['anon_uuid', 'provider', 'zhihu_user_id'])
    op.create_index('ix_user_identities_external', 'user_identities', ['provider', 'zhihu_user_id'])


def downgrade() -> None:
    op.drop_index('ix_user_identities_external', table_name='user_identities')
    op.drop_constraint('uq_user_identities_pair', 'user_identities', type_='unique')
    op.create_unique_constraint('uq_user_identities_pair', 'user_identities',
                                ['anon_uuid', 'zhihu_user_id'])
    op.drop_column('user_identities', 'provider')
