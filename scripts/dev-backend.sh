#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR/backend"

if [ ! -d .venv ]; then
  echo "尚未安装依赖，请先在项目根目录运行 ./scripts/setup.sh"
  exit 1
fi

source .venv/bin/activate
if [ -f .env ]; then
  set -a
  source .env
  set +a
fi
exec uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

