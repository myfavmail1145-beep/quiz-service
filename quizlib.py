"""题库 ZIP 校验与 SQLite 持久化。仅使用 Python 标准库。"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_ZIP_BYTES = 12 * 1024 * 1024
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_STATE_BYTES = 2 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
QUESTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
UNSAFE_HTML_RE = re.compile(r"<\s*(?:script|iframe|object|embed)\b|\son[a-z]+\s*=|javascript\s*:", re.I)
VIDEO_URL_RE = re.compile(r"^https?://[^\s<>\"']+$")
QUESTION_TYPES = {"choice", "fill", "short", "practical"}


class QuizError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_quiz_zip(raw: bytes, filename: str = "quiz.zip") -> dict[str, Any]:
    if not raw:
        raise QuizError("ZIP 文件为空")
    if len(raw) > MAX_ZIP_BYTES:
        raise QuizError("ZIP 超过 12 MiB 限制")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = zf.namelist()
            if "quiz.json" not in names:
                raise QuizError("ZIP 根目录必须包含 quiz.json")
            info = zf.getinfo("quiz.json")
            if info.file_size > MAX_JSON_BYTES:
                raise QuizError("quiz.json 超过 8 MiB 限制")
            with zf.open(info) as fh:
                payload = json.loads(fh.read(MAX_JSON_BYTES + 1).decode("utf-8"))
    except QuizError:
        raise
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QuizError(f"无法读取 {filename}：{exc}") from exc
    return validate_payload(payload)


def require_text(value: Any, label: str, max_len: int = 200_000, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()) or len(value) > max_len:
        raise QuizError(f"{label} 缺失、类型错误或过长")
    return value


def check_safe_html(value: Any, path: str = "quiz") -> None:
    if isinstance(value, str):
        if UNSAFE_HTML_RE.search(value):
            raise QuizError(f"{path} 含不允许的脚本、事件或嵌入内容")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            check_safe_html(item, f"{path}[{index}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            check_safe_html(item, f"{path}.{key}")


def validate_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise QuizError("quiz.json 顶层必须是对象")
    quiz_id = require_text(payload.get("id"), "题库 id", 80)
    if not ID_RE.fullmatch(quiz_id):
        raise QuizError("题库 id 只能包含小写字母、数字、横线和下划线")
    title = require_text(payload.get("title"), "题目标题", 200)
    description = require_text(payload.get("description", ""), "题目描述", 2000, allow_empty=True)
    source_range = require_text(payload.get("source_range", ""), "笔记范围", 500, allow_empty=True)
    questions = payload.get("questions")
    if not isinstance(questions, list) or not 1 <= len(questions) <= 200:
        raise QuizError("questions 必须包含 1–200 道题")
    seen: set[str] = set()
    for index, question in enumerate(questions, 1):
        if not isinstance(question, dict):
            raise QuizError(f"第 {index} 题不是对象")
        qid = require_text(question.get("id"), f"第 {index} 题 id", 40)
        if not QUESTION_ID_RE.fullmatch(qid) or qid in seen:
            raise QuizError(f"题目 id 无效或重复：{qid}")
        seen.add(qid)
        qtype = question.get("type")
        if qtype not in QUESTION_TYPES:
            raise QuizError(f"{qid} 的 type 必须是 choice/fill/short/practical")
        points = question.get("points")
        if isinstance(points, bool) or not isinstance(points, (int, float)) or not 0 < points <= 100:
            raise QuizError(f"{qid} 的 points 必须大于 0 且不超过 100")
        require_text(question.get("title"), f"{qid}.title", 500)
        require_text(question.get("scenario"), f"{qid}.scenario")
        require_text(question.get("source"), f"{qid}.source", 500)
        require_text(question.get("chapter"), f"{qid}.chapter", 500)
        require_text(question.get("legacy"), f"{qid}.legacy", allow_empty=True)
        if "highRisk" in question and not isinstance(question["highRisk"], bool):
            raise QuizError(f"{qid}.highRisk 必须是布尔值")
        if qtype == "choice":
            options = question.get("options")
            reasons = question.get("reasons")
            if not isinstance(options, list) or len(options) != 4 or not isinstance(reasons, list) or len(reasons) != 4:
                raise QuizError(f"{qid} 必须有 4 个选项和 4 条逐项解析")
            answer = question.get("answer")
            if isinstance(answer, bool) or not isinstance(answer, int) or not 0 <= answer <= 3:
                raise QuizError(f"{qid}.answer 必须是 0–3")
            for i, text in enumerate(options + reasons):
                require_text(text, f"{qid} 选项/解析 {i + 1}")
        elif qtype == "fill":
            blanks = question.get("blanks")
            if not isinstance(blanks, list) or not 1 <= len(blanks) <= 20:
                raise QuizError(f"{qid}.blanks 必须包含 1–20 个空")
            for blank_index, blank in enumerate(blanks, 1):
                if not isinstance(blank, dict):
                    raise QuizError(f"{qid} 第 {blank_index} 空不是对象")
                require_text(blank.get("label"), f"{qid} 第 {blank_index} 空 label", 500)
                require_text(blank.get("placeholder", ""), f"{qid} 第 {blank_index} 空 placeholder", 500, allow_empty=True)
                require_text(blank.get("answer"), f"{qid} 第 {blank_index} 空 answer", 2000)
                require_text(blank.get("why"), f"{qid} 第 {blank_index} 空 why")
                accepted = blank.get("accepted")
                if not isinstance(accepted, list) or not accepted or not all(isinstance(x, str) and x for x in accepted):
                    raise QuizError(f"{qid} 第 {blank_index} 空 accepted 必须是非空字符串数组")
        elif qtype == "short":
            key_points = question.get("keyPoints")
            if not isinstance(key_points, list) or not 3 <= len(key_points) <= 5:
                raise QuizError(f"{qid}.keyPoints 必须包含 3–5 个得分点")
            require_text(question.get("pitfalls"), f"{qid}.pitfalls")
            require_text(question.get("copyAnswer"), f"{qid}.copyAnswer")
        else:
            require_text(question.get("answerHtml"), f"{qid}.answerHtml")
            require_text(question.get("copyAnswer"), f"{qid}.copyAnswer")
    videos = payload.get("videos", [])
    if not isinstance(videos, list) or len(videos) > 50:
        raise QuizError("videos 必须是数组，最多 50 条")
    clean_videos = []
    for index, video in enumerate(videos, 1):
        if not isinstance(video, dict):
            raise QuizError(f"第 {index} 个视频不是对象")
        video_title = require_text(video.get("title"), f"第 {index} 个视频 title", 200)
        url = require_text(video.get("url"), f"第 {index} 个视频 url", 1000)
        if not VIDEO_URL_RE.fullmatch(url):
            raise QuizError(f"第 {index} 个视频 url 必须以 http:// 或 https:// 开头")
        clean_videos.append({"title": video_title, "url": url})
    normalized = {
        "id": quiz_id,
        "title": title,
        "description": description,
        "source_range": source_range,
        "videos": clean_videos,
        "questions": questions,
    }
    check_safe_html(normalized)
    return normalized


def validate_state(payload: dict[str, Any], state: Any) -> dict[str, Any]:
    if not isinstance(state, dict):
        raise QuizError("答题状态必须是对象")
    mode = state.get("mode", "answering")
    if mode not in {"answering", "draft", "final"}:
        raise QuizError("答题状态 mode 无效")
    questions = payload["questions"]
    by_id = {q["id"]: q for q in questions}
    valid_ids = set(by_id)
    graded_raw = state.get("graded", [])
    if not isinstance(graded_raw, list) or any(x not in valid_ids for x in graded_raw):
        raise QuizError("graded 含未知题目 id")
    graded = list(dict.fromkeys(graded_raw))
    if mode == "final" and set(graded) != valid_ids:
        raise QuizError("正式交卷状态必须包含全部题目的批改记录")
    answers_raw = state.get("answers", {})
    if not isinstance(answers_raw, dict) or any(x not in valid_ids for x in answers_raw):
        raise QuizError("answers 含未知题目 id")
    answers: dict[str, Any] = {}
    for qid, q in by_id.items():
        value = answers_raw.get(qid)
        if q["type"] == "choice":
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 3):
                raise QuizError(f"{qid} 的选择答案无效")
            answers[qid] = value
        elif q["type"] == "fill":
            if value is None:
                value = [""] * len(q["blanks"])
            if not isinstance(value, list) or len(value) != len(q["blanks"]) or any(not isinstance(x, str) or len(x) > 10000 for x in value):
                raise QuizError(f"{qid} 的填空答案无效")
            answers[qid] = value
        else:
            if value is not None and (not isinstance(value, str) or len(value) > 500000):
                raise QuizError(f"{qid} 的主观题答案无效")
            answers[qid] = value or ""
    self_raw = state.get("selfScores", {})
    if not isinstance(self_raw, dict):
        raise QuizError("selfScores 必须是对象")
    self_scores: dict[str, str] = {}
    for qid, value in self_raw.items():
        q = by_id.get(qid)
        if not q or q["type"] not in {"short", "practical"} or qid not in graded:
            raise QuizError(f"selfScores 含无效题目：{qid}")
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise QuizError(f"{qid} 自评分无效") from exc
        if str(value).strip() != str(number) or not 0 <= number <= q["points"]:
            raise QuizError(f"{qid} 自评分超出范围")
        self_scores[qid] = str(number)
    return {"mode": mode, "graded": graded, "answers": answers, "selfScores": self_scores}


def count_answered(questions: list[dict[str, Any]], answers: dict[str, Any]) -> int:
    count = 0
    for q in questions:
        value = answers.get(q["id"])
        if q["type"] == "choice" and value is not None:
            count += 1
        elif q["type"] == "fill" and isinstance(value, list) and value and all(isinstance(x, str) and x.strip() for x in value):
            count += 1
        elif q["type"] in {"short", "practical"} and isinstance(value, str) and value.strip():
            count += 1
    return count


class QuizStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS quizzes (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    source_range TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    import_filename TEXT NOT NULL,
                    import_count INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS quiz_states (
                    quiz_id TEXT PRIMARY KEY REFERENCES quizzes(id) ON DELETE CASCADE,
                    mode TEXT NOT NULL,
                    graded TEXT NOT NULL,
                    answers TEXT NOT NULL,
                    self_scores TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def import_quiz(self, payload: dict[str, Any], filename: str) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO quizzes (id,title,description,source_range,payload,import_filename,import_count,created_at,updated_at)
                VALUES (?,?,?,?,?,?,1,?,?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,description=excluded.description,
                    source_range=excluded.source_range,payload=excluded.payload,import_filename=excluded.import_filename,
                    import_count=quizzes.import_count+1,updated_at=excluded.updated_at
                """,
                (payload["id"], payload["title"], payload["description"], payload["source_range"],
                 json.dumps(payload, ensure_ascii=False), filename[:250], now, now),
            )
        return self.get_quiz_summary(payload["id"])

    def get_quiz_summary(self, quiz_id: str) -> dict[str, Any]:
        quizzes = self.list_quizzes()
        for quiz in quizzes:
            if quiz["id"] == quiz_id:
                return quiz
        raise QuizError("题库不存在", 404)

    def list_quizzes(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT q.*,s.mode,s.graded,s.answers,s.updated_at AS last_activity
                FROM quizzes q LEFT JOIN quiz_states s ON s.quiz_id=q.id
                ORDER BY COALESCE(s.updated_at,q.updated_at) DESC
                """
            ).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload"])
            answers = json.loads(row["answers"]) if row["answers"] else {}
            graded = json.loads(row["graded"]) if row["graded"] else []
            type_counts = {kind: sum(q["type"] == kind for q in payload["questions"]) for kind in QUESTION_TYPES}
            result.append({
                "id": row["id"], "title": row["title"], "description": row["description"],
                "source_range": row["source_range"], "question_count": len(payload["questions"]),
                "type_counts": type_counts, "import_filename": row["import_filename"],
                "import_count": row["import_count"], "created_at": row["created_at"], "updated_at": row["updated_at"],
                "mode": row["mode"] or "answering", "graded_count": len(graded),
                "answered": count_answered(payload["questions"], answers), "last_activity": row["last_activity"],
            })
        return result

    def get_quiz(self, quiz_id: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM quizzes WHERE id=?", (quiz_id,)).fetchone()
            state_row = db.execute("SELECT * FROM quiz_states WHERE quiz_id=?", (quiz_id,)).fetchone()
        if not row:
            raise QuizError("题库不存在", 404)
        state = None
        if state_row:
            state = {
                "mode": state_row["mode"], "graded": json.loads(state_row["graded"]),
                "answers": json.loads(state_row["answers"]), "selfScores": json.loads(state_row["self_scores"]),
            }
        return {"payload": json.loads(row["payload"]), "state": state}

    def save_state(self, quiz_id: str, state: Any) -> dict[str, Any]:
        payload = self.get_quiz(quiz_id)["payload"]
        clean = validate_state(payload, state)
        now = utc_now()
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO quiz_states (quiz_id,mode,graded,answers,self_scores,updated_at)
                VALUES (?,?,?,?,?,?)
                ON CONFLICT(quiz_id) DO UPDATE SET mode=excluded.mode,graded=excluded.graded,
                    answers=excluded.answers,self_scores=excluded.self_scores,updated_at=excluded.updated_at
                """,
                (quiz_id, clean["mode"], json.dumps(clean["graded"]), json.dumps(clean["answers"], ensure_ascii=False),
                 json.dumps(clean["selfScores"]), now),
            )
        return clean

    def reset_state(self, quiz_id: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM quiz_states WHERE quiz_id=?", (quiz_id,))

    def delete_quiz(self, quiz_id: str) -> None:
        with self.connect() as db:
            cursor = db.execute("DELETE FROM quizzes WHERE id=?", (quiz_id,))
        if not cursor.rowcount:
            raise QuizError("题库不存在", 404)
