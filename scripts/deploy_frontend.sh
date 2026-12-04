#!/bin/zsh
# 部署两个前端 SPA（只部署，不构建——构建用 build_frontend.sh；数据库迁移用 deploy_database.sh）
# 读取根 cloudbaserc.json：hosting×2（portal → /，admin → /admin-console）
set -euo pipefail
cd "$(dirname "$0")/.."   # 切到仓库根，保证根清单与 .env.local 被正确读取
set -a; source <(grep -v '^#' .env.local 2>/dev/null); set +a
ENV_ID=${TCB_ENV_ID:?请在 .env.local 配置 TCB_ENV_ID}

# 先预览变更计划，再正式部署
tcb validate -e "$ENV_ID"
tcb deploy --dry-run -e "$ENV_ID"
echo "---- 以上为变更预览，即将正式部署 ----"
tcb deploy --yes -e "$ENV_ID"
