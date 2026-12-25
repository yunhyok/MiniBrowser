"""Real Qt widgets with a deterministic ACP peer and throwaway local projects."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import (
    QCoreApplication,
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    Qt,
    QUrl,
)
from PyQt6.QtGui import QEnterEvent, QImage, QInputMethodEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu

from agy_composer import attachment
from antigravity_tab import AntigravityTab
from test_agy_client import CAPS, CONFIG, make_client


class TabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Antigravity tab test"])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.proj = self.root / "시계 & test"
        self.proj.mkdir()
        self.file = self.proj / "시험.txt"
        self.file.write_bytes("변경 전".encode("cp949"))
        self.state = self.root / "local" / "projects.json"
        self.trust = self.enterContext(patch("antigravity_tab.confirm", return_value=True))
        self.tab = AntigravityTab(state_path=self.state, client_factory=make_client)
        self.tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.tab.resize(1180, 700)
        self.tab.show()
        self.app.processEvents()
        self.addCleanup(self.cleanup_tab)

    def cleanup_tab(self):
        self.tab.shutdown()
        self.tab.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        sip.delete(self.tab)
        self.app.processEvents()

    def open(self, root=None, sid="first", history=None):
        self.tab.open_project(str(root or self.proj))
        self.workspace = p = self.tab.current()
        self.wire = w = p.client.wire
        w.reply("initialize", CAPS)
        w.reply("session/list", history or {"sessions": []})
        w.update(sid, "available_commands_update", availableCommands=[{"name": "help"}])
        w.reply("session/new", {"sessionId": sid, "configOptions": CONFIG})
        self.app.processEvents()
        return p.current()

    def send(self, chat, text="한글로 설명해 주세요."):
        chat.composer.edit.setPlainText(text)
        QTest.keyClick(chat.composer.edit, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertTrue(chat.turns)
        self.assertFalse(chat.composer.edit.toPlainText())

    def test_starts_only_on_explicit_project_choice(self):
        self.assertEqual(self.tab.projects, [])
        self.assertFalse(self.state.exists())
        self.trust.return_value = False
        self.tab.open_project(self.proj)
        self.assertFalse(self.state.exists())
        self.trust.return_value = True
        self.open()
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), [str(self.proj)])
        self.tab.open_project(self.proj)
        self.assertEqual(len(self.tab.projects), 1)
        self.assertEqual(self.trust.call_count, 2)
        self.tab.close_project()
        self.assertEqual(self.wire.closed, 1)
        self.assertIsNone(self.tab.current())
        self.tab._forget(str(self.proj))
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), [])
        self.assertTrue(self.file.is_file())

    def test_general_chat_uses_its_own_folder_and_preserves_drafts_across_switches(self):
        self.assertFalse(self.tab.chat_dir.exists())
        with patch("antigravity_tab.QFileDialog.getExistingDirectory") as picker:
            self.tab.start_btn.click()
            picker.assert_not_called()
        self.trust.assert_not_called()
        p = self.tab.current()
        wire = p.client.wire
        self.assertTrue(p.general)
        self.assertEqual(Path(wire.root), self.state.parent / "antigravity-chat")
        self.assertTrue(Path(wire.root).is_dir())
        self.assertFalse(self.state.exists())
        wire.reply("initialize", CAPS)
        for method in ("session/list", "session/new"):
            self.assertEqual(wire.sent(method)[0]["params"]["cwd"], wire.root)
        wire.reply("session/list", {"sessions": [{"sessionId": "other", "title": "프로젝트", "cwd": str(self.proj)}]})
        wire.reply("session/new", {"sessionId": "general", "configOptions": CONFIG})
        self.app.processEvents()
        chat = p.current()
        self.assertFalse(p.history)
        self.assertFalse(p.right)
        self.assertIn("일반 대화", self.tab.folders.text())
        self.assertNotIn("프로젝트", chat.intro_note.text())
        self.tab.resize(320, 392)
        self.app.processEvents()
        self.assertLess(self.tab.more.geometry().right(), 320)
        self.assertTrue(chat.composer.send.isVisible())
        self.assertEqual(chat.body.currentWidget().horizontalScrollBar().maximum(), 0)
        self.send(chat, "테스트 질문")
        wire.update("general", "agent_message_chunk", content={"type": "text", "text": "테스트 답변"})
        wire.reply("session/prompt", {"stopReason": "end_turn"})
        self.assertIn("테스트 답변", chat.thread.export_text())
        self.assertEqual(self.tab.sessions.by_id, {"general": wire.root})
        chat.populate("일반 초안")
        project_chat = self.open()
        project_chat.populate("프로젝트 초안")
        menu = QMenu(self.tab)
        self.tab._project_menu(menu)
        next(a for a in menu.actions() if "프로젝트 없이" in a.text()).trigger()
        self.assertIs(self.tab.current(), p)
        self.assertIs(p.current(), chat)
        self.assertEqual(chat.composer.edit.toPlainText(), "일반 초안")
        self.assertEqual(project_chat.composer.edit.toPlainText(), "프로젝트 초안")
        self.assertEqual(self.tab.recent, [str(self.proj)])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), [str(self.proj)])
        self.tab.new_chat()
        self.assertEqual(len(wire.sent("session/new")), 2)
        self.assertEqual(len(self.tab.projects), 2)

    def test_general_chat_shortcut_history_and_replaced_directory(self):
        self.tab.new_chat()
        p = self.tab.current()
        wire = p.client.wire
        self.tab.sessions.remember(wire.root, "old")
        wire.reply("initialize", CAPS)
        wire.reply("session/list", {"sessions": [{"sessionId": "old", "title": "이전 대화", "cwd": wire.root}]})
        wire.reply("session/new", {"sessionId": "new"})
        p._choose(p.list.item(1))
        self.assertEqual(wire.sent("session/load")[-1]["params"], {
            "sessionId": "old", "cwd": wire.root, "mcpServers": []})
        wire.reply("session/load", {})
        self.tab.chat_dir.rename(self.state.parent / "previous")
        self.tab.chat_dir.mkdir()
        chat = p.current()
        chat.populate("보내면 안 되는 초안")
        chat.composer.send.click()
        self.assertFalse(wire.sent("session/prompt"))
        self.assertIn("초안", chat.composer.edit.toPlainText())

    def test_general_chat_never_falls_back_to_another_directory(self):
        folder = self.tab.chat_dir
        folder.parent.mkdir()
        folder.write_text("existing", encoding="utf8")
        with patch("antigravity_tab.QMessageBox.warning") as warning:
            self.tab.start_btn.click()
        warning.assert_called_once()
        self.assertFalse(self.tab.projects)
        self.assertEqual(folder.read_text(encoding="utf8"), "existing")
        folder.unlink()
        folder.mkdir()
        (folder / "existing.txt").touch()
        self.trust.return_value = False
        self.tab.start_btn.click()
        self.trust.assert_called_once()
        self.assertFalse(self.tab.projects)

    def test_history_is_filtered_and_replay_precedes_load_reply(self):
        self.open(history={"sessions": [
            {"sessionId": "remote", "cwd": str(self.root), "title": "other"},
            {"sessionId": "one", "cwd": str(self.proj), "title": "첫 번째 기록"},
            {"sessionId": "hidden", "title": "no workspace"}], "nextCursor": "older"})
        p = self.workspace
        self.assertEqual(set(p.history), {"one"})
        p.older.click()
        self.assertEqual(self.wire.sent("session/list")[-1]["params"]["cursor"], "older")
        self.wire.reply("session/list", {"sessions": [
            {"sessionId": "two", "cwd": str(self.proj), "title": "두 번째 제목"}]})
        self.assertEqual(p.list.count(), 1)
        p.archive.click()
        self.assertEqual(p.list.count(), 3)
        p.search.setText("두 번째")
        with patch("agy_workspace.confirm", return_value=False):
            QTest.keyClick(p.search, Qt.Key.Key_Return)
        self.assertEqual(self.wire.sent("session/load"), [])
        with patch("agy_workspace.confirm", return_value=True):
            QTest.keyClick(p.search, Qt.Key.Key_Return)
        chat = p.current()
        self.assertEqual(chat.sid, "two")
        self.assertTrue(chat.loading)
        self.wire.update("two", "user_message_chunk", content={"type": "text", "text": "테스트 요청"})
        self.wire.update("two", "agent_message_chunk", content={"type": "text", "text": "국문"})
        self.wire.update("two", "agent_message_chunk", content={"type": "text", "text": " 답변"})
        self.wire.reply("session/load", {"configOptions": CONFIG})
        self.assertIn("테스트 요청", chat.thread.export_text())
        self.assertIn("국문 답변", chat.thread.export_text())
        p.fork()
        self.wire.reply("session/fork", {"sessionId": "three", "configOptions": CONFIG})
        self.assertEqual(p.current().sid, "three")
        self.assertTrue(p.current().has_turn)
        p.close_chat()
        self.assertEqual(self.wire.sent("session/close")[-1]["params"]["sessionId"], "three")
        self.assertIs(p.current(), chat)

    def test_attachments_snapshot_and_keyboard(self):
        chat = self.open()
        comp = chat.composer
        self.assertEqual(comp.commands, [{"name": "help"}])
        comp.edit.setPlainText("가")
        comp.edit.inputMethodEvent(QInputMethodEvent("나", []))
        QTest.keyClick(comp.edit, Qt.Key.Key_Return)
        self.assertFalse(self.wire.sent("session/prompt"))
        comp.edit.inputMethodEvent(QInputMethodEvent("", []))
        QTest.keyClick(comp.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.assertIn("\n", comp.edit.toPlainText())
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.file))])
        comp.edit.insertFromMimeData(mime)
        self.file.write_text("다른 내용", encoding="utf-8")
        pic = QImage(32, 32, QImage.Format.Format_RGB32)
        pic.fill(Qt.GlobalColor.red)
        comp.add_image(pic)
        self.assertEqual(len(comp.files), 2)
        self.send(chat)
        payload = self.wire.sent("session/prompt")[-1]["params"]["prompt"]
        self.assertEqual([b["type"] for b in payload], ["text", "resource", "image"])
        self.assertEqual(payload[1]["resource"]["text"], "변경 전")
        self.assertEqual(payload[2]["mimeType"], "image/png")
        self.assertFalse(comp.files)
        self.assertIn(self.file.name, chat.thread.export_text())
        self.assertNotIn("변경 전", chat.thread.export_text())

    def test_rejected_attachment_and_failed_write_do_not_discard_draft(self):
        chat = self.open()
        self.file.write_bytes(b"\0bin")
        with self.assertRaises(ValueError):
            attachment(self.file)
        chat.composer.add_files([str(self.file)])
        self.assertFalse(chat.alert.isHidden())
        self.wire.blocked = True
        chat.populate("다시 전송할 초안")
        chat.composer.send.click()
        self.assertIn("초안", chat.composer.edit.toPlainText())
        self.assertEqual(chat.turns, 0)
        self.assertNotIn("초안", self.tab.state_path.read_text(encoding="utf-8"))

    def test_two_live_sessions_permission_review_and_steering(self):
        a = self.open()
        self.send(a)
        self.workspace.new_btn.click()
        self.wire.reply("session/new", {"sessionId": "b", "configOptions": CONFIG})
        b = self.workspace.current()
        self.send(b, "별도 작업")
        self.wire.ask("first", 770)
        self.wire.ask("first", "another")
        self.assertIs(self.workspace.current(), b)
        self.assertIn("승인 2", self.tab.last_title)
        menu = QMenu(self.tab)
        self.tab._jobs_menu(menu)
        menu.actions()[0].trigger()
        self.assertIs(self.workspace.current(), a)
        self.assertFalse(a.permission.isHidden())
        self.assertTrue(b.composer.enabled)
        self.assertFalse(a.composer.enabled)
        a.permission.allow.click()
        self.assertEqual(self.wire.answers(770)[0]["optionId"], "yes")
        a.permission.deny.click()
        self.assertEqual(self.wire.answers("another")[0]["optionId"], "no")
        self.assertTrue(a.composer.enabled)
        self.send(a, "추가 설명")
        self.assertEqual(a.turns, 2)
        self.wire.reply("session/prompt", {"stopReason": "end_turn"})
        self.assertEqual(a.turns, 1)
        self.wire.ask("first", 775)
        a.composer.stop.click()
        self.assertTrue(a.cancelling)
        self.assertEqual(self.wire.answers(775), [{"outcome": "cancelled"}])
        self.assertEqual(self.wire.sent("session/cancel")[-1]["params"]["sessionId"], "first")
        self.wire.reply("session/prompt", {"stopReason": "cancelled"}, 0)
        self.assertFalse(a.cancelling)
        self.assertEqual(b.turns, 1)
        self.wire.reply("session/prompt", {"stopReason": "end_turn"}, 1)
        self.assertTrue(b.new_updates)
        menu.clear()
        self.tab._jobs_menu(menu)
        menu.actions()[0].trigger()
        self.assertIs(self.workspace.current(), b)
        self.assertFalse(b.new_updates)

    def test_local_identifiers_in_two_projects_cannot_cross(self):
        first = self.open()
        first_wire = self.wire
        self.send(first)
        other = self.root / "other"
        other.mkdir()
        second = self.open(other)
        self.send(second)
        first_wire.ask("first", 8)
        self.wire.ask("first", 8)
        first.permission.deny.click()
        self.assertEqual(first_wire.answers(8)[0]["optionId"], "no")
        self.assertFalse(self.wire.answers(8))
        with patch("agy_workspace.confirm", return_value=False):
            self.assertFalse(self.tab.can_close())
            self.tab.close_project()
            self.assertEqual(len(self.tab.projects), 2)
        self.tab.shutdown()
        self.tab.shutdown()
        for wire in (self.wire, first_wire):
            self.assertEqual(wire.closed, 1)
            self.assertEqual(len(wire.sent("session/cancel")), 1)
        self.assertEqual(self.wire.answers(8)[0]["outcome"], "cancelled")

    def test_reconnect_preserves_draft_without_resending(self):
        chat = self.open()
        chat.add_file(self.file)
        chat.populate("전송하지 마세요.")
        self.wire.failed.emit("연결 오류")
        self.assertFalse(chat.ready)
        self.assertFalse(chat.retry.isHidden())
        chat.retry.click()
        self.assertEqual(self.wire.closed, 1)
        wire = self.workspace.client.wire
        wire.reply("initialize", CAPS)
        wire.reply("session/load", {"configOptions": CONFIG})
        current = self.workspace.current()
        self.assertEqual(current.composer.edit.toPlainText(), "전송하지 마세요.")
        self.assertEqual(len(current.composer.files), 1)
        self.assertFalse(wire.sent("session/prompt"))
        with patch("agy_workspace.confirm", return_value=False):
            self.assertFalse(self.tab.can_close())
            self.workspace.close_chat()
            self.assertIs(current, self.workspace.current())

    def test_ambiguous_history_cannot_follow_another_project(self):
        chat = self.open(sid="owned")
        self.send(chat, "비공개 초안")
        self.wire.reply("session/prompt", {"stopReason": "end_turn"})
        self.tab.close_project()
        state = self.tab.sessions.file.read_text(encoding="utf-8")
        self.assertNotIn("비공개", state)
        self.assertEqual(json.loads(state), {"owned": str(self.proj)})
        other = self.root / "second"
        other.mkdir()
        self.open(other, sid="new", history={"sessions": [
            {"sessionId": "owned", "title": "생성한 대화", "cwd": str(other)}]})
        self.assertTrue(self.workspace.archive.isHidden())
        self.assertEqual(self.workspace.list.count(), 1)
        self.tab.close_project()
        self.open(self.proj, sid="new2", history={"sessions": [
            {"sessionId": "owned", "title": "이 폴더에서 연 대화", "cwd": str(self.proj)}]})
        self.assertEqual(self.workspace.list.count(), 2)
        self.workspace._choose(self.workspace.list.item(1))
        self.assertEqual(self.wire.sent("session/load")[0]["params"]["sessionId"], "owned")

    def test_current_mode_bubble_tracks_server_mode_and_disappears_on_leave(self):
        chat = self.open()
        button, bubble = chat.composer.selectors["mode"], chat.composer.mode_help
        bubble.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        for key, phrase in (("default", "Default"), ("plan", "Plan")):
            self.wire.update("first", "current_mode_update", currentModeId=key)
            pos = button.rect().center()
            enter = QEnterEvent(QPointF(pos), QPointF(pos), QPointF(button.mapToGlobal(pos)))
            self.app.sendEvent(button, enter)
            QTest.qWait(360)
            self.assertTrue(bubble.isVisible())
            self.assertIn(phrase, bubble.title.text())
            self.assertIn(phrase, button.accessibleDescription())
            self.assertEqual(bubble.focusPolicy(), Qt.FocusPolicy.NoFocus)
            self.app.sendEvent(button, QEvent(QEvent.Type.Leave))
            self.assertFalse(bubble.isVisible())
        self.assertFalse(self.wire.sent("session/set_config_option"))

    def test_menu_hover_explains_each_mode_without_changing_it(self):
        chat = self.open()
        button, bubble = chat.composer.selectors["mode"], chat.composer.mode_help
        menu = button.menu()
        for obj in (menu, bubble):
            obj.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        menu.popup(button.mapToGlobal(QPoint(0, -menu.sizeHint().height())))
        try:
            for action, original, phrase in zip(menu.actions(), ("Default", "Plan", "Accept edits"),
                                                 ("권한 설정", "계획", "승인 없이"), strict=True):
                pos = menu.actionGeometry(action).center()
                move = QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), QPointF(menu.mapToGlobal(pos)),
                                   Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
                self.app.sendEvent(menu, move)
                QTest.qWait(370)
                self.assertTrue(bubble.isVisible())
                self.assertIn(original, bubble.title.text())
                self.assertIn(phrase, bubble.text.text())
                self.assertIn(original, action.toolTip())
                self.assertEqual(chat.options["mode"][0], "default")
        finally:
            menu.hide()
        self.assertFalse(bubble.isVisible())
        self.assertFalse(self.wire.sent("session/set_config_option"))

    def test_mode_help_fits_edges_and_cancels_if_menu_is_replaced(self):
        chat = self.open()
        bubble = chat.composer.mode_help
        bubble.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        bubble.setFixedSize(328, 118)
        for bounds in (QRect(0, 0, 455, 440), QRect(-1280, 0, 1280, 720)):
            for origin in (bounds.topLeft(), bounds.bottomRight() - QPoint(92, 27)):
                rectangle = QRect(origin.x(), origin.y(), 90, 26)
                bubble._place(rectangle, bounds)
                self.assertTrue(bounds.contains(bubble.geometry()))
                self.assertFalse(rectangle.intersects(bubble.geometry()))
        bubble._schedule("default")
        self.wire.update("first", "config_option_update", configOptions=CONFIG)
        QTest.qWait(330)
        self.assertFalse(bubble.isVisible())
        self.assertFalse(bubble.delay.isActive())

    def test_mode_switch_requires_confirmation_and_server_ack(self):
        chat = self.open()
        menu = chat.composer.selectors["mode"].menu()
        with patch("agy_composer.confirm", return_value=False):
            menu.actions()[2].trigger()
        self.assertFalse(self.wire.sent("session/set_config_option"))
        chat.composer.selectors["mode"].menu().actions()[1].trigger()
        self.assertEqual(self.wire.sent("session/set_config_option")[-1]["params"],
                         {"sessionId": "first", "configId": "mode", "value": "plan"})
        chat.populate("전송 대기")
        chat.composer.send.click()
        self.assertFalse(self.wire.sent("session/prompt"))
        self.wire.reply("session/set_config_option", {
            "configOptions": [*CONFIG[:2], dict(CONFIG[2], currentValue="plan")]})
        self.assertEqual(chat.options["mode"][0], "plan")
        self.assertTrue(chat.composer.send.isEnabled())
        self.assertIn("계획", chat.state.full)

    def test_markdown_and_quotation_are_native_and_omit_private_thoughts(self):
        chat = self.open()
        self.send(chat)
        self.wire.update("first", "agent_thought_chunk", content={"type": "text", "text": "internal"})
        self.wire.update("first", "agent_message_chunk",
                         content={"type": "text", "text": "**설명**\n\n[web](https://example.org)\n\n"})
        self.wire.update("first", "agent_message_chunk", content={"type": "text", "text": "한글 인용"})
        message = chat.thread.last
        message.paint_text()
        self.assertFalse(message.body.openLinks())
        self.assertFalse(message.body.openExternalLinks())
        link = message.body.document().find("web").charFormat()
        self.assertEqual(link.foreground().color().name(), "#8fc1ff")
        self.assertEqual(link.anchorHref(), "https://example.org")
        self.assertIsNone(message.body.loadResource(2, QUrl.fromLocalFile(str(self.file))))
        self.assertNotIn("internal", chat.thread.export_text())
        message.body.selectAll()
        message.quote.click()
        self.assertIn("> 한글 인용", chat.composer.edit.toPlainText())
        self.assertEqual(len(self.wire.sent("session/prompt")), 1)

    def test_compact_approval_keeps_stop_and_review_controls_reachable(self):
        chat = self.open()
        self.tab.resize(455, 440)
        self.app.processEvents()
        self.send(chat)
        self.wire.ask("first", 1)
        self.app.processEvents()
        self.assertTrue(chat.permission.allow.isVisible())
        self.assertTrue(chat.composer.isHidden())
        self.assertTrue(chat.stop.isVisible())
        self.tab.toggle_right()
        self.assertTrue(chat.review.isVisible())
        self.assertTrue(chat.center.isHidden())
        self.tab.toggle_right()
        chat.stop.click()
        self.assertEqual(self.wire.answers(1), [{"outcome": "cancelled"}])
        self.assertTrue(chat.composer.isVisible())
        self.assertTrue(chat.permission.isHidden())

    def test_rejection_only_when_command_cannot_be_reviewed(self):
        chat = self.open()
        self.send(chat)
        self.wire.ask("first", 99, call={"rawInput": "x" * 260000})
        self.assertFalse(chat.permission.allow.isEnabled())
        chat.permission.deny.click()
        self.assertEqual(self.wire.answers(99), [{"outcome": "selected", "optionId": "no"}])
        self.wire.ask("first", 100, call={})
        self.assertFalse(chat.permission.allow.isEnabled())
        self.wire.reply("session/prompt", {"stopReason": "cancelled"})
        self.assertEqual(self.wire.answers(100), [{"outcome": "cancelled"}])
        self.assertFalse(chat.pending)
