#!/usr/bin/env python3
"""本地题库 HTTP 服务：ZIP 导入、题库列表、统一练习页与进度保存。"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from quizlib import MAX_STATE_BYTES, MAX_ZIP_BYTES, QuizError, QuizStore, load_quiz_zip

ROOT = Path(__file__).resolve().parent
QUIZ_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")


def json_for_script(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def format_points(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


class QuizServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, store: QuizStore):
        super().__init__(address, handler)
        self.store = store
        self.template = (ROOT / "static" / "quiz_template.html").read_text(encoding="utf-8")
        self.dashboard = (ROOT / "static" / "index.html").read_bytes()
        self.example_zip = ROOT / "examples" / "hsp-068-081.zip"


class Handler(BaseHTTPRequestHandler):
    server: QuizServer

    def log_message(self, fmt: str, *args) -> None:
        print(f"[quiz] {self.address_string()} {fmt % args}", flush=True)

    def send_json(self, value, status: int = 200) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, body: bytes, content_type: str, filename: str | None = None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def read_body(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise QuizError("Content-Length 无效") from exc
        if length <= 0:
            raise QuizError("请求体为空")
        if length > limit:
            raise QuizError("上传内容超过大小限制", 413)
        body = self.rfile.read(length)
        if len(body) != length:
            raise QuizError("上传内容不完整")
        return body

    def error_response(self, exc: Exception) -> None:
        if isinstance(exc, QuizError):
            self.send_json({"error": str(exc)}, exc.status)
        else:
            print(f"[quiz] internal error: {exc!r}", flush=True)
            self.send_json({"error": "服务端内部错误"}, 500)

    def do_GET(self) -> None:
        try:
            path = self.path.split("?", 1)[0]
            if path == "/":
                self.send_bytes(self.server.dashboard, "text/html; charset=utf-8")
            elif path == "/api/health":
                self.send_json({"ok": True, "quizzes": len(self.server.store.list_quizzes())})
            elif path == "/api/quizzes":
                self.send_json({"quizzes": self.server.store.list_quizzes()})
            elif path == "/example.zip":
                if not self.server.example_zip.exists():
                    raise QuizError("示例 ZIP 不存在", 404)
                self.send_bytes(self.server.example_zip.read_bytes(), "application/zip", "hsp-068-081.zip")
            else:
                match = re.fullmatch(r"/quiz/([a-z0-9][a-z0-9_-]{0,79})", path)
                api_match = re.fullmatch(r"/api/quizzes/([a-z0-9][a-z0-9_-]{0,79})", path)
                if match:
                    self.send_bytes(self.render_quiz(match.group(1)).encode("utf-8"), "text/html; charset=utf-8")
                elif api_match:
                    self.send_json(self.server.store.get_quiz(api_match.group(1)))
                else:
                    raise QuizError("页面不存在", 404)
        except Exception as exc:
            self.error_response(exc)

    def do_POST(self) -> None:
        try:
            if self.path != "/api/import":
                raise QuizError("接口不存在", 404)
            filename = unquote(self.headers.get("X-Filename", "quiz.zip"))
            raw = self.read_body(MAX_ZIP_BYTES)
            payload = load_quiz_zip(raw, filename)
            summary = self.server.store.import_quiz(payload, filename)
            self.send_json({"ok": True, "quiz": summary}, 201)
        except Exception as exc:
            self.error_response(exc)

    def do_PUT(self) -> None:
        try:
            match = re.fullmatch(r"/api/quizzes/([a-z0-9][a-z0-9_-]{0,79})/state", self.path)
            if not match:
                raise QuizError("接口不存在", 404)
            raw = self.read_body(MAX_STATE_BYTES)
            try:
                state = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise QuizError(f"答题状态 JSON 无效：{exc}") from exc
            clean = self.server.store.save_state(match.group(1), state)
            self.send_json({"ok": True, "state": clean})
        except Exception as exc:
            self.error_response(exc)

    def do_DELETE(self) -> None:
        try:
            state_match = re.fullmatch(r"/api/quizzes/([a-z0-9][a-z0-9_-]{0,79})/state", self.path)
            quiz_match = re.fullmatch(r"/api/quizzes/([a-z0-9][a-z0-9_-]{0,79})", self.path)
            if state_match:
                quiz_id = state_match.group(1)
                self.server.store.get_quiz(quiz_id)
                self.server.store.reset_state(quiz_id)
                self.send_json({"ok": True})
            elif quiz_match:
                self.server.store.delete_quiz(quiz_match.group(1))
                self.send_json({"ok": True})
            else:
                raise QuizError("接口不存在", 404)
        except Exception as exc:
            self.error_response(exc)

    def render_quiz(self, quiz_id: str) -> str:
        data = self.server.store.get_quiz(quiz_id)
        payload = data["payload"]
        questions = payload["questions"]
        type_counts = {kind: sum(q["type"] == kind for q in questions) for kind in ("choice", "fill", "short", "practical")}
        labels = {"choice": "选择", "fill": "填空", "short": "简答", "practical": "动手"}
        total_points = sum(q["points"] for q in questions)
        chips = [f'<span class="chip">总题数<strong>{len(questions)}</strong></span>']
        chips.extend(f'<span class="chip">{labels[kind]}<strong>{type_counts[kind]} 题</strong></span>' for kind in labels)
        chips.append(f'<span class="chip">满分<strong>{format_points(total_points)}</strong></span>')
        if payload["source_range"]:
            chips.append(f'<span class="chip">范围<strong>{html.escape(payload["source_range"])}</strong></span>')
        videos = "".join(
            f'<li><a href="{html.escape(v["url"])}" target="_blank" rel="noopener">{html.escape(v["title"])}</a></li>'
            for v in payload.get("videos", [])
        )
        replacements = {
            "__QUIZ_TITLE__": html.escape(f'{payload["title"]} · 题库服务'),
            "__QUIZ_HEADING__": html.escape(payload["title"]),
            "__QUIZ_DESCRIPTION__": html.escape(payload["description"]),
            "__QUIZ_VIDEOS__": f'<aside class="watch-first wrap"><strong>开始前先看</strong><ul>{videos}</ul></aside>' if videos else "",
            "__QUIZ_META__": "".join(chips),
            "__QUESTION_COUNT__": str(len(questions)),
            "__QUIZ_FOOTER__": html.escape(f'{payload["source_range"]} · 通用题库服务'),
            "__QUIZ_PAYLOAD__": json_for_script(payload),
            "__INITIAL_STATE__": json_for_script(data["state"]),
        }
        page = self.server.template
        for token, value in replacements.items():
            page = page.replace(token, value)
        unresolved = re.findall(r"__[A-Z][A-Z_]+__", page)
        if unresolved:
            raise RuntimeError(f"模板占位符未替换：{unresolved}")
        return page


def main() -> None:
    parser = argparse.ArgumentParser(description="ZIP 题库服务")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")))
    parser.add_argument("--db", default=os.environ.get("QUIZ_DB_PATH", str(ROOT / "data" / "quizzes.db")))
    args = parser.parse_args()
    store = QuizStore(args.db)
    server = QuizServer((args.host, args.port), Handler, store)
    print(f"题库服务已启动：http://{args.host}:{args.port} · 数据库 {args.db}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
