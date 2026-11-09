#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "[1/2] 安装小程序依赖..."
cd "$PROJECT_DIR/miniapp"
mkdir -p "$PROJECT_DIR/.cache/npm"
npm_config_cache="$PROJECT_DIR/.cache/npm" npm install

echo "[2/2] 创建后端 Python 环境..."
cd "$PROJECT_DIR/backend"
python3 -m venv .venv
source .venv/bin/activate
mkdir -p "$PROJECT_DIR/.cache/pip"
PIP_CACHE_DIR="$PROJECT_DIR/.cache/pip" python -m pip install --upgrade pip
PIP_CACHE_DIR="$PROJECT_DIR/.cache/pip" python -m pip install -r requirements.txt

echo ""
echo "安装完成。请按照 README 的‘日常启动’继续。"

