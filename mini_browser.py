import json
import os
import sys
import urllib.parse

from PyQt6.QtCore import QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QStyle,
    QTabBar,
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


PRIMARY_DOWNLOAD_DIR = r"D:\Downloads"
FALLBACK_DOWNLOAD_DIR = os.path.join(os.path.expanduser("~"), "Downloads")


def resolve_default_download_dir():
    """Return the preferred default download directory for this machine.

    The app is intended to run on one specific Windows PC that has a D:
    drive, so PRIMARY_DOWNLOAD_DIR is used whenever that drive is present.
    On any other machine (e.g. no D: drive), fall back to the current
    user's home Downloads folder so startup doesn't crash.
    """
    drive, _ = os.path.splitdrive(PRIMARY_DOWNLOAD_DIR)
    drive_root = drive + os.sep
    if os.path.isdir(drive_root):
        return PRIMARY_DOWNLOAD_DIR
    return FALLBACK_DOWNLOAD_DIR


DEFAULT_DOWNLOAD_DIR = resolve_default_download_dir()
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
SEARCH_URL_TEMPLATE = "https://www.google.com/search?q={query}"


APP_STYLESHEET = """
QMainWindow {
    background-color: #f5f6f8;
}

QWidget {
    color: #1a1d21;
}

QToolBar {
    background-color: #ffffff;
    border: none;
    border-bottom: 1px solid #e0e2e6;
    padding: 4px 6px;
    spacing: 4px;
}

QToolBar::separator {
    background-color: #e0e2e6;
    width: 1px;
    margin: 4px 4px;
}

QToolBar QToolButton {
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px 8px;
    color: #1a1d21;
}

QToolBar QToolButton:hover {
    background-color: #e8ecf3;
}

QToolBar QToolButton:pressed {
    background-color: #dde3ee;
}

QLineEdit {
    background-color: #ffffff;
    border: 1px solid #d0d3d9;
    border-radius: 14px;
    padding: 4px 12px;
    color: #1a1d21;
    selection-background-color: #4d88ff;
    selection-color: #ffffff;
}

QLineEdit:focus {
    border: 1px solid #4d88ff;
}

QTabWidget::pane {
    border: none;
    background-color: #f5f6f8;
}

QTabBar {
    background-color: #f5f6f8;
}

QTabBar::tab {
    background-color: #eceef1;
    color: #1a1d21;
    padding: 6px 16px;
    margin-right: 2px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    min-width: 120px;
}

QTabBar::tab:hover {
    background-color: #f2f4f7;
}

QTabBar::tab:selected {
    background-color: #ffffff;
    border-top: 2px solid #4d88ff;
    padding-top: 4px;
}

QStatusBar {
    background-color: #f5f6f8;
    color: #5a6270;
    font-size: 12px;
    border-top: 1px solid #e0e2e6;
}

QStatusBar::item {
    border: none;
}

QProgressBar {
    border: none;
    background-color: transparent;
    max-height: 3px;
    min-height: 3px;
}

QProgressBar::chunk {
    background-color: #4d88ff;
}

QMenuBar {
    background-color: #ffffff;
    color: #1a1d21;
    border-bottom: 1px solid #e0e2e6;
}

QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
}

QMenuBar::item:selected {
    background-color: #e8ecf3;
    border-radius: 6px;
}

QMenu {
    background-color: #ffffff;
    color: #1a1d21;
    border: 1px solid #e0e2e6;
    border-radius: 8px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 20px;
    border-radius: 6px;
}

QMenu::item:selected {
    background-color: #e8ecf3;
}

QMenu::separator {
    height: 1px;
    background: #e0e2e6;
    margin: 4px 8px;
}
"""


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


def looks_like_search_query(text):
    """Return True when text should be treated as a search query rather than a URL."""
    if " " in text or "\t" in text:
        return True

    return "." not in text and ":" not in text


def normalize_url(text):
    text = (text or "").strip().strip("\"'")
    if not text:
        return START_URL

    if text.startswith(("http://", "https://", "file://", "view-source:", "about:", "data:")):
        return text

    if "://" in text:
        return text

    if looks_like_search_query(text):
        return SEARCH_URL_TEMPLATE.format(query=urllib.parse.quote_plus(text))

    return "https://" + text


def get_initial_url(argv):
    for arg in argv[1:]:
        if arg.startswith("-"):
            continue
        return normalize_url(arg)

    return START_URL


class UrlLineEdit(QLineEdit):
    """A QLineEdit that selects all of its text whenever it gains focus."""

    def focusInEvent(self, event):
        super().focusInEvent(event)
        QTimer.singleShot(0, self.selectAll)


