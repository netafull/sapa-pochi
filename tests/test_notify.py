"""notify.py のテスト(送信はしない)。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import notify  # noqa: E402


def summary(data):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return notify.read_run_summary(p)


class NotifyTest(unittest.TestCase):
    def test_quiet_when_nothing(self):
        s = summary({"mode": "list", "companies": {"east": {"status": "ok", "new": [], "missing": [], "detail_failed": []}}})
        self.assertIsNone(notify.build_message(s))

    def test_skipped_run_is_quiet(self):
        s = summary({"mode": "list", "skipped": "重複", "companies": {}})
        self.assertIsNone(notify.build_message(s))

    def test_new_missing_and_failed(self):
        s = summary({"mode": "list", "companies": {
            "east": {"status": "ok", "new": ["a", "b"], "missing": ["c"], "detail_failed": ["x"], "pending": 3},
            "west": {"status": "blocked", "error": "HTTP 429", "fail_streak": 2}}})
        title, body = notify.build_message(s)
        self.assertIn("新しいページ 2件", title)
        self.assertIn("一覧から消えた 1件", title)
        self.assertIn("止まった会社 1", title)
        self.assertIn("西日本(blocked・2回連続)", body)
        self.assertIn("次回以降", body)

    def test_no_topic_no_send(self):
        with mock.patch.dict("os.environ", {"NTFY_TOPIC": ""}), mock.patch.object(notify, "send") as send, \
                mock.patch.object(sys, "argv", ["notify.py", "--failure"]):
            self.assertEqual(notify.main(), 0)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
