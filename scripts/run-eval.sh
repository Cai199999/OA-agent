#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/python ]]; then
  echo "缺少 .venv；请先创建并安装依赖。"
  exit 1
fi

PYTHONPATH="$ROOT/src" .venv/bin/python -m flow_agent.eval.runner "$@"
