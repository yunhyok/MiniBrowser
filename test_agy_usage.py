"""Offline quota checks using Qt and a short-lived local process."""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QDateTime, QProcess, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QProgressBar, QToolButton

from agy_usage import EMPTY, FAILED, Limit, UsageDialog, brief, percent, quota_groups, tightest, until
from antigravity_tab import AntigravityTab
from test_agy_client import CAPS, CONFIG, make_client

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


def reply(*groups):
    return json.dumps({"status": "SUCCESS", "command": {"data": {"groups": list(groups)}}})


class UsageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Usage test"])

    def test_uses_remaining_account_quota_and_local_time(self):
        self.assertEqual([percent(v) for v in (0, .0001, .9999, 1)], ["0%", "<0.1%", ">99.9%", "100%"])
        self.assertEqual([brief(v) for v in (0, .004, .199, .9999, 1)], ["0%", "<1%", "19%", "99%", "100%"])
        reset = QDateTime.fromString(RESET, Qt.DateFormat.ISODate)
        groups = quota_groups(json.dumps(SAMPLE))
        self.assertEqual(groups, [
            ("Gemini Models", [Limit("주간", .751, None, reset), Limit("5시간", 0)]),
            ("Claude and GPT models", [Limit("5시간", 1)]),
        ])
        weekly, short = groups[0][1]
        local = datetime.fromisoformat(RESET).astimezone().strftime("%m/%d %H:%M")
        self.assertEqual(weekly.remaining(), "75.1% 남음")
        self.assertEqual(weekly.resets(reset.addSecs(-3 * 86400 - 3 * 3600 - 59 * 60)), f"3일 3시간 후 초기화   ·   {local}")
        self.assertEqual(short.resets(), "초기화 시각 미제공")
        for seconds, text in ((-5, "곧 초기화"), (1, "1분"), (3600, "1시간"), (4 * 3600 + 59 * 60, "4시간 59분"),
                              (86400, "1일"), (2 * 86400 + 60, "2일")):
            self.assertTrue(until(reset, reset.addSecs(-seconds)).startswith(text), text)
        for raw in (b"not JSON", b"[]", b"{}", b"\xff", json.dumps(dict(SAMPLE, status="FAILED"))):
            self.assertEqual(quota_groups(raw), [])

    def test_counted_and_unknown_buckets_never_show_a_made_up_share(self):
        unknown = [{"window": "5h", "remaining_fraction": v} for v in (False, "0", None, -1, 1.2, float("nan"))]
        groups = quota_groups(reply(
            {"name": "Counted", "buckets": [
                {"window": "weekly", "remaining_amount": 1200}, {"name": "Daily", "remaining_amount": 3.0},
                {"window": "5h", "remaining_fraction": .5, "remaining_amount": 7},
                {"window": "5h", "remaining_amount": -1}, {"window": "5h", "remaining_amount": "9"},
            ]},
            {"name": "Unknown", "buckets": [None, {}, {"remaining_fraction": .5}, *unknown]},
            {"name": "No buckets"}, {"buckets": [{"window": "5h", "remaining_fraction": 1}]},
        ))
        self.assertEqual([name for name, _ in groups], ["Counted", "Unknown"])
        self.assertEqual([limit.remaining() for limit in groups[0][1]],
                         ["1,200 남음", "3 남음", "50% 남음", "한도 정보 없음", "한도 정보 없음"])
        self.assertEqual(groups[0][1][1].title, "Daily")
        self.assertEqual({limit.remaining() for limit in groups[1][1]}, {"한도 정보 없음"})
        self.assertEqual(len(groups[1][1]), len(unknown))
        # Only a metered limit can be the tightest one.
        self.assertEqual(tightest(groups), ("Counted", groups[0][1][2]))
        self.assertIsNone(tightest(groups[1:]))

    def test_tightest_limit_follows_the_model_only_when_one_group_is_named_like_it(self):
        groups = quota_groups(json.dumps(SAMPLE))
        gemini, others = groups[0][1], groups[1][1]
        self.assertEqual(tightest(groups), ("Gemini Models", gemini[1]))
        self.assertEqual(tightest(groups, "Gemini 3.1 Pro (High)"), ("Gemini Models", gemini[1]))
        for model in ("Claude Sonnet 4.6 (Thinking)", "GPT-OSS 120B"):
            self.assertEqual(tightest(groups, model), ("Claude and GPT models", others[0]), model)
        for model in ("", "Other model", "Gemini and Claude"):
            self.assertEqual(tightest(groups, model), ("Gemini Models", gemini[1]), model)
        flash = quota_groups(reply({"name": "Gemini Pro", "buckets": [{"window": "5h", "remaining_fraction": .1}]},
                                   {"name": "Gemini Flash", "buckets": [{"window": "5h", "remaining_fraction": .9}]}))
        self.assertEqual(tightest(flash, "Gemini 3 Flash")[0], "Gemini Flash")
        self.assertEqual(tightest(flash, "Gemini 3 Ultra")[0], "Gemini Pro")
        self.assertIsNone(tightest([]))

    def prepare(self, **options):
        self.tab = AntigravityTab(**{"state_path": Path.cwd() / "build" / "usage-test.json", **options})
        self.tab.resize(640, 440)
        self.tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(sip.delete, self.tab)
        self.addCleanup(self.tab.shutdown)
        self.monitor = self.tab.quota
        self.dialog = self.tab.usage_dialog = UsageDialog(self.tab, self.monitor)
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.finder = self.enterContext(patch("agy_usage.find_agy", return_value=sys.executable))
        self.launch = self.enterContext(patch("agy_usage._launch", side_effect=self.launch_peer))
        self.script = f"print({json.dumps(SAMPLE)!r})"

    def launch_peer(self, process, path, args):
        self.assertEqual(args, ("usage", "--json"))
        self.assertEqual(Path(process.workingDirectory()), Path(path).parent)
        process.start(path, ["-c", self.script])

    def wait_result(self):
        for _ in range(500):
            if not self.monitor.busy:
                return
            QTest.qWait(10)
        self.fail("Usage query did not finish")

    def captions(self):
        return [w.text() for w in self.dialog.findChildren(QLabel)]

    def test_home_and_menu_share_one_query_without_starting_a_chat(self):
        self.prepare()
        home = next(b for b in self.tab.home.findChildren(QToolButton) if b.text() == "사용량 확인")
        self.assertEqual(self.tab.quota_chip.text(), "한도")
        home.click()
        self.assertFalse(self.dialog.retry.isEnabled())
        self.assertIn("확인하고", self.dialog.note.text())
        menu = QMenu(self.tab)
        self.tab._more_menu(menu)
        next(a for a in menu.actions() if a.text() == "사용량 확인").trigger()
        self.wait_result()
        self.assertFalse(self.tab.projects)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual([bar.value() for bar in self.dialog.findChildren(QProgressBar)], [75, 0, 100])
        self.assertEqual([bar.property("low") for bar in self.dialog.findChildren(QProgressBar)], [False, True, False])
        captions = self.captions()
        for value in ("0% 남음", "75.1% 남음", "100% 남음", "초기화 시각 미제공", "주간 한도", "5시간 한도"):
            self.assertIn(value, captions)
        self.assertTrue(any("후 초기화" in text or "곧 초기화" in text for text in captions))
        self.assertEqual(self.dialog.scroll.horizontalScrollBar().maximum(), 0)
        # The same answer reaches the header, the sidebar and the start screen.
        self.assertEqual(self.tab.quota_chip.text(), "한도 0%")
        self.assertEqual(self.tab.sidebar.usage.text(), "0%")
        self.assertEqual(home.text(), "사용량 확인   ·   Gemini Models 0% 남음")
        for line in ("Gemini Models", "    주간   75.1% 남음", "Claude and GPT models", "    5시간   100% 남음"):
            self.assertIn(line, self.tab.quota_chip.toolTip())
        self.assertTrue(self.tab.quota_chip.toolTip().endswith(" 조회"))

    def test_failed_refresh_keeps_the_last_answer_marked_old_and_never_shows_a_diagnostic(self):
        self.prepare()
        self.tab.show_usage()
        self.wait_result()
        seen = self.monitor.checked
        self.script = "import sys; print('private'); print('private', file=sys.stderr); sys.exit(1)"
        self.dialog.retry.click()
        self.wait_result()
        self.assertEqual(self.monitor.checked, seen)
        self.assertEqual(len(self.dialog.findChildren(QProgressBar)), 3)
        self.assertTrue(self.dialog.old.isVisible())
        self.assertIn("agy login", self.dialog.old.text())
        self.assertIn("새로 고치지 못했습니다", self.tab.quota_chip.toolTip())
        self.assertEqual(self.tab.quota_chip.text(), "한도 0%")
        self.assertNotIn("private", " ".join(self.captions()) + self.tab.quota_chip.toolTip())
        # An answer that has grown too old is taken away instead of being shown as the current state.
        self.monitor.checked = seen.addSecs(-3600)
        self.dialog.retry.click()
        self.wait_result()
        self.assertFalse(self.dialog.findChildren(QProgressBar))
        self.assertEqual(self.dialog.note.text(), FAILED)
        self.assertFalse(self.dialog.old.isVisible())
        self.assertEqual((self.tab.quota_chip.text(), self.tab.quota_chip.toolTip()), ("한도", FAILED))
        self.assertEqual(self.tab.sidebar.usage.text(), "")

    def test_malformed_and_oversize_output_do_not_show_a_quota_or_a_diagnostic(self):
        self.prepare()
        self.tab.show_usage()
        self.wait_result()
        # An answer without limits replaces the limits of the account that was signed in before.
        for script, note in (("print('private')", EMPTY), ("print('private' * 50000)", "너무 큽니다"),
                             (f"print({reply()!r})", EMPTY)):
            self.script = script
            self.dialog.close()
            self.tab.show_usage()
            self.wait_result()
            self.assertTrue(self.dialog.note.isVisible())
            self.assertIn(note, self.dialog.note.text())
            self.assertNotIn("private", self.dialog.note.text())
            self.assertFalse(self.dialog.findChildren(QProgressBar))
            self.assertEqual(self.tab.quota_chip.text(), "한도")

    def test_missing_cli_timeout_and_close(self):
        self.prepare()
        self.finder.return_value = ""
        self.tab.show_usage()
        self.assertIn("설치", self.dialog.note.text())
        self.launch.assert_not_called()
        self.finder.return_value = sys.executable
        self.script = "import time; time.sleep(30)"
        self.dialog.retry.click()
        self.monitor.deadline.start(100)
        self.wait_result()
        self.assertIn("초과", self.dialog.note.text())
        self.launch.side_effect = OSError
        self.dialog.retry.click()
        self.assertIn("시작할 수 없습니다", self.dialog.note.text())
        self.launch.side_effect = self.launch_peer
        self.dialog.retry.click()
        self.assertTrue(self.monitor.busy)
        self.tab.shutdown()
        self.assertEqual(self.monitor.process.state(), QProcess.ProcessState.NotRunning)
        for timer in (self.monitor.deadline, self.monitor.soon, self.monitor.every):
            self.assertFalse(timer.isActive())

    def test_tab_asks_by_itself_only_when_the_browser_allows_it_and_only_while_in_view(self):
        self.prepare()
        self.tab.show()
        self.tab.working = 1
        self.tab._sync()
        self.assertFalse(self.monitor.soon.isActive() or self.monitor.every.isActive())
        self.tab.hide()
        self.tab.keep_current()
        self.assertFalse(self.monitor.soon.isActive() or self.monitor.every.isActive())
        self.tab.show()
        self.assertTrue(self.monitor.soon.isActive() and self.monitor.every.isActive())
        self.monitor.soon.start(0)
        for _ in range(200):
            if self.launch.call_count:
                break
            QTest.qWait(10)
        self.wait_result()
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(self.tab.quota_chip.text(), "한도 0%")
        # A fresh answer is not asked for again just because the tab comes back into view.
        self.tab.hide()
        self.assertFalse(self.monitor.every.isActive())
        self.tab.show()
        self.assertTrue(self.monitor.every.isActive())
        self.assertFalse(self.monitor.soon.isActive())
        # A finished turn makes the answer old: at once in view, otherwise on return.
        self.tab.working = 1
        self.tab._sync()
        self.assertTrue(self.monitor.soon.isActive())
        self.tab.hide()
        self.tab.working = 1
        self.tab._sync()
        self.assertFalse(self.monitor.soon.isActive())
        self.tab.show()
        self.assertTrue(self.monitor.soon.isActive())
        self.assertEqual(self.launch.call_count, 1)

    def test_header_shows_the_group_of_the_model_selected_in_the_conversation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        self.prepare(client_factory=make_client, state_path=root / "state" / "projects.json")
        self.tab.resize(1180, 700)
        self.tab.show()
        self.monitor.groups = quota_groups(reply(
            {"name": "Gemini <b>Models", "buckets": [{"window": "5h", "remaining_fraction": .42}]},
            {"name": "Claude & GPT models", "buckets": [{"window": "5h", "remaining_fraction": .05}]},
        ))
        self.monitor.checked = QDateTime.currentDateTime()
        self.monitor.changed.emit()
        self.assertEqual(self.tab.quota_chip.text(), "한도 5%")
        self.assertEqual(self.tab.usage_link.text(), "사용량 확인   ·   Claude && GPT models 5% 남음")
        self.assertNotIn("<", self.tab.quota_chip.toolTip())
        project = root / "project"
        project.mkdir()
        self.tab.open_project(str(project))
        wire = self.tab.current().client.wire
        wire.reply("initialize", CAPS)
        wire.reply("session/list", {"sessions": []})
        wire.reply("session/new", {"sessionId": "one", "configOptions": CONFIG})
        self.app.processEvents()
        self.assertTrue(self.tab.quota_chip.isVisible())
        self.assertEqual(self.tab.quota_chip.text(), "한도 42%")
        self.assertEqual(self.tab.sidebar.usage.text(), "42%")
        self.assertEqual(self.tab.quota_chip.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.tab.resize(455, 600)
        self.app.processEvents()
        self.assertEqual(self.tab.quota_chip.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.assertIn("42% 남음", self.tab.quota_chip.toolTip())
