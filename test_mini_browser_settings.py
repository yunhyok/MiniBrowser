import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import mini_browser


class SettingsTests(unittest.TestCase):
    def test_load_settings_uses_defaults_when_file_is_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")

            settings = mini_browser.load_settings(path)

            self.assertEqual(settings["home_page"], mini_browser.START_URL)
            self.assertEqual(settings["download_dir"], mini_browser.DEFAULT_DOWNLOAD_DIR)

    def test_resource_path_uses_project_root_by_default(self):
        expected = os.path.join(os.path.dirname(mini_browser.__file__), "assets", "minibrowser.ico")

        actual = mini_browser.resource_path("assets", "minibrowser.ico")

        self.assertEqual(actual, expected)

    def test_resource_path_uses_pyinstaller_extract_dir_when_present(self):
        original_meipass = getattr(sys, "_MEIPASS", None)
        had_meipass = hasattr(sys, "_MEIPASS")
        try:
            sys._MEIPASS = r"C:\Temp\MiniBrowserExtract"

            actual = mini_browser.resource_path("assets", "minibrowser.ico")

            self.assertEqual(actual, r"C:\Temp\MiniBrowserExtract\assets\minibrowser.ico")
        finally:
            if had_meipass:
                sys._MEIPASS = original_meipass
            else:
                delattr(sys, "_MEIPASS")

    def test_save_and_load_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")
            expected = {
                "home_page": "https://example.com/",
                "download_dir": os.path.join(temp_dir, "downloads"),
            }

            mini_browser.save_settings(expected, path)
            actual = mini_browser.load_settings(path)

            self.assertEqual(actual, expected)

    def test_invalid_settings_are_normalized_to_defaults(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"home_page": "", "download_dir": ""}')

            settings = mini_browser.load_settings(path)

            self.assertEqual(settings["home_page"], mini_browser.START_URL)
            self.assertEqual(settings["download_dir"], mini_browser.DEFAULT_DOWNLOAD_DIR)


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class FailingDownload:
    def __init__(self):
        self.stateChanged = FakeSignal()
        self.directory = None
        self.filename = None

    def suggestedFileName(self):
        return "ClaudeSetup.exe"

    def setDownloadDirectory(self, directory):
        self.directory = directory

    def setDownloadFileName(self, filename):
        self.filename = filename

    def accept(self):
        raise RuntimeError("download request was deleted before it could be accepted")


class DownloadTests(unittest.TestCase):
    def test_claude_desktop_redirect_url_is_treated_as_download(self):
        url = mini_browser.QUrl(
            "https://claude.ai/api/desktop/win32/x64/setup/latest/redirect"
        )
        browser = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)

        self.assertTrue(browser.looks_like_download(url))

    def test_download_accept_errors_do_not_escape_qt_slot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            browser = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
            browser.download_dir = temp_dir
            browser.active_downloads = []
            download = FailingDownload()

            with patch.object(mini_browser.QMessageBox, "warning") as warning, patch("builtins.print"):
                browser.handle_download(download)

            self.assertEqual(browser.active_downloads, [])
            warning.assert_called_once()

    def test_open_download_url_uses_page_download_without_navigating_tab(self):
        class FakePage:
            def __init__(self):
                self.downloaded = []

            def download(self, url, filename=""):
                self.downloaded.append((url.toString(), filename))

        class FakeBrowser:
            def __init__(self):
                self.page_obj = FakePage()
                self.navigated = []

            def page(self):
                return self.page_obj

            def setUrl(self, url):
                self.navigated.append(url.toString())

        fake_browser = FakeBrowser()
        browser = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        browser.current_browser = lambda: fake_browser
        url = mini_browser.QUrl(
            "https://claude.ai/api/desktop/win32/x64/setup/latest/redirect"
        )

        browser.open_download_url(url)

        self.assertEqual(fake_browser.page_obj.downloaded, [(url.toString(), "")])
        self.assertEqual(fake_browser.navigated, [])


if __name__ == "__main__":
    unittest.main()
