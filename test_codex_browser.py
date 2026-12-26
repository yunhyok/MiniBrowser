"""Qt tab integration using stub panels, a temporary profile and local pages only."""
import sys
import unittest
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtTest import QTest

import mini_browser as mb
from test_antigravity_browser import BrowserFixture, FakePanel

CTRL = Qt.KeyboardModifier.ControlModifier
CTRL_SHIFT = CTRL | Qt.KeyboardModifier.ShiftModifier


class ChatGPTOriginTests(unittest.TestCase):
    def test_only_the_https_origin_without_credentials_is_reused(self):
        for address in ("https://chatgpt.com/", "https://CHATGPT.COM:443/c/123?q=1#message"):
            with self.subTest(address=address):
                self.assertTrue(mb.is_chatgpt_url(mb.QUrl(address)))
        for address in (
            "", "http://chatgpt.com", "https://chatgpt.com:8443", "https://chatgpt.com.",
            "https://chatgpt.com.example.org", "https://www.chatgpt.com", "https://ch\u0430tgpt.com",
            "https://chatgpt.com@example.org", "https://user:pass@chatgpt.com", "https://@chatgpt.com",
            "https://example.org/#https://chatgpt.com/", "view-source:https://chatgpt.com/",
            "file:///chatgpt.com", "data:text/plain,https://chatgpt.com", "codex://chatgpt.com",
        ):
            with self.subTest(address=address):
                self.assertFalse(mb.is_chatgpt_url(mb.QUrl(address)))


class ServiceOriginTests(unittest.TestCase):
    def test_a_tab_is_named_after_a_service_only_on_that_service_s_own_https_host(self):
        for address, name in (("https://claude.ai/", "Claude"), ("https://CLAUDE.AI:443/chat/1?q=1#top", "Claude"),
                              ("https://chatgpt.com/c/1", "ChatGPT")):
            with self.subTest(address=address):
                self.assertEqual(mb.web_service(mb.QUrl(address)), name)
                self.assertEqual(mb.is_claude_url(mb.QUrl(address)), name == "Claude")
        for address in (
            "", "http://claude.ai", "https://claude.ai:8443", "https://claude.ai.", "https://claude.ai.example.org",
            "https://www.claude.ai", "https://cl\u0430ude.ai", "https://claude.ai@example.org",
            "https://user:pass@claude.ai", "https://example.org/#https://claude.ai/", "view-source:https://claude.ai/",
            "file:///claude.ai", "data:text/plain,https://claude.ai",
        ):
            with self.subTest(address=address):
                self.assertEqual(mb.web_service(mb.QUrl(address)), "")
                self.assertFalse(mb.is_claude_url(mb.QUrl(address)))

    def test_tab_name_puts_the_service_first_and_keeps_what_else_the_page_title_says(self):
        for title, expected in (
            ("", "Claude"), ("Claude", "Claude"), (" claude ", "Claude"), ("휴가 일정 - Claude", "Claude · 휴가 일정"),
            ("휴가 일정 | Claude", "Claude · 휴가 일정"), ("A - B - Claude", "Claude · A - B"),
            ("Claude Code 설정", "Claude · Claude Code 설정"), ("New chat", "Claude · New chat"),
        ):
            with self.subTest(title=title):
                self.assertEqual(mb.service_tab_title("Claude", title), expected)
        self.assertEqual(mb.service_tab_title("ChatGPT", "ChatGPT"), "ChatGPT")
        self.assertEqual(mb.service_tab_title("ChatGPT", "A & B"), "ChatGPT · A & B")


class FakeCodex(FakePanel):
    pass


