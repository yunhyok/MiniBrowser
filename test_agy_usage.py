"""Offline quota checks using Qt and a short-lived local process."""
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QProgressBar, QToolButton

from agy_usage import UsageDialog, percent, quota_groups
from antigravity_tab import AntigravityTab

RESET = "2026-12-28T23:46:58Z"
SAMPLE = {
    "status": "SUCCESS", "usage": {"total_tokens": 0},
    "command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": .751, "reset_time": RESET},
            {"window": "5h", "remaining_fraction": 0},
        ]},
        {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 1}]},
    ]}},
}


class UsageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Usage test"])

    def test_uses_remaining_account_quota_and_local_time(self):
        self.assertEqual([percent(v) for v in (0, .0001, .9999, 1)], ["0%", "<0.1%", ">99.9%", "100%"])
        local = datetime.fromisoformat(RESET).astimezone().strftime("%m/%d %H:%M")
        self.assertEqual(quota_groups(json.dumps(SAMPLE)), [
            ("Gemini Models", [("주간", .751, local), ("5시간", 0, "")]),
            ("Claude and GPT models", [("5시간", 1, "")]),
        ])
        for raw in (b"not JSON", b"[]", b"{}", b"\xff", json.dumps(dict(SAMPLE, status="FAILED"))):
            self.assertEqual(quota_groups(raw), [])
        malformed = [{"window": "5h", "remaining_fraction": v} for v in (False, "0", None, -1, 1.2, float("nan"))]
        invalid = {"name": "Group", "buckets": [None, {}, *malformed]}
        self.assertFalse(quota_groups(json.dumps({"status": "SUCCESS", "command": {"data": {"groups": [invalid]}}})))

    def prepare(self):
        self.tab = AntigravityTab(state_path=Path.cwd() / "build" / "usage-test.json")
        self.tab.resize(320, 440)
        self.tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(sip.delete, self.tab)
        self.addCleanup(self.tab.shutdown)
        self.dialog = self.tab.usage_dialog = UsageDialog(self.tab)
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.finder = self.enterContext(patch("agy_usage.find_agy", return_value=sys.executable))
        self.launch = self.enterContext(patch("agy_usage._launch", side_effect=self.launch_peer))

    def launch_peer(self, process, path, args):
        self.assertEqual(args, ("usage", "--json"))
        self.assertEqual(Path(process.workingDirectory()), Path(path).parent)
        process.start(path, ["-c", self.script])

    def wait_result(self):
        for _ in range(500):
            if self.dialog.retry.isEnabled():
                return
            QTest.qWait(10)
        self.fail("Usage query did not finish")

    def test_home_and_menu_share_one_query_without_starting_a_chat(self):
        self.prepare()
        self.script = f"print({json.dumps(SAMPLE)!r})"
        home = next(b for b in self.tab.home.findChildren(QToolButton) if b.text() == "사용량 확인")
        home.click()
        menu = QMenu(self.tab)
        self.tab._more_menu(menu)
        next(a for a in menu.actions() if a.text() == "사용량 확인").trigger()
        self.wait_result()
        self.assertFalse(self.tab.projects)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual([bar.value() for bar in self.dialog.findChildren(QProgressBar)], [75, 0, 100])
        captions = [w.text() for w in self.dialog.findChildren(QLabel)]
        for value in ("0% 남음", "75.1% 남음", "100% 남음", "초기화 시각 미제공", "주간   ·   24.9% 사용"):
            self.assertIn(value, captions)
        self.assertEqual(self.dialog.scroll.horizontalScrollBar().maximum(), 0)
        self.script = "import sys; print('private'); print('private', file=sys.stderr); sys.exit(1)"
        self.dialog.retry.click()
        self.wait_result()
        self.assertNotIn("private", self.dialog.note.text())
        self.assertIn("agy login", self.dialog.note.text())
        self.assertFalse(self.dialog.findChildren(QProgressBar))

    def test_malformed_and_oversize_output_do_not_show_a_quota_or_a_diagnostic(self):
        self.prepare()
        for script in ("print('private')", "print('private' * 50000)"):
            self.script = script
            self.tab.show_usage()
            self.wait_result()
            self.assertTrue(self.dialog.note.isVisible())
            self.assertNotIn("private", self.dialog.note.text())
            self.assertFalse(self.dialog.findChildren(QProgressBar))
            self.dialog.close()

    def test_missing_cli_timeout_and_close(self):
        self.prepare()
        self.finder.return_value = ""
        self.tab.show_usage()
        self.assertIn("설치", self.dialog.note.text())
        self.launch.assert_not_called()
        self.finder.return_value = sys.executable
        self.script = "import time; time.sleep(30)"
        self.dialog.retry.click()
        self.dialog.timer.start(100)
        self.wait_result()
        self.assertIn("초과", self.dialog.note.text())
        self.dialog.retry.click()
        self.tab.shutdown()
        self.assertEqual(self.dialog.process.state(), QProcess.ProcessState.NotRunning)
        self.assertFalse(self.dialog.timer.isActive())
