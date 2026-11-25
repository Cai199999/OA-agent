#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  echo "缺少 $ROOT/.env；请先 cp .env.example .env 并填写。"
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

HOST="${APP_HOST:-127.0.0.1}"
PORT="${APP_PORT:-8810}"
PID_FILE="$ROOT/run/flow-agent.pid"
LOG_FILE="$ROOT/logs/flow-agent.log"

mkdir -p "$ROOT/run" "$ROOT/logs"

if ss -ltn 2>/dev/null | awk '{print $4}' | grep -q ":${PORT}$"; then
  echo "端口 ${PORT} 已被占用，停止启动（不清理占用者）。"
  exit 1
fi

if [[ ! -x "$ROOT/.venv/bin/uvicorn" ]]; then
  echo "缺少 .venv；请先 python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "flow-agent 已在运行，PID=$(cat "$PID_FILE")"
  exit 0
fi

echo "启动 flow-agent：http://${HOST}:${PORT}/"
nohup "$ROOT/.venv/bin/uvicorn" flow_agent.main:app \
  --app-dir "$ROOT/src" \
  --host "$HOST" \
  --port "$PORT" \
  >"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

for _ in $(seq 1 30); do
  if curl -sf "http://${HOST}:${PORT}/health" >/dev/null 2>&1; then
    echo "已就绪：PID=$(cat "$PID_FILE") 日志=$LOG_FILE"
    exit 0
  fi
  sleep 1
done

echo "启动超时，查看日志：$LOG_FILE"
exit 1
