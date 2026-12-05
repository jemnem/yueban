"""「上次玩的课件」：user_profiles 加 last_lesson_id/last_played_at（spec: portal-progress-stats D1）

纯增量：既有行回填空串/NULL（语义=从未进入过课件数据页）。

Revision ID: a7f2d9c4e815
Revises: e8c4a1b73f52
Create Date: 2026-12-05

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a7f2d9c4e815'
down_revision: Union[str, Sequence[str], None] = 'e8c4a1b73f52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('user_profiles',
                  sa.Column('last_lesson_id', sa.String(length=32), nullable=False, server_default=''))
    op.add_column('user_profiles',
                  sa.Column('last_played_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('user_profiles', 'last_played_at')
    op.drop_column('user_profiles', 'last_lesson_id')
