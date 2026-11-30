#!/usr/bin/env bash
set -euo pipefail

cd /app

# 迁移走 DATABASE_URL_MIGRATE（Supabase Direct connection），由 alembic/env.py
# 读取 settings.migrate_url；运行时 uvicorn 仍用 DATABASE_URL（session pooler）。
# 两者互不覆盖：不要在这里 export DATABASE_URL，否则运行时连接也会被切到直连。
echo "[entrypoint] alembic upgrade head (migrate URL) ..."
alembic upgrade head

echo "[entrypoint] start uvicorn on PORT=${PORT:-8000} ..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
