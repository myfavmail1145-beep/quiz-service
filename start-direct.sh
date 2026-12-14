#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p run data
if [ -f run/server.pid ] && kill -0 "$(cat run/server.pid)" 2>/dev/null; then
  printf '题库服务已在运行：http://127.0.0.1:8765（PID %s）\n' "$(cat run/server.pid)"
  exit 0
fi
nohup python3 server.py --host 127.0.0.1 --port 8765 --db "$PWD/data/quizzes.db" >> run/server.log 2>&1 &
pid=$!
printf '%s\n' "$pid" > run/server.pid
i=0
while [ "$i" -lt 25 ]; do
  if curl -fsS http://127.0.0.1:8765/api/health >/dev/null 2>&1; then
    printf '题库服务已启动：http://127.0.0.1:8765（PID %s）\n' "$pid"
    exit 0
  fi
  if ! kill -0 "$pid" 2>/dev/null; then
    printf '启动失败，请查看 %s/run/server.log\n' "$PWD" >&2
    exit 1
  fi
  i=$((i+1))
  sleep 0.2
done
printf '服务尚未就绪，请查看 %s/run/server.log\n' "$PWD" >&2
exit 1
