"""数据模型（PostgreSQL：timestamptz + JSONB + FK 级联 + CHECK 约束；迁移规格见 openspec postgres-storage）"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def uid() -> str:
    return uuid.uuid4().hex  # 不可枚举


def utcnow() -> datetime:
    """统一 aware UTC（timestamptz 列语义）"""
    return datetime.now(timezone.utc)


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (
        CheckConstraint("status IN ('draft','generating','pending_review','approved','failed')", name="ck_lessons_status"),  # spec: product-review-gate
        CheckConstraint("script_status IN ('','draft','generating','pending_review','approved','failed')", name="ck_lessons_script_status"),
        CheckConstraint("sandbox_status IN ('','draft','generating','pending_review','approved','failed')", name="ck_lessons_sandbox_status"),
        CheckConstraint("inquiry_status IN ('','draft','generating','pending_review','approved','failed')", name="ck_lessons_inquiry_status"),
        CheckConstraint("mode IN ('textbook','open')", name="ck_lessons_mode"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    topic: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # 与上方 ck_lessons_status 值域一致：draft/generating/pending_review/approved/failed
    mode: Mapped[str] = mapped_column(String(20), default="textbook")  # textbook=教材锚点 / open=纯知乎课外拓展
    # 主题级描述（门户卡片/详情介绍用）：客观史实向，与任何单一产物（剧本杀/沙盘/探究）解耦；
    # 内容流水线 Stage 10 生成，管理后台可编辑
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 门户朝代归类（枚举见 app/dynasty.py）：管理后台下拉选定；为空时 catalog 按关键词兜底归类
    dynasty: Mapped[str] = mapped_column(String(16), default="")
    content_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # 沙盘演练（附属产物）：推演数据与史实内容严格分离
    sandbox_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    sandbox_status: Mapped[str] = mapped_column(String(20), default="")  # 值域与 script_status 一致：空/draft/generating/pending_review/approved/failed
    # 深度探究（附属产物）：立场分组证据卡包
    inquiry_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    inquiry_status: Mapped[str] = mapped_column(String(20), default="")  # 空/generating/ready/failed
    # 素材采集报告（design D5）：研读综述/引用验证/覆盖度裁决/补采记录；采集态由 stages 推断，无独立 status
    acquisition_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # 事实基座：采集时从素材同步抽取的 7 维事实（时间/地点/人物/事件/起因/经过/结果），
    # 独立存储；工作台只在素材底座卡显示摘要，不出现第二层可见结构
    facts_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    facts_rev: Mapped[str] = mapped_column(String(24), default="")
    # 剧本杀（附属产物）：draft/generating/pending_review/ready/failed
    script_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    script_status: Mapped[str] = mapped_column(String(20), default="")
    # 产物审核通过时绑定的素材池版本号（pipeline/materials.material_rev）；
    # 与当前版本不一致 = 产物基于旧素材生成，工作台提示「建议重新生成」
    content_rev: Mapped[str] = mapped_column(String(24), default="")
    sandbox_rev: Mapped[str] = mapped_column(String(24), default="")
    script_rev: Mapped[str] = mapped_column(String(24), default="")
    inquiry_rev: Mapped[str] = mapped_column(String(24), default="")
    # 玩家门户上架（与 script_status 正交）：玩家可见 = is_published AND script_status='ready'
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 体验卷标记（spec: add-anon-trial-entitlement D1）：匿名仅可达 is_trial=true 的上架课件
    is_trial: Mapped[bool] = mapped_column(Boolean, default=False)
    # 剧本画布乐观锁专用版本号（与 updated_at 解耦：流水线各 runner 会 bump updated_at，
    # 不应干扰画布 409 冲突判定；仅画布保存接口递增）
    script_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Source(Base):
    __tablename__ = "sources"
    # POC：暂不去重，每次检索结果都是独立行；content_hash 仅记录，供后期去重调整
    __table_args__ = (CheckConstraint("authority_level BETWEEN 1 AND 4", name="ck_sources_authority"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str] = mapped_column(String(128), default="")
    url: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(300), default="")
    excerpt: Mapped[str] = mapped_column(Text, default="")
    voteup: Mapped[int] = mapped_column(Integer, default=0)
    authority_level: Mapped[int] = mapped_column(Integer, default=1)  # 1-4，缺失按 1
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    # 老师按需求项手剔（spec 7.1）：仅剔除不删行（区别于 Stage 2 机器审核删行），可随重新核查恢复
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GenerationTask(Base):
    __tablename__ = "generation_tasks"
    __table_args__ = (
        UniqueConstraint("lesson_id", "stage"),
        CheckConstraint("status IN ('pending','running','done','failed')", name="ck_generation_tasks_status"),
        CheckConstraint("stage BETWEEN 0 AND 499", name="ck_generation_tasks_stage"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    stage: Mapped[int] = mapped_column(Integer)  # 0-10 主流程 / 101-104 沙盘 / 201-202 探究 / 299 采集哨兵 / 300+ 采集 / 400-404 剧本杀
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/running/done/failed
    output_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    retried: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # svg
    path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LlmUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    agent: Mapped[str] = mapped_column(String(64))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuotaCounter(Base):
    """额度计数（key 维度单行累加；替代进程内计数器，重启/多 worker 一致）"""
    __tablename__ = "quota_counters"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class InquiryCard(Base):
    """深度探究卡：origin 区分学生论证卡与 AI 观点（AI 观点逐篇独立审核）"""
    __tablename__ = "inquiry_cards"
    __table_args__ = (
        CheckConstraint("origin IN ('student','ai')", name="ck_inquiry_cards_origin"),
        CheckConstraint("status IN ('pending_review','approved','rejected')", name="ck_inquiry_cards_status"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    student_name: Mapped[str] = mapped_column(String(64))
    stance: Mapped[str] = mapped_column(String(120))
    claim: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[dict] = mapped_column(JSONB)  # [{source_idx, side, reason}]
    origin: Mapped[str] = mapped_column(String(10), default="student")  # student=学生论证卡 / ai=AI 观点
    status: Mapped[str] = mapped_column(String(20), default="approved")  # 观点独立审核
    feedback_note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdminSession(Base):
    """会话 token（kind 区分会话域：admin=管理端 / portal=玩家门户；互斥校验见 deps.py）"""
    __tablename__ = "admin_sessions"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)  # secrets.token_hex(32)
    kind: Mapped[str] = mapped_column(String(10), default="admin")  # admin/portal
    # portal 会话专属：签发时写入的 CloudBase 外部ID（spec: add-account-profile-progress D1），
    # admin 会话恒为空；进度派生键 cb:<external_id> 由本列推导，请求层免重复验签
    external_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: utcnow() + timedelta(days=7))


class UserIdentity(Base):
    """匿名 uuid ↔ 外部身份绑定（provider：zhihu OAuth / cloudbase_email）：
    一个外部 ID 可绑多个设备 uuid，历史行不回填；zhihu_user_id 列名保留（语义扩展为外部用户 ID）"""
    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("anon_uuid", "provider", "zhihu_user_id", name="uq_user_identities_pair"),
        Index("ix_user_identities_external", "provider", "zhihu_user_id"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    anon_uuid: Mapped[str] = mapped_column(String(32), index=True)
    provider: Mapped[str] = mapped_column(String(16), default="zhihu")  # zhihu / cloudbase_email
    zhihu_user_id: Mapped[str] = mapped_column(String(64), index=True)  # 外部用户 ID
    bound_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Entitlement(Base):
    """权益行（design D6）：数据期上架包隐式免费（不插行），V0.2 支付以插行接入（source=payment 等）"""
    __tablename__ = "entitlements"
    __table_args__ = (
        UniqueConstraint("user_key", "lesson_id", name="uq_entitlements_user_lesson"),
        CheckConstraint("source IN ('free','payment','membership','redeem')", name="ck_entitlements_source"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    user_key: Mapped[str] = mapped_column(String(64), index=True)  # 匿名 uuid 或登录用户派生键
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(20), default="free")  # free/payment/membership/redeem
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserProfile(Base):
    """账号资料（spec: add-account-profile-progress D4）：键=派生键（cb:<外部ID>），仅登录用户有行"""
    __tablename__ = "user_profiles"
    user_key: Mapped[str] = mapped_column(String(64), primary_key=True)  # 派生键
    nickname: Mapped[str] = mapped_column(String(64), default="")  # 1–12 字，空串=未设置
    # 「上次玩的课件」（spec: portal-progress-stats D1）：课件=历史主题，只记最近一次；
    # 门户数据接口（play_data / inquiry analyses）成功返回时服务端自记，客户端零触发
    last_lesson_id: Mapped[str] = mapped_column(String(32), default="")
    last_played_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AppSetting(Base):
    """配置中心 DB 覆盖值（任务 3）：密钥类 Fernet 加密落库；无行 = 回落 .env 默认"""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContentDraft(Base):
    """产物级审核草稿暂存（spec: product-review-gate D1/D3）：
    四类产物的重生成/首次生成一律先落草稿（pending_review），人工审核通过才原子切换为
    lesson 行上的正式 JSON 列——正式内容列只被 approve 写入，永不被驳回或修改。"""
    __tablename__ = "content_drafts"
    __table_args__ = (
        CheckConstraint(
            "product IN ('content','sandbox','script','inquiry')", name="ck_content_drafts_product"
        ),
        CheckConstraint(
            "status IN ('pending_review','approved','rejected')", name="ck_content_drafts_status"
        ),
        Index("ix_content_drafts_lesson_product", "lesson_id", "product"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    product: Mapped[str] = mapped_column(String(20))  # content/sandbox/script/inquiry
    draft_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending_review")
    feedback_note: Mapped[str] = mapped_column(Text, default="")  # 驳回意见（下一版重生成的 feedback）
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlaySession(Base):
    """游玩会话埋点（任务 2）：POST /api/stats/session 公开上报，dashboard 聚合"""
    __tablename__ = "play_sessions"
    __table_args__ = (
        CheckConstraint("session_type IN ('script','sandbox','inquiry','guide')", name="ck_play_sessions_type"),
        CheckConstraint("channel IN ('admin','web','micro','aiworks')", name="ck_play_sessions_channel"),
        # 热查询复合索引：_user_finished 解锁判定 + 用户维度统计（每次门户 play 请求都走）
        Index("ix_play_sessions_lesson_user", "lesson_id", "user_id", "session_type"),
        # 角色完局率聚合（ops MVP-1）：按课题 × 角色 × 时间取窗口内最早一局
        Index("ix_play_sessions_lesson_char", "lesson_id", "character_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    session_type: Mapped[str] = mapped_column(String(20), default="script")  # script/sandbox/inquiry/guide
    channel: Mapped[str] = mapped_column(String(20), default="admin")  # admin/web/micro/aiworks
    user_id: Mapped[str] = mapped_column(String(32), default="")  # admin 渠道="admin"；其他=匿名 uuid
    # 所选角色 id（spec: add-content-ops-mvp1 D1）：ScriptPlayer 选角后由 beacon 随本局上报；
    # 空串 = 旧客户端未升级或非剧本局，只参与课题级统计、不参与角色级统计
    character_id: Mapped[str] = mapped_column(String(32), default="")
    decision_seq: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # script: [{act_no, choice_idx, dwell_ms}]；sandbox: [{node_id, opt_idx, dwell_ms}]
    # 先存不算：L2 上包分布 / L4 面板的原料（V0.2 玩家量起来再开指标）
    abandon_node: Mapped[str] = mapped_column(String(64), default="")  # 空 = 完局
    ending_id: Mapped[str] = mapped_column(String(32), default="")
    share_clicked: Mapped[bool] = mapped_column(Boolean, default=False)
    dwell_total_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 完局可信标记（design D4 防伪造）：script 完局行需通过 nonce 签名 + 服务端最短时长 + 决策覆盖校验，
    # 折二/三/四解锁只认 verified=True 的行（api/nonces.py 校验，落库时定谳）
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------- 内容运营闭环 MVP-1（spec: add-content-ops-mvp1，design D3）----------


class OpsRule(Base):
    """规则即数据（版本化）：判定过程确定性、可回放；同一 rule_key 只有一个 current 版本"""
    __tablename__ = "ops_rules"
    __table_args__ = (
        UniqueConstraint("rule_key", "rule_version", name="ux_ops_rules_key_version"),
        Index("ux_ops_rules_current", "rule_key", unique=True,
              postgresql_where=text("is_current")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_key: Mapped[str] = mapped_column(String(64))  # 如 completion_rate_lag
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    signal: Mapped[str] = mapped_column(String(32), default="completion_rate")  # 信号类型
    params: Mapped[dict] = mapped_column(JSONB, default=dict)  # {lesson_gap_pp, sibling_gap_pp, ...}
    min_sample: Mapped[int] = mapped_column(Integer, default=10)  # 样本硬门槛
    insight_type: Mapped[str] = mapped_column(String(20), default="action")  # action/observation
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OpsRun(Base):
    """洞察运行记录：支撑「上次运行」「每自然日自动 1 次」限频与运行统计（零命中运行也有落点）"""
    __tablename__ = "ops_runs"
    __table_args__ = (
        CheckConstraint("trigger IN ('auto','manual')", name="ck_ops_runs_trigger"),
        CheckConstraint("status IN ('running','done','failed')", name="ck_ops_runs_status"),
        Index("ix_ops_runs_started_at", "started_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger: Mapped[str] = mapped_column(String(10), default="manual")  # auto=惰性到期 / manual=手动
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_days: Mapped[int] = mapped_column(Integer, default=14)
    status: Mapped[str] = mapped_column(String(10), default="running")  # running/done/failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    insights_created: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # {notes: [...], lessons_scanned: n}


class OpsInsight(Base):
    """洞察卡：身份键 = rule_key + lesson_id + character_id；
    活跃态（pending/adopted）同键唯一（部分唯一索引），去重三态由此判定"""
    __tablename__ = "ops_insights"
    __table_args__ = (
        CheckConstraint("insight_type IN ('action','observation')", name="ck_ops_insights_type"),
        CheckConstraint("status IN ('pending','adopted','rejected','archived')", name="ck_ops_insights_status"),
        Index("ux_ops_insights_active", "rule_key", "lesson_id", "character_id", unique=True,
              postgresql_where=text("status IN ('pending','adopted')")),
        Index("ix_ops_insights_status", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_key: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    character_id: Mapped[str] = mapped_column(String(64), default="")  # 剧本 characters[].id
    insight_type: Mapped[str] = mapped_column(String(20), default="action")  # action=行动卡 / observation=观察卡
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_days: Mapped[int] = mapped_column(Integer, default=14)
    # 证据快照：lesson_rate/median/lesson_n/char_rate/char_n/char_finished/siblings[]/window/first_attempt/verified_finished
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_card: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # {title,diagnosis,revision_brief,expected_effect}
    llm_used: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/adopted/rejected/archived
    rejected_reason: Mapped[str] = mapped_column(Text, default="")  # 驳回理由（必填，参与规则复盘）
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 驳回时间（记录用，无冷却逻辑）
    run_id: Mapped[int | None] = mapped_column(ForeignKey("ops_runs.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OpsAction(Base):
    """修订任务（采纳后跟踪，与洞察一对一）：状态机见 design D7"""
    __tablename__ = "ops_actions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('generating','reviewing','published','done_valid','done_invalid','failed','abandoned')",
            name="ck_ops_actions_status"),
        CheckConstraint("product IN ('script')", name="ck_ops_actions_product"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    insight_id: Mapped[int] = mapped_column(ForeignKey("ops_insights.id", ondelete="CASCADE"), unique=True)
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    character_id: Mapped[str] = mapped_column(String(64), default="")
    product: Mapped[str] = mapped_column(String(20), default="script")  # MVP 只有角色剧本修订
    revision_brief: Mapped[str] = mapped_column(Text, default="")  # 修订指令 = 管线 feedback
    status: Mapped[str] = mapped_column(String(20), default="generating")
    review_round: Mapped[int] = mapped_column(Integer, default=0)  # 产物页打回轮次（≤2）
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verify_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # 上架 +14 天
    baseline_rate: Mapped[float] = mapped_column(Float, default=0.0)  # 采纳时角色完局率（百分数）
    receipt: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # {baseline_rate,current_rate,delta_pp,...}
    error: Mapped[str] = mapped_column(Text, default="")  # 生成失败原因（管线 error 透传）
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
