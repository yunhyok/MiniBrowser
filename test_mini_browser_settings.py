import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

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
            }

            mini_browser.save_settings(expected, path)
            actual = mini_browser.load_settings(path)

            self.assertEqual(actual, expected)

    def test_save_settings_does_not_persist_credentials_or_unknown_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")

            mini_browser.save_settings(
                {
                    "home_page": "https://example.com/",
                    "download_dir": temp_dir,
                    "password": "do-not-save",
                    "account_pin": "123456",
                    "refresh_token": "do-not-save",
                },
                path,
            )

            with open(path, "r", encoding="utf-8") as handle:
                saved = json.load(handle)

            self.assertEqual(
                saved,
                {
                    "home_page": "https://example.com/",
                    "download_dir": temp_dir,
                },
            )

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

    def test_favorites_round_trip_is_sanitized_and_unknown_keys_are_filtered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")
            mini_browser.save_settings(
                {
                    "home_page": "https://example.com/",
                    "download_dir": temp_dir,
                    "favorites": [
                        {"title": " Example ", "url": "example.com"},
                        {"title": "duplicate", "url": "https://example.com"},
                        {"title": "bad", "url": "javascript:alert(1)"},
                        {"title": "credential", "url": "https://user:secret@example.com"},
                        "malformed",
                    ],
                    "password": "never-save",
                },
                path,
            )
            with open(path, "r", encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved["favorites"], [{"title": "Example", "url": "https://example.com"}])
            self.assertNotIn("password", saved)
            self.assertEqual(mini_browser.load_settings(path)["favorites"], saved["favorites"])

    def test_missing_favorites_preserves_legacy_settings_shape(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "settings.json")
            mini_browser.save_settings({"home_page": "https://example.com/", "download_dir": temp_dir}, path)
            self.assertNotIn("favorites", mini_browser.load_settings(path))

    def test_trusted_clipboard_host_matching_requires_https_and_label_boundary(self):
        self.assertTrue(mini_browser.is_trusted_clipboard_origin("https://excel.officeapps.live.com"))
        self.assertTrue(mini_browser.is_trusted_clipboard_origin("https://contoso.sharepoint.com"))
        self.assertFalse(mini_browser.is_trusted_clipboard_origin("http://excel.officeapps.live.com"))
        self.assertFalse(mini_browser.is_trusted_clipboard_origin("https://evilsharepoint.com"))
        self.assertFalse(mini_browser.is_trusted_clipboard_origin("https://sharepoint.com.evil.test"))
        self.assertFalse(mini_browser.is_trusted_clipboard_origin("https://sharepoint.com:8443"))
        self.assertFalse(mini_browser.is_trusted_clipboard_origin("https://user@sharepoint.com"))

    def test_format_origin_omits_path_and_userinfo_but_keeps_port(self):
        self.assertEqual(
            mini_browser.format_origin("https://user:secret@example.com:8443/workbook"),
            "https://example.com:8443",
        )


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class FakeProfile:
    def __init__(self, storage_name, parent, off_the_record=False):
        self.storage_name = storage_name
        self.parent = parent
        self.off_the_record = off_the_record
        self.storage_path = None
        self.cache_path = None
        self.cache_type = None
        self.cookie_policy = None
        self.permission_policy = None
        self.deleted = False

    def setPersistentStoragePath(self, path):
        self.storage_path = path

    def setCachePath(self, path):
        self.cache_path = path

    def setHttpCacheType(self, cache_type):
        self.cache_type = cache_type

    def setPersistentCookiesPolicy(self, policy):
        self.cookie_policy = policy

    def setPersistentPermissionsPolicy(self, policy):
        self.permission_policy = policy

    def isOffTheRecord(self):
        return self.off_the_record

    def deleteLater(self):
        self.deleted = True


