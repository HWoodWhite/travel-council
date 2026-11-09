#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR/miniapp"

if [ ! -d node_modules ]; then
  echo "尚未安装依赖，请先在项目根目录运行 ./scripts/setup.sh"
  exit 1
fi

exec npm run dev:mp-weixin

