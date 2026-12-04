#!/bin/zsh
# 构建两个前端 SPA（只构建，不部署——部署用 deploy_frontend.sh）
# 域名全部从云端派生：仓库与本地文件中不存在任何 hardcode 域名
set -euo pipefail
cd "$(dirname "$0")/.."   # 切到仓库根，保证 .env.local 与 --prefix 路径稳定
set -a; source <(grep -v '^#' .env.local 2>/dev/null); set +a
ENV_ID=${TCB_ENV_ID:?请在 .env.local 配置 TCB_ENV_ID}

derive() {
  local url
  # CLI 返回结构：{ data: { BaseInfo: { DefaultDomainName } } }；兜底兼容旧扁平结构
  url=$(tcb cloudrun detail -s "$1" -e "$ENV_ID" --json \
    | jq -r '.data.BaseInfo.DefaultDomainName // .DefaultDomainName // empty')
  if [[ -z "$url" ]]; then
    echo "错误：查不到服务 $1 的域名" >&2
    exit 1
  fi
  echo "$url"
}

PORTAL_API_BASE=$(derive xueban-portal-api)
ADMIN_API_BASE=$(derive xueban-admin-api)
echo "portal API: $PORTAL_API_BASE"
echo "admin  API: $ADMIN_API_BASE"

VITE_API_BASE="$PORTAL_API_BASE" npm --prefix portal  run build:cloud
VITE_API_BASE="$ADMIN_API_BASE"  npm --prefix frontend run build:cloud:admin
