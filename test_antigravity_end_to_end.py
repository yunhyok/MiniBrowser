"""Use the real browser, tab, client, and QProcess with a deterministic local test peer."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest

import mini_browser as mb
from test_agy_client import CAPS, CONFIG, make_client

PEER = r"""
import json
import sys
from pathlib import Path

def packet(**data):
    print(json.dumps(dict(jsonrpc="2.0", **data)), flush=True)

def reply(**data):
    packet(id=message["id"], result=data)

def notify(name, **fields):
    packet(method="session/update",params=dict(sessionId="test", update=dict(sessionUpdate=name, **fields)))

target = Path("example.txt")
for line in sys.stdin.buffer:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        reply(protocolVersion=1, agentInfo={"version":"test"},agentCapabilities={"loadSession":True})
    elif method == "session/new":
        assert Path(message["params"]["cwd"]) == Path.cwd()
        reply(sessionId="test")
    elif method == "session/prompt":
        turn = message["id"]
        previous = target.read_text(encoding="utf-8")
        proposed = message["params"]["prompt"][0]["text"]
        info = dict(toolCallId=str(turn), title="example.txt 변경",kind="edit",status="pending",
                    content=[dict(type="diff",path="example.txt",oldText=previous,newText=proposed)])
        notify("tool_call", **info)
        packet(id="approve"+str(turn),method="session/request_permission",params={
            "sessionId":"test","toolCall":info,"options":[
             {"kind":"allow_once","optionId":"once"}, {"kind":"reject_once","optionId":"decline"}]})
    elif not method:
        assert message["id"]=="approve"+str(turn)
        ok = message['result']['outcome'].get("optionId")=="once"
        if ok:
            target.write_bytes(proposed.encode("utf8"))
        notify("tool_call_update", toolCallId=str(turn), status="completed" if ok else "failed")
        notify("agent_message_chunk", content=dict(type="text",text="저장했습니다." if ok else "거부되었습니다."))
        packet(id=turn,result={"stopReason":"end_turn"})
