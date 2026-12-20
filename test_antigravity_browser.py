"""Exercise the native tab in a real browser without a CLI, network or user profile."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, pyqtSignal
from PyQt6.QtTest import QTest

import mini_browser as mb


class FakePanel(mb.QWidget):
    titleChanged = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.editor = mb.QTextEdit(self)
        self.editor.setAcceptRichText(False)
        self.editor.setTabChangesFocus(True)
        self.setFocusProxy(self.editor)
        self.can_close = Mock(return_value=True)
        self.shutdown = Mock()


class AntigravityBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = mb.QApplication.instance() or mb.QApplication(["MiniBrowser test"])
        cls.addClassCleanup(cls.app.setStyleSheet, cls.app.styleSheet())
        cls.app.setStyleSheet(mb.APP_STYLESHEET)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        local = root / "Antigravity.html"
        local.write_text("<title>Local bookmark</title>", encoding="utf-8")
        self.url = mb.QUrl.fromLocalFile(str(local)).toString()
        settings = {
            "home_page": "about:blank",
            "download_dir": str(root),
            "bookmarks": [{"title": "Antigravity", "url": self.url}],
        }
        self.enterContext(patch.dict(sys.modules, antigravity_tab=SimpleNamespace(AntigravityTab=FakePanel)))
        self.enterContext(patch.multiple(
            mb, PROFILE_DIR=str(root / "profile"), CACHE_DIR=str(root / "cache"),
            load_settings=lambda: settings, save_settings=Mock(),
        ))
        self.win = mb.MiniBrowser()
        self.addCleanup(self.cleanup_window)
        self.win.resize(640, 480)
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(50)
        self.web = self.win.current_browser()

    def cleanup_window(self):
        if self.win.antigravity_tab is not None:
            self.win.antigravity_tab.can_close.return_value = True
        self.win.close()
        self.win.shutdown_profile()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        sip.delete(self.win)
        self.app.processEvents()

    def test_button_menu_shortcut_and_moving_tabs_share_one_panel(self):
        win = self.win
        self.assertIsNone(win.antigravity_tab)
        self.assertIn(win.antigravity_action, win.menuBar().actions()[0].menu().actions())
        self.assertIn("Ctrl+Shift+A", win.antigravity_button.toolTip())
        self.assertEqual(win.antigravity_button.text(), "Antigravity")
        win.resize(540, 420)
        self.app.processEvents()
        self.assertTrue(win.antigravity_button.isVisible())
        self.assertTrue(win.navbar.rect().contains(win.antigravity_button.geometry()))
        QTest.mouseClick(win.antigravity_button, Qt.MouseButton.LeftButton)
        panel = win.antigravity_tab
        self.assertIsInstance(panel, FakePanel)
        self.assertIs(win.tabs.currentWidget(), panel)
        self.assertIsNone(win.current_browser())
        self.assertTrue(win.navbar.isHidden())
        self.assertFalse(win.tabs.tabIcon(1).isNull())
        self.assertTrue(win.new_tab_button.isVisible())
        self.assertEqual(win.windowTitle(), f"Antigravity — {mb.APP_DISPLAY_NAME}")
        panel.editor.setText("draft")
        win.tabs.tabBar().moveTab(1, 0)
        panel.titleChanged.emit("Antigravity · A & B")
        self.assertEqual(win.tabs.tabText(0), "Antigravity · A && B")
        self.assertEqual(win.tabs.tabToolTip(0), "Antigravity · A & B")
        bar = win.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(1).center())
        self.assertIs(win.current_browser(), self.web)
        self.assertTrue(win.navbar.isVisible())
        title = win.windowTitle()
        panel.titleChanged.emit("Antigravity · 프로젝트")
        self.assertEqual(win.windowTitle(), title)
        QTest.keyClick(win.url_bar, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(win.tabs.currentWidget(), panel)
        self.assertEqual(win.windowTitle(), f"Antigravity · 프로젝트 — {mb.APP_DISPLAY_NAME}")
        win.antigravity_action.trigger()
        self.assertIs(win.focusWidget(), panel.editor)
        self.assertEqual(panel.editor.toPlainText(), "draft")
        self.assertEqual(win.tabs.count(), 2)
        QTest.keyClick(panel.editor, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        self.assertIs(win.current_browser(), self.web)
        QTest.keyClick(win.url_bar, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
        self.assertIs(win.tabs.currentWidget(), panel)

    def test_missing_native_component_keeps_browser_usable(self):
        win = self.win
        with patch.dict(sys.modules, antigravity_tab=None), patch.object(mb.QMessageBox, "warning") as warning:
            win.antigravity_action.trigger()
            warning.assert_called_once()
        self.assertIs(win.current_browser(), self.web)
        self.assertIsNone(win.antigravity_tab)
        self.assertEqual(win.tabs.count(), 1)
        win.antigravity_action.trigger()
        self.assertIsInstance(win.antigravity_tab, FakePanel)

    def test_web_commands_and_background_events_leave_panel_untouched(self):
        win = self.win
        win.tab_load_started(self.web)
        panel = win.open_antigravity()
        for action in (win.back_action, win.forward_action, win.reload_action, win.stop_action,
                       win.bookmark_action, win.page_source_action, win.set_current_home_action):
            self.assertFalse(action.isEnabled(), action.text())
        win.reload_or_stop()
        win.show_page_source()
        win.toggle_current_bookmark()
        win.set_current_page_as_home()
        win.tab_load_progress(self.web, 50)
        win.tab_title_changed(self.web, "Background page")
        win.tab_url_changed(self.web, mb.QUrl(self.url))
        win.handle_link_hovered(self.url)
        self.assertFalse(win.status_bar.currentMessage())
        self.assertEqual(win.url_bar.text(), "")
        self.assertTrue(win.progress_bar.isHidden())
        self.assertEqual(win.windowTitle(), f"Antigravity — {mb.APP_DISPLAY_NAME}")
        self.assertEqual(win.source_windows, [])
        mb.save_settings.assert_not_called()
        download = Mock()
        url = mb.QUrl("about:blank#file")
        win.open_download_url(url, download)
        download.download.assert_called_once_with(url)
        with patch.object(win.download_menu, "popup") as popup:
            win.downloads_action.trigger()
            popup.assert_called_once()
        win.tabs.setCurrentWidget(self.web)
        self.assertTrue(win.progress_bar.isVisible())
        self.assertTrue(win.page_source_action.isEnabled())
        self.assertEqual(win.url_bar.text(), self.web.url().toString())
        win.tab_load_finished(self.web, True)
        self.assertTrue(win.progress_bar.isHidden())
        panel.shutdown.assert_not_called()

    def test_bookmarks_external_links_and_popups_target_web_tabs(self):
        win = self.win
        bookmark = win.bookmarks_bar.findChild(mb.BookmarkButton)
        with self.assertRaises(ValueError):
            mb.get_initial_url(["MiniBrowser.exe", "--open-url", "antigravity://open"])
        win.open_requested_url(self.url)
        self.assertIsNone(win.antigravity_tab)
        panel = win.open_antigravity()
        QTest.mouseClick(bookmark, Qt.MouseButton.MiddleButton)
        self.assertIs(win.tabs.currentWidget(), panel)
        self.assertIsInstance(win.tabs.widget(3), mb.BrowserView)
        page = self.web.page().createWindow(mb.QWebEnginePage.WebWindowType.WebBrowserBackgroundTab)
        self.assertIs(win.tabs.currentWidget(), panel)
        self.assertIs(win.tabs.widget(4).page(), page)
        menu_entry = next(a for a in win.bookmarks_menu.actions() if a.text() == "Antigravity")
        for navigate in (bookmark.click, menu_entry.trigger, win.home_action.trigger,
                         win.new_tab_button.click, lambda: win.open_requested_url(self.url)):
            win.open_antigravity()
            count = win.tabs.count()
            navigate()
            self.assertEqual(win.tabs.count(), count + 1)
            self.assertIsInstance(win.current_browser(), mb.BrowserView)
            self.assertIs(win.antigravity_tab, panel)
        panel.shutdown.assert_not_called()

    def test_shortcuts_and_closing_last_tab(self):
        win = self.win
        panel = win.open_antigravity()
        win.close_tab(0)
        self.assertIs(win.tabs.currentWidget(), panel)
        QTest.keyClick(panel.editor, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
        self.assertIsInstance(win.current_browser(), mb.BrowserView)
        self.assertIs(win.focusWidget(), win.url_bar)
        self.assertEqual(win.url_bar.text(), "")
        QTest.keyClick(win.url_bar, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(win.tabs.count(), 1)
        panel.can_close.return_value = False
        QTest.keyClick(panel.editor, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        panel.can_close.assert_called_once()
        panel.shutdown.assert_not_called()
        self.assertIs(win.tabs.currentWidget(), panel)
        panel.can_close.return_value = True
        bar = win.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.MiddleButton, pos=bar.tabRect(0).center())
        self.assertIsNone(win.antigravity_tab)
        self.assertIsInstance(win.current_browser(), mb.BrowserView)
        self.assertEqual(win.tabs.count(), 1)
        panel.shutdown.assert_called_once()
        self.assertIsNot(win.open_antigravity(), panel)

    def test_window_close_honors_background_veto_and_shuts_down_once(self):
        win = self.win
        panel = win.open_antigravity()
        win.tabs.setCurrentWidget(self.web)
        panel.can_close.return_value = False
        win.tabs.tabCloseRequested.emit(1)
        self.assertFalse(win.close())
        self.assertTrue(win.isVisible())
        panel.shutdown.assert_not_called()
        self.assertIs(win.antigravity_tab, panel)
        panel.can_close.return_value = True
        self.assertTrue(win.close())
        win.shutdown_profile()
        panel.shutdown.assert_called_once()

    def test_application_quit_also_cleans_up_if_window_close_was_skipped(self):
        panel = self.win.open_antigravity()
        self.win.shutdown_profile()
        panel.shutdown.assert_called_once()
        self.assertIsNone(self.win.antigravity_tab)
