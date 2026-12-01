"""hot-path indexes on created_at

Revision ID: f3d5b7c91e42
Revises: b7e4c2a91f30
Create Date: 2026-12-01

看板热路径索引：dashboard 按 created_at 过滤+排序（play_sessions）、课件列表按
created_at 倒序（lessons），此前均为全表扫描；埋点量增长后延迟失控。
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'f3d5b7c91e42'
down_revision: Union[str, Sequence[str], None] = 'b7e4c2a91f30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_play_sessions_created_at", "play_sessions", ["created_at"])
    op.create_index("ix_lessons_created_at", "lessons", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_lessons_created_at", table_name="lessons")
    op.drop_index("ix_play_sessions_created_at", table_name="play_sessions")
