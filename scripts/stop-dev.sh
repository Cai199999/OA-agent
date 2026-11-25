#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT/run/flow-agent.pid"

if [[ ! -f "$PID_FILE" ]]; then
  echo "没有找到 $PID_FILE，flow-agent 可能未启动。"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill "$PID"
  for _ in $(seq 1 20); do
    if ! kill -0 "$PID" 2>/dev/null; then
      break
    fi
    sleep 0.5
  done
  echo "已停止 flow-agent 进程 $PID"
else
  echo "进程 $PID 不存在"
fi

rm -f "$PID_FILE"
