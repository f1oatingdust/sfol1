#!/usr/bin/env bash
# 一键启动 SFOL v0.2 服务（默认端口 8000，可通过 PORT 环境变量覆盖）
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
exec python3.11 -m uvicorn sfol.api:app --host 0.0.0.0 --port "$PORT"
