"""Version checks and updates against a stand-in CLI and a local address. Nothing here reaches the network."""
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtNetwork import QNetworkProxy
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

import agy_update
from agy_update import UpdateDialog, UpdateMonitor, clean, manifest_platform, newer, offered, version_of
from antigravity_tab import AntigravityTab
from test_agy_client import CAPS, CONFIG, make_client

REAL_FETCH = UpdateMonitor._fetch
# Answers --version from a file beside it. update follows how.txt: fail, wait, or write a new answer.
CLI = r"""
import sys, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
state = Path(__file__).with_name("version.txt")
command, *rest = sys.argv[1:]
if command == "--version":
    sys.stdout.write(state.read_text())
elif command == "update":
    how = Path(__file__).with_name("how.txt").read_text()
    print("\x1b[32mChecking for updates\x1b[0m", flush=True)
    sys.stdout.write("downloading 10%\rdownloading 10%\rdownloading 100%\r\n\x1b]0;title\x07\u202edone\n")
    sys.stdout.flush()
    if how == "wait":
        time.sleep(30)
    if how == "fail":
        print("access denied", file=sys.stderr)
        sys.exit(3)
    if how.startswith("to "):
        state.write_text(how[3:])
"""
OFFER = b'{\n  "version": "1.6.5",\n  "url": "https://example.invalid/cli.exe",\n  "sha512": "00ff"\n}\n'
PAGES = {
    "/manifests/here.json": (200, OFFER), "/manifests/missing.json": (404, OFFER),
    "/manifests/moved.json": (302, OFFER), "/manifests/long.json": (200, OFFER + b" " * 9000),
    "/manifests/page.json": (200, b"<html>1.9.9</html>"), "/manifests/bare.json": (200, b"1.9.9\n"),
    "/manifests/list.json": (200, b'["1.9.9"]'), "/manifests/number.json": (200, b'{"version": 1.9}'),
    "/manifests/words.json": (200, b'{"version": "1.9.9 beta"}'), "/manifests/none.json": (200, b"{}"),
}