class TabBar(QTabBar):
    """A QTabBar that closes a tab when it is middle-clicked."""

    def __init__(self, on_middle_click, parent=None):
        super().__init__(parent)
        self._on_middle_click = on_middle_click

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            index = self.tabAt(event.pos())
            if index >= 0:
                self._on_middle_click(index)
                return

        super().mouseReleaseEvent(event)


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
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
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
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.browser_window = browser_window
        self.setWindowTitle("Login")
        self.resize(1100, 800)

        self.browser = BrowserView(browser_window, self)
        self.setCentralWidget(self.browser)

        page = DownloadPage(browser_window, profile)
        self.browser.setPage(page)
        browser_window.configure_settings(self.browser.settings())
        page.linkHovered.connect(browser_window.handle_link_hovered)

        self.browser.urlChanged.connect(self.update_title)

    def update_title(self, url):
        host = url.host() or url.toString()
        self.setWindowTitle(f"Login - {host}")


class MiniBrowser(QMainWindow):
    def __init__(self, initial_url=START_URL):
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(QIcon(resource_path(*APP_ICON_RELATIVE_PATH)))
        self.resize(1280, 840)
        self.source_windows = []
        self.popup_windows = []
        self.active_downloads = []
        self.allow_download_navigation = False
        self.settings_data = load_settings()
        self.home_page = self.settings_data["home_page"]
        self.download_dir = self.settings_data["download_dir"]

        try:
            os.makedirs(self.download_dir, exist_ok=True)
        except OSError:
            try:
                os.makedirs(DEFAULT_DOWNLOAD_DIR, exist_ok=True)
                self.download_dir = DEFAULT_DOWNLOAD_DIR
            except OSError:
                fallback_dir = os.path.expanduser("~")
                os.makedirs(fallback_dir, exist_ok=True)
                self.download_dir = fallback_dir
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
        self.tabs.setTabBar(TabBar(self.close_tab, self.tabs))
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.current_tab_changed)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(3)
        self.progress_bar.hide()

        central_widget = QWidget()
        central_layout = QVBoxLayout(central_widget)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self.progress_bar)
        central_layout.addWidget(self.tabs)
        self.setCentralWidget(central_widget)

        self.status_bar = self.statusBar()

        self.create_actions()
        self.create_toolbar()
        self.create_menus()
        self.create_tab(normalize_url(initial_url or self.home_page))

    def create_actions(self):
        style = self.style()

        self.back_action = QAction(
            style.standardIcon(QStyle.StandardPixmap.SP_ArrowBack), "Back", self
        )
        self.back_action.setShortcut(QKeySequence("Alt+Left"))
        self.back_action.setToolTip("Go back (Alt+Left)")
        self.back_action.triggered.connect(lambda: self.current_browser().back())

        self.forward_action = QAction(
            style.standardIcon(QStyle.StandardPixmap.SP_ArrowForward), "Forward", self
        )
        self.forward_action.setShortcut(QKeySequence("Alt+Right"))
        self.forward_action.setToolTip("Go forward (Alt+Right)")
        self.forward_action.triggered.connect(lambda: self.current_browser().forward())

        self.reload_action = QAction(
            style.standardIcon(QStyle.StandardPixmap.SP_BrowserReload), "Reload", self
        )
        self.reload_action.setShortcuts([QKeySequence("F5"), QKeySequence("Ctrl+R")])
        self.reload_action.setToolTip("Reload page (F5, Ctrl+R)")
        self.reload_action.triggered.connect(lambda: self.current_browser().reload())

        self.home_action = QAction(
            style.standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon), "Home", self
        )
        self.home_action.setToolTip("Go to home page")
        self.home_action.triggered.connect(self.navigate_home)

        self.new_tab_action = QAction("+", self)
        self.new_tab_action.setShortcut(QKeySequence("Ctrl+T"))
        self.new_tab_action.setToolTip("New tab (Ctrl+T)")
        self.new_tab_action.triggered.connect(lambda: self.create_tab(self.home_page))

        self.close_tab_action = QAction("Close Tab", self)
        self.close_tab_action.setShortcut(QKeySequence("Ctrl+W"))
        self.close_tab_action.setToolTip("Close current tab (Ctrl+W)")
        self.close_tab_action.triggered.connect(lambda: self.close_tab(self.tabs.currentIndex()))

        self.exit_action = QAction("Exit", self)
        self.exit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.exit_action.triggered.connect(self.close)

        self.page_source_action = QAction("Page Source", self)
        self.page_source_action.setShortcut(QKeySequence("Ctrl+U"))
        self.page_source_action.setToolTip("View page source (Ctrl+U)")
        self.page_source_action.triggered.connect(self.show_page_source)

        self.focus_url_action = QAction("Focus Address Bar", self)
        self.focus_url_action.setShortcut(QKeySequence("Ctrl+L"))
        self.focus_url_action.setToolTip("Focus the address bar (Ctrl+L)")
        self.focus_url_action.triggered.connect(self.focus_url_bar)
        self.addAction(self.focus_url_action)

    def create_toolbar(self):
        navbar = QToolBar("Navigation")
        navbar.setObjectName("NavigationToolBar")
        navbar.setMovable(False)
        navbar.setIconSize(QSize(20, 20))
        navbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(navbar)

        navbar.addAction(self.back_action)
        navbar.addAction(self.forward_action)
        navbar.addAction(self.reload_action)
        navbar.addAction(self.home_action)
        navbar.addSeparator()
        navbar.addAction(self.new_tab_action)

        new_tab_button = navbar.widgetForAction(self.new_tab_action)
        if new_tab_button is not None:
            new_tab_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        self.url_bar = UrlLineEdit()
        self.url_bar.setPlaceholderText("Search or enter address")
        self.url_bar.setClearButtonEnabled(True)
        self.url_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.url_bar.returnPressed.connect(self.navigate_to_url)
        navbar.addWidget(self.url_bar)

        self.navbar = navbar

    def create_menus(self):
        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction(self.new_tab_action)
        file_menu.addAction(self.close_tab_action)
        file_menu.addSeparator()
        file_menu.addAction(self.exit_action)

        view_menu = self.menuBar().addMenu("View")
        view_menu.addAction(self.reload_action)
        view_menu.addAction(self.page_source_action)
        view_menu.addSeparator()
        view_menu.addAction(self.focus_url_action)

        settings_menu = self.menuBar().addMenu("Settings")
        settings_menu.addAction(self.home_action)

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
        page.linkHovered.connect(self.handle_link_hovered)

        index = self.tabs.addTab(browser, "New Tab")
        if switch:
            self.tabs.setCurrentIndex(index)

        browser.urlChanged.connect(lambda changed_url, view=browser: self.tab_url_changed(view, changed_url))
        browser.titleChanged.connect(lambda title, view=browser: self.tab_title_changed(view, title))
        browser.iconChanged.connect(lambda icon, view=browser: self.tab_icon_changed(view, icon))
        browser.loadStarted.connect(lambda view=browser: self.tab_load_started(view))
        browser.loadProgress.connect(lambda value, view=browser: self.tab_load_progress(view, value))
        browser.loadFinished.connect(lambda ok, view=browser: self.tab_load_finished(view, ok))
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
            self.update_window_title(browser.title())
            if browser.property("is_loading"):
                self.progress_bar.setValue(0)
                self.progress_bar.show()
            else:
                self.progress_bar.hide()
        else:
            self.progress_bar.hide()

    def tab_url_changed(self, browser, url):
        if browser is self.current_browser():
            self.update_url(url)

    def tab_title_changed(self, browser, title):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            short_title = title[:30] if title else "New Tab"
            self.tabs.setTabText(index, short_title)
            self.tabs.setTabToolTip(index, title or "New Tab")
            if browser is self.tabs.currentWidget():
                self.update_window_title(title)

    def tab_icon_changed(self, browser, icon):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            self.tabs.setTabIcon(index, icon)

    def tab_load_started(self, browser):
        browser.setProperty("is_loading", True)
        if browser is self.tabs.currentWidget():
            self.progress_bar.setValue(0)
            self.progress_bar.show()

    def tab_load_progress(self, browser, value):
        if browser is self.tabs.currentWidget():
            self.progress_bar.setValue(value)

    def tab_load_finished(self, browser, ok):
        browser.setProperty("is_loading", False)
        if browser is self.tabs.currentWidget():
            self.progress_bar.hide()
            self.progress_bar.setValue(0)

    def update_window_title(self, title):
        title = (title or "").strip()
        if title:
            self.setWindowTitle(f"{title} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_DISPLAY_NAME)

    def close_tab(self, index):
        if index < 0:
            return

        if self.tabs.count() <= 1:
            self.current_browser().setUrl(QUrl(self.home_page))
            return

        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if widget is not None:
            if widget.page() is not None:
                widget.page().deleteLater()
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

    def focus_url_bar(self):
        self.url_bar.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.url_bar.selectAll()

    def update_url(self, url):
        self.url_bar.setText(url.toString())

    def show_status_message(self, text, timeout=4000):
        try:
            self.statusBar().showMessage(text, timeout)
        except RuntimeError:
            pass

    def handle_link_hovered(self, url):
        if url:
            self.show_status_message(url, 0)
        else:
            try:
                self.statusBar().clearMessage()
            except RuntimeError:
                pass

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
            self.show_status_message(f"Download failed: {error}", 6000)
            return

        self.show_status_message(f"Downloading {filename}…", 5000)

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
    app.setStyleSheet(APP_STYLESHEET)

    window = MiniBrowser(get_initial_url(sys.argv))
    window.showMaximized()
    sys.exit(app.exec())
