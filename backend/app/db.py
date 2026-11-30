"""数据库引擎与会话（PostgreSQL）。

存储层规格见 openspec/changes/migrate-sqlite-to-postgres：
- 唯一生产存储 = PostgreSQL（DATABASE_URL，postgresql+psycopg://）
- schema 演进由 Alembic 管理，init_db 只负责 upgrade head + 一次性数据修复；
  SQLite 的手写 PRAGMA 缺列迁移已整体移除（列漂移事故的根）
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import BASE_DIR, settings

# cloudbase 轨没有 DATABASE_URL（SHARED PG 仅 HTTP 网关可达），导入期不得建 engine
# ——否则 uvicorn 加载 app 时即崩。engine/SessionLocal 仅在配置了直连串时创建。
engine = None
SessionLocal = None
if settings.database_url:
    engine = create_engine(
        settings.database_url,
        pool_pre_ping=True,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
else:
    def SessionLocal(*_args, **_kwargs):  # noqa: N802  占位：cloudbase 轨误用直连时给出明确报错
        raise RuntimeError(
            "DATABASE_URL 未配置（DB_DRIVER=cloudbase 走 CloudBase 网关，不走直连轨）；"
            "出现本错误说明有代码在 cloudbase 轨上调用了未迁移的 SQLAlchemy 分支"
        )


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """执行 Alembic 迁移到最新版本；应用启动与测试基座共用。"""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BASE_DIR / "alembic.ini"))
    # 迁移走 migrate_url（DATABASE_URL_MIGRATE 直连，缺省回退运行时串）
    cfg.set_main_option("sqlalchemy.url", settings.migrate_url)
    try:
        command.upgrade(cfg, "head")
    except Exception as e:  # noqa: BLE001
        if "connect" in str(e).lower() or "refused" in str(e).lower():
            raise RuntimeError(
                "PostgreSQL 不可达。前置条件：docker compose up -d db（见 docker-compose.yml），"
                "并确认 backend/.env 的 DATABASE_URL 指向正确实例。"
            ) from e
        raise
