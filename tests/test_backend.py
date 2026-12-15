from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from quizlib import QuizError, QuizStore, load_quiz_zip, validate_payload

ROOT = Path(__file__).resolve().parents[1]


class QuizBackendTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = QuizStore(Path(self.temp.name) / "test.db")
        self.payload = load_quiz_zip((ROOT / "examples" / "hsp-068-081.zip").read_bytes())

    def tearDown(self):
        self.temp.cleanup()

    def test_sample_import_and_reimport(self):
        self.assertEqual(len(self.payload["questions"]), 20)
        self.assertEqual({q["type"] for q in self.payload["questions"]}, {"choice", "fill", "short", "practical"})
        first = self.store.import_quiz(self.payload, "sample.zip")
        second = self.store.import_quiz(self.payload, "sample-v2.zip")
        self.assertEqual(first["import_count"], 1)
        self.assertEqual(second["import_count"], 2)
        self.assertEqual(second["import_filename"], "sample-v2.zip")

    def test_state_roundtrip_and_summary(self):
        self.store.import_quiz(self.payload, "sample.zip")
        state = self.store.save_state("hsp-068-081", {
            "mode": "draft", "graded": ["q1", "q9", "q13"],
            "answers": {"q1": 2, "q9": ["ps -ef", "PPID"], "q13": "先取证"},
            "selfScores": {"q13": "6"},
        })
        self.assertEqual(state["answers"]["q10"], [""])
        restored = self.store.get_quiz("hsp-068-081")["state"]
        self.assertEqual(restored["answers"]["q1"], 2)
        self.assertEqual(restored["selfScores"]["q13"], "6")
        summary = self.store.get_quiz_summary("hsp-068-081")
        self.assertEqual(summary["answered"], 3)
        self.assertEqual(summary["graded_count"], 3)
        self.store.reset_state("hsp-068-081")
        self.assertIsNone(self.store.get_quiz("hsp-068-081")["state"])

    def test_final_requires_all_questions_graded(self):
        self.store.import_quiz(self.payload, "sample.zip")
        with self.assertRaises(QuizError):
            self.store.save_state("hsp-068-081", {"mode": "final", "graded": ["q1"], "answers": {}, "selfScores": {}})

    def test_validation_rejects_duplicate_ids_and_scripts(self):
        bad = copy.deepcopy(self.payload)
        bad["questions"][1]["id"] = bad["questions"][0]["id"]
        with self.assertRaises(QuizError):
            validate_payload(bad)
        bad = copy.deepcopy(self.payload)
        bad["questions"][0]["scenario"] = "<script>alert(1)</script>"
        with self.assertRaises(QuizError):
            validate_payload(bad)

    def test_full_systemctl_answer_is_accepted(self):
        q10 = next(q for q in self.payload["questions"] if q["id"] == "q10")
        accepted = q10["blanks"][0]["accepted"]
        self.assertIn("sudo systemctl enable --now quiz-web", accepted)
        self.assertIn("systemctl enable --now quiz-web.service", accepted)
        self.assertIn("enable --now", accepted)

    def test_ss_option_order_and_full_command_are_accepted(self):
        q11 = next(q for q in self.payload["questions"] if q["id"] == "q11")
        accepted = q11["blanks"][0]["accepted"]
        self.assertIn("-tlpn", accepted)
        self.assertIn("ss -tlpn 'sport = :18080'", accepted)
        self.assertIn("sudo ss -ltnp 'sport = :18080'", accepted)

    def test_incomplete_process_and_journal_answers_are_not_accepted(self):
        q9 = next(q for q in self.payload["questions"] if q["id"] == "q9")
        q12 = next(q for q in self.payload["questions"] if q["id"] == "q12")
        self.assertNotIn("ps -aux", q9["blanks"][0]["accepted"])
        self.assertNotIn("journalctl -u quiz-worker", q12["blanks"][0]["accepted"])
        self.assertNotIn("journalctl -k", q12["blanks"][1]["accepted"])

    def test_v2_core_questions_stay_within_notes(self):
        """核心题（legacy 提示除外）不得出现笔记 068-081 没讲过的命令。"""
        payload = load_quiz_zip((ROOT / "examples" / "hsp-068-081-v2.zip").read_bytes())
        questions = payload["questions"]
        core = [q for q in questions if q["source"].startswith("课堂笔记")]
        self.assertEqual((len(core), len(questions) - len(core)), (14, 6))
        self.assertEqual(sum(q["points"] for q in questions), 100)
        untaught = re.compile(r"\bss -|journalctl|enable --now|daemon-reload|top -b|is-active|nproc|"
                              r"SIGTERM|SIGKILL|kill -TERM|systemd-analyze|MemoryMax|systemctl cat|wchan|pgrep|ps -o")
        for q in core:
            text = json.dumps({k: v for k, v in q.items() if k != "legacy"}, ensure_ascii=False)
            self.assertIsNone(untaught.search(text), q["id"])

    def test_videos_are_plain_text(self):
        payload = load_quiz_zip((ROOT / "examples" / "hsp-068-081-v2.zip").read_bytes())
        self.assertEqual(len(payload["videos"]), 7)
        self.assertTrue(all(set(v) == {"title", "url"} and "<" not in v["title"] for v in payload["videos"]))
        self.assertEqual(self.payload["videos"], [])
        for url in ("javascript:alert(1)", "//x.com", 'https://x.com/" onclick', ""):
            bad = copy.deepcopy(self.payload)
            bad["videos"] = [{"title": "x", "url": url}]
            with self.assertRaises(QuizError):
                validate_payload(bad)

    def test_bad_zip_and_missing_quiz(self):
        with self.assertRaises(QuizError):
            load_quiz_zip(b"not a zip")
        path = Path(self.temp.name) / "missing.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("other.json", "{}")
        with self.assertRaises(QuizError):
            load_quiz_zip(path.read_bytes())

    def test_delete_quiz(self):
        self.store.import_quiz(self.payload, "sample.zip")
        self.store.delete_quiz("hsp-068-081")
        with self.assertRaises(QuizError):
            self.store.get_quiz("hsp-068-081")


if __name__ == "__main__":
    unittest.main()
