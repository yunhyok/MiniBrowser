"""Exercise native Codex controls, approvals and the shared project UI offline."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PyQt6.QtGui import QEnterEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

from antigravity_tab import AntigravityTab
from codex_tab import CodexTab
from test_codex_client import PATCH, LocalCodex, login, opened


class CodexTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["MiniBrowser"])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "새 프로젝트"
        self.folder.mkdir()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root), TEMP=str(self.root)))
        self.confirm = self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        self.tab = CodexTab(client_factory=LocalCodex)
        self.tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.tab.resize(1240, 760)
        self.tab.show()
        self.app.processEvents()
        self.addCleanup(self.dispose)

    def dispose(self):
        self.tab.shutdown()
        self.tab.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        sip.delete(self.tab)
        self.app.processEvents()

    def open(self):
        self.tab.open_project(self.folder)
        self.project = self.tab.current()
        self.wire = self.project.client.wire
        login(self.wire)
        self.wire.reply("thread/list", {"data": []})
        self.wire.reply("thread/start", opened(str(self.folder)))
        self.app.processEvents()
        self.chat = self.project.current()
        return self.chat

    def start_edit(self):
        chat = self.open()
        with patch("agy_composer.confirm", return_value=True):
            chat.composer.selectors["mode"].menu().actions()[1].trigger()
        chat.populate("파일을 만들어 주세요.")
        QTest.mouseClick(chat.composer.send, Qt.MouseButton.LeftButton)
        self.wire.reply("turn/start", {"turn": {"id": "turn"}})
        self.ids = {"threadId": chat.sid, "turnId": "turn", "itemId": "edit"}
        self.change = {"id": "edit", "type": "fileChange", "changes": [PATCH]}
        self.wire.received.emit({"method": "item/started", "params": {**self.ids, "item": self.change}})
        self.wire.received.emit({"id": "once", "method": "item/fileChange/requestApproval", "params": self.ids})
        self.app.processEvents()
        return chat

    def test_small_window_keeps_permission_readable_and_actions_visible(self):
        chat = self.open()
        for width in (320, 455, 1240, 320):
            self.tab.resize(width, 440)
            QTest.qWait(80)
            button = chat.composer.selectors["mode"]
            self.assertEqual(button.text(), "읽기 전용")
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 35)
            self.assertTrue(chat.composer.send.isVisible())
            self.assertEqual(chat.body.currentWidget().horizontalScrollBar().maximum(), 0)
            self.assertEqual(chat.controls_box.verticalScrollBar().maximum(), 0)

    def test_project_trust_state_and_modes_are_separate_from_antigravity(self):
        self.assertIs(self.tab.start_btn, self.tab.open_btn)
        with patch("antigravity_tab.QFileDialog.getExistingDirectory", return_value="") as choose:
            self.tab.new_chat()
            choose.assert_called_once()
        menu = QMenu(self.tab)
        for build in (self.tab._project_menu, self.tab._more_menu):
            build(menu)
            self.assertFalse(any("사용량" in a.text() or "프로젝트 없이" in a.text() for a in menu.actions()))
        self.confirm.return_value = False
        self.tab.open_project(self.folder)
        self.assertFalse(self.tab.projects)
        self.assertFalse(self.tab.state_path.exists())
        self.assertIn("읽기 전용", self.confirm.call_args.args[2])
        self.confirm.return_value = True
        chat = self.open()
        self.assertEqual(self.tab.state_path.name, "codex-projects.json")
        self.assertFalse(self.tab.state_path.with_name("antigravity-projects.json").exists())
        self.assertIn("Codex", chat.composer.edit.accessibleName())
        connection = self.project.connection
        self.assertIn("Codex", connection.text())
        self.assertIn("ChatGPT", connection.toolTip() or connection.text())
        self.assertEqual(chat.options["mode"][0], "codex-read")
        self.assertEqual(chat.options["thought_level"][0], "high")
        mode = chat.composer.selectors["mode"]
        bubble = chat.composer.mode_help
        bubble.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        for key, label in [("codex-read", "Read-only"), ("codex-write", "Workspace write")]:
            if key == "codex-write":
                with patch("agy_composer.confirm", return_value=False):
                    mode.menu().actions()[1].trigger()
                self.assertEqual(chat.options["mode"][0], "codex-read")
                with patch("agy_composer.confirm", return_value=True):
                    mode.menu().actions()[1].trigger()
            pos = mode.rect().center()
            self.app.sendEvent(mode, QEnterEvent(QPointF(pos), QPointF(pos), QPointF(mode.mapToGlobal(pos))))
            QTest.qWait(340)
            self.assertTrue(bubble.isVisible())
            self.assertIn(label, bubble.title.text())
            self.app.sendEvent(mode, QEvent(QEvent.Type.Leave))
            self.assertEqual(chat.options["mode"][0], key)
        self.assertFalse(self.wire.sent("turn/start"))
        other = AntigravityTab()
        try:
            self.assertFalse(other.recent)
            self.assertIn("임시 폴더", other.permission_note(self.folder))
            self.assertNotEqual(other.sessions, self.tab.sessions)
        finally:
            other.shutdown()
            sip.delete(other)

    def test_file_approval_display_and_result_refresh(self):
        chat = self.start_edit()
        self.assertIn("승인 1", self.tab.last_title)
        self.assertIn("새 파일   설명.txt\n내용", chat.permission.details.toPlainText())
        self.assertTrue(chat.permission.allow.isEnabled())
        self.assertFalse(chat.composer.send.isEnabled())
        self.assertFalse(chat.thread.tools["edit"].changes.isHidden())
        QTest.mouseClick(chat.permission.allow, Qt.MouseButton.LeftButton)
        self.assertEqual(self.wire.writes[-1], {"id": "once", "result": {"decision": "accept"}})
        self.assertFalse((self.folder / PATCH["path"]).exists())
        (self.folder / PATCH["path"]).write_bytes(PATCH["diff"].replace("\n", "\r\n").encode())
        self.wire.received.emit({"method": "item/completed", "params": {
            **self.ids, "item": {**self.change, "status": "completed"}}})
        self.wire.received.emit({"method": "item/completed", "params": {
            **self.ids, "item": {"id": "answer", "type": "agentMessage", "text": "완료"}}})
        self.wire.received.emit({"method": "turn/completed", "params": {
            **self.ids, "turn": {"id": "turn", "status": "completed"}}})
        QTest.qWait(120)
        self.assertEqual(chat.review.tree.topLevelItem(0).text(0), PATCH["path"])
        self.assertFalse(chat.pending)
        self.assertEqual(chat.turns, 0)
        self.assertIn("## Codex\n\n완료", chat.thread.export_text())
        self.assertEqual(len(chat.review._diffs), 1)
        chat.thread.tools["edit"].changes.click()
        with patch.object(chat.review, "_enlarge") as dialog:
            chat.review.compare.click()
            dialog.assert_not_called()
        self.assertIn("줄바꿈 형식", chat.review._diff_note.text())
        self.assertIn("일치합니다", chat.review._diff_note.text())

    def test_new_chat_cannot_inherit_write_mode_from_empty_conversation(self):
        first = self.open()
        with patch("agy_composer.confirm", return_value=True):
            first.composer.selectors["mode"].menu().actions()[1].trigger()
        self.assertEqual(first.options["mode"][0], "codex-write")
        self.tab.create.click()
        self.assertEqual(len(self.wire.sent("thread/start")), 2)
        self.wire.reply("thread/start", opened(str(self.folder), "new"))
        chat = self.project.current()
        self.assertEqual(chat.options["mode"][0], "codex-read")
        chat.populate("파일 검토")
        chat.composer.send.click()
        params = self.wire.sent("turn/start")[-1]["params"]
        self.assertEqual(params["sandboxPolicy"]["type"], "readOnly")
        self.assertEqual(params["approvalPolicy"], "never")

    def test_reconnect_empty_chat_resets_mode_and_carries_draft(self):
        chat = self.open()
        chat.populate("전송 전")
        self.project.reconnect()
        w = self.project.client.wire
        login(w)
        w.reply("thread/list", {"data": []})
        w.reply("thread/start", opened(str(self.folder), "new"))
        self.assertFalse(w.sent("thread/resume"))
        self.assertEqual(self.project.current().options["mode"][0], "codex-read")
        self.assertEqual(self.project.current().composer.edit.toPlainText(), "전송 전")

    def test_reconnect_failure_preserves_transcript_and_draft(self):
        chat = self.open()
        chat.populate("이전 요청")
        chat.composer.send.click()
        self.wire.reply("turn/start", {"turn": {"id": "t"}})
        self.wire.received.emit({"method": "turn/completed", "params": {
            "threadId": chat.sid, "turn": {"id": "t", "status": "completed"}}})
        chat.populate("초안")
        self.project.reconnect()
        wire = self.project.client.wire
        login(wire)
        wire.reply("thread/list", {"data": []})
        self.assertFalse(chat.ready)
        self.assertFalse(chat.loading)
        self.assertIs(self.project.current(), chat)
        self.assertIn("이전 요청", chat.thread.export_text())
        self.assertEqual(chat.composer.edit.toPlainText(), "초안")

    def test_patch_replacement_removes_stale_review_and_approval(self):
        chat = self.start_edit()
        data = {**self.ids, "changes": [{**PATCH, "path": "new.txt"}]}
        self.wire.received.emit({"method": "item/fileChange/patchUpdated", "params": data})
        self.assertFalse(chat.pending)
        self.assertEqual(list(chat.review._diffs), [("edit", "new.txt")])
        self.wire.received.emit({"method": "item/fileChange/patchUpdated", "params": {**self.ids, "changes": []}})
        self.assertFalse(chat.review._diffs)
        self.assertTrue(chat.diff.isHidden())
        self.assertTrue(chat.thread.tools["edit"].changes.isHidden())

    def test_rejected_followup_keeps_draft_and_file_without_auto_resend(self):
        chat = self.open()
        chat.populate("작업")
        chat.composer.send.click()
        self.wire.reply("turn/start", {"turn": {"id": "t"}})
        attachment = self.folder / "문서.txt"
        attachment.write_bytes(b"snapshot")
        chat.populate("추가 지시")
        chat.add_file(attachment)
        chat.composer.send.click()
        req = self.wire.sent("turn/steer")[-1]
        self.wire.received.emit({"method": "turn/completed", "params": {
            "threadId": chat.sid, "turn": {"id": "t", "status": "completed"}}})
        chat.populate("와 새 문장")
        self.wire.received.emit({"id": req["id"], "error": {"code": -1, "message": "turn ended"}})
        self.assertEqual(chat.composer.edit.toPlainText(), "추가 지시와 새 문장")
        self.assertEqual(chat.composer.files[0].block["resource"]["text"], "snapshot")
        self.assertNotIn("추가 지시", chat.thread.export_text())
        self.assertTrue(chat.composer.send.isEnabled())
        self.assertEqual(len(self.wire.sent("turn/start")), 1)
        self.assertEqual(len(self.wire.sent("turn/steer")), 1)

    def test_replaced_project_blocks_write_and_reconnect(self):
        chat = self.open()
        with patch("agy_composer.confirm", return_value=True):
            chat.composer.selectors["mode"].menu().actions()[1].trigger()
        self.folder.rename(self.root / "original")
        self.folder.mkdir()
        chat.populate("수정 요청")
        chat.composer.send.click()
        self.assertFalse(self.wire.sent("turn/start"))
        self.assertEqual(chat.composer.edit.toPlainText(), "수정 요청")
        self.project.reconnect()
        self.assertFalse(self.project.client.wire.sent("initialize"))
        self.assertIn("폴더가 바뀌었거나", self.project.info.text())

    def test_released_mouse_cannot_authorize_a_replacement_request(self):
        chat = self.start_edit()
        self.wire.received.emit({"id": "next", "method": "item/commandExecution/requestApproval",
                                 "params": {**self.ids, "itemId": "other", "cwd": str(self.folder), "command": "echo ok"}})
        allow = chat.permission.allow
        QTest.mousePress(allow, Qt.MouseButton.LeftButton)
        self.wire.received.emit({"method": "serverRequest/resolved", "params": {
            "threadId": chat.sid, "requestId": "once"}})
        QTest.mouseRelease(allow, Qt.MouseButton.LeftButton)
        self.assertEqual(list(chat.pending), ["next"])
        self.assertFalse(any(m.get("id") == "next" for m in self.wire.writes))
        QTest.mouseClick(allow, Qt.MouseButton.LeftButton)
        self.assertEqual(self.wire.writes[-1], {"id": "next", "result": {"decision": "accept"}})

    def test_compact_request_dismissal_and_draft_on_network_failure(self):
        self.tab.resize(455, 395)
        chat = self.start_edit()
        QTest.qWait(100)
        self.assertTrue(chat.permission.allow.isVisible())
        self.assertTrue(chat.stop.isVisible())
        self.assertFalse(chat.composer.isVisible())
        self.wire.received.emit({"method": "serverRequest/resolved", "params": {
            "threadId": chat.sid, "requestId": "once"}})
        self.assertFalse(chat.pending)
        self.assertFalse(chat.permission.isVisible())
        self.assertTrue(chat.composer.isVisible())
        chat.populate("미전송 초안")
        self.wire.failed.emit("연결 끊김")
        self.assertFalse(chat.ready)
        self.assertEqual(chat.composer.edit.toPlainText(), "미전송 초안")
        self.assertFalse(chat.composer.send.isEnabled())
        self.assertEqual(len(self.wire.sent("turn/start")), 1)
