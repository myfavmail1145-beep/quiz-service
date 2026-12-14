#!/usr/bin/env python3
"""把本项目的单文件练习卷转换为通用 ZIP，并生成服务端模板。"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARRAY_RE = re.compile(r"const questions = (\[[\s\S]*?\n    \]);\n\n    const sectionInfo")


def extract_questions(source: str) -> tuple[list, str]:
    match = ARRAY_RE.search(source)
    if not match:
        raise ValueError("找不到 questions 数组")
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as tmp:
        tmp.write(f"const value = {match.group(1)}; console.log(JSON.stringify(value));")
        tmp.flush()
        raw = subprocess.check_output(["node", tmp.name], text=True)
    return json.loads(raw), match.group(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--id", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--source-range", default="")
    parser.add_argument("--zip", dest="zip_path", type=Path, required=True)
    parser.add_argument("--template", type=Path)
    args = parser.parse_args()

    source = args.source.read_text(encoding="utf-8")
    questions, raw_array = extract_questions(source)
    payload = {
        "id": args.id,
        "title": args.title,
        "description": args.description,
        "source_range": args.source_range,
        "questions": questions,
    }
    args.zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("quiz.json", json.dumps(payload, ensure_ascii=False, indent=2))
    (args.zip_path.parent / f"{args.id}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if args.template:
        template = source.replace(
            f"const questions = {raw_array}",
            "const injectedPayload = __QUIZ_PAYLOAD__;\n    const INITIAL_STATE = __INITIAL_STATE__;\n    const questions = injectedPayload.questions;",
        )
        template = re.sub(r"<title>.*?</title>", "<title>__QUIZ_TITLE__</title>", template)
        template = re.sub(r"<h1>[\s\S]*?</h1>", "<h1>__QUIZ_HEADING__</h1>", template, count=1)
        template = re.sub(
            r'<p class="subtitle">[\s\S]*?</p>',
            '<p class="subtitle">__QUIZ_DESCRIPTION__</p>',
            template,
            count=1,
        )
        template = re.sub(
            r'<div class="meta-row">[\s\S]*?</div>',
            '<div class="meta-row">__QUIZ_META__</div>',
            template,
            count=1,
        )
        template = template.replace("0 / 20（0%）", "0 / __QUESTION_COUNT__（0%）")
        template = template.replace('aria-valuemax="20"', 'aria-valuemax="__QUESTION_COUNT__"')
        template = template.replace(
            "单文件离线练习卷 · 终端片段已在 Debian 12 练习机实测 · PID 与资源数值以你的环境为准",
            "__QUIZ_FOOTER__",
        )
        template = template.replace(
            '"# Linux 068–081 错题、简答与实操记录"',
            "`# ${injectedPayload.title} · 错题、简答与实操记录`",
        )
        template = template.replace("${questions.filter(isAnswered).length}/20", "${questions.filter(isAnswered).length}/${questions.length}")
        args.template.parent.mkdir(parents=True, exist_ok=True)
        args.template.write_text(template, encoding="utf-8")

    print(f"已导出 {len(questions)} 题：{args.zip_path}")
    if args.template:
        print(f"已生成模板：{args.template}")


if __name__ == "__main__":
    main()
