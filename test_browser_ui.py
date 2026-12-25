"""Real Qt regression smoke; uses a temporary profile and loopback pages only."""
import os
import tempfile
import threading
import time
import unittest
import subprocess
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QSignalSpy, QTest

import mini_browser as mb


class PageHandler(BaseHTTPRequestHandler):
    restored_cookie = False
    last_headers = {}

    def do_GET(self):
        type(self).last_headers = {key.lower(): value for key, value in self.headers.items()}
        if self.path == "/auth-redirect":
            self.send_response(302)
            self.send_header("Location", "minibrowser-test://callback?code=sample%2Bcode&state=sample")
            self.end_headers()
            return
        if self.path == "/restore-cookie":
            type(self).restored_cookie = "restart-smoke=local-test" in self.headers.get("Cookie", "")
        self.send_response(200)
        download = self.path.split("?")[0].endswith(".zip")
        self.send_header("Content-Type", "application/zip" if download else "text/html")
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="archive.zip"')
        if self.path == "/slow.zip":
            self.send_header("Content-Length", str(64 * 65536))
        self.end_headers()
        try:
            if self.path == "/slow.zip":
                for _ in range(64):
                    self.wfile.write(b"x" * 65536)
                    self.wfile.flush()
                    time.sleep(0.05)
                return
            if "parallel.zip" in self.path:
                time.sleep(0.3)
                body = self.path.encode()
            else:
                body = b'new-download' if download else b'<title>Local test</title><a href="/two">Next page</a>'
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass  # Closing a tab can cancel its in-flight loopback request.

    def log_message(self, *args):
        pass


class BrowserSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = mb.QApplication.instance() or mb.QApplication(["MiniBrowser test"])
        cls.app.setStyleSheet(mb.APP_STYLESHEET)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def wait_for(self, predicate, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            QTest.qWait(20)
        self.fail("Timed out waiting for Qt state")

    def test_cookie_is_sent_after_a_full_process_restart(self):
        script = '''
import sys
from pathlib import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtNetwork import QNetworkCookie
import mini_browser as m
root, phase, url = sys.argv[1:]
m.PROFILE_DIR=str(Path(root)/'profile'); m.CACHE_DIR=str(Path(root)/'cache')
m.load_settings=lambda: {'home_page':url,'download_dir':str(Path(root)/'downloads')}
app=m.QApplication(['MiniBrowser persistence test']); window=m.MiniBrowser()
if phase == 'write':
    cookie=QNetworkCookie(b'restart-smoke',b'local-test'); cookie.setPath('/')
    window.profile.cookieStore().setCookie(cookie,m.QUrl(url))
QTimer.singleShot(1800,app.quit)
app.exec()
'''
        PageHandler.restored_cookie = False
        with tempfile.TemporaryDirectory() as folder:
            for phase in ("write", "read"):
                url = f"http://127.0.0.1:{self.server.server_port}/" + ("write-cookie" if phase == "write" else "restore-cookie")
                subprocess.run([sys.executable, "-c", script, folder, phase, url], check=True, timeout=20, cwd=Path(mb.__file__).parent)
            self.assertTrue(PageHandler.restored_cookie)

    def test_browsing_profile_popups_keyboard_and_layout(self):
        # Qt can finish profile writes after QObject deletion on Windows.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            home = f"http://127.0.0.1:{self.server.server_port}/one"
            settings = {"home_page": home, "download_dir": os.path.join(folder, "downloads")}
            with patch.object(mb, "PROFILE_DIR", os.path.join(folder, "profile")), patch.object(mb, "CACHE_DIR", os.path.join(folder, "cache")), patch.object(mb, "load_settings", return_value=settings):
                window = mb.MiniBrowser()
            try:
                window.resize(640, 480)
                window.show()
                view = window.current_browser()
                self.wait_for(lambda: view.url().toString() == home and view.title() == "Local test" and not view.property("is_loading"))
                self.assertNotIn("QtWebEngine/", PageHandler.last_headers.get("user-agent", ""))
                self.assertIn("Chrome/", PageHandler.last_headers.get("user-agent", ""))
                self.assertTrue(PageHandler.last_headers.get("accept-language"))
                self.assertIn("Google Chrome", PageHandler.last_headers.get("sec-ch-ua", ""))
                self.assertFalse(window.profile.isOffTheRecord())
                self.assertEqual(window.profile.httpCacheType(), mb.QWebEngineProfile.HttpCacheType.DiskHttpCache)
                self.assertFalse(window.back_action.isEnabled())
                self.assertFalse(window.forward_action.isEnabled())
                self.assertFalse(window.home_action.icon().isNull())
                self.assertEqual(window.new_tab_button.accessibleName(), "New tab")
                def assert_plus_after_last_tab():
                    self.app.processEvents()
                    bar = window.tabs.tabBar()
                    last_right = bar.mapTo(window, bar.tabRect(bar.count() - 1).topRight()).x()
                    plus_left = window.new_tab_button.mapTo(window, window.new_tab_button.rect().topLeft()).x()
                    self.assertGreaterEqual(plus_left, last_right)
                    self.assertLessEqual(plus_left - last_right, 8)

                assert_plus_after_last_tab()
                self.assertEqual(window.windowTitle(), f"Local test — {mb.APP_DISPLAY_NAME}")
                self.assertNotIn("Remote", [action.text() for action in window.menuBar().actions()])
                self.assertFalse(any("Remote Desktop" in action.text() for action in window.findChildren(mb.QAction)))
                self.assertFalse(any(action.shortcut() == mb.QKeySequence("Ctrl+Shift+R") for action in window.findChildren(mb.QAction)))
                self.assertGreaterEqual(window.url_bar.width(), 120)
                for action in (window.back_action, window.forward_action, window.reload_action, window.home_action):
                    button = window.navbar.widgetForAction(action)
                    self.assertGreaterEqual(button.width(), 32)
                    self.assertTrue(button.isVisible())

                finished = QSignalSpy(view.loadFinished)
                view.setUrl(mb.QUrl(home.replace("/one", "/two")))
                self.assertTrue(finished.wait(10000))
                self.assertTrue(window.back_action.isEnabled())
                finished = QSignalSpy(view.loadFinished)
                window.back_action.trigger()
                self.assertTrue(finished.wait(10000))
                self.assertTrue(window.forward_action.isEnabled())

                window.focus_url_action.trigger()
                QTest.qWait(50)
                self.assertEqual(window.url_bar.selectedText(), home)
                QTest.keyClick(window.url_bar, Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)
                self.wait_for(lambda: window.tabs.count() == 2)
                assert_plus_after_last_tab()
                QTest.keyClick(window.url_bar, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
                self.wait_for(lambda: window.tabs.count() == 1)
                assert_plus_after_last_tab()

                window.tabs.setTabText(0, "A considerably longer tab title")
                assert_plus_after_last_tab()
                window.resize(1000, 600)
                assert_plus_after_last_tab()
                for _ in range(8):
                    window.create_tab("about:blank")
                window.resize(640, 480)
                self.app.processEvents()
                self.assertLessEqual(window.width(), 640)
                self.assertTrue(window.new_tab_button.isVisible())
                self.assertLessEqual(window.new_tab_button.mapTo(window, window.new_tab_button.rect().bottomRight()).x(), window.width())
                self.assertTrue(any(button.isVisible() for button in window.tabs.tabBar().findChildren(mb.QToolButton) if button.objectName().startswith("Scroll")))
                before = window.tabs.count()
                QTest.mouseClick(window.new_tab_button, Qt.MouseButton.LeftButton)
                self.assertEqual(window.tabs.count(), before + 1)
                while window.tabs.count() > 1:
                    window.close_tab(window.tabs.count() - 1)
                assert_plus_after_last_tab()

                self.assertEqual(window.url_bar.cursorPosition(), 0)
                self.assertTrue(view.settings().testAttribute(mb.QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard))
                self.assertFalse(view.settings().testAttribute(mb.QWebEngineSettings.WebAttribute.JavascriptCanPaste))

                # Bookmarks: add, navigate, middle-click background tab, rename, remove, and persist rollback.
                self.assertFalse(window.bookmarks_bar.isVisible())
                with patch.object(mb, "save_settings") as save_mock:
                    window.bookmark_action.trigger()
                    self.assertEqual(window.bookmarks, [{"title": "Local test", "url": home}])
                    self.assertTrue(window.bookmarks_bar.isVisible())
                    self.assertEqual(len(window.bookmarks_bar.findChildren(mb.BookmarkButton)), 1)
                    self.assertEqual(window.bookmark_action.text(), "Remove This Bookmark")
                    save_mock.assert_called_once()

                    # Toggle bar off and back on.
                    window.toggle_bookmarks_bar_action.trigger()
                    self.assertFalse(window.bookmarks_bar.isVisible())
                    window.toggle_bookmarks_bar_action.trigger()
                    self.assertTrue(window.bookmarks_bar.isVisible())

                    # Middle-click bookmark bar button opens in a background tab.
                    bm_button = window.bookmarks_bar.findChildren(mb.BookmarkButton)[0]
                    tabs_before = window.tabs.count()
                    QTest.mouseClick(bm_button, Qt.MouseButton.MiddleButton)
                    self.assertEqual(window.tabs.count(), tabs_before + 1)
                    self.assertEqual(window.tabs.currentIndex(), 0)
                    window.close_tab(window.tabs.count() - 1)

                    # Rename with ampersand escaping and remove via helper.
                    with patch.object(mb.QInputDialog, "getText", return_value=("A & B", True)):
                        window.rename_bookmark(home)
                    self.assertEqual(window.bookmarks[0]["title"], "A & B")
                    self.assertEqual(window.bookmarks_bar.findChildren(mb.BookmarkButton)[0].text(), "A && B")
                    window.remove_bookmark(home)
                    self.assertEqual(window.bookmarks, [])
                    self.assertFalse(window.bookmarks_bar.isVisible())
                    self.assertEqual(window.bookmark_action.text(), "Bookmark This Page")

                # createWindow routes tab requests to tabs and dialog/window requests to popups.
                tabs_before = window.tabs.count()
                fg_page = view.page().createWindow(mb.QWebEnginePage.WebWindowType.WebBrowserTab)
                self.assertEqual(window.tabs.count(), tabs_before + 1)
                self.assertIs(window.current_browser().page(), fg_page)
                window.close_tab(window.tabs.currentIndex())

                bg_page = view.page().createWindow(mb.QWebEnginePage.WebWindowType.WebBrowserBackgroundTab)
                self.assertEqual(window.tabs.count(), tabs_before + 1)
                self.assertIsNot(window.current_browser().page(), bg_page)
                window.close_tab(window.tabs.count() - 1)

                dialog_page = view.page().createWindow(mb.QWebEnginePage.WebWindowType.WebDialog)
                self.assertEqual(len(window.popup_windows), 1)
                self.assertIs(dialog_page.parent(), window.popup_windows[0].browser)
                window.popup_windows[0].close()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.wait_for(lambda: not window.popup_windows)

                page = window.create_popup_page()
                popup = window.popup_windows[0]
                self.assertIs(page.parent(), popup.browser)
                page.windowCloseRequested.emit()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.wait_for(lambda: sip.isdeleted(page))
                self.assertEqual(window.popup_windows, [])

                window.open_source_window("<html>source</html>")
                source = window.source_windows[0]
                self.assertTrue(source.isWindow())
                source.close()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

                # Closing main window closes owned popup and source windows.
                window.create_popup_page()
                window.open_source_window("<html>child</html>")
                self.assertEqual(len(window.popup_windows), 1)
                self.assertEqual(len(window.source_windows), 1)
                window.close()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.wait_for(lambda: not window.popup_windows and not window.source_windows)
                window.show()

                with patch.object(mb.QDesktopServices, "openUrl") as open_url, patch.object(mb.QMessageBox, "question", return_value=mb.QMessageBox.StandardButton.Yes) as question:
                    url = mb.QUrl("mailto:test@example.invalid")
                    self.assertTrue(window.open_external_scheme(url))
                    open_url.assert_not_called()
                    question.assert_not_called()
                    self.assertTrue(window.open_external_scheme(url, True))
                    open_url.assert_called_once_with(url)

                callback = mb.QUrl("minibrowser-test://callback?code=sample%2Bcode&state=sample")
                with patch.object(mb.QDesktopServices, "openUrl", return_value=True) as open_url, patch.object(mb.QMessageBox, "question", return_value=mb.QMessageBox.StandardButton.Yes) as question:
                    window.create_tab(home.replace("/one", "/auth-redirect"))
                    self.wait_for(lambda: open_url.called)
                    open_url.assert_called_once_with(callback)
                    self.assertNotIn("sample%2Bcode", question.call_args.args[2])
                window.close_tab(window.tabs.currentIndex())
                with patch.object(mb.QDesktopServices, "openUrl") as open_url, patch.object(mb.QMessageBox, "question", return_value=mb.QMessageBox.StandardButton.No) as question:
                    view.page().runJavaScript("window.location = 'minibrowser-test://callback?code=declined'")
                    self.wait_for(lambda: question.called)
                    open_url.assert_not_called()
                with patch.object(mb.QDesktopServices, "openUrl") as open_url, patch.object(mb.QMessageBox, "question") as question:
                    self.assertFalse(view.page().acceptNavigationRequest(callback, mb.QWebEnginePage.NavigationType.NavigationTypeOther, False))
                    open_url.assert_not_called()
                    question.assert_not_called()

                launched_url = home + "?state=sample%2Bstate&code=sample'"
                window.open_requested_url(launched_url)
                self.assertEqual(window.tabs.count(), 2)
                self.wait_for(lambda: window.current_browser().url().toString() == launched_url)
                window.open_requested_url("")
                self.assertEqual(window.tabs.count(), 2)
                window.close_tab(window.tabs.currentIndex())
                with patch.object(mb.QDesktopServices, "openUrl", return_value=True) as open_url:
                    window.open_default_browser_settings()
                    open_url.assert_called_once_with(mb.QUrl("ms-settings:defaultapps"))

                with patch.object(mb, "save_settings", side_effect=PermissionError("read only")), patch.object(mb.QMessageBox, "warning") as warning:
                    window.home_page = "https://example.net/"
                    window.bookmarks.append({"title": "Unsaved", "url": "https://example.net/"})
                    self.assertFalse(window.persist_user_settings())
                    self.assertEqual(window.home_page, home)
                    self.assertEqual(window.bookmarks, [])
                    warning.assert_called_once()

                destination = Path(settings["download_dir"])
                existing = destination / "archive.zip"
                existing.write_bytes(b"existing-file")
                with patch.object(mb.QMessageBox, "information") as information:
                    view.page().download(mb.QUrl(home.replace("/one", "/archive.zip")))
                    self.wait_for(lambda: window.download_history and not window.active_downloads)
                    information.assert_not_called()
                self.assertEqual(existing.read_bytes(), b"existing-file")
                self.assertTrue(any(p.read_bytes() == b"new-download" for p in destination.iterdir()))
                self.assertIn("Complete", window.download_history[0].text())
                self.assertIn("Complete", window.downloads_button.toolTip())
                self.assertFalse(window.downloads_button.property("busy"))
                with patch.object(mb.QDesktopServices, "openUrl", return_value=True) as open_url:
                    window.download_history[0].trigger()
                    open_url.assert_called_once_with(mb.QUrl.fromLocalFile(str(destination)))
                with patch.object(mb.QMessageBox, "information"):
                    for number in (1, 2):
                        view.page().download(mb.QUrl(home.replace("/one", f"/parallel.zip?item={number}")))
                    self.wait_for(lambda: len(window.download_history) == 3 and not window.active_downloads)
                contents = {p.read_bytes() for p in destination.iterdir()}
                self.assertIn(b"/parallel.zip?item=1", contents)
                self.assertIn(b"/parallel.zip?item=2", contents)

                view.page().download(mb.QUrl(home.replace("/one", "/slow.zip")))
                self.wait_for(lambda: window.active_downloads and "%" in window.download_history[0].text())
                self.assertEqual(window.downloads_button.text(), "1")
                self.assertTrue(window.downloads_button.property("busy"))
                self.assertFalse(window.download_history[0].isEnabled())
                window.downloads_action.trigger()
                self.assertTrue(window.download_menu.isVisible())
                self.wait_for(lambda: "(0%)" not in window.download_history[0].text())
                window.active_downloads[0].cancel()
                self.wait_for(lambda: not window.active_downloads)
                self.assertIn("Cancelled", window.download_history[0].text())
                window.download_menu.hide()

                failed = Mock()
                failed.suggestedFileName.return_value = failed.downloadFileName.return_value = "failed.zip"
                failed.downloadDirectory.return_value = str(destination)
                failed.state.return_value = mb.QWebEngineDownloadRequest.DownloadState.DownloadRequested
                failed.receivedBytes.return_value = 0
                failed.totalBytes.return_value = -1
                failed.accept.side_effect = RuntimeError("Deleted request")
                with patch.object(mb.QMessageBox, "warning") as warning:
                    window.handle_download(failed)
                    warning.assert_called_once()
                self.assertFalse(window.active_downloads)
                self.assertIn("Failed to start", window.download_history[0].text())
                failed.cancel.assert_called_once()

                failed.accept.side_effect = None
                window.handle_download(failed)
                self.assertNotIn("%", window.download_history[0].text())
                failed.state.return_value = mb.QWebEngineDownloadRequest.DownloadState.DownloadInterrupted
                failed.interruptReasonString.return_value = "Connection lost"
                window.download_state_changed(failed.state(), failed)
                self.assertFalse(window.active_downloads)
                self.assertIn("Failed: Connection lost", window.download_history[0].text())

                failed.state.return_value = mb.QWebEngineDownloadRequest.DownloadState.DownloadRequested
                window.handle_download(failed)
                running_action = window.download_actions[failed]
                for number in range(22):
                    finished = Mock()
                    finished.suggestedFileName.return_value = finished.downloadFileName.return_value = f"finished-{number}.zip"
                    finished.downloadDirectory.return_value = str(destination)
                    finished.state.return_value = mb.QWebEngineDownloadRequest.DownloadState.DownloadCompleted
                    window.handle_download(finished)
                    window.download_state_changed(finished.state(), finished)
                self.assertEqual(len(window.download_history), 21)
                self.assertEqual(window.active_downloads, [failed])
                self.assertIn(running_action, window.download_menu.actions())
                self.assertIn("finished-21.zip", window.download_history[0].text())
                failed.state.return_value = mb.QWebEngineDownloadRequest.DownloadState.DownloadCancelled
                window.download_state_changed(failed.state(), failed)
                self.assertEqual(len(window.download_history), 20)
            finally:
                window.shutdown_profile()
                # A step that failed above can leave a download running. Never wait for an answer then.
                with patch.object(mb.QMessageBox, "question", return_value=mb.QMessageBox.StandardButton.Yes):
                    window.close()
                sip.delete(window)
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