class CodexBrowserTests(BrowserFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(sys.modules, codex_tab=SimpleNamespace(CodexTab=FakeCodex)))

    def test_chatgpt_opens_an_ordinary_page_and_reuses_the_latest_conversation(self):
        win = self.win
        self.assertIn(win.chatgpt_action, win.menuBar().actions()[0].menu().actions())
        self.assertIn("Ctrl+Shift+G", win.chatgpt_button.toolTip())
        self.assertEqual(win.chatgpt_button.text(), "ChatGPT")
        self.assertFalse(win.chatgpt_action.icon().isNull())
        self.enterContext(patch.object(self.web, "url", return_value=mb.QUrl("https://chatgpt.com.example.org/")))
        win.tab_title_changed(self.web, "ChatGPT")

        # Intercept every navigation before it reaches WebEngine. Only the local fixture loads.
        set_url = mb.BrowserView.setUrl
        requests = []

        def local_navigation(view, url):
            requests.append(url.toString())
            set_url(view, mb.QUrl(self.url))

        with patch.object(mb.BrowserView, "setUrl", local_navigation):
            QTest.mouseClick(win.chatgpt_button, Qt.MouseButton.LeftButton)
            first = win.current_browser()
            self.assertIsInstance(first, mb.BrowserView)
            self.assertIsNot(first, self.web)
            self.assertIs(first.page().profile(), win.profile)
            self.assertEqual(requests, ["https://chatgpt.com/"])
            self.assertIsNone(win.antigravity_tab)
            self.assertIsNone(win.codex_tab)
            self.enterContext(patch.object(first, "url", return_value=mb.QUrl("https://chatgpt.com/c/first")))
            other = win.create_tab(load_default=False)
            self.enterContext(patch.object(other, "url", return_value=mb.QUrl("https://chatgpt.com/c/latest")))
            panel = win.open_codex()
            QTest.keyClick(panel.editor, Qt.Key.Key_G, CTRL_SHIFT)
            self.assertIs(win.current_browser(), other)
            win.tabs.tabBar().moveTab(win.tabs.indexOf(first), 0)
            self.assertIs(win.open_chatgpt(), other)
            win.close_tab(win.tabs.indexOf(other))
            win.open_antigravity()
            win.chatgpt_action.trigger()
            self.assertIs(win.current_browser(), first)
            self.assertEqual(requests, ["https://chatgpt.com/"])
            panel.shutdown.assert_not_called()

    def test_claude_opens_its_own_web_page_and_reuses_the_latest_conversation(self):
        win = self.win
        menu = win.menuBar().actions()[0].menu().actions()
        self.assertEqual(menu.index(win.claude_action), menu.index(win.chatgpt_action) + 1)
        self.assertEqual(win.claude_button.toolTip(), "Open Claude (Ctrl+Shift+L)")
        self.assertEqual(win.claude_button.accessibleName(), "Open Claude")
        set_url = mb.BrowserView.setUrl
        requests = []

        def local_navigation(view, url):
            requests.append(url.toString())
            set_url(view, mb.QUrl(self.url))

        with patch.object(mb.BrowserView, "setUrl", local_navigation):
            QTest.mouseClick(win.claude_button, Qt.MouseButton.LeftButton)
            first = win.current_browser()
            self.assertIsNot(first, self.web)
            self.assertIs(first.page().profile(), win.profile)
            self.assertEqual(requests, ["https://claude.ai/"])
            self.assertIsNone(win.antigravity_tab)
            self.assertIsNone(win.codex_tab)
            self.enterContext(patch.object(first, "url", return_value=mb.QUrl("https://claude.ai/chat/first")))
            # ChatGPT and Claude each return to their own tab only.
            chat = win.open_chatgpt()
            self.assertIsNot(chat, first)
            self.enterContext(patch.object(chat, "url", return_value=mb.QUrl("https://chatgpt.com/c/1")))
            panel = win.open_codex()
            QTest.keyClick(panel.editor, Qt.Key.Key_L, CTRL_SHIFT)
            self.assertIs(win.current_browser(), first)
            win.chatgpt_action.trigger()
            self.assertIs(win.current_browser(), chat)
            win.claude_action.trigger()
            self.assertIs(win.current_browser(), first)
            self.assertEqual(requests, ["https://claude.ai/", "https://chatgpt.com/"])
            win.close_tab(win.tabs.indexOf(first))
            self.assertIsNot(win.open_claude(), chat)
            self.assertEqual(requests[2:], ["https://claude.ai/"])
            panel.shutdown.assert_not_called()

    def test_launchers_show_each_service_s_mark_and_its_tabs_show_the_mark_with_the_name(self):
        win = self.win
        names = ("ChatGPT", "Claude", "Codex", "Antigravity")
        buttons = (win.chatgpt_button, win.claude_button, win.codex_button, win.antigravity_button)
        self.assertEqual(win.launchers, list(buttons))
        self.assertEqual(len({win.service_icons[name].cacheKey() for name in names}), 4)
        for name, button in zip(names, buttons, strict=True):
            with self.subTest(name=name):
                mark = win.service_icons[name]
                # A missing picture would leave the button empty, because it shows no text.
                self.assertEqual(mark.availableSizes(), [QSize(96, 96)])
                self.assertEqual(button.objectName(), name + "Button")
                self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
                self.assertEqual(button.icon().cacheKey(), mark.cacheKey())
                self.assertEqual((button.text(), button.accessibleName()), (name, f"Open {name}"))
                self.assertIn(f"Open {name} (Ctrl+Shift+", button.toolTip())
        for panel, name in ((win.open_antigravity(), "Antigravity"), (win.open_codex(), "Codex")):
            index = win.tabs.indexOf(panel)
            self.assertEqual(win.tabs.tabText(index), name)
            self.assertEqual(win.tabs.tabIcon(index).cacheKey(), win.service_icons[name].cacheKey())
        web, index = self.web, win.tabs.indexOf(self.web)
        picture = QPixmap(8, 8)
        picture.fill(Qt.GlobalColor.red)
        favicon = QIcon(picture)
        for address, title, text, name in (
            ("https://claude.ai/chat/1", "휴가 일정 - Claude", "Claude · 휴가 일정", "Claude"),
            ("https://claude.ai/new", "Claude", "Claude", "Claude"),
            ("https://chatgpt.com/c/1", "A & B", "ChatGPT · A && B", "ChatGPT"),
            ("https://chatgpt.com/", "", "ChatGPT", "ChatGPT"),
            # While a page loads, the engine reports its address as the title.
            ("https://claude.ai/chat/1?q=1", "claude.ai/chat/1?q=1", "Claude", "Claude"),
            ("https://chatgpt.com/", "https://chatgpt.com/", "ChatGPT", "ChatGPT"),
            ("https://example.org/a", "example.org/a", "example.org/a", ""),
            # Another site may call its page anything. It gets neither the name in front nor the mark.
            ("https://claude.ai.example.org/", "Claude", "Claude", ""),
            ("https://example.org/", "휴가 일정 - Claude", "휴가 일정 - Claude", ""),
            ("https://example.org/", "", "New Tab", ""),
        ):
            with self.subTest(address=address, title=title), \
                    patch.object(web, "url", return_value=mb.QUrl(address)):
                win.tab_title_changed(web, title)
                win.tab_icon_changed(web, favicon)
                self.assertEqual(win.tabs.tabText(index), text)
                self.assertEqual(win.tabs.tabToolTip(index), title or text)
                expected = win.service_icons[name] if name else favicon
                self.assertEqual(win.tabs.tabIcon(index).cacheKey(), expected.cacheKey())
        # Moving on to another site in the same tab takes the name and the mark away again.
        with patch.object(web, "url", return_value=mb.QUrl("https://claude.ai/new")):
            win.tab_title_changed(web, "Claude")
            win.tab_icon_changed(web, favicon)
        left = mb.QUrl("https://example.org/")
        with patch.multiple(web, url=Mock(return_value=left), title=Mock(return_value="Example"),
                            icon=Mock(return_value=favicon)):
            win.tab_url_changed(web, left)
            self.assertEqual(win.tabs.tabText(index), "Example")
            self.assertEqual(win.tabs.tabIcon(index).cacheKey(), favicon.cacheKey())
        back = mb.QUrl("https://chatgpt.com/")
        with patch.multiple(web, url=Mock(return_value=back), title=Mock(return_value="Example"),
                            icon=Mock(return_value=favicon)):
            win.tab_url_changed(web, back)
            self.assertEqual(win.tabs.tabText(index), "ChatGPT · Example")
            self.assertEqual(win.tabs.tabIcon(index).cacheKey(), win.service_icons["ChatGPT"].cacheKey())

    def test_shortcuts_switch_between_two_independent_local_panels_and_last_web_page(self):
        win = self.win
        self.assertIn(win.codex_action, win.menuBar().actions()[0].menu().actions())
        self.assertIn("Ctrl+Shift+K", win.codex_button.toolTip())
        self.assertEqual(win.codex_button.text(), "Codex")
        self.assertFalse(win.codex_action.icon().isNull())
        last = win.create_tab("about:blank#last")
        win.focus_url_bar()
        QTest.keyClick(win.url_bar, Qt.Key.Key_K, CTRL_SHIFT)
        codex = win.codex_tab
        self.assertIsInstance(codex, FakeCodex)
        self.assertIs(win.focusWidget(), codex.editor)
        self.assertEqual(win.tabs.indexOf(codex), win.tabs.indexOf(last) + 1)
        self.assertEqual(win.codex_button.text(), "웹 탭으로")
        self.assertEqual(win.antigravity_button.text(), "Antigravity")
        codex.editor.setPlainText("codex draft")
        QTest.keyClick(codex.editor, Qt.Key.Key_A, CTRL_SHIFT)
        agent = win.antigravity_tab
        self.assertIs(win.focusWidget(), agent.editor)
        self.assertIsNot(agent, codex)
        self.assertEqual(win.codex_button.text(), "Codex")
        self.assertEqual(win.antigravity_button.text(), "웹 탭으로")
        agent.editor.setPlainText("agent draft")
        codex.titleChanged.emit("Codex · A & B")
        self.assertEqual(win.windowTitle(), f"Antigravity — {mb.APP_DISPLAY_NAME}")
        self.assertEqual(win.tabs.tabText(win.tabs.indexOf(codex)), "Codex · A && B")
        win.tabs.tabBar().moveTab(win.tabs.indexOf(codex), 0)
        win.codex_button.click()
        self.assertIs(win.open_codex(), codex)
        self.assertEqual(win.windowTitle(), f"Codex · A & B — {mb.APP_DISPLAY_NAME}")
        self.assertEqual(codex.editor.toPlainText(), "codex draft")
        self.assertEqual(agent.editor.toPlainText(), "agent draft")
        win.create_tab(self.url, switch=False)
        QTest.keyClick(codex.editor, Qt.Key.Key_K, CTRL_SHIFT)
        self.assertIs(win.current_browser(), last)
        self.assertEqual(win.tabs.count(), 5)
        self.assertEqual(win.codex_button.text(), "Codex")
        self.assertEqual(win.antigravity_button.text(), "Antigravity")
        agent.shutdown.assert_not_called()
        codex.shutdown.assert_not_called()

    def test_navigation_and_close_shortcuts_with_both_panels(self):
        win = self.win
        agent = win.open_antigravity()
        codex = win.open_codex()
        self.assertIsNone(win.current_browser())
        self.assertFalse(win.reload_action.isEnabled())
        self.assertFalse(win.bookmark_action.isEnabled())
        QTest.keyClick(codex.editor, Qt.Key.Key_L, CTRL)
        self.assertIs(win.focusWidget(), win.url_bar)
        QTest.keyClick(win.url_bar, Qt.Key.Key_Tab, CTRL_SHIFT)
        self.assertIs(win.focusWidget(), agent.editor)
        win.focus_url_bar()
        QTest.keyClick(win.url_bar, Qt.Key.Key_Tab, CTRL)
        self.assertIs(win.focusWidget(), codex.editor)
        self.assertEqual(win.tabs.count(), 3)
        win.focus_url_bar()
        win.url_bar.setText(self.url)
        win.close_tab(win.tabs.indexOf(self.web))
        self.assertEqual(win.url_bar.text(), self.url)
        self.assertEqual(win.codex_button.text(), "새 웹 탭")
        QTest.keyClick(win.url_bar, Qt.Key.Key_Return)
        web = win.current_browser()
        self.assertEqual(web.url().toString(), self.url)
        win.open_codex()
        codex.can_close.return_value = False
        QTest.keyClick(codex.editor, Qt.Key.Key_W, CTRL)
        self.assertIs(win.tabs.currentWidget(), codex)
        codex.shutdown.assert_not_called()
        codex.can_close.return_value = True
        QTest.keyClick(codex.editor, Qt.Key.Key_W, CTRL)
        self.assertIs(win.current_browser(), web)
        self.assertIsNone(win.codex_tab)
        self.assertIs(win.antigravity_tab, agent)
        codex.shutdown.assert_called_once()
        replacement = win.open_codex()
        self.assertIsNot(replacement, codex)
        win.close_tab(win.tabs.indexOf(web))
        win.close_tab(win.tabs.indexOf(replacement))
        self.assertIs(win.tabs.currentWidget(), agent)
        self.assertEqual(win.tabs.count(), 1)
        self.assertEqual(win.antigravity_button.text(), "새 웹 탭")
        agent.shutdown.assert_not_called()

    def test_window_veto_preserves_both_panels_until_all_accept(self):
        win = self.win
        agent, codex = win.open_antigravity(), win.open_codex()
        for veto in (codex, agent):
            veto.can_close.return_value = False
            self.assertFalse(win.close())
            self.assertIs(win.antigravity_tab, agent)
            self.assertIs(win.codex_tab, codex)
            self.assertIs(win.tabs.currentWidget(), codex)
            self.assertEqual(win.tabs.count(), 3)
            agent.shutdown.assert_not_called()
            codex.shutdown.assert_not_called()
            veto.can_close.return_value = True
        self.assertTrue(win.close())
        win.shutdown_profile()
        agent.shutdown.assert_called_once()
        codex.shutdown.assert_called_once()

    def test_external_launch_and_missing_codex_leave_web_and_other_panel_alone(self):
        win = self.win
        for scheme in ("codex://open", "antigravity://open"):
            with self.assertRaises(ValueError):
                mb.get_initial_url(["MiniBrowser.exe", "--open-url", scheme])
        win.open_requested_url(self.url)
        self.web.page().createWindow(mb.QWebEnginePage.WebWindowType.WebBrowserTab)
        self.assertIsInstance(win.current_browser(), mb.BrowserView)
        self.assertEqual(win.agent_panels(), ())
        agent = win.open_antigravity()
        with patch.dict(sys.modules, codex_tab=None), patch.object(mb.QMessageBox, "warning") as warning:
            win.codex_action.trigger()
            warning.assert_called_once()
        self.assertIs(win.tabs.currentWidget(), agent)
        self.assertIsNone(win.codex_tab)
        self.assertEqual(win.tabs.count(), 4)
        agent.shutdown.assert_not_called()

    def test_compact_toolbar_keeps_navigation_and_four_launchers_reachable(self):
        win = self.win
        win.active_downloads = [Mock(), Mock()]
        self.addCleanup(win.active_downloads.clear)
        win.refresh_download_button()
        agent, codex = win.open_antigravity(), win.open_codex()
        for _ in range(5):
            win.create_tab(load_default=False, switch=False)
        widgets = (win.url_bar, win.chatgpt_button, win.claude_button, win.codex_button, win.antigravity_button)
        # Windows clamps top-level windows to the logical monitor size at high DPI.
        available = win.screen().availableGeometry()
        for requested in (320, 359, 360, 409, 410, 449, 450, 499, 500, 540, 599, 600, 640, 1150, 320):
            width = min(requested, available.width() - 32)
            with self.subTest(width=width):
                win.resize(width, min(450, available.height() - 48))
                self.app.processEvents()
                self.assertEqual(win.width(), width)
                original = [w.geometry() for w in widgets]
                for page in (self.web, agent, codex):
                    win.tabs.setCurrentWidget(page)
                    self.app.processEvents()
                    self.assertEqual(original, [w.geometry() for w in widgets])
                    self.assertGreaterEqual(win.url_bar.width(), 64)
                    for widget in widgets:
                        self.assertTrue(widget.isVisible())
                        self.assertTrue(win.navbar.rect().contains(widget.geometry()))
                    for left, right in pairwise(original):
                        self.assertLess(left.right(), right.left())
                    plus = win.new_tab_button
                    self.assertTrue(plus.isVisible())
                    self.assertTrue(win.rect().contains(plus.mapTo(win, plus.rect().bottomRight())))
        self.assertTrue(win.home_action.isVisible())
        self.assertTrue(win.downloads_action.isVisible())
        self.assertIn(win.home_action, win.menuBar().actions()[-1].menu().actions())
        self.assertIn(win.downloads_action, win.menuBar().actions()[1].menu().actions())
