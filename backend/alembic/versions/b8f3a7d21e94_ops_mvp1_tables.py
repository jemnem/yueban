"""内容运营闭环 MVP-1：play_sessions.character_id + ops 四表 + R1 规则种子

Revision ID: b8f3a7d21e94
Revises: a9f4e2c71b85
Create Date: 2026-12-02

spec: add-content-ops-mvp1（design D1/D3）：
- play_sessions 补 character_id（所选角色，空=旧客户端/非角色局）+ 聚合索引；
- ops_rules（规则即数据，版本化）/ ops_runs（运行记录与限频）/ ops_insights（洞察卡，
  身份键 rule_key+lesson_id+character_id 活跃态部分唯一）/ ops_actions（修订任务状态机）；
- R1 规则种子：课题低于同类中位数 + 角色显著低于兄弟角色（默认参数）。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = 'b8f3a7d21e94'
down_revision: Union[str, Sequence[str], None] = 'a9f4e2c71b85'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1) 游玩会话补角色维度
    op.add_column("play_sessions", sa.Column("character_id", sa.String(length=32), nullable=False,
                                             server_default="", comment="所选角色 id，空=旧客户端/非角色局"))
    op.create_index("ix_play_sessions_lesson_char", "play_sessions",
                    ["lesson_id", "character_id", "created_at"])

    # 2) ops_rules：规则即数据（版本化）
    op.create_table(
        "ops_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("rule_key", sa.String(64), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("signal", sa.String(32), nullable=False, server_default="completion_rate"),
        sa.Column("params", JSONB, nullable=False, server_default="{}"),
        sa.Column("min_sample", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("insight_type", sa.String(20), nullable=False, server_default="action"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("rule_key", "rule_version", name="ux_ops_rules_key_version"),
    )
    op.create_index("ux_ops_rules_current", "ops_rules", ["rule_key"], unique=True,
                    postgresql_where=sa.text("is_current"))

    # 3) ops_runs：运行记录（上次运行 / 每日自动限频 / 运行统计）
    op.create_table(
        "ops_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trigger", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("status", sa.String(10), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("insights_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("llm_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("summary", JSONB, nullable=True),
        sa.CheckConstraint("trigger IN ('auto','manual')", name="ck_ops_runs_trigger"),
        sa.CheckConstraint("status IN ('running','done','failed')", name="ck_ops_runs_status"),
    )
    op.create_index("ix_ops_runs_started_at", "ops_runs", ["started_at"])

    # 4) ops_insights：洞察卡（身份键去重）
    op.create_table(
        "ops_insights",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("rule_key", sa.String(64), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lesson_id", sa.String(32),
                  sa.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("character_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("insight_type", sa.String(20), nullable=False, server_default="action"),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("evidence", JSONB, nullable=False, server_default="{}"),
        sa.Column("llm_card", JSONB, nullable=True),
        sa.Column("llm_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("rejected_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("ops_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("insight_type IN ('action','observation')", name="ck_ops_insights_type"),
        sa.CheckConstraint("status IN ('pending','adopted','rejected','archived')", name="ck_ops_insights_status"),
    )
    op.create_index("ux_ops_insights_active", "ops_insights", ["rule_key", "lesson_id", "character_id"],
                    unique=True, postgresql_where=sa.text("status IN ('pending','adopted')"))
    op.create_index("ix_ops_insights_status", "ops_insights", ["status"])

    # 5) ops_actions：修订任务（与洞察一对一）
    op.create_table(
        "ops_actions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("insight_id", sa.Integer(), sa.ForeignKey("ops_insights.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("lesson_id", sa.String(32),
                  sa.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("character_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("product", sa.String(20), nullable=False, server_default="script"),
        sa.Column("revision_brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="generating"),
        sa.Column("review_round", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verify_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("baseline_rate", sa.Float(), nullable=False, server_default="0"),
        sa.Column("receipt", JSONB, nullable=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("product IN ('script')", name="ck_ops_actions_product"),
        sa.CheckConstraint(
            "status IN ('generating','reviewing','published','done_valid','done_invalid','failed','abandoned')",
            name="ck_ops_actions_status"),
    )

    # 6) R1 规则种子：角色完局率偏低（课题低于同类中位数 + 角色显著低于兄弟角色）
    op.execute("""
        INSERT INTO ops_rules (rule_key, rule_version, signal, params, min_sample, insight_type, enabled, is_current)
        VALUES ('completion_rate_lag', 1, 'completion_rate',
                '{"lesson_gap_pp": 10, "sibling_gap_pp": 15}'::jsonb, 10, 'action', true, true)
    """)


def downgrade() -> None:
    op.drop_table("ops_actions")
    op.drop_index("ix_ops_insights_status", table_name="ops_insights")
    op.drop_index("ux_ops_insights_active", table_name="ops_insights")
    op.drop_table("ops_insights")
    op.drop_index("ix_ops_runs_started_at", table_name="ops_runs")
    op.drop_table("ops_runs")
    op.drop_index("ux_ops_rules_current", table_name="ops_rules")
    op.drop_table("ops_rules")
    op.drop_index("ix_play_sessions_lesson_char", table_name="play_sessions")
    op.drop_column("play_sessions", "character_id")