class PersistentProfileTests(unittest.TestCase):
    def test_named_profile_uses_disk_storage_and_persistent_policies(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_dir = os.path.join(temp_dir, "profile")
            cache_dir = os.path.join(temp_dir, "cache")

            profile = mini_browser.create_persistent_profile(
                parent="owner",
                storage_dir=storage_dir,
                cache_dir=cache_dir,
                profile_factory=FakeProfile,
            )

            self.assertEqual(profile.storage_name, mini_browser.APP_NAME)
            self.assertEqual(profile.parent, "owner")
            self.assertEqual(profile.storage_path, storage_dir)
            self.assertEqual(profile.cache_path, cache_dir)
            self.assertEqual(
                profile.cache_type,
                mini_browser.QWebEngineProfile.HttpCacheType.DiskHttpCache,
            )
            self.assertEqual(
                profile.cookie_policy,
                mini_browser.QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies,
            )
            self.assertEqual(
                profile.permission_policy,
                mini_browser.QWebEngineProfile.PersistentPermissionsPolicy.StoreInMemory,
            )
            self.assertTrue(os.path.isdir(storage_dir))
            self.assertTrue(os.path.isdir(cache_dir))

    def test_off_the_record_profile_is_rejected(self):
        created_profiles = []

        def create_off_the_record(storage_name, parent):
            profile = FakeProfile(storage_name, parent, off_the_record=True)
            created_profiles.append(profile)
            return profile

        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "persistent browser profile"):
                mini_browser.create_persistent_profile(
                    storage_dir=os.path.join(temp_dir, "profile"),
                    cache_dir=os.path.join(temp_dir, "cache"),
                    profile_factory=create_off_the_record,
                )

        self.assertTrue(created_profiles[0].deleted)

    def test_clear_profile_data_removes_site_data_but_keeps_settings(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_dir = os.path.join(temp_dir, "profile")
            cache_dir = os.path.join(temp_dir, "cache")
            settings_path = os.path.join(temp_dir, "settings.json")
            os.makedirs(storage_dir)
            os.makedirs(cache_dir)
            with open(os.path.join(storage_dir, "Cookies"), "w", encoding="utf-8") as handle:
                handle.write("sensitive")
            with open(os.path.join(cache_dir, "cache"), "w", encoding="utf-8") as handle:
                handle.write("cached")
            with open(settings_path, "w", encoding="utf-8") as handle:
                handle.write("{}")

            mini_browser.clear_profile_data(storage_dir, cache_dir, temp_dir)

            self.assertFalse(os.path.exists(storage_dir))
            self.assertFalse(os.path.exists(cache_dir))
            self.assertTrue(os.path.isfile(settings_path))

    def test_clear_profile_data_refuses_paths_outside_app_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            app_data_dir = os.path.join(temp_dir, "app-data")
            outside_dir = os.path.join(temp_dir, "outside")
            os.makedirs(app_data_dir)
            os.makedirs(outside_dir)

            with self.assertRaisesRegex(RuntimeError, "outside MiniBrowser data"):
                mini_browser.clear_profile_data(
                    outside_dir,
                    os.path.join(app_data_dir, "cache"),
                    app_data_dir,
                )

            self.assertTrue(os.path.isdir(outside_dir))

    def test_pending_clear_removes_profile_on_next_start_and_keeps_settings(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage_dir = os.path.join(temp_dir, "profile")
            cache_dir = os.path.join(temp_dir, "cache")
            marker_path = os.path.join(temp_dir, "clear-profile.requested")
            settings_path = os.path.join(temp_dir, "settings.json")
            os.makedirs(storage_dir)
            os.makedirs(cache_dir)
            with open(settings_path, "w", encoding="utf-8") as handle:
                handle.write("{}")

            mini_browser.request_profile_clear(marker_path)
            cleared = mini_browser.process_pending_profile_clear(
                marker_path, storage_dir, cache_dir, temp_dir
            )

            self.assertTrue(cleared)
            self.assertFalse(os.path.exists(marker_path))
            self.assertFalse(os.path.exists(storage_dir))
            self.assertFalse(os.path.exists(cache_dir))
            self.assertTrue(os.path.isfile(settings_path))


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


class WindowTitleTests(unittest.TestCase):
    def test_application_version_is_030(self):
        self.assertEqual(mini_browser.APP_VERSION, "0.3.0")

    def test_window_title_includes_application_name_and_version(self):
        window = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        titles = []
        window.setWindowTitle = titles.append

        window.update_window_title("Example Page")

        self.assertEqual(titles, [f"Example Page - {mini_browser.APP_DISPLAY_NAME}"])


class ClipboardPermissionTests(unittest.TestCase):
    class FakePermission:
        def __init__(self, origin, permission_type=None):
            self._origin = mini_browser.QUrl(origin)
            self._permission_type = permission_type or mini_browser.QWebEnginePermission.PermissionType.ClipboardReadWrite
            self.granted = 0
            self.denied = 0

        def origin(self):
            return self._origin

        def permissionType(self):
            return self._permission_type

        def grant(self):
            self.granted += 1

        def deny(self):
            self.denied += 1

    class FakePage:
        def __init__(self, url):
            self._url = mini_browser.QUrl(url)

        def url(self):
            return self._url

    def setUp(self):
        self.window = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        self.window.show_status_message = Mock()

    def test_trusted_clipboard_request_requires_confirmation(self):
        permission = self.FakePermission("https://excel.officeapps.live.com")
        page = self.FakePage("https://excel.officeapps.live.com/x")
        with patch.object(
            mini_browser.QMessageBox,
            "question",
            return_value=mini_browser.QMessageBox.StandardButton.No,
        ) as question:
            self.window.handle_permission_requested(permission, page)
        self.assertEqual(permission.granted, 0)
        self.assertEqual(permission.denied, 1)
        question.assert_called_once()

    def test_trusted_clipboard_request_is_granted_when_confirmed(self):
        permission = self.FakePermission("https://excel.officeapps.live.com")
        page = self.FakePage("https://excel.officeapps.live.com/x")
        with patch.object(
            mini_browser.QMessageBox,
            "question",
            return_value=mini_browser.QMessageBox.StandardButton.Yes,
        ):
            self.window.handle_permission_requested(permission, page)
        self.assertEqual(permission.granted, 1)
        self.assertEqual(permission.denied, 0)

    def test_untrusted_https_request_uses_user_decision(self):
        permission = self.FakePermission("https://example.test")
        page = self.FakePage("https://example.test/sheet")
        with patch.object(
            mini_browser.QMessageBox,
            "question",
            return_value=mini_browser.QMessageBox.StandardButton.No,
        ):
            self.window.handle_permission_requested(permission, page)
        self.assertEqual(permission.granted, 0)
        self.assertEqual(permission.denied, 1)

    def test_trusted_request_from_untrusted_main_page_shows_provenance(self):
        permission = self.FakePermission("https://tenant.sharepoint.com")
        page = self.FakePage("https://attacker.example")
        with patch.object(
            mini_browser.QMessageBox,
            "question",
            return_value=mini_browser.QMessageBox.StandardButton.No,
        ) as question:
            self.window.handle_permission_requested(permission, page)
        self.assertEqual(permission.granted, 0)
        self.assertEqual(permission.denied, 1)
        self.assertIn("Top-level page: https://attacker.example", question.call_args.args[2])

    def test_clipboard_prompt_preserves_custom_ports_and_omits_path(self):
        permission = self.FakePermission("https://excel.example:8443/workbook")
        page = self.FakePage("https://portal.example:9443/frame")
        with patch.object(
            mini_browser.QMessageBox,
            "question",
            return_value=mini_browser.QMessageBox.StandardButton.No,
        ) as question:
            self.window.handle_permission_requested(permission, page)
        prompt = question.call_args.args[2]
        self.assertIn("https://excel.example:8443", prompt)
        self.assertIn("Top-level page: https://portal.example:9443", prompt)
        self.assertNotIn("/workbook", prompt)
        self.assertNotIn("/frame", prompt)

    def test_non_https_clipboard_request_is_denied_without_prompt(self):
        permission = self.FakePermission("http://example.test")
        with patch.object(mini_browser.QMessageBox, "question") as question:
            self.window.handle_permission_requested(permission)
        self.assertEqual(permission.granted, 0)
        self.assertEqual(permission.denied, 1)
        question.assert_not_called()

    def test_unsupported_permission_is_denied_without_prompt(self):
        permission = self.FakePermission(
            "https://example.test",
            mini_browser.QWebEnginePermission.PermissionType.Geolocation,
        )
        with patch.object(mini_browser.QMessageBox, "question") as question:
            self.window.handle_permission_requested(permission)
        self.assertEqual(permission.granted, 0)
        self.assertEqual(permission.denied, 1)
        question.assert_not_called()


class FavoritesTests(unittest.TestCase):
    class EmptyTabs:
        def count(self):
            return 0

    class FakeBrowser:
        def __init__(self, url="https://example.com", title="Example"):
            self._url = mini_browser.QUrl(url)
            self._title = title
            self.navigated = []

        def url(self):
            return self._url

        def title(self):
            return self._title

        def setUrl(self, url):
            self.navigated.append(url.toString())

    def setUp(self):
        self.window = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        self.window.favorites = []
        self.window.settings_data = {}
        self.window.home_page = mini_browser.START_URL
        self.window.download_dir = "downloads"
        self.window.current_browser = lambda: self.browser
        self.window.persist_user_settings = Mock()
        self.window.refresh_favorite_state = Mock()
        self.window.show_status_message = Mock()
        self.browser = self.FakeBrowser()

    def test_add_remove_and_deduplicate_current_favorite(self):
        self.assertTrue(self.window.add_current_favorite())
        self.assertFalse(self.window.add_current_favorite())
        self.assertEqual(self.window.favorites, [{"title": "Example", "url": "https://example.com"}])
        self.assertTrue(self.window.remove_current_favorite())
        self.assertEqual(self.window.favorites, [])

    def test_open_favorite_navigates_current_tab(self):
        self.assertTrue(self.window.open_favorite("https://example.com/path"))
        self.assertEqual(self.browser.navigated, ["https://example.com/path"])

    def test_favorite_state_with_no_tabs_does_not_create_a_tab(self):
        self.window.tabs = self.EmptyTabs()
        self.window.current_browser = Mock(side_effect=AssertionError("unexpected tab creation"))
        self.assertFalse(self.window.is_current_favorite())

class SavedSignInUiTests(unittest.TestCase):
    def test_clear_failure_is_reported_without_closing_browser(self):
        window = mini_browser.MiniBrowser.__new__(mini_browser.MiniBrowser)
        window.close = Mock()

        with (
            patch.object(
                mini_browser.QMessageBox,
                "question",
                return_value=mini_browser.QMessageBox.StandardButton.Yes,
            ),
            patch.object(mini_browser, "request_profile_clear", side_effect=OSError("locked")),
            patch.object(mini_browser.QMessageBox, "critical") as critical,
        ):
            window.clear_saved_sign_ins()

        window.close.assert_not_called()
        critical.assert_called_once()


if __name__ == "__main__":
    unittest.main()
