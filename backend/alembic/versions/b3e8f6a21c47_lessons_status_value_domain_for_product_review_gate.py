"""lessons status value domain for product-review-gate

Revision ID: b3e8f6a21c47
Revises: a7f2c1d94b30
Create Date: 2026-11-29

spec: product-review-gate（design D2）：ready → approved 值域换名，
四列 CHECK 约束同步扩展（status 增 pending_review/approved）。
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b3e8f6a21c47'
down_revision: Union[str, Sequence[str], None] = 'a7f2c1d94b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_MAIN = "status IN ('draft','generating','ready','failed')"
_NEW_MAIN = "status IN ('draft','generating','pending_review','approved','failed')"
_OLD_SUB = "IN ('','draft','generating','ready','failed')"
_NEW_SUB = "IN ('','draft','generating','pending_review','approved','failed')"


def _swap(table: str, old_name: str, new_name: str, old_expr: str, new_expr: str) -> None:
    op.drop_constraint(old_name, table, type_='check')
    op.create_check_constraint(new_name, table, new_expr)


def upgrade() -> None:
    # 三段式：先删全部旧 CHECK → 迁移数据（ready→approved）→ 建新 CHECK。
    # 若"删旧+建新"与 UPDATE 同批，新约束建时会校验存量 ready 行而失败。
    op.drop_constraint('ck_lessons_status', 'lessons', type_='check')
    for name in ('ck_lessons_script_status', 'ck_lessons_sandbox_status', 'ck_lessons_inquiry_status'):
        op.drop_constraint(name, 'lessons', type_='check')
    # 值域换名：存量 ready → approved（祖父条款：旧规则下已上线的课件视为已过审）
    for col in ('status', 'sandbox_status', 'script_status', 'inquiry_status'):
        op.execute(f"UPDATE lessons SET {col} = 'approved' WHERE {col} = 'ready'")
    op.create_check_constraint('ck_lessons_status', 'lessons', _NEW_MAIN)
    for col, name in (('script_status', 'ck_lessons_script_status'),
                      ('sandbox_status', 'ck_lessons_sandbox_status'),
                      ('inquiry_status', 'ck_lessons_inquiry_status')):
        op.create_check_constraint(name, 'lessons', col + " " + _NEW_SUB)


def downgrade() -> None:
    # 先换回旧约束前需先把新值域数据映射回旧值域（approved/pending_review → ready）
    op.drop_constraint('ck_lessons_status', 'lessons', type_='check')
    for name in ('ck_lessons_script_status', 'ck_lessons_sandbox_status', 'ck_lessons_inquiry_status'):
        op.drop_constraint(name, 'lessons', type_='check')
    op.execute("UPDATE lessons SET status = 'ready' WHERE status IN ('pending_review','approved')")
    for col in ('sandbox_status', 'script_status', 'inquiry_status'):
        op.execute(f"UPDATE lessons SET {col} = 'ready' WHERE {col} IN ('pending_review','approved')")
    op.create_check_constraint('ck_lessons_status', 'lessons', _OLD_MAIN)
    for col, name in (('script_status', 'ck_lessons_script_status'),
                      ('sandbox_status', 'ck_lessons_sandbox_status'),
                      ('inquiry_status', 'ck_lessons_inquiry_status')):
        op.create_check_constraint(name, 'lessons', col + " " + _OLD_SUB)