class Latest(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = PAGES[self.path]
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/manifests/here.json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Update test"])

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cli = self.folder / "agy.py"
        self.cli.write_text(CLI, encoding="utf-8")
        self.installed("agy version 1.6.1\n")
        self.how("to agy version 1.6.5\n")
        self.published = "1.6.5"
        self.launches = []
        self.finder = self.enterContext(patch("agy_update.find_agy", return_value=str(self.cli)))
        self.launch = self.enterContext(patch("agy_update._launch", side_effect=self.launch_peer))
        self.fetch = self.enterContext(patch.object(
            UpdateMonitor, "_fetch", autospec=True, side_effect=lambda monitor: monitor._latest(self.published)))

    def installed(self, text):
        (self.folder / "version.txt").write_text(text, encoding="utf-8")

    def how(self, text):
        (self.folder / "how.txt").write_text(text, encoding="utf-8")

    def launch_peer(self, process, path, args):
        self.assertEqual(Path(process.workingDirectory()), Path(path).parent)
        self.launches.append(tuple(args))
        process.start(sys.executable, [path, *args])

    def refuse_update(self, process, path, args):
        if args == ("update",):
            raise OSError
        self.launch_peer(process, path, args)

    def wait_for(self, done, what="The stand-in CLI did not finish"):
        for _ in range(1000):
            if done():
                return
            QTest.qWait(10)
        self.fail(what)

    def monitor(self):
        monitor = UpdateMonitor()
        self.addCleanup(sip.delete, monitor)
        self.addCleanup(monitor.shutdown)
        return monitor

    def checked(self, monitor):
        monitor.check()
        self.wait_for(lambda: not monitor.busy)
        return monitor.installed, monitor.latest, monitor.available

    def test_versions_are_read_from_short_answers_and_compared_as_numbers(self):
        for raw, version in ((b"agy version 1.6.1\n", "1.6.1"), (b"1.10.0", "1.10.0"), (b"agy v2.0.0 (linux_amd64)", "2.0.0"),
                             (b"Antigravity CLI 1.6.5-beta.2", "1.6.5"), (b"", ""), (b"version 1.6", ""),
                             (b"built 2026-12-01", ""), (b"10.1.6.1", ""), (b"x" * 600 + b"1.6.1", "")):
            self.assertEqual(version_of(raw), version, raw)
        self.assertTrue(newer("1.10.0", "1.9.9") and newer("2.0.0", "1.99.99") and newer("1.6.5", "1.6.1"))
        self.assertFalse(newer("1.6.1", "1.6.1") or newer("1.6.1", "1.6.5") or newer("1.9.9", "1.10.0"))
        self.assertEqual(clean(b"\x1b[1;32mok\x1b[0m\t\xe2\x80\xae\x00 done \x1b]0;t\x07\xff  "), "ok     done \ufffd")
        self.assertEqual(len(clean(b"a" * 900)), 500)

    def test_check_compares_the_installed_version_with_the_published_one_and_changes_nothing(self):
        monitor = self.monitor()
        seen = []
        monitor.changed.connect(lambda: seen.append(monitor.busy))
        self.assertEqual(self.checked(monitor), ("1.6.1", "1.6.5", True))
        self.assertEqual((self.launches, seen, monitor.reached), ([("--version",)], [True, False], True))
        self.assertEqual((self.folder / "version.txt").read_text(), "agy version 1.6.1\n")
        self.published = "1.6.1"
        self.assertEqual(self.checked(monitor), ("1.6.1", "1.6.1", False))
        self.installed("agy version 1.7.0\n")
        self.assertEqual(self.checked(monitor), ("1.7.0", "1.6.1", False))
        # A check that cannot read the published version keeps the one it knew, and says so.
        self.installed("agy version 1.6.0\n")
        self.published = ""
        self.assertEqual(self.checked(monitor), ("1.6.0", "1.6.1", True))
        self.assertFalse(monitor.reached)

    def test_cli_that_is_missing_or_does_not_answer_is_never_reported_as_current(self):
        monitor = self.monitor()
        self.finder.return_value = ""
        self.assertEqual(self.checked(monitor), ("", "", False))
        self.assertEqual((self.launches, self.fetch.call_count), ([], 0))
        self.finder.return_value = str(self.cli)
        for answer in ("no version here", "", "import sys\n" * 20000):
            self.installed(answer)
            self.assertEqual(self.checked(monitor), ("", "1.6.5", False), answer[:20])
        self.launch.side_effect = OSError
        self.assertEqual(self.checked(monitor), ("", "1.6.5", False))
        self.launch.side_effect = lambda process, path, args: process.start(sys.executable, ["-c", "import sys; sys.exit(2)"])
        self.assertEqual(self.checked(monitor), ("", "1.6.5", False))
        self.launch.side_effect = lambda process, path, args: process.start(
            sys.executable, ["-c", "import time; print('1.6.1', flush=True); time.sleep(30)"])
        monitor.deadline.setInterval(100)
        self.assertEqual(self.checked(monitor), ("", "1.6.5", False))
        monitor.check()
        self.assertTrue(monitor.busy)
        monitor.shutdown()
        self.assertEqual(monitor.process.state(), QProcess.ProcessState.NotRunning)
        self.assertFalse(monitor.deadline.isActive() or monitor.every.isActive() or monitor.soon.isActive())

    def test_offered_version_is_the_one_in_the_manifest_that_the_cli_updater_reads(self):
        # The address is the one in Google's install script, with that script's name for this computer.
        self.assertTrue(agy_update.MANIFEST_URL.startswith("https://antigravity-cli-auto-updater-"))
        self.assertTrue(agy_update.MANIFEST_URL.endswith(".run.app/manifests/{platform}.json"))
        for system, machine, name in (("win32", "AMD64", "windows_amd64"), ("win32", "ARM64", "windows_arm64"),
                                      ("linux", "x86_64", "linux_amd64"), ("linux", "aarch64", "linux_arm64"),
                                      ("darwin", "arm64", "darwin_arm64"), ("darwin", "x86_64", "darwin_amd64")):
            with patch.object(sys, "platform", system), patch.object(agy_update.platform, "machine", return_value=machine):
                self.assertEqual(manifest_platform(), name)
        self.assertEqual(offered(OFFER), "1.6.5")
        for body in (b"", b"1.6.5", b'"1.6.5"', b'{"version": "v1.6.5"}', b'{"version": "1.6"}', b'{"version": null}',
                     b'{"Version": "1.6.5"}', b'{"version": "\xd9\xa1.6.5"}', b"\xff\xfe", b"[" * 3000,
                     b'{"version": "1.6.5"}' + b" " * 4096):
            self.assertEqual(offered(body), "", body[:40])
        server = ThreadingHTTPServer(("127.0.0.1", 0), Latest)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_address[1]}/manifests/{{platform}}.json"
        for page, expected in (("here", "1.6.5"), ("missing", ""), ("moved", ""), ("long", ""), ("page", ""),
                               ("bare", ""), ("list", ""), ("number", ""), ("words", ""), ("none", "")):
            monitor = self.monitor()
            monitor.net.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
            with patch.object(agy_update, "MANIFEST_URL", address), patch.object(UpdateMonitor, "_fetch", REAL_FETCH), \
                    patch.object(agy_update, "manifest_platform", return_value=page):
                self.assertEqual(self.checked(monitor)[1], expected, page)
            self.assertEqual(monitor.reached, bool(expected), page)
        # Nothing answers at this address any more.
        server.shutdown()
        server.server_close()
        monitor = self.monitor()
        monitor.net.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        with patch.object(agy_update, "MANIFEST_URL", address), patch.object(UpdateMonitor, "_fetch", REAL_FETCH):
            self.assertEqual(self.checked(monitor), ("1.6.1", "", False))

    def tab(self, **options):
        tab = AntigravityTab(state_path=self.folder / "state" / "projects.json", **options)
        tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        tab.resize(900, 600)
        self.addCleanup(sip.delete, tab)
        self.addCleanup(tab.shutdown)
        return tab

    def dialog(self, tab=None):
        tab = tab or self.tab()
        dialog = tab.update_dialog = UpdateDialog(tab, tab.updates)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        tab.show_update()
        self.wait_for(lambda: not tab.updates.busy)
        return dialog

    def update(self, dialog):
        dialog.start.click()
        self.wait_for(lambda: dialog.result is not None and not dialog.monitor.busy, "The update did not end")
        return dialog.state.text()

    def test_update_runs_the_cli_updater_and_reports_the_version_installed_afterwards(self):
        dialog = self.dialog()
        self.assertEqual((dialog.installed.full, dialog.latest.full, dialog.where.full), ("1.6.1", "1.6.5", str(self.cli)))
        self.assertEqual(dialog.state.text(), "새 버전이 나왔습니다: 1.6.5")
        self.assertEqual((dialog.start.objectName(), dialog.start.isEnabled(), dialog.log.isVisible()), ("Primary", True, False))
        self.assertEqual(self.launches, [("--version",)])
        dialog.start.click()
        self.assertTrue(dialog.running)
        self.assertFalse(dialog.start.isEnabled() or dialog.again.isEnabled())
        dialog.reject()
        self.assertTrue(dialog.isVisible())
        self.assertIn("끝난 뒤", dialog.checked.text())
        self.wait_for(lambda: dialog.result is not None and not dialog.monitor.busy)
        self.assertEqual(self.launches, [("--version",), ("update",), ("--version",)])
        self.assertIn("1.6.1 → 1.6.5 업데이트를 마쳤습니다", dialog.state.text())
        self.assertEqual((dialog.state.objectName(), dialog.start.objectName()), ("Ready", ""))
        self.assertEqual(dialog.log.toPlainText().splitlines(),
                         ["Checking for updates", "downloading 10%", "downloading 100%", "done"])
        self.assertEqual((dialog.installed.full, dialog.latest.full), ("1.6.5", "1.6.5"))
        dialog.reject()
        self.assertFalse(dialog.isVisible())
        # Looking again starts from what the installation says now, not from the last update.
        self.published = "1.7.0"
        dialog.tab.show_update()
        self.wait_for(lambda: not dialog.monitor.busy)
        self.assertEqual(dialog.state.text(), "새 버전이 나왔습니다: 1.7.0")

    def test_update_that_changes_nothing_fails_or_breaks_the_cli_is_reported_as_such(self):
        dialog = self.dialog()
        self.how("fail")
        text = self.update(dialog)
        self.assertIn("종료 코드 3", text)
        self.assertEqual(dialog.state.objectName(), "Warning")
        self.assertIn("access denied", dialog.log.toPlainText())
        self.assertEqual(dialog.installed.full, "1.6.1")
        self.how("same")
        self.assertIn("1.6.1 그대로입니다", self.update(dialog))
        # Without a published version to compare with, the outcome is left to the updater's own words.
        self.published = dialog.monitor.latest = ""
        self.assertIn("최신 버전은 확인하지 못했으므로", self.update(dialog))
        self.published = "1.6.1"
        self.assertIn("이미 최신 버전입니다. 설치된 버전 1.6.1", self.update(dialog))
        self.assertEqual(dialog.state.objectName(), "Ready")
        self.published = "1.6.5"
        self.how("to blocked")
        text = self.update(dialog)
        self.assertIn("보안 프로그램이 새 실행 파일을 막았는지", text)
        self.assertEqual((dialog.state.objectName(), dialog.installed.full), ("Warning", "확인할 수 없음"))
        self.installed("agy version 1.6.1\n")
        self.launch.side_effect = self.refuse_update
        self.assertIn("시작할 수 없습니다", self.update(dialog))
        self.assertFalse(dialog.running)

    def test_update_asks_before_interrupting_work_and_stops_with_the_tab(self):
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        tab = self.tab(client_factory=make_client)
        dialog = self.dialog(tab)
        work = self.folder / "work"
        work.mkdir()
        tab.open_project(str(work))
        wire = tab.current().client.wire
        wire.reply("initialize", {"protocolVersion": 1, "agentCapabilities": {}})
        wire.reply("session/new", {"sessionId": "one"})
        self.app.processEvents()
        chat = tab.current().current()
        chat.turns = 1
        ask = self.enterContext(patch("agy_update.confirm", return_value=False))
        dialog.start.click()
        self.assertFalse(dialog.running)
        self.assertIn("진행 중인 작업이 1개", ask.call_args.args[2])
        self.assertEqual(self.launches, [("--version",)])
        chat.turns = 0
        self.how("wait")
        dialog.start.click()
        self.assertTrue(dialog.running)
        ask.assert_called_once()
        self.wait_for(lambda: "downloading 100%" in dialog.log.toPlainText())
        # Closing the tab is the one way to stop a running update, and it says what that risks.
        with patch("antigravity_tab.confirm", return_value=False) as leave:
            self.assertFalse(tab.can_close())
            self.assertIn("CLI 업데이트가 진행 중", leave.call_args.args[2])
        self.assertTrue(dialog.running)
        dialog.timer.start(100)
        self.wait_for(lambda: dialog.result is not None and not dialog.monitor.busy)
        self.assertIn("시간이 초과", dialog.state.text())
        dialog.start.click()
        self.assertTrue(dialog.running)
        tab.shutdown()
        self.assertEqual(dialog.process.state(), QProcess.ProcessState.NotRunning)
        self.assertFalse(dialog.running or dialog.isVisible() or dialog.timer.isActive())

    def test_version_named_by_a_connected_conversation_stands_in_only_while_the_cli_does_not_answer(self):
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        self.enterContext(patch("agy_usage.find_agy", return_value=""))
        self.installed("no version here")
        tab = self.tab(client_factory=make_client)
        dialog = self.dialog(tab)
        updates = tab.updates
        self.assertEqual((updates.current, updates.available, dialog.installed.full), ("", False, "확인할 수 없음"))
        self.assertIn("버전을 알려 주지 않았습니다", dialog.state.text())
        work = self.folder / "work"
        work.mkdir()
        tab.open_project(str(work))
        self.assertEqual(updates.hint, "")
        wire = tab.current().client.wire
        wire.reply("initialize", dict(CAPS, agentInfo={"version": "1.6.1-nightly"}))
        wire.reply("session/list", {"sessions": []})
        wire.reply("session/new", {"sessionId": "one", "configOptions": CONFIG})
        self.app.processEvents()
        self.assertEqual((updates.hint, updates.installed, updates.available), ("1.6.1", "", True))
        self.assertEqual((tab.update_chip.isHidden(), tab.update_chip.text()), (False, "업데이트 1.6.5"))
        self.assertEqual(tab.update_link.text(), "CLI 1.6.1 → 1.6.5 업데이트")
        dialog.check_now()
        self.wait_for(lambda: not updates.busy)
        self.assertEqual((dialog.installed.full, dialog.state.text()),
                         ("1.6.1   ·   연결된 대화 기준", "새 버전이 나왔습니다: 1.6.5"))
        # What a conversation named when it connected says nothing about the installation after an update.
        self.how("same")
        self.assertIn("결과는 확인하지 못했습니다", self.update(dialog))
        self.assertEqual(dialog.state.objectName(), "Caption")
        self.how("fail")
        self.assertIn("종료 코드 3", self.update(dialog))
        self.how("to agy version 1.6.5\n")
        self.assertEqual(self.update(dialog), "이미 최신 버전입니다. 설치된 버전 1.6.5")
        self.assertEqual((updates.hint, updates.current, updates.available), ("1.6.1", "1.6.5", False))
        self.assertTrue(tab.update_chip.isHidden())
        self.assertEqual(dialog.installed.full, "1.6.5")

    def test_tab_offers_the_update_where_it_is_seen_and_checks_by_itself_only_if_allowed(self):
        self.enterContext(patch("agy_usage.find_agy", return_value=""))
        tab = self.tab()
        updates = tab.updates
        tab.show()
        self.assertFalse(updates.every.isActive() or updates.soon.isActive())
        self.assertTrue(tab.update_chip.isHidden())
        self.assertEqual((tab.update_link.text(), tab.update_link.objectName()), ("CLI 업데이트 확인", ""))
        self.assertEqual(self.launches, [])
        tab.keep_current()
        self.assertTrue(updates.every.isActive() and updates.soon.isActive())
        updates.soon.start(0)
        self.wait_for(lambda: updates.checked is not None and not updates.busy)
        self.assertEqual(self.launches, [("--version",)])
        self.assertFalse(tab.update_chip.isHidden())
        self.assertEqual((tab.update_chip.text(), tab.update_chip.toolTip()),
                         ("업데이트 1.6.5", "Antigravity CLI 1.6.1 → 1.6.5 업데이트"))
        self.assertEqual((tab.update_link.text(), tab.update_link.objectName()), ("CLI 1.6.1 → 1.6.5 업데이트", "Notice"))
        menu = QMenu(tab)
        tab._more_menu(menu)
        self.assertIn("CLI 1.6.5 업데이트", [action.text() for action in menu.actions()])
        # Coming back into view does not ask again. The next check is the timer's.
        tab.hide()
        tab.show()
        self.assertFalse(updates.soon.isActive())
        self.assertEqual(updates.every.interval(), 6 * 60 * 60 * 1000)
        self.installed("agy version 1.6.5\n")
        updates.check()
        self.wait_for(lambda: not updates.busy)
        self.assertTrue(tab.update_chip.isHidden())
        self.assertEqual((tab.update_link.text(), tab.update_link.objectName()), ("CLI 1.6.5   ·   최신 버전", ""))
        tab._more_menu(menu)
        self.assertIn("CLI 업데이트 확인", [action.text() for action in menu.actions()])
        self.published = ""
        updates.check()
        self.wait_for(lambda: not updates.busy)
        self.assertEqual(tab.update_link.text(), "CLI 1.6.5   ·   업데이트 확인")
        tab.shutdown()
        self.assertFalse(updates.every.isActive() or updates.soon.isActive())


if __name__ == "__main__":
    unittest.main()
