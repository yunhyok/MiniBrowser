"""Clipboard questions from real pages, and deletion of saved sign-ins at the next start."""
import unittest
from pathlib import Path
from unittest.mock import DEFAULT, Mock, patch

from PyQt6.QtTest import QTest

import mini_browser as mb
from test_browser_pages import NO, YES, PageFixture

READ = "navigator.clipboard.readText().then(t => { window.answer = 'read ' + t }, e => { window.answer = e.name })"


class ClipboardAccess(PageFixture):
    def setUp(self):
        super().setUp()
        self.clipboard = self.app.clipboard()
        self.addCleanup(self.clipboard.clear)
        self.clipboard.setText("copied elsewhere")
        (self.view.focusProxy() or self.view).setFocus()
        self.wait_for(lambda: self.js(self.view, "document.hasFocus()"))

    def ask(self, view, script=READ):
        self.js(view, f"window.answer = ''; {script}; 0")

    def answer(self, view):
        self.wait_for(lambda: self.js(view, "window.answer"))
        return self.js(view, "window.answer")

    def test_page_reads_the_clipboard_only_after_the_user_allows_its_site(self):
        with patch.object(mb.QMessageBox, "question", return_value=YES) as question:
            self.ask(self.view)
            self.assertEqual(self.answer(self.view), "read copied elsewhere")
            parent, _title, text = question.call_args.args[:3]
            self.assertIs(parent, self.win)
            self.assertIn(f"{self.address('')} wants to read", text)
            self.assertNotIn("part of the page", text)
            self.assertEqual(question.call_args.args[4], NO)
            # The answer holds for the site until MiniBrowser closes.
            self.go("/other", "Other")
            self.ask(self.view)
            self.assertEqual(self.answer(self.view), "read copied elsewhere")
            question.assert_called_once()

    def test_refused_page_gets_an_error_and_is_not_asked_about_again(self):
        with patch.object(mb.QMessageBox, "question", return_value=NO) as question:
            for _ in range(2):
                self.ask(self.view)
                self.assertEqual(self.answer(self.view), "NotAllowedError")
            question.assert_called_once()

    def test_requests_made_while_the_question_is_open_share_its_answer(self):
        def slow_answer(*_args):
            QTest.qWait(500)
            return YES

        both = ("Promise.all([navigator.clipboard.readText(), new Promise(r => setTimeout(r, 100))"
                ".then(() => navigator.clipboard.readText())]).then(t => { window.answer = t.join('|') })")
        with patch.object(mb.QMessageBox, "question", side_effect=slow_answer) as question:
            self.ask(self.view, both)
            self.assertEqual(self.answer(self.view), "copied elsewhere|copied elsewhere")
            question.assert_called_once()

    def test_page_closed_during_the_question_is_left_alone(self):
        view = self.win.create_tab(self.address("/other"))
        self.loaded(view, "Other")
        (view.focusProxy() or view).setFocus()
        self.wait_for(lambda: self.js(view, "document.hasFocus()"))

        def close_tab(*_args):
            self.win.close_tab(self.win.tabs.indexOf(view))
            QTest.qWait(200)
            return YES

        with patch.object(mb.QMessageBox, "question", side_effect=close_tab) as question:
            self.ask(view)
            self.wait_for(lambda: question.called and not self.win.clipboard_prompt_open)
        self.assertEqual(self.win.tabs.count(), 1)
        self.assertEqual(self.view.title(), "Text")

    def test_question_names_the_asking_site_and_the_page_around_it(self):
        page = Mock()
        page.url.return_value = mb.QUrl("https://user:secret@host.example/path?token=1")
        with patch.object(mb.QWebEngineView, "forPage", return_value=None), \
                patch.object(mb.QMessageBox, "question", return_value=YES) as question:
            self.assertTrue(self.win.confirm_clipboard_access(page, mb.QUrl("https://excel.officeapps.live.com:8443/")))
            text = question.call_args.args[2]
            self.assertTrue(text.startswith("https://excel.officeapps.live.com:8443 wants"), text)
            self.assertIn("part of the page https://host.example.", text)
            self.assertNotIn("secret", text)
            self.assertNotIn("token", text)
            self.win.confirm_clipboard_access(page, mb.QUrl("https://\u0430pple.com/"))
            self.assertIn("https://xn--", question.call_args.args[2])

    def test_sites_without_https_are_refused_without_a_question(self):
        with patch.object(mb.QMessageBox, "question") as question:
            for address in ("http://site.example/", "file:///C:/page.html", "http://localhost.example/", ""):
                self.assertFalse(self.win.confirm_clipboard_access(Mock(), mb.QUrl(address)), address)
            question.assert_not_called()


