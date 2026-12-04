#!/bin/zsh
# 执行 CloudBase PostgreSQL 迁移（与前端部署解耦——前端部署用 deploy_frontend.sh）
# 迁移文件在 cloudbase/migrations/，按文件名时间戳版本与云端台账比对后应用增量
set -euo pipefail
cd "$(dirname "$0")/.."   # 切到仓库根，保证 .env.local 与迁移目录路径稳定
set -a; source <(grep -v '^#' .env.local 2>/dev/null); set +a
ENV_ID=${TCB_ENV_ID:?请在 .env.local 配置 TCB_ENV_ID}

# 先展示本地/远端差异，再应用待执行的迁移
tcb db pg migration list -e "$ENV_ID"
echo "---- 以上为迁移差异预览，即将应用待执行迁移 ----"
tcb db pg migration up -e "$ENV_ID"