"""


class BrowserAcpIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = mb.QApplication.instance() or mb.QApplication(["MiniBrowser test"])

    def wait_for(self, predicate):
        deadline = time.monotonic() + 10
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(predicate())

    def test_relaunch_restores_native_tab_but_never_launches_cli_or_overrides_open_url(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        settings = folder / "settings.json"
        load, save = mb.load_settings, mb.save_settings
        save({"home_page": "about:blank", "download_dir": str(folder)}, settings)
        self.enterContext(patch.multiple(
            mb, PROFILE_DIR=str(folder / "profile"), CACHE_DIR=str(folder / "cache"),
            load_settings=lambda: load(settings), save_settings=lambda data: save(data, settings),
        ))
        self.enterContext(patch("antigravity_tab.project_file", return_value=folder / "folders.json"))
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        for launch in range(5):
            with patch("agy_client.AcpClient.start") as start:
                win = mb.MiniBrowser("about:blank" if launch == 2 else None)
                win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                win.show()
                self.app.processEvents()
            try:
                start.assert_not_called()
                if launch == 0:
                    self.assertIsNone(win.antigravity_tab)
                    tab = win.open_antigravity()
                    tab.client_factory = make_client
                    tab.open_project(folder)
                    tab.open_general_chat()
                elif launch == 4:
                    self.assertIsNone(win.antigravity_tab)
                    self.assertIsNotNone(win.current_browser())
                else:
                    tab = win.antigravity_tab
                    self.assertEqual(len(tab.projects), 2)
                    self.assertTrue(tab.current().general)
                    self.assertTrue(all(p.client is None for p in tab.projects))
                    self.assertEqual(win.tabs.currentWidget() is tab, launch == 1)
                    if launch == 3:
                        win.close_tab(win.tabs.indexOf(tab))
            finally:
                win.close()
                win.shutdown_profile()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                sip.delete(win)
                self.app.processEvents()

    def test_delayed_project_and_chat_do_not_capture_address_bar_input(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(patch.multiple(
            mb, PROFILE_DIR=str(folder / "profile"), CACHE_DIR=str(folder / "cache"),
            load_settings=lambda: {"home_page": "about:blank", "download_dir": str(folder), "bookmarks": []},
            save_settings=Mock(),
        ))
        self.enterContext(patch("antigravity_tab.project_file", return_value=folder / "folders.json"))
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        win = mb.MiniBrowser()
        try:
            win.show()
            win.activateWindow()
            QTest.qWait(50)
            web = win.current_browser()
            tab = win.open_antigravity()
            tab.client_factory = make_client
            tab.open_project(folder)
            workspace = tab.current()
            wire = workspace.client.wire
            win.focus_url_bar()
            self.app.processEvents()
            QTest.keyClicks(win.url_bar, "about:")
            wire.reply("initialize", CAPS)
            wire.reply("session/list", {"sessions": []})
            self.assertIs(win.focusWidget(), win.url_bar)
            QTest.keyClicks(win.focusWidget(), "blank")
            wire.reply("session/new", {"sessionId": "first", "configOptions": CONFIG})
            self.assertIs(win.focusWidget(), win.url_bar)
            self.assertEqual(win.url_bar.text(), "about:blank")
            self.assertFalse(workspace.current().composer.edit.toPlainText())
            win.tabs.tabBar().moveTab(1, 0)
            self.assertEqual(win.url_bar.text(), "about:blank")
            self.assertIs(win.focusWidget(), win.url_bar)
            QTest.keyClick(win.url_bar, Qt.Key.Key_Return)
            self.assertEqual(win.tabs.count(), 3)
            self.assertIsNot(win.current_browser(), web)
            self.assertFalse(wire.sent("session/prompt"))
            win.antigravity_button.click()
            self.assertIs(win.focusWidget(), workspace.current().composer.edit)
        finally:
            win.shutdown_antigravity()
            win.close()
            win.shutdown_profile()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            sip.delete(win)
            self.app.processEvents()

    def test_native_tab_isolated_write_requires_approval_while_web_tab_is_open(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        root = folder / "테스트 프로젝트"
        root.mkdir()
        target = root / "example.txt"
        target.write_bytes(b"original")
        (root / "acp").write_text(PEER, encoding="utf8")
        self.enterContext(patch.multiple(
            mb, PROFILE_DIR=str(folder / "profile"), CACHE_DIR=str(folder / "cache"),
            load_settings=lambda: {"home_page": "about:blank", "download_dir": str(folder), "bookmarks": []},
            save_settings=Mock(),
        ))
        self.enterContext(patch("antigravity_tab.project_file", return_value=folder / "folders.json"))
        self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        self.enterContext(patch("agy_transport.find_agy", return_value=sys.executable))
        win = mb.MiniBrowser()
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        win.resize(1260, 780)
        try:
            win.show()
            win.antigravity_button.click()
            tab = win.antigravity_tab
            tab.open_project(root)
            p = tab.current()
            self.wait_for(lambda: p.current() and p.current().ready)
            chat = p.current()
            chat.populate("첫 번째 수정")
            chat.composer.send.click()
            win.antigravity_button.click()
            self.wait_for(lambda: bool(chat.pending))
            self.assertIs(win.current_browser(), win.tabs.widget(0))
            self.assertEqual(win.tabs.count(), 2)
            self.assertIn("승인 1", win.tabs.tabText(win.tabs.indexOf(tab)))
            self.assertEqual(target.read_bytes(), b"original")
            bar = win.tabs.tabBar()
            QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(win.tabs.indexOf(tab)).center())
            self.assertIs(win.tabs.currentWidget(), tab)
            self.assertIs(tab.current().current(), chat)
            chat.permission.deny.click()
            self.wait_for(lambda: chat.turns == 0)
            self.assertEqual(target.read_bytes(), b"original")
            self.assertIn("거부되었습니다", chat.thread.export_text())
            chat.populate("두 번째 수정")
            chat.composer.send.click()
            self.wait_for(lambda: bool(chat.pending))
            self.assertEqual(target.read_bytes(), b"original")
            self.assertTrue(chat.permission.allow.isEnabled())
            chat.permission.allow.click()
            self.wait_for(lambda: chat.turns == 0)
            self.assertEqual(target.read_text(encoding="utf-8"), "두 번째 수정")
            self.assertIn("저장했습니다", chat.thread.export_text())
            first, second = chat.thread.tools.values()
            first.changes.click()
            self.assertIn("+첫 번째", chat.review._diff_preview.editor.toPlainText())
            second.changes.click()
            self.assertIn("+두 번째", chat.review._diff_preview.editor.toPlainText())
            chat.review.compare.click()
            self.assertIn("일치", chat.review._diff_note.text())
            win.close_tab(win.tabs.indexOf(tab))
            self.assertIsNone(win.antigravity_tab)
            self.assertFalse(p.client.wire.is_running())
            self.assertIsNotNone(win.current_browser())
        finally:
            win.shutdown_antigravity()
            win.close()
            win.shutdown_profile()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            sip.delete(win)
            self.app.processEvents()
