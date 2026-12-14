#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -f run/server.pid ]; then
  echo '没有记录中的直接运行进程。'
  exit 0
fi
pid=$(cat run/server.pid)
if kill -0 "$pid" 2>/dev/null; then
  kill "$pid"
  i=0
  while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 25 ]; do
    i=$((i+1))
    sleep 0.2
  done
fi
rm -f run/server.pid
echo '直接运行的题库服务已停止。'
