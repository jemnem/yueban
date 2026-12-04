#!/bin/zsh
# 幂等部署两个后端云托管服务（可重复执行，每次执行都把服务收敛到声明的期望状态）
#
# 存储轨道（关键事实）：
#   云端 PG 是 SHARED 实例，不支持 TCP 直连——唯一通路是 HTTP 网关（PostgREST 兼容 REST）。
#   云端服务必须 DB_DRIVER=cloudbase + CLOUDBASE_ENV_ID/CLOUDBASE_API_KEY（backend/.env 已有）。
#   ❌ 云端不要 DATABASE_URL / DATABASE_URL_MIGRATE（那是本地 SQLAlchemy 直连轨专用，
#      注入上云会让 entrypoint 误入 alembic 轨、去连 localhost PG 而崩溃）。
#   ❌ 云端不需要 VPC 配置（HTTP 网关是公网 HTTPS）。
#   schema 迁移由 cloudbase/migrations 经 HTTP 网关管理，entrypoint 跳过 alembic。
#
# 配置分层（desired state）：
#   backend/.env   本地开发基础配置（含 DATABASE_URL=localhost，仅本地有效）
#   backend/.env.cloud   云端覆盖层（可选，不入 git；一般无需创建）
#   本脚本         注入 SERVICE_ROLE / DB_DRIVER=cloudbase / CORS_ORIGINS / 实例边界，
#                  并剔除 DATABASE_URL*（本地专用键，禁止上云）
#   合并顺序：.env 基础 → .env.cloud 覆盖 → 脚本注入/剔除（后写覆盖先写）
#
# 域名派生（仓库中零 hardcode）：
#   静态托管域名 / CORS_ORIGINS ← https://${TCB_ENV_ID}-${CLOUD_APP_ID}.tcloudbaseapp.com
#   （注意必须带 -${CLOUD_APP_ID} 后缀，静态域名不是纯 envId）
#
# ⚠️ --env-params 全量覆盖是刻意设计（脚本即真相）。
#    控制台手工改过的环境变量会在下一次执行时被覆盖——配置变更改 .env / .env.cloud / 脚本。
#
# 已知边界：CLI 无法设置 CPU/内存规格（新建默认 1C/2G），调整走控制台或 MCP updateConfig。
#
# 用法：./scripts/deploy_backend.sh [portal|admin|all]，缺省 all
set -euo pipefail
cd "$(dirname "$0")/.."   # 切到仓库根，读取 .env.local 与 backend/.env*
set -a; source <(grep -v '^#' .env.local 2>/dev/null); set +a
ENV_ID=${TCB_ENV_ID:?请在 .env.local 配置 TCB_ENV_ID}
CLOUD_APP_ID=${CLOUD_APP_ID:?请在 .env.local 配置 CLOUD_APP_ID（appId，见静态托管域名后缀）}
TARGET=${1:-all}

CORS_ORIGIN="https://${ENV_ID}-${CLOUD_APP_ID}.tcloudbaseapp.com"

env_to_json() {
  jq -Rs '
    split("\n")
    | map(select(test("^[A-Za-z_][A-Za-z0-9_]*=")) | capture("^(?<k>[^=]+)=(?<v>.*)") | {(.k): .v})
    | add // {}
  ' "$1"
}

# 基础层 = 本地 .env；覆盖层 = 云端 .env.cloud（存在时按 key 叠加覆盖）
BASE_ENV=$(env_to_json backend/.env)
if [[ -f backend/.env.cloud ]]; then
  BASE_ENV=$(jq -c -s '.[0] * .[1]' \
    <(env_to_json backend/.env) <(env_to_json backend/.env.cloud))
fi

# 本地专用键禁止上云：DATABASE_URL 指向 localhost PG，进入云端会误导 entrypoint 走直连轨
LOCAL_ONLY_KEYS=(DATABASE_URL DATABASE_URL_MIGRATE)

ensure_service() {
  local name=$1 role=$2 minnum=$3
  local params
  params=$(jq -c --arg role "$role" --arg cors "$CORS_ORIGIN" --arg driver cloudbase \
    'delpaths([ $ARGS.positional[] | [.] ] | .)
     | . + {SERVICE_ROLE: $role, DB_DRIVER: $driver, CORS_ORIGINS: $cors}' \
    --args "${LOCAL_ONLY_KEYS[@]}" <<< "$BASE_ENV")
  echo "== deploy $name（SERVICE_ROLE=$role，DB_DRIVER=cloudbase，min=$minnum）=="
  tcb cloudrun deploy -s "$name" --source ./backend --port 8000 \
    --min-num "$minnum" --max-num 3 --open-access-types PUBLIC \
    --env-params "$params" --force --wait --env-id "$ENV_ID"
}

case "$TARGET" in
  portal) ensure_service xueban-portal-api public 1 ;;
  admin)  ensure_service xueban-admin-api  admin 0 ;;
  all)    ensure_service xueban-portal-api public 1
          ensure_service xueban-admin-api  admin 0 ;;
  *) echo "用法: $0 [portal|admin|all]" >&2; exit 1 ;;
esac
