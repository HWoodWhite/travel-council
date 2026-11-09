#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "检查后端..."
cd "$PROJECT_DIR/backend"
source .venv/bin/activate
pytest -q

echo "检查前端类型..."
cd "$PROJECT_DIR/miniapp"
npm run type-check

echo "编译 H5..."
npm run build:h5

echo "编译微信小程序..."
npm run build:mp-weixin

echo "全部检查通过。"

