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
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QSignalSpy, QTest

import mini_browser as mb


class PageHandler(BaseHTTPRequestHandler):
    restored_cookie = False

    def do_GET(self):
        if self.path == "/restore-cookie":
            type(self).restored_cookie = "restart-smoke=local-test" in self.headers.get("Cookie", "")
        self.send_response(200)
        download = self.path.split("?")[0].endswith(".zip")
        self.send_header("Content-Type", "application/zip" if download else "text/html")
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="archive.zip"')
        self.end_headers()
        try:
            if "parallel.zip" in self.path:
                time.sleep(0.3)
                body = self.path.encode()
            else:
                body = b'new-download' if download else b'<title>Local test</title><a href="/two">Next page</a>'
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError):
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
                self.assertFalse(window.profile.isOffTheRecord())
                self.assertEqual(window.profile.httpCacheType(), mb.QWebEngineProfile.HttpCacheType.DiskHttpCache)
                self.assertFalse(window.back_action.isEnabled())
                self.assertFalse(window.forward_action.isEnabled())
                self.assertFalse(window.home_action.icon().isNull())
                self.assertEqual(window.new_tab_button.accessibleName(), "New tab")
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
                QTest.keyClick(window.url_bar, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
                self.wait_for(lambda: window.tabs.count() == 1)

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

                with patch.object(mb.QDesktopServices, "openUrl") as open_url, patch.object(mb.QMessageBox, "question", return_value=mb.QMessageBox.StandardButton.Yes) as question:
                    url = mb.QUrl("mailto:test@example.invalid")
                    self.assertTrue(window.open_external_scheme(url))
                    open_url.assert_not_called()
                    question.assert_not_called()
                    self.assertTrue(window.open_external_scheme(url, True))
                    open_url.assert_called_once_with(url)

                with patch.object(mb, "save_settings", side_effect=PermissionError("read only")), patch.object(mb.QMessageBox, "warning") as warning:
                    window.home_page = "https://example.net/"
                    self.assertFalse(window.persist_user_settings())
                    self.assertEqual(window.home_page, home)
                    warning.assert_called_once()

                destination = Path(settings["download_dir"])
                existing = destination / "archive.zip"
                existing.write_bytes(b"existing-file")
                completed = []
                with patch.object(mb.QMessageBox, "information", side_effect=lambda *args: completed.append(True)):
                    view.page().download(mb.QUrl(home.replace("/one", "/archive.zip")))
                    self.wait_for(lambda: completed)
                self.assertEqual(existing.read_bytes(), b"existing-file")
                self.assertTrue(any(p.read_bytes() == b"new-download" for p in destination.iterdir()))
                completed.clear()
                with patch.object(mb.QMessageBox, "information", side_effect=lambda *args: completed.append(True)):
                    for number in (1, 2):
                        view.page().download(mb.QUrl(home.replace("/one", f"/parallel.zip?item={number}")))
                    self.wait_for(lambda: len(completed) == 2)
                contents = {p.read_bytes() for p in destination.iterdir()}
                self.assertIn(b"/parallel.zip?item=1", contents)
                self.assertIn(b"/parallel.zip?item=2", contents)
            finally:
                window.shutdown_profile()
                window.close()
                sip.delete(window)
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
