FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8765 \
    QUIZ_DB_PATH=/app/data/quizzes.db

WORKDIR /app

RUN groupadd --gid 10001 quiz && useradd --uid 10001 --gid quiz --no-create-home quiz

COPY quizlib.py server.py ./
COPY static ./static
COPY examples ./examples

RUN python -m py_compile quizlib.py server.py \
    && mkdir -p /app/data \
    && chown -R quiz:quiz /app

USER quiz
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)" || exit 1

CMD ["python", "server.py"]