class SavedSignIns(PageFixture):
    def setUp(self):
        super().setUp()
        self.marker = self.root / "clear-site-data.requested"
        self.enterContext(patch.object(mb, "CLEAR_SITE_DATA_FILE", str(self.marker)))

    def test_user_can_decline_or_keep_the_window_open_without_losing_sign_ins(self):
        with patch.object(mb.QMessageBox, "question", return_value=NO):
            self.win.clear_sign_ins_action.trigger()
        self.assertFalse(self.marker.exists())
        self.assertTrue(self.win.isVisible())
        with patch.object(mb.QMessageBox, "question", return_value=YES), \
                patch.object(self.win, "confirm_abandon_downloads", return_value=False):
            self.win.clear_sign_ins_action.trigger()
        self.assertFalse(self.marker.exists())
        self.assertTrue(self.win.isVisible())
        self.assertIn("were kept", self.win.statusBar().currentMessage())

    def test_confirmed_request_closes_the_window_and_is_carried_out_once(self):
        with patch.object(mb.QMessageBox, "question", return_value=YES):
            self.win.clear_sign_ins_action.trigger()
        self.assertFalse(self.win.isVisible())
        self.assertTrue(self.marker.exists())
        self.win.shutdown_profile()
        self.folder.mkdir(exist_ok=True)
        kept = [self.root / "settings.json", self.folder / "report.zip", self.root / "antigravity-projects.state"]
        for path in kept:
            path.write_text("keep", encoding="utf-8")
        self.assertTrue(Path(mb.PROFILE_DIR).is_dir())
        self.assertTrue(mb.clear_requested_site_data())
        self.assertFalse(Path(mb.PROFILE_DIR).exists())
        self.assertFalse(Path(mb.CACHE_DIR).exists())
        self.assertFalse(self.marker.exists())
        for path in kept:
            self.assertEqual(path.read_text(encoding="utf-8"), "keep")
        Path(mb.PROFILE_DIR).mkdir()
        self.assertFalse(mb.clear_requested_site_data())
        self.assertTrue(Path(mb.PROFILE_DIR).is_dir())

    def test_request_that_cannot_be_saved_leaves_the_window_open(self):
        with patch.object(mb, "CLEAR_SITE_DATA_FILE", str(self.root)), \
                patch.object(mb.QMessageBox, "question", return_value=YES), \
                patch.object(mb.QMessageBox, "warning") as warning:
            self.win.clear_sign_ins_action.trigger()
        warning.assert_called_once()
        self.assertTrue(self.win.isVisible())

    def test_locked_files_stop_the_start_and_keep_the_request(self):
        self.marker.touch()
        busy = PermissionError("in use")
        parts = patch.multiple(mb, QApplication=DEFAULT, BrowserInstance=DEFAULT, start_relay=DEFAULT, MiniBrowser=DEFAULT)
        with parts as started, patch.object(mb.sys, "excepthook", mb.sys.excepthook), \
                patch.object(mb.shutil, "rmtree", side_effect=busy), \
                patch.object(mb.time, "monotonic", side_effect=range(0, 1000, 10)), \
                patch.object(mb.QMessageBox, "warning") as warning:
            self.assertEqual(mb.main(["MiniBrowser"]), 1)
            started["MiniBrowser"].assert_not_called()
        self.assertIn("could not be deleted", warning.call_args.args[2])
        self.assertTrue(self.marker.exists())

    def test_files_released_after_a_moment_are_deleted(self):
        self.marker.touch()
        remove = mb.shutil.rmtree
        with patch.object(mb.shutil, "rmtree", side_effect=[PermissionError("in use"), DEFAULT, DEFAULT], wraps=remove):
            self.win.close()
            self.win.shutdown_profile()
            self.assertTrue(mb.clear_requested_site_data())
        self.assertFalse(Path(mb.PROFILE_DIR).exists())


if __name__ == "__main__":
    unittest.main()
