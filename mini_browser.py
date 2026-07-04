import json
import os
import sys

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView


DEFAULT_DOWNLOAD_DIR = r"D:\Downloads"
START_URL = "https://www.google.com/"
APP_NAME = "MiniBrowser"
APP_VERSION = "0.1.0"
APP_DISPLAY_NAME = f"{APP_NAME} {APP_VERSION}"
APP_DATA_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "MiniBrowser",
)
PROFILE_DIR = os.path.join(APP_DATA_DIR, "profile")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
SETTINGS_FILE = os.path.join(APP_DATA_DIR, "settings.json")
WEB_SCHEMES = {"http", "https", "file", "view-source", "about", "data", "blob"}
APP_ICON_RELATIVE_PATH = ("assets", "minibrowser.ico")
DOWNLOAD_PATH_MARKERS = (
    "/api/desktop/",
)


def resource_path(*parts):
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, *parts)


def default_settings():
    return {
        "home_page": START_URL,
        "download_dir": DEFAULT_DOWNLOAD_DIR,
    }


def load_settings(path=SETTINGS_FILE):
    settings = default_settings()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return settings

    if isinstance(loaded, dict):
        home_page = str(loaded.get("home_page", "")).strip()
        download_dir = str(loaded.get("download_dir", "")).strip()
        if home_page:
            settings["home_page"] = normalize_url(home_page)
        if download_dir:
            settings["download_dir"] = download_dir

    return settings


