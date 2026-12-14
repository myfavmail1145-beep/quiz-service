#!/bin/sh
set -eu
cd "$(dirname "$0")"
docker compose up -d
printf '\n题库服务监听地址：%s（端口 %s）；外部访问请使用部署主机的实际 IP。\n' "${QUIZ_BIND:-0.0.0.0}" "${QUIZ_PORT:-8765}"
docker compose ps
