"""Real pages from a loopback server: keys, find, zoom, fullscreen, script-closed tabs and downloads."""
import contextlib
import html
import io
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt, QTimer
from PyQt6.QtGui import QTextDocument, QWheelEvent
from PyQt6.QtTest import QTest

import mini_browser as mb

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
YES, NO = mb.QMessageBox.StandardButton.Yes, mb.QMessageBox.StandardButton.No
MARKUP = "<img src='file:///C:/probe.png'>Q&A <b>report</b>"
PAGES = {
    "/text": "<title>Text</title><p>alpha beta alpha gamma ALPHA</p>",
    "/other": "<title>Other</title><p>second page</p>",
    "/keys": "<title>keys</title>keys alpha<script>addEventListener('keydown', e => { document.title = 'key ' + e.key })</script>",
    "/markup": f"<title>{html.escape(MARKUP)}</title>",
    "/full": (
        "<title>full</title><button style='position:fixed;left:0;top:0;width:100%;height:100%' "
        "onclick='document.documentElement.requestFullscreen()'>fill</button><script>"
        "document.addEventListener('fullscreenchange', () => { "
        "document.title = document.fullscreenElement ? 'entered' : 'left' })</script>"
    ),
    "/links": (
        "<title>links</title><a id=zip target=_blank href='/file.zip'>file</a>"
        "<form id=export method=post action='/export.zip'><input name=rows value='1 2'></form>"
    ),
    "/closing": "<title>closing</title>",
    "/files": (
        "<title>files</title><p>alpha beta alpha</p><a id=report href='/report'>report</a>"
        "<a id=zip href='/file.zip'>file</a><a id=late href='/late'>late</a><a id=other href='/other'>other</a>"
        "<form id=export method=post action='/export.zip'><input name=rows value=1></form>"
    ),
}


class Pages(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        self.answer(b"")

    def do_POST(self):
        self.answer(self.rfile.read(int(self.headers.get("Content-Length", 0))))

    def answer(self, sent):
        path = self.path.split("?")[0]
        type(self).seen.append((self.command, path, sent))
        if path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/moved.zip")
            self.end_headers()
            return
        if path == "/empty":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/late":
            time.sleep(0.6)  # The browser cannot know yet that a file is coming.
        # An address without a file name is only known as a download from the answer.
        download = path.endswith(".zip") or path in ("/report", "/late")
        # Unfinished for five seconds, or for a moment, unless the browser stops it first.
        chunks = 100 if path in ("/slow.zip", "/stalled") else 8 if path == "/only.zip" else 0
        self.send_response(200)
        self.send_header("Content-Type", "application/zip" if download else "text/html; charset=utf-8")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path[1:]}"')
        if chunks:
            self.send_header("Content-Length", str(chunks * 4096))
        self.end_headers()
        try:
            if chunks:
                for _ in range(chunks):
                    self.wfile.write(b" " * 4096)
                    self.wfile.flush()
                    time.sleep(0.05)
            elif download:
                self.wfile.write(self.command.encode() + b" " + sent)
            else:
                self.wfile.write(PAGES.get(path, "<title>Empty</title>").encode())
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass  # Stopping a load or a download closes its connection.

    def log_message(self, *args):
        pass


def shown(tip):
    """The text that Qt displays for a tooltip."""
    document = QTextDocument()
    if Qt.mightBeRichText(tip):
        document.setHtml(tip)
    else:
        document.setPlainText(tip)
    return document.toPlainText()


class PageFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = mb.QApplication.instance() or mb.QApplication(["MiniBrowser test"])
        cls.addClassCleanup(cls.app.setStyleSheet, cls.app.styleSheet())
        cls.app.setStyleSheet(mb.APP_STYLESHEET)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.folder = self.root / "downloads"
        settings = {"home_page": self.address("/text"), "download_dir": str(self.folder)}
        self.enterContext(patch.multiple(
            mb, PROFILE_DIR=str(self.root / "profile"), CACHE_DIR=str(self.root / "cache"),
            load_settings=lambda: settings, save_settings=Mock(),
        ))
        Pages.seen.clear()
        self.win = mb.MiniBrowser()
        self.addCleanup(self.cleanup_window)
        self.win.resize(900, 600)
        self.win.show()
        self.win.activateWindow()
        self.view = self.win.current_browser()
        self.loaded(self.view, "Text")

    def cleanup_window(self):
        # A failed test can leave a download running. Never wait for an answer then.
        with patch.object(mb.QMessageBox, "question", return_value=YES):
            self.win.close()
        self.win.shutdown_profile()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        sip.delete(self.win)
        self.app.processEvents()

    def address(self, path):
        return f"http://127.0.0.1:{self.server.server_port}{path}"

    def wait_for(self, predicate, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            QTest.qWait(20)
        self.fail("Timed out waiting for Qt state")

    def loaded(self, view, title):
        self.wait_for(lambda: view.title() == title and not view.property("is_loading"))

    def go(self, path, title):
        self.view.setUrl(mb.QUrl(self.address(path)))
        self.loaded(self.view, title)
        return self.view

    def press(self, view, key, modifiers=Qt.KeyboardModifier.NoModifier):
        target = view.focusProxy() or view
        target.setFocus()
        QTest.keyClick(target, key, modifiers)

    def until(self, act, reacted, seconds=10):
        """Chromium drops input to a page that has not painted yet. Repeat until the page answers."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            act()
            for _ in range(15):
                QTest.qWait(20)
                if reacted():
                    return
        self.fail("The page did not react to input")

    def js(self, view, script):
        answers = []
        view.page().runJavaScript(script, answers.append)
        self.wait_for(lambda: answers)
        return answers[0]


class PageTests(PageFixture):
    def test_escape_reaches_an_idle_page_and_stops_one_that_is_loading(self):
        win, view = self.win, self.go("/keys", "keys")
        self.assertFalse(win.stop_action.isEnabled())
        self.until(lambda: self.press(view, Qt.Key.Key_Escape), lambda: view.title() == "key Escape")

        # An open find bar does not take the key from the page. As in Chromium, it closes from its own field.
        view.page().runJavaScript("document.title = 'keys'")
        self.wait_for(lambda: view.title() == "keys")
        win.find_action.trigger()
        win.find_edit.setText("alpha")
        self.wait_for(lambda: win.find_count.text() == "1 / 1")
        view.setFocus()
        self.assertFalse(win.stop_action.isEnabled())
        self.until(lambda: self.press(view, Qt.Key.Key_Escape), lambda: view.title() == "key Escape")
        self.assertTrue(win.find_bar.isVisible())
        win.find_action.trigger()
        QTest.keyClick(win.find_edit, Qt.Key.Key_Escape)
        self.assertTrue(win.find_bar.isHidden())
        self.assertIn(win.focusWidget(), (view, view.focusProxy()))
        # Closed with its button, the bar leaves the focus where it was.
        win.find_action.trigger()
        win.url_bar.setFocus()
        win.hide_find_bar()
        self.assertTrue(win.find_bar.isHidden())
        self.assertIs(win.focusWidget(), win.url_bar)

        view.setUrl(mb.QUrl(self.address("/stalled")))
        self.wait_for(lambda: win.stop_action.isEnabled())
        # In the find field the key closes the bar, and the page goes on loading.
        win.find_action.trigger()
        QTest.keyClick(win.find_edit, Qt.Key.Key_Escape)
        self.assertTrue(win.find_bar.isHidden())
        self.assertTrue(view.property("is_loading"))
        self.press(view, Qt.Key.Key_Escape)
        self.wait_for(lambda: not view.property("is_loading"), 4)
        self.assertFalse(win.stop_action.isEnabled())

    def test_find_bar_counts_matches_steps_through_them_and_ends_with_the_page(self):
        win, view = self.win, self.view
        self.press(view, Qt.Key.Key_F, CTRL)
        self.assertTrue(win.find_bar.isVisible())
        self.assertIs(win.focusWidget(), win.find_edit)
        QTest.keyClicks(win.find_edit, "alpha")
        self.wait_for(lambda: win.find_count.text() == "1 / 3")
        QTest.keyClick(win.find_edit, Qt.Key.Key_Return)
        self.wait_for(lambda: win.find_count.text() == "2 / 3")
        QTest.keyClick(win.find_edit, Qt.Key.Key_Return, SHIFT)
        self.wait_for(lambda: win.find_count.text() == "1 / 3")
        QTest.keyClick(win.find_edit, Qt.Key.Key_F3)
        self.wait_for(lambda: win.find_count.text() == "2 / 3")
        QTest.keyClick(win.find_edit, Qt.Key.Key_F3, SHIFT)
        self.wait_for(lambda: win.find_count.text() == "1 / 3")
        win.find_edit.setText("missing")
        self.wait_for(lambda: win.find_count.text() == "No matches")

        QTest.keyClick(win.find_edit, Qt.Key.Key_Escape)
        self.assertTrue(win.find_bar.isHidden())
        self.assertFalse(win.find_count.text())
        self.assertIn(win.focusWidget(), (view, view.focusProxy()))
        # F3 brings the previous search back.
        self.press(view, Qt.Key.Key_F3)
        self.assertTrue(win.find_bar.isVisible())
        self.assertEqual(win.find_edit.selectedText(), "missing")
        win.find_edit.setText("gamma")
        self.wait_for(lambda: win.find_count.text() == "1 / 1")

        # The search belongs to its tab and to the page that was searched.
        other = win.create_tab(self.address("/other"))
        self.assertTrue(win.find_bar.isHidden())
        self.assertIn(win.focusWidget(), (other, other.focusProxy()))
        self.loaded(other, "Other")
        win.find_action.trigger()
        win.find_edit.setText("second")
        self.wait_for(lambda: win.find_count.text() == "1 / 1")
        other.setUrl(mb.QUrl(self.address("/text")))
        self.wait_for(lambda: win.find_bar.isHidden())
        self.loaded(other, "Text")
        self.assertFalse(win.find_count.text())

    def search(self, text, total):
        """Search anew. Chromium goes on from the last match, so the first one is not always 1."""
        self.win.hide_find_bar()
        self.win.find_edit.clear()
        self.win.find_action.trigger()
        self.win.find_edit.setText(text)
        self.wait_for(lambda: self.win.find_count.text().endswith(f" / {total}"))
        return self.win.find_count.text()

    def test_find_bar_stays_when_a_load_ends_without_another_page(self):
        win, view = self.win, self.go("/files", "files")
        started, finished = [], []
        view.loadStarted.connect(lambda: started.append(True))
        view.loadFinished.connect(finished.append)

        def stays(act):
            count = self.search("alpha", 2)
            started.clear()
            finished.clear()
            act()
            self.wait_for(lambda: finished)
            self.assertEqual((started, finished), ([True], [False]))
            self.wait_for(lambda: not win.active_downloads)
            QTest.qWait(100)
            self.assertEqual(view.title(), "files")
            self.assertTrue(win.find_bar.isVisible())
            self.assertIs(win.focusWidget(), win.find_edit)
            # The matches are still there to step through.
            self.assertEqual(win.find_count.text(), count)
            QTest.keyClick(win.find_edit, Qt.Key.Key_Return)
            self.wait_for(lambda: win.find_count.text() == ("2 / 2" if count == "1 / 2" else "1 / 2"))

        def click(name):
            return lambda: view.page().runJavaScript(f"document.getElementById('{name}').click()")

        for name, act, saved in (
            ("answered with a file", click("report"), "report"),
            ("address of a file", click("zip"), "file.zip"),
            ("file after a wait", click("late"), "late"),
            ("form", lambda: view.page().runJavaScript("document.getElementById('export').submit()"), "export.zip"),
            ("typed address", lambda: view.setUrl(mb.QUrl(self.address("/late?typed"))), "late (1)"),
        ):
            with self.subTest(name):
                stays(act)
                self.wait_for(lambda: (self.folder / saved).exists())
        with self.subTest("no content"):
            stays(lambda: view.setUrl(mb.QUrl(self.address("/empty"))))

        # A page that follows such a load still ends the search.
        self.search("alpha", 2)
        click("other")()
        self.loaded(view, "Other")
        self.assertTrue(win.find_bar.isHidden())

    def test_find_bar_closes_with_every_kind_of_page_change(self):
        win, view = self.win, self.view
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            refused = f"http://127.0.0.1:{unused.getsockname()[1]}/"
        for name, act in (
            ("link", lambda: view.page().runJavaScript("document.getElementById('other').click()")),
            ("reload", view.reload),
            ("same address", lambda: view.setUrl(view.url())),
            ("back", view.back),
            ("error page", lambda: view.setUrl(mb.QUrl(refused))),
        ):
            with self.subTest(name):
                self.go("/text", "Text")
                self.go("/files", "files")
                self.search("alpha", 2)
                finished = []
                connection = view.loadFinished.connect(finished.append)
                act()
                self.wait_for(lambda: finished)
                view.loadFinished.disconnect(connection)
                self.assertTrue(win.find_bar.isHidden())
                self.assertFalse(win.find_count.text())
                self.assertIn(win.focusWidget(), (view, view.focusProxy()))

        # The new page is enough. The bar does not wait for the rest of it.
        self.go("/files", "files")
        self.search("alpha", 2)
        view.setUrl(mb.QUrl(self.address("/stalled")))
        self.wait_for(lambda: win.find_bar.isHidden(), 3)
        self.assertTrue(view.property("is_loading"))
        # A search that starts while the page is still arriving belongs to it.
        win.find_action.trigger()
        view.stop()
        self.wait_for(lambda: not view.property("is_loading"))
        self.assertTrue(win.find_bar.isVisible())

    def test_zoom_keys_step_like_a_browser_and_stay_with_their_tab(self):
        win, view = self.win, self.view
        self.press(view, Qt.Key.Key_Equal, CTRL)
        self.assertAlmostEqual(view.zoomFactor(), 1.1, places=3)
        self.press(view, Qt.Key.Key_Plus, CTRL)
        self.assertAlmostEqual(view.zoomFactor(), 1.25, places=3)
        self.assertEqual(win.statusBar().currentMessage(), "Zoom 125%")
        self.press(view, Qt.Key.Key_Minus, CTRL)
        self.assertAlmostEqual(view.zoomFactor(), 1.1, places=3)

        other = win.create_tab(self.address("/other"))
        self.loaded(other, "Other")
        self.assertAlmostEqual(other.zoomFactor(), 1.0, places=3)
        # A background tab that changes its zoom says nothing in the status bar.
        win.statusBar().clearMessage()
        view.setZoomFactor(1.5)
        self.assertFalse(win.statusBar().currentMessage())
        win.tabs.setCurrentWidget(view)
        self.press(view, Qt.Key.Key_0, CTRL)
        self.assertAlmostEqual(view.zoomFactor(), 1.0, places=3)
        self.assertEqual(win.statusBar().currentMessage(), "Zoom 100%")

        # Ctrl+wheel moves in tenths inside Qt WebEngine. The keys continue from wherever it stopped.
        for start, step, expected in ((1.35, 1, 1.5), (1.35, -1, 1.25), (5.0, 1, 5.0), (0.25, -1, 0.25)):
            view.setZoomFactor(start)
            win.change_zoom(step)
            self.assertAlmostEqual(view.zoomFactor(), expected, places=3)
        self.assertEqual(mb.next_zoom(1.100000023841858, 1), 1.25)
        self.assertEqual(mb.next_zoom(1.100000023841858, -1), 1.0)

    def test_zoom_from_the_wheel_or_the_keys_survives_a_move_to_another_site(self):
        win, view = self.win, self.view
        elsewhere = f"http://localhost:{self.server.server_port}"

        def wheel():
            target = view.focusProxy()
            at = QPointF(target.rect().center())
            self.app.sendEvent(target, QWheelEvent(
                at, QPointF(target.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                CTRL, Qt.ScrollPhase.NoScrollPhase, False,
            ))

        self.until(wheel, lambda: view.zoomFactor() > 1.05)
        # Further turns of the wheel may still be on their way. Go on once the level has stayed for a while.
        chosen = None
        while chosen != view.zoomFactor():
            chosen = view.zoomFactor()
            QTest.qWait(500)
        self.assertEqual(win.statusBar().currentMessage(), f"Zoom {round(chosen * 100)}%")
        # Another site gets another renderer, where Qt applies the factor that it remembers.
        win.statusBar().clearMessage()
        view.setUrl(mb.QUrl(elsewhere + "/other"))
        self.loaded(view, "Other")
        self.assertAlmostEqual(view.zoomFactor(), chosen, places=3)
        self.assertNotIn("Zoom", win.statusBar().currentMessage())

        win.change_zoom(0)
        win.change_zoom(-1)
        win.statusBar().clearMessage()
        view.setUrl(mb.QUrl(self.address("/text")))
        self.loaded(view, "Text")
        self.assertAlmostEqual(view.zoomFactor(), 0.9, places=3)
        self.assertNotIn("Zoom", win.statusBar().currentMessage())
        # Qt reports the factor again when it applies it to the new renderer. That is not a change to announce.
        win.statusBar().clearMessage()
        win.zoom_changed(view, view.zoomFactor())
        self.assertFalse(win.statusBar().currentMessage())

    def test_page_fullscreen_fills_the_window_until_escape_or_a_tab_switch(self):
        win, view = self.win, self.go("/full", "full")
        frame = (win.menuBar(), win.navbar, win.tabs.tabBar(), win.statusBar())

        def click():
            QTest.mouseClick(view.focusProxy(), Qt.MouseButton.LeftButton)

        self.until(click, lambda: view.title() == "entered")
        self.assertTrue(win.isFullScreen())
        self.assertFalse(any(part.isVisible() for part in frame))
        self.wait_for(lambda: view.height() == win.height())
        note = win.fullscreen_note
        self.assertTrue(note.isVisible())
        self.assertEqual(note.text(), "127.0.0.1 is now full screen. Press Esc to exit.")
        self.wait_for(lambda: abs(note.geometry().center().x() - win.width() // 2) <= 1)
        self.assertTrue(win.stop_action.isEnabled())
        self.press(view, Qt.Key.Key_F, CTRL)
        self.assertTrue(win.find_bar.isHidden())
        # The address field is hidden. As in Chromium, Ctrl+L gives it no focus.
        self.assertFalse(win.focus_url_action.isEnabled())
        self.press(view, Qt.Key.Key_L, CTRL)
        self.assertIsNot(win.focusWidget(), win.url_bar)

        self.press(view, Qt.Key.Key_Escape)
        # The window comes back at once, whether or not the page answers.
        self.assertFalse(win.isFullScreen())
        self.assertTrue(note.isHidden())
        self.wait_for(lambda: view.title() == "left")
        self.assertTrue(all(part.isVisible() for part in frame))
        self.assertTrue(win.bookmarks_bar.isHidden())
        self.assertFalse(win.stop_action.isEnabled())
        self.assertTrue(win.focus_url_action.isEnabled())

        self.until(click, lambda: view.title() == "entered")
        self.assertTrue(win.isFullScreen())
        other = win.create_tab(self.address("/other"))
        self.assertFalse(win.isFullScreen())
        self.assertTrue(all(part.isVisible() for part in frame))
        # Only the tab in front may take the screen.
        request = Mock()
        request.toggleOn.return_value = True
        win.handle_fullscreen_request(view, request)
        request.reject.assert_called_once()
        request.accept.assert_not_called()
        self.assertFalse(win.isFullScreen())
        # A hidden page learns that it left fullscreen when it is drawn again.
        win.tabs.setCurrentWidget(view)
        self.wait_for(lambda: view.title() == "left")
        self.assertFalse(win.isFullScreen())
        self.assertFalse(self.js(view, "!!document.fullscreenElement"))

        # Closing the tab that fills the screen brings the window back as well.
        self.until(click, lambda: view.title() == "entered")
        win.close_tab(win.tabs.indexOf(view))
        self.assertFalse(win.isFullScreen())
        self.assertIsNone(win.fullscreen_view)
        self.assertIs(win.current_browser(), other)
        self.assertTrue(all(part.isVisible() for part in frame))

    def test_popup_window_goes_fullscreen_and_returns(self):
        self.win.create_popup_page()
        popup = self.win.popup_windows[-1]
        self.assertFalse(popup.exit_fullscreen_action.isEnabled())
        request = Mock()
        request.toggleOn.return_value = True
        request.origin.return_value = mb.QUrl("https://video.example/")
        popup.handle_fullscreen_request(request)
        self.assertTrue(popup.isFullScreen())
        self.assertTrue(popup.exit_fullscreen_action.isEnabled())
        self.assertTrue(popup.fullscreen_note.isVisible())
        self.assertIn("video.example", popup.fullscreen_note.text())
        request.toggleOn.return_value = False
        popup.handle_fullscreen_request(request)
        self.assertFalse(popup.isFullScreen())
        self.assertFalse(popup.exit_fullscreen_action.isEnabled())
        self.assertTrue(popup.fullscreen_note.isHidden())
        self.assertEqual(request.accept.call_count, 2)

        # Esc brings the window back without waiting for the page.
        request.toggleOn.return_value = True
        request.origin.return_value = mb.QUrl()
        popup.handle_fullscreen_request(request)
        self.assertEqual(popup.fullscreen_note.text(), "Press Esc to exit full screen.")
        popup.exit_fullscreen_action.trigger()
        self.assertFalse(popup.isFullScreen())
        self.assertFalse(popup.exit_fullscreen_action.isEnabled())
        popup.close()

    def test_script_closes_the_tab_it_runs_in_but_never_the_last_one(self):
        win, view = self.win, self.view
        self.js(view, f"window.open('{self.address('/closing')}', '_blank'); 1")
        self.wait_for(lambda: win.tabs.count() == 2)
        opened = win.current_browser()
        self.loaded(opened, "closing")
        opened.setFocus()
        opened.page().runJavaScript("window.close()")
        self.wait_for(lambda: win.tabs.count() == 1)
        self.assertIs(win.current_browser(), view)
        # The keyboard goes to the page that is shown again, not to the tab strip.
        self.assertIn(win.focusWidget(), (view, view.focusProxy()))
        # The same when the user closes the tab in front.
        extra = win.create_tab(self.address("/other"))
        self.loaded(extra, "Other")
        extra.setFocus()
        win.close_tab(win.tabs.indexOf(extra))
        self.assertIn(win.focusWidget(), (view, view.focusProxy()))
        # A tab closed in the background leaves the focus alone.
        extra = win.create_tab(self.address("/other"), switch=False)
        win.url_bar.setFocus()
        win.close_tab(win.tabs.indexOf(extra))
        self.assertIs(win.focusWidget(), win.url_bar)
        view.setFocus()

        view.page().runJavaScript("window.close()")
        QTest.qWait(300)
        self.assertEqual(win.tabs.count(), 1)
        self.assertEqual(view.url().toString(), self.address("/text"))

    def test_tab_opened_only_to_hand_over_a_download_closes_itself(self):
        win, view = self.win, self.go("/links", "links")
        view.setFocus()
        with patch.object(win, "create_tab", wraps=win.create_tab) as created:
            self.js(view, "document.getElementById('zip').click(); 1")
            self.wait_for(lambda: (self.folder / "file.zip").exists() and not win.active_downloads)
            created.assert_called_once()
        self.wait_for(lambda: win.tabs.count() == 1)
        self.assertIs(win.current_browser(), view)
        self.assertEqual(view.title(), "links")
        # The keyboard is back with the page that the link was on.
        self.assertIn(win.focusWidget(), (view, view.focusProxy()))
        self.assertEqual((self.folder / "file.zip").read_bytes(), b"GET ")

        # The same for an address that another program asked this window to open.
        win.open_requested_url(self.address("/launched.zip"))
        self.assertEqual(win.tabs.count(), 2)
        self.wait_for(lambda: (self.folder / "launched.zip").exists() and win.tabs.count() == 1)
        self.assertIs(win.current_browser(), view)

        # A popup window that only delivers a file goes away as well. One that shows a page stays.
        self.js(view, f"window.open('{self.address('/popup.zip')}', 'files', 'width=320,height=240'); 1")
        self.wait_for(lambda: (self.folder / "popup.zip").exists() and not win.popup_windows)
        self.js(view, f"window.open('{self.address('/other')}', 'pages', 'width=320,height=240'); 1")
        self.wait_for(lambda: len(win.popup_windows) == 1 and win.popup_windows[0].browser.title() == "Other")
        win.popup_windows[0].browser.page().download(mb.QUrl(self.address("/later.zip")))
        self.wait_for(lambda: (self.folder / "later.zip").exists() and not win.active_downloads)
        QTest.qWait(200)
        self.assertEqual(len(win.popup_windows), 1)
        self.assertEqual(win.tabs.count(), 1)

        # With no other tab to return to, the tab shows the home page.
        only = win.create_tab(self.address("/only.zip"))
        win.close_tab(win.tabs.indexOf(view))
        self.assertEqual(win.tabs.count(), 1)
        self.loaded(only, "Text")
        # The download goes on after its tab has moved to the home page, and ends later than that page loads.
        self.wait_for(lambda: (self.folder / "only.zip").exists() and not win.active_downloads)
        self.assertEqual((self.folder / "only.zip").stat().st_size, 8 * 4096)
        self.assertEqual(win.tabs.count(), 1)

    def test_only_tab_never_repeats_a_download_that_the_home_page_starts(self):
        win, view = self.win, self.view

        def requests(path):
            return Pages.seen.count(("GET", path, b""))

        win.home_page = self.address("/home.zip")
        blank = win.create_tab(win.home_page)
        win.close_tab(win.tabs.indexOf(view))
        self.wait_for(lambda: (self.folder / "home.zip").exists() and not win.active_downloads)
        QTest.qWait(400)
        self.assertEqual(requests("/home.zip"), 1)

        # A home page that leads to a file is opened once more, and then left alone.
        win.home_page = self.address("/redirect")
        other = win.create_tab(self.address("/first.zip"))
        win.close_tab(win.tabs.indexOf(blank))
        self.wait_for(lambda: requests("/moved.zip") == 1 and not win.active_downloads)
        QTest.qWait(400)
        self.assertEqual((requests("/first.zip"), requests("/redirect"), requests("/moved.zip")), (1, 1, 1))
        self.assertEqual(win.tabs.count(), 1)
        self.assertIs(win.current_browser(), other)

    def test_submitted_form_keeps_its_method_and_fields_when_the_address_looks_like_a_file(self):
        win, view = self.win, self.go("/links", "links")
        view.page().runJavaScript("document.getElementById('export').submit()")
        self.wait_for(lambda: (self.folder / "export.zip").exists() and not win.active_downloads)
        self.assertEqual((self.folder / "export.zip").read_bytes(), b"POST rows=1+2")
        self.assertIn(("POST", "/export.zip", b"rows=1+2"), Pages.seen)
        self.assertNotIn(("GET", "/export.zip", b""), Pages.seen)
        self.assertEqual(view.title(), "links")
        self.assertEqual(win.tabs.count(), 1)

    def test_exit_asks_before_stopping_downloads_and_the_menu_cancels_them(self):
        win, view = self.win, self.view
        self.assertFalse(win.cancel_downloads_action.isVisible())
        view.page().download(mb.QUrl(self.address("/slow.zip")))
        self.wait_for(lambda: win.active_downloads)
        self.assertTrue(win.cancel_downloads_action.isVisible())
        with patch.object(mb.QMessageBox, "question", return_value=NO) as question:
            self.assertFalse(win.close())
            question.assert_called_once()
            self.assertIn("1 download is still in progress", question.call_args.args[2])
        self.assertTrue(win.isVisible())
        self.assertEqual(len(win.active_downloads), 1)

        win.cancel_downloads_action.trigger()
        self.wait_for(lambda: not win.active_downloads)
        self.assertIn("Cancelled", win.download_history[0].text())
        self.assertFalse(win.cancel_downloads_action.isVisible())
        with patch.object(mb.QMessageBox, "question") as question:
            self.assertTrue(win.close())
            question.assert_not_called()
        win.show()

    def test_page_titles_are_shown_as_text_in_tabs_tooltips_and_bookmarks(self):
        win, view = self.win, self.go("/markup", MARKUP)
        index = win.tabs.indexOf(view)
        self.wait_for(lambda: win.tabs.tabText(index) == MARKUP.replace("&", "&&"))
        self.assertEqual(shown(win.tabs.tabToolTip(index)), MARKUP)
        self.assertNotIn("<img", win.tabs.tabToolTip(index))

        win.bookmark_action.trigger()
        expected = f"{MARKUP}\n{view.url().toString()}"
        button = win.bookmarks_bar.findChild(mb.BookmarkButton)
        self.assertEqual(shown(button.toolTip()), expected)
        self.assertNotIn("<img", button.toolTip())
        entry = next(action for action in win.bookmarks_menu.actions() if "probe.png" in action.toolTip())
        self.assertEqual(shown(entry.toolTip()), expected)

        # Text that Qt would show as written stays exactly as it was.
        for plain in ("Local test", "R&D budget", "1 < 2\n<b>second line</b>", "C:\\Users\\name\\a.zip\nComplete"):
            self.assertEqual(mb.plain_tooltip(plain), plain)
        for markup in ("a < b and c > d", "<b>bold</b>", "Terms &lt;1&gt;", "<!doctype html>x"):
            self.assertNotEqual(mb.plain_tooltip(markup), markup)
            self.assertEqual(shown(mb.plain_tooltip(markup)), markup)


class ErrorReportTests(PageFixture):
    def test_error_in_a_handler_is_recorded_without_its_message_and_the_window_stays(self):
        win, log = self.win, self.root / "state" / "error.log"
        secret = "https://private.example/?token=1"
        with patch.object(mb, "ERROR_LOG_FILE", str(log)), patch.object(sys, "excepthook", mb.report_unhandled_error), \
                contextlib.redirect_stderr(io.StringIO()) as printed:
            QTimer.singleShot(0, lambda: {}[secret])
            self.wait_for(log.exists)
            QTimer.singleShot(0, lambda: int("not a number"))
            self.wait_for(lambda: "ValueError" in log.read_text(encoding="utf-8"))
        text = log.read_text(encoding="utf-8")
        self.assertIn(f"{mb.APP_DISPLAY_NAME}  KeyError", text)
        self.assertIn(f"{Path(__file__).name}:", text)
        self.assertNotIn("private.example", text)
        self.assertNotIn("not a number", text)
        self.assertIn("private.example", printed.getvalue())
        self.assertIn(str(log), win.statusBar().currentMessage())
        self.assertTrue(win.isVisible())
        self.assertEqual(self.view.title(), "Text")

    def test_error_log_starts_again_when_large_and_reports_a_folder_it_cannot_write(self):
        log = self.root / "error.log"
        log.write_text("x" * mb.ERROR_LOG_LIMIT, encoding="utf-8")
        self.assertTrue(mb.log_unhandled_error(RuntimeError, None, str(log)))
        self.assertLess(log.stat().st_size, 200)
        self.assertTrue(mb.log_unhandled_error(RuntimeError, None, str(log)))
        self.assertEqual(log.read_text(encoding="utf-8").count("RuntimeError"), 2)
        self.assertFalse(mb.log_unhandled_error(RuntimeError, None, str(self.root)))
        with patch.object(mb, "log_unhandled_error", return_value=False), contextlib.redirect_stderr(io.StringIO()):
            mb.report_unhandled_error(RuntimeError, RuntimeError("x"), None)
            self.assertIn("unexpected error occurred", self.win.statusBar().currentMessage())
            # Ctrl+C and exit requests are not errors to record.
            self.win.statusBar().clearMessage()
            mb.report_unhandled_error(KeyboardInterrupt, KeyboardInterrupt(), None)
            self.assertFalse(self.win.statusBar().currentMessage())


if __name__ == "__main__":
    unittest.main()