def save_settings(settings, path=SETTINGS_FILE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clean_settings = default_settings()
    clean_settings.update(settings or {})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(clean_settings, handle, indent=2)


def normalize_url(text):
    text = (text or "").strip().strip("\"'")
    if not text:
        return START_URL

    if text.startswith(("http://", "https://", "file://", "view-source:")):
        return text

    if "://" in text:
        return text

    return "https://" + text


def get_initial_url(argv):
    for arg in argv[1:]:
        if arg.startswith("-"):
            continue
        return normalize_url(arg)

    return START_URL


class DownloadPage(QWebEnginePage):
    def __init__(self, browser_window, profile=None):
        if profile is None:
            profile = QWebEngineProfile.defaultProfile()
        super().__init__(profile, browser_window)
        self.browser_window = browser_window

    def createWindow(self, window_type):
        return self.browser_window.create_popup_page()

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if self.browser_window.open_external_scheme(url):
            return False

        if self.browser_window.allow_download_navigation:
            self.browser_window.allow_download_navigation = False
            return True

        if is_main_frame and self.browser_window.looks_like_download(url):
            self.browser_window.open_download_url(url)
            return False

        return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class BrowserView(QWebEngineView):
    def __init__(self, browser_window, parent=None):
        super().__init__(parent or browser_window)
        self.browser_window = browser_window

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()

        source_action = menu.addAction("View Page Source")
        source_action.triggered.connect(self.browser_window.show_page_source)

        menu.exec(event.globalPos())


class SourceWindow(QWidget):
    def __init__(self, html, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Page Source")
        self.resize(1000, 700)

        editor = QTextEdit(self)
        editor.setReadOnly(True)
        editor.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        editor.setPlainText(html)

        layout = QVBoxLayout(self)
        layout.addWidget(editor)


class PopupWindow(QMainWindow):
    def __init__(self, browser_window, profile):
        super().__init__(browser_window)
        self.browser_window = browser_window
        self.setWindowTitle("Login")
        self.resize(1100, 800)

        self.browser = BrowserView(browser_window, self)
        self.setCentralWidget(self.browser)

        page = DownloadPage(browser_window, profile)
        self.browser.setPage(page)
        browser_window.configure_settings(self.browser.settings())

        self.browser.urlChanged.connect(self.update_title)

    def update_title(self, url):
        host = url.host() or url.toString()
        self.setWindowTitle(f"Login - {host}")


class MiniBrowser(QMainWindow):
    def __init__(self, initial_url=START_URL):
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(QIcon(resource_path(*APP_ICON_RELATIVE_PATH)))
        self.source_windows = []
        self.popup_windows = []
        self.active_downloads = []
        self.allow_download_navigation = False
        self.settings_data = load_settings()
        self.home_page = self.settings_data["home_page"]
        self.download_dir = self.settings_data["download_dir"]

        os.makedirs(self.download_dir, exist_ok=True)
        os.makedirs(PROFILE_DIR, exist_ok=True)
        os.makedirs(CACHE_DIR, exist_ok=True)

        profile = QWebEngineProfile.defaultProfile()
        profile.setPersistentStoragePath(PROFILE_DIR)
        profile.setCachePath(CACHE_DIR)
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        profile.setPersistentPermissionsPolicy(
            QWebEngineProfile.PersistentPermissionsPolicy.StoreOnDisk
        )
        profile.downloadRequested.connect(self.handle_download)
        self.profile = profile

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.current_tab_changed)
        self.setCentralWidget(self.tabs)

        navbar = QToolBar("Navigation")
        self.addToolBar(navbar)

        new_tab_btn = QPushButton("New")
        new_tab_btn.clicked.connect(lambda: self.create_tab(self.home_page))
        navbar.addWidget(new_tab_btn)

        back_btn = QPushButton("Back")
        back_btn.clicked.connect(lambda: self.current_browser().back())
        navbar.addWidget(back_btn)

        forward_btn = QPushButton("Forward")
        forward_btn.clicked.connect(lambda: self.current_browser().forward())
        navbar.addWidget(forward_btn)

        reload_btn = QPushButton("Reload")
        reload_btn.clicked.connect(lambda: self.current_browser().reload())
        navbar.addWidget(reload_btn)

        home_btn = QPushButton("Home")
        home_btn.clicked.connect(self.navigate_home)
        navbar.addWidget(home_btn)

        self.url_bar = QLineEdit()
        self.url_bar.returnPressed.connect(self.navigate_to_url)
        navbar.addWidget(self.url_bar)

        self.create_menus()
        self.create_tab(normalize_url(initial_url or self.home_page))

    def create_menus(self):
        file_menu = self.menuBar().addMenu("File")

        new_tab_action = QAction("New Tab", self)
        new_tab_action.triggered.connect(lambda: self.create_tab(self.home_page))
        file_menu.addAction(new_tab_action)

        close_tab_action = QAction("Close Tab", self)
        close_tab_action.triggered.connect(lambda: self.close_tab(self.tabs.currentIndex()))
        file_menu.addAction(close_tab_action)

        file_menu.addSeparator()
        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        settings_menu = self.menuBar().addMenu("Settings")

        home_action = QAction("Go Home", self)
        home_action.triggered.connect(self.navigate_home)
        settings_menu.addAction(home_action)

        set_current_home_action = QAction("Set Current Page as Home", self)
        set_current_home_action.triggered.connect(self.set_current_page_as_home)
        settings_menu.addAction(set_current_home_action)

        edit_home_action = QAction("Home Page...", self)
        edit_home_action.triggered.connect(self.edit_home_page)
        settings_menu.addAction(edit_home_action)

        download_dir_action = QAction("Download Folder...", self)
        download_dir_action.triggered.connect(self.choose_download_folder)
        settings_menu.addAction(download_dir_action)

    def create_tab(self, url=None, switch=True):
        browser = BrowserView(self, self.tabs)
        page = DownloadPage(self, self.profile)
        browser.setPage(page)
        self.configure_settings(browser.settings())

        index = self.tabs.addTab(browser, "New Tab")
        if switch:
            self.tabs.setCurrentIndex(index)

        browser.urlChanged.connect(lambda changed_url, view=browser: self.tab_url_changed(view, changed_url))
        browser.titleChanged.connect(lambda title, view=browser: self.tab_title_changed(view, title))
        browser.setUrl(QUrl(normalize_url(url or self.home_page)))
        return browser

    def current_browser(self):
        browser = self.tabs.currentWidget()
        if browser is None:
            browser = self.create_tab(self.home_page)
        return browser

    def current_tab_changed(self, index):
        browser = self.tabs.widget(index)
        if browser is not None:
            self.update_url(browser.url())

    def tab_url_changed(self, browser, url):
        if browser is self.current_browser():
            self.update_url(url)

    def tab_title_changed(self, browser, title):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            self.tabs.setTabText(index, title[:30] if title else "New Tab")

    def close_tab(self, index):
        if index < 0:
            return

        if self.tabs.count() <= 1:
            self.current_browser().setUrl(QUrl(self.home_page))
            return

        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if widget is not None:
            widget.deleteLater()

    def configure_settings(self, settings):
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)

    def navigate_to_url(self):
        text = self.url_bar.text().strip()
        if not text:
            return

        self.current_browser().setUrl(QUrl(normalize_url(text)))

    def navigate_home(self):
        self.current_browser().setUrl(QUrl(self.home_page))

    def update_url(self, url):
        self.url_bar.setText(url.toString())

    def handle_download(self, download):
        filename = download.suggestedFileName() or "downloaded_file"

        try:
            os.makedirs(self.download_dir, exist_ok=True)
            download.setDownloadDirectory(self.download_dir)
            download.setDownloadFileName(filename)

            self.active_downloads.append(download)
            download.stateChanged.connect(
                lambda state, active_download=download: self.download_state_changed(
                    state, active_download
                )
            )
            download.accept()
        except Exception as error:
            self.forget_download(download)
            QMessageBox.warning(
                self,
                "Download failed",
                str(error) or "The download could not be started.",
            )
            print(f"Download failed: {error}")
            return

        print(f"Download started: {os.path.join(self.download_dir, filename)}")

    def download_state_changed(self, state, download):
        try:
            if state == QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
                QMessageBox.information(
                    self,
                    "Download complete",
                    f"Saved to:\n{download.downloadDirectory()}\\{download.downloadFileName()}",
                )
                self.forget_download(download)

            elif state == QWebEngineDownloadRequest.DownloadState.DownloadInterrupted:
                QMessageBox.warning(
                    self,
                    "Download failed",
                    download.interruptReasonString() or "The download was interrupted.",
                )
                self.forget_download(download)

            elif state == QWebEngineDownloadRequest.DownloadState.DownloadCancelled:
                self.forget_download(download)

        except RuntimeError:
            self.forget_download(download)

    def forget_download(self, download):
        if download in self.active_downloads:
            self.active_downloads.remove(download)

    def create_popup_page(self):
        popup_window = PopupWindow(self, self.profile)
        popup_window.show()
        self.popup_windows.append(popup_window)

        popup_window.destroyed.connect(
            lambda: self.popup_windows.remove(popup_window)
            if popup_window in self.popup_windows
            else None
        )
        return popup_window.browser.page()

    def open_external_scheme(self, url):
        scheme = url.scheme().lower()
        if scheme and scheme not in WEB_SCHEMES:
            QDesktopServices.openUrl(url)
            return True

        return False

    def open_download_url(self, url):
        self.current_browser().page().download(url)

    def looks_like_download(self, url):
        path = url.path().lower()
        if any(marker in path for marker in DOWNLOAD_PATH_MARKERS):
            return True

        download_extensions = (
            ".7z",
            ".bin",
            ".dmg",
            ".exe",
            ".gz",
            ".img",
            ".iso",
            ".msi",
            ".pkg",
            ".rar",
            ".tar",
            ".tgz",
            ".xz",
            ".zip",
        )
        return path.endswith(download_extensions)

    def show_page_source(self):
        self.current_browser().page().toHtml(self.open_source_window)

    def open_source_window(self, html):
        source_window = SourceWindow(html, self)
        source_window.show()
        self.source_windows.append(source_window)

        source_window.destroyed.connect(
            lambda: self.source_windows.remove(source_window)
            if source_window in self.source_windows
            else None
        )

    def persist_user_settings(self):
        self.settings_data["home_page"] = self.home_page
        self.settings_data["download_dir"] = self.download_dir
        save_settings(self.settings_data)

    def set_current_page_as_home(self):
        current_url = self.current_browser().url().toString()
        if not current_url:
            return

        self.home_page = current_url
        self.persist_user_settings()
        QMessageBox.information(self, "Home Page", f"Home page set to:\n{current_url}")

    def edit_home_page(self):
        text, accepted = QInputDialog.getText(
            self,
            "Home Page",
            "Home page URL:",
            text=self.home_page,
        )
        if not accepted:
            return

        new_home_page = normalize_url(text)
        self.home_page = new_home_page
        self.persist_user_settings()

    def choose_download_folder(self):
        selected = QFileDialog.getExistingDirectory(
            self,
            "Select Download Folder",
            self.download_dir,
        )
        if not selected:
            return

        self.download_dir = selected
        os.makedirs(self.download_dir, exist_ok=True)
        self.persist_user_settings()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(QIcon(resource_path(*APP_ICON_RELATIVE_PATH)))

    window = MiniBrowser(get_initial_url(sys.argv))
    window.showMaximized()
    sys.exit(app.exec())
