#!/usr/bin/env bash
# 只备份本项目 flow_agent_db；不触碰其他库。用法：bash scripts/backup-db.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  echo "缺少 $ROOT/.env"
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

OUT_DIR="${BACKUP_DIR:-$ROOT/backups/flow-agent}"
mkdir -p "$OUT_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
FILE="$OUT_DIR/flow_agent_db-$STAMP.sql.gz"

# 从 DATABASE_URL 解析连接信息，避免在脚本里写死密码。
read -r DB_HOST DB_PORT DB_USER DB_PASS DB_NAME <<<"$(python3 - "$DATABASE_URL" <<'PY'
import sys
from urllib.parse import unquote, urlparse

url = urlparse(sys.argv[1])
print(
    url.hostname or "127.0.0.1",
    url.port or 3306,
    unquote(url.username or "root"),
    unquote(url.password or ""),
    (url.path or "/flow_agent_db").lstrip("/"),
)
PY
)"

if [[ "$DB_NAME" != "flow_agent_db" ]]; then
  echo "拒绝备份非本项目库：$DB_NAME"
  exit 1
fi

MYSQL_PWD="$DB_PASS" mysqldump \
  --host="$DB_HOST" --port="$DB_PORT" --user="$DB_USER" \
  --single-transaction --routines --triggers --no-tablespaces \
  --default-character-set=utf8mb4 \
  "$DB_NAME" | gzip >"$FILE"

# 只保留最近 7 天，避免磁盘无限增长。
find "$OUT_DIR" -name 'flow_agent_db-*.sql.gz' -mtime +7 -delete

echo "已备份：$FILE"
