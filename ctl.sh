#!/usr/bin/env bash
# 知乎学伴 服务控制脚本
# 用法：./ctl.sh {start|stop|restart|status} [backend|frontend|portal|all]（缺省 all）
# 说明：后端 uvicorn :8001（backend/.venv，管理端与门户共用同一实例；PG 存储见 docker-compose.yml）；
#       管理端前端 vite :5173 与门户 vite :5174（dev）的 /api 均代理到 8001；
#       启动前置：DB_DRIVER=sqlalchemy（默认）时需 docker compose up -d db（本地 PG），
#       backend 启动前自动执行 alembic upgrade head（schema 迁移是部署步骤，不在 uvicorn 生命周期内）；
#       DB_DRIVER=cloudbase 时走 CloudBase HTTP 网关，schema 归 cloudbase/migrations，无需本地库。
#       上线若改用构建产物，把 FRONTEND_CMD 换成 `npm run preview -- --port 5173 --host` 即可。
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="$ROOT/logs"; mkdir -p "$LOG_DIR"

BACKEND_PORT=8001
FRONTEND_PORT=5173
PORTAL_PORT=5174
BACKEND_PID_FILE="$LOG_DIR/backend.pid"
FRONTEND_PID_FILE="$LOG_DIR/frontend.pid"
PORTAL_PID_FILE="$LOG_DIR/portal.pid"
# start_one 经 bash -c 重放函数体，这几个变量必须对子进程可见
export ROOT BACKEND_PORT FRONTEND_PORT PORTAL_PORT

backend_cmd()  {
  cd "$ROOT/backend" || exit 1
  # Alembic 只服务直连轨（TCP 可达的 PG，迁移是部署步骤不在 uvicorn 生命周期内）；
  # DB_DRIVER=cloudbase 时 schema 由 cloudbase/migrations 管理（网关无法跑 DDL），
  # 跳过 alembic —— 否则启动会因本地 PG 不在场而失败（cloudbase 轨本不依赖它）
  local driver
  driver=$(grep -E '^DB_DRIVER=' .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -E 's/[[:space:]]*#.*//; s/[[:space:]]+$//')
  if [ "$driver" != "cloudbase" ]; then
    .venv/bin/alembic upgrade head || exit 1
  fi
  exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT"
}
frontend_cmd() { cd "$ROOT/frontend" && exec npm run dev -- --port "$FRONTEND_PORT" --host; }
portal_cmd()   { cd "$ROOT/portal" && exec npm run dev -- --port "$PORTAL_PORT" --host; }

port_pid() { lsof -ti tcp:"$1" -sTCP:LISTEN 2>/dev/null | head -1; }
alive()    { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }

start_one() { # $1=名字 $2=pid文件 $3=端口 $4=命令函数
  if alive "$2"; then echo "[$1] 已在运行 (pid $(cat "$2"))"; return; fi
  local occupied; occupied=$(port_pid "$3")
  if [ -n "$occupied" ]; then echo "[$1] 端口 $3 已被 pid $occupied 占用（非本脚本管理，先处理它）"; return 1; fi
  nohup bash -c "$(declare -f "$4"); $4" > "$LOG_DIR/$1.log" 2>&1 &
  echo $! > "$2"
  # 等端口起来（最多 15s），失败则回滚
  for _ in $(seq 1 30); do [ -n "$(port_pid "$3")" ] && break; sleep 0.5; done
  if [ -z "$(port_pid "$3")" ]; then echo "[$1] 启动失败，查看 logs/$1.log"; kill "$(cat "$2")" 2>/dev/null; rm -f "$2"; return 1; fi
  echo "[$1] 已启动 (pid $(cat "$2")，端口 $3，日志 logs/$1.log)"
}

stop_one() { # $1=名字 $2=pid文件 $3=端口
  local pid
  if alive "$2"; then pid=$(cat "$2")
  else pid=$(port_pid "$3"); [ -z "$pid" ] && { echo "[$1] 未在运行"; return; }
  fi
  kill "$pid" 2>/dev/null
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null
  rm -f "$2"
  echo "[$1] 已停止"
}

status_one() { # $1=名字 $2=pid文件 $3=端口
  local pid managed=""
  if alive "$2"; then managed="yes"; pid=$(cat "$2"); else pid=$(port_pid "$3"); fi
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "[$1] 运行中  pid=$pid  端口=$3  本脚本管理=${managed:-no(手工启动)}  日志=logs/$1.log"
  else
    echo "[$1] 未运行"
  fi
}

TARGET="${1:-status}"
SERVICE="${2:-all}"

do_each() { # $1=回调函数名
  case "$SERVICE" in
    backend)  "$1" backend  "$BACKEND_PID_FILE"  "$BACKEND_PORT"  backend_cmd ;;
    frontend) "$1" frontend "$FRONTEND_PID_FILE" "$FRONTEND_PORT" frontend_cmd ;;
    portal)   "$1" portal   "$PORTAL_PID_FILE"   "$PORTAL_PORT"   portal_cmd ;;
    all)      "$1" backend  "$BACKEND_PID_FILE"  "$BACKEND_PORT"  backend_cmd
              "$1" frontend "$FRONTEND_PID_FILE" "$FRONTEND_PORT" frontend_cmd
              "$1" portal   "$PORTAL_PID_FILE"   "$PORTAL_PORT"   portal_cmd ;;
    *) echo "未知服务: $SERVICE（可选 backend|frontend|portal|all）"; exit 2 ;;
  esac
}

case "$TARGET" in
  start)   do_each start_one ;;
  stop)    do_each stop_one ;;
  restart) do_each stop_one; do_each start_one ;;
  status)  do_each status_one ;;
  *) echo "用法: $0 {start|stop|restart|status} [backend|frontend|all]"; exit 2 ;;
esac
