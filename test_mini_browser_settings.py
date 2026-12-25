import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import mini_browser


class SettingsTests(unittest.TestCase):
    def test_shell_url_preserves_auth_parameters_and_rejects_flags(self):
        url = "https://example.org/login?state=a%2Bb%26c&redirect_uri=http%3A%2F%2Flocalhost%3A1234%2Fdone#part"
        self.assertEqual(mini_browser.get_initial_url(["MiniBrowser.exe", "--open-url", url]), url)
        for args in (
            ["--open-url"], ["--open-url", url, "--platformpluginpath", "bad"],
            ["--open-url", "javascript:alert(1)"], ["--open-url", "file:///C:/test.html"],
            ["--open-url", "https://"], ["--open-url", "https://example.org/\n"],
            ["--platformpluginpath", "bad"],
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                mini_browser.get_initial_url(["MiniBrowser.exe"] + args)

    def test_normalize_preserves_apostrophe_in_auth_url(self):
        url = "https://example.org/callback?state=abc'"
        self.assertEqual(mini_browser.normalize_url(url), url)
        self.assertEqual(mini_browser.normalize_url('"' + url + '"'), url)
        self.assertEqual(mini_browser.get_initial_url(["MiniBrowser.exe", "--open-url", url]), url)

    def test_shell_html_file_supports_spaces_unicode_and_reserved_characters(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "한글 page #1.html")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("<title>local</title>")
            url = mini_browser.get_initial_url(["MiniBrowser.exe", "--open-file", path])
            self.assertEqual(mini_browser.QUrl(url).toLocalFile(), path.replace("\\", "/"))
            self.assertIn("%23", url)
            for invalid in (os.path.join(folder, "missing.html"), __file__):
                with self.assertRaises(ValueError):
                    mini_browser.get_initial_url(["MiniBrowser.exe", "--open-file", invalid])

    def test_invalid_types_and_encoding_use_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "settings.json")
            for content in (b'{"home_page": null, "download_dir": 42}', b'\xff\xfeBAD',
                            b'{"antigravity_tab": true}', b'{"antigravity_tab": "file:///project"}'):
                with open(path, "wb") as handle:
                    handle.write(content)
                self.assertEqual(mini_browser.load_settings(path), mini_browser.default_settings())

    def test_failed_atomic_save_preserves_previous_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "settings.json")
            mini_browser.save_settings({"home_page": "https://example.org/"}, path)
            with open(path, "rb") as handle:
                original = handle.read()
            with patch.object(mini_browser.os, "replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    mini_browser.save_settings({"home_page": "https://example.net/"}, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), original)
            self.assertEqual(os.listdir(folder), ["settings.json"])

    def test_no_command_line_url_allows_saved_homepage(self):
        self.assertIsNone(mini_browser.get_initial_url(["MiniBrowser.exe"]))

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

            expected = os.path.join(r"C:\Temp\MiniBrowserExtract", "assets", "minibrowser.ico")
            self.assertEqual(actual, expected)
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
                "bookmarks": [
                    {"title": "Example & Docs", "url": "https://example.com/docs"},
                ],
            }

            mini_browser.save_settings(expected, path)
            actual = mini_browser.load_settings(path)

            self.assertEqual(actual, expected)

    def test_clean_bookmarks_filters_invalid_and_duplicate_entries(self):
        cleaned = mini_browser.clean_bookmarks([
            {"title": "  Google  ", "url": "https://www.google.com/"},
            {"title": "Duplicate", "url": "https://www.google.com/"},
            {"title": "", "url": "https://photos.google.com/"},
            {"title": "Bad scheme", "url": "javascript:alert(1)"},
            {"title": "Null byte", "url": "https://example.com/\x00bad"},
            "not-a-dict",
            {"title": "Missing url"},
        ])
        self.assertEqual(cleaned, [
            {"title": "Google", "url": "https://www.google.com/"},
            {"title": "photos.google.com", "url": "https://photos.google.com/"},
        ])

    def test_invalid_settings_are_normalized_to_defaults(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"home_page": "", "download_dir": ""}')

            settings = mini_browser.load_settings(path)

            self.assertEqual(settings["home_page"], mini_browser.START_URL)
            self.assertEqual(settings["download_dir"], mini_browser.DEFAULT_DOWNLOAD_DIR)

    def test_normalize_url_passes_about_blank_through_unchanged(self):
        self.assertEqual(mini_browser.normalize_url("about:blank"), "about:blank")

    def test_normalize_url_adds_https_scheme_to_bare_domain(self):
        self.assertEqual(
            mini_browser.normalize_url("example.com"),
            "https://example.com",
        )

    def test_normalize_url_strips_quotes_and_whitespace(self):
        self.assertEqual(
            mini_browser.normalize_url('  "https://example.com"  '),
            "https://example.com",
        )
        self.assertEqual(
            mini_browser.normalize_url("  'example.com'  "),
            "https://example.com",
        )

    def test_resolve_default_download_dir_uses_primary_when_drive_present(self):
        real_isdir = os.path.isdir
        drive, _ = os.path.splitdrive(mini_browser.PRIMARY_DOWNLOAD_DIR)
        drive_root = drive + os.sep

        def fake_isdir(path):
            if path == drive_root:
                return True
            return real_isdir(path)

        with patch("os.path.isdir", side_effect=fake_isdir):
            result = mini_browser.resolve_default_download_dir()

        self.assertEqual(result, mini_browser.PRIMARY_DOWNLOAD_DIR)
        self.assertEqual(mini_browser.PRIMARY_DOWNLOAD_DIR, r"D:\Downloads")

    def test_resolve_default_download_dir_falls_back_when_drive_missing(self):
        real_isdir = os.path.isdir
        drive, _ = os.path.splitdrive(mini_browser.PRIMARY_DOWNLOAD_DIR)
        drive_root = drive + os.sep

        def fake_isdir(path):
            if path == drive_root:
                return False
            return real_isdir(path)

        with patch("os.path.isdir", side_effect=fake_isdir):
            result = mini_browser.resolve_default_download_dir()

        self.assertEqual(result, mini_browser.FALLBACK_DOWNLOAD_DIR)
        home = os.path.expanduser("~")
        self.assertTrue(mini_browser.FALLBACK_DOWNLOAD_DIR.startswith(home))

    def test_normalize_url_treats_text_with_spaces_as_search_query(self):
        self.assertEqual(
            mini_browser.normalize_url("python tutorials"),
            "https://www.google.com/search?q=python+tutorials",
        )

    def test_normalize_url_treats_single_word_without_dot_as_search_query(self):
        self.assertEqual(
            mini_browser.normalize_url("localhost"),
            "https://www.google.com/search?q=localhost",
        )

    def test_normalize_url_still_expands_bare_domain_with_dot(self):
        self.assertEqual(
            mini_browser.normalize_url("example.com"),
            "https://example.com",
        )

    def test_normalize_url_leaves_scheme_with_colon_alone(self):
        self.assertEqual(
            mini_browser.normalize_url("localhost:8080"),
            "https://localhost:8080",
        )

    def test_build_user_agent_strips_qtwebengine_token(self):
        default_ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) QtWebEngine/6.11.0 Chrome/140.0.0.0 Safari/537.36"
        )
        self.assertEqual(
            mini_browser.build_user_agent(default_ua),
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
        )

    def test_build_accept_language_formats_system_locales_with_fallbacks(self):
        self.assertEqual(
            mini_browser.build_accept_language(["ko-Kore-KR", "ko-KR", "ko-Kore", "ko"]),
            "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        )
        self.assertEqual(
            mini_browser.build_accept_language(["en-US", "en"]),
            "en-US,en;q=0.9",
        )
        self.assertEqual(
            mini_browser.build_accept_language([]),
            "en-US,en;q=0.9",
        )


class DownloadTests(unittest.TestCase):
    def test_popup_download_uses_requesting_page(self):
        from unittest.mock import Mock
        browser = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        browser.current_browser = Mock(side_effect=AssertionError("Wrong tab"))
        page = Mock()
        url = mini_browser.QUrl("https://example.com/archive.zip")
        browser.open_download_url(url, page)
        page.download.assert_called_once_with(url)

    def test_claude_desktop_redirect_url_is_treated_as_download(self):
        url = mini_browser.QUrl(
            "https://claude.ai/api/desktop/win32/x64/setup/latest/redirect"
        )
        browser = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)

        self.assertTrue(browser.looks_like_download(url))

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
