#!/usr/bin/env bash
set -euo pipefail

cd /app

# Alembic 只服务直连轨（DB_DRIVER=sqlalchemy，TCP 可达的 PG，迁移是部署步骤）。
# DB_DRIVER=cloudbase 时 schema 由 cloudbase/migrations 管理（HTTP 网关无法跑 DDL），
# 必须跳过 alembic —— 否则容器内没有 TCP 可达的 PG，启动直接失败。
# 驱动取值：环境变量优先（云托管注入），缺省再读 .env（本地直连轨）。
driver="${DB_DRIVER:-}"
if [ -z "$driver" ]; then
  driver=$(grep -E '^DB_DRIVER=' .env 2>/dev/null | tail -1 | cut -d= -f2- \
           | sed -E 's/[[:space:]]*#.*//; s/[[:space:]]+$//') || true
fi

if [ "${driver:-}" != "cloudbase" ]; then
  # 直连轨：迁移走 DATABASE_URL_MIGRATE（Supabase Direct connection），由
  # alembic/env.py 读取 settings.migrate_url；运行时 uvicorn 仍用 DATABASE_URL。
  # 两者互不覆盖：不要在这里 export DATABASE_URL，否则运行时连接也会被切到直连。
  echo "[entrypoint] alembic upgrade head (migrate URL) ..."
  alembic upgrade head
else
  echo "[entrypoint] DB_DRIVER=cloudbase：schema 由 cloudbase/migrations 管理，跳过 alembic"
fi

echo "[entrypoint] start uvicorn on PORT=${PORT:-8000} ..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
