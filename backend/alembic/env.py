"""Alembic 迁移环境：URL 优先来自 DATABASE_URL_MIGRATE（直连），缺省回退 DATABASE_URL；metadata 来自 app.models.Base"""
from logging.config import fileConfig

from sqlalchemy import pool

from alembic import context

from app.config import settings
from app.models import Base  # noqa: F401  target_metadata 需要 import 触发表注册

config = context.config
# 迁移必须走直连（Supabase Direct connection）：session pooler 也能跑 DDL，
# 但 transaction pooler 不支持 prepared statement / advisory lock，Alembic 会失败。
config.set_main_option("sqlalchemy.url", settings.migrate_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    from sqlalchemy import create_engine

    connectable = create_engine(config.get_main_option("sqlalchemy.url"), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        do_run_migrations(connection)


run_migrations_online()
