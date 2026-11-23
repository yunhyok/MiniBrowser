import json
import os
import re
import sys
import tempfile
import urllib.parse

from PyQt6.QtCore import QLocale, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QKeySequence, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QStyle,
    QTabBar,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QToolButton,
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

from browser_instance import BrowserInstance, valid_launch_url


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
APP_VERSION = "0.2.5"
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
    padding: 6px;
    color: #1a1d21;
}

QToolBar QToolButton:hover {
    background-color: #e8ecf3;
}

QToolBar QToolButton:pressed {
    background-color: #dde3ee;
}

QToolButton#DownloadsButton[busy="true"] {
    background-color: #dbeafe;
    color: #174ea6;
}

QToolButton:focus {
    border: 1px solid #4d88ff;
}

QToolButton#NewTabButton {
    background: transparent;
    border: none;
    border-radius: 6px;
    margin: 2px 6px;
}

QToolButton#NewTabButton:hover {
    background: #e0e6f0;
}

QToolButton#NewTabButton:focus {
    border: 1px solid #4d88ff;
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
    min-width: 80px;
    max-width: 220px;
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


def toolbar_icon(glyph, fallback):
    """Use Windows' matching monochrome symbols, with a Qt fallback elsewhere."""
    families = QFontDatabase.families()
    family = next((name for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if name in families), None)
    if family is None:
        return QApplication.style().standardIcon(fallback)
    pixmap = QPixmap(60, 60)
    pixmap.setDevicePixelRatio(3)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    font = QFont(family)
    font.setPixelSize(18)
    painter.setFont(font)
    painter.setPen(QColor("#374151"))
    painter.drawText(0, 0, 20, 20, Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return QIcon(pixmap)


def build_user_agent(default_ua):
    """Strip the non-standard QtWebEngine token while keeping the real Chromium version."""
    return re.sub(r"\s*QtWebEngine/\S+", "", default_ua or "").strip()


def build_accept_language(ui_languages=None):
    """Build a standard Accept-Language header from OS UI locales."""
    raw_languages = QLocale.system().uiLanguages() if ui_languages is None else ui_languages
    tags = []
    seen = set()
    for item in list(raw_languages) + ["en-US", "en"]:
        if not isinstance(item, str):
            continue
        parts = [part for part in item.replace("_", "-").split("-") if part]
        if not parts:
            continue
        # Drop 4-letter ISO 15924 script subtags (e.g. ko-Kore-KR -> ko-KR, ko-Kore -> ko)
        # to match standard Chromium Accept-Language headers.
        cleaned = [parts[0].lower()]
        for part in parts[1:]:
            if len(part) == 4 and part.isalpha():
                continue
            cleaned.append(part.upper() if len(part) == 2 and part.isalpha() else part)
        tag = "-".join(cleaned[:2])
        key = tag.lower()
        if key not in seen:
            seen.add(key)
            tags.append(tag)
        if len(tags) >= 5:
            break

    if not tags:
        return "en-US,en;q=0.9"

    weighted = [tags[0]]
    for index, tag in enumerate(tags[1:], start=1):
        quality = max(1, 10 - index)
        weighted.append(f"{tag};q=0.{quality}")
    return ",".join(weighted)


def configure_profile_headers(profile):
    """Configure standard Chromium-compatible HTTP headers and Client Hints."""
    user_agent = build_user_agent(profile.httpUserAgent())
    if user_agent:
        profile.setHttpUserAgent(user_agent)
    profile.setHttpAcceptLanguage(build_accept_language())
    client_hints = profile.clientHints()
    full_version = client_hints.fullVersion()
    if full_version:
        brands = dict(client_hints.fullVersionList())
        brands.setdefault("Google Chrome", full_version)
        client_hints.setFullVersionList(brands)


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
    except (OSError, UnicodeError, json.JSONDecodeError):
        return settings

    if isinstance(loaded, dict):
        home_page = loaded.get("home_page", "")
        download_dir = loaded.get("download_dir", "")
        home_page = home_page.strip() if isinstance(home_page, str) and "\0" not in home_page else ""
        download_dir = download_dir.strip() if isinstance(download_dir, str) and "\0" not in download_dir else ""
        if home_page:
            settings["home_page"] = normalize_url(home_page)
        if download_dir:
            settings["download_dir"] = download_dir

    return settings


def save_settings(settings, path=SETTINGS_FILE):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clean_settings = default_settings()
    clean_settings.update(settings or {})
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False) as handle:
            temp_path = handle.name
            json.dump(clean_settings, handle, indent=2)
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def looks_like_search_query(text):
    """Return True when text should be treated as a search query rather than a URL."""
    if " " in text or "\t" in text:
        return True

    return "." not in text and ":" not in text


def normalize_url(text):
    text = (text or "").strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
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
    args = argv[1:]
    if not args:
        return None
    if args[0] in {"--open-url", "--open-file"}:
        if len(args) != 2:
            raise ValueError("Expected one address or HTML file.")
        mode, value = args
        if mode == "--open-file":
            if not os.path.isfile(value) or os.path.splitext(value)[1].lower() not in {".htm", ".html"}:
                raise ValueError("The HTML file could not be opened.")
            return QUrl.fromLocalFile(os.path.abspath(value)).toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if not valid_launch_url(value) or QUrl(value).scheme() not in {"http", "https"}:
            raise ValueError("Expected a valid HTTP or HTTPS address.")
        return value
    if len(args) != 1 or args[0].startswith("-"):
        raise ValueError("Expected one address, --open-url URL, or --open-file HTML_FILE.")
    value = normalize_url(args[0])
    if not valid_launch_url(value):
        raise ValueError("Unsupported launch address.")
    return value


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


class NewTabCorner(QWidget):
    def sizeHint(self):
        size = super().sizeHint()
        tabs = self.parentWidget()
        # Fill unused strip space so the button sits directly after the tabs.
        size.setWidth(max(size.width(), tabs.width() - tabs.tabBar().sizeHint().width()))
        return size


class DownloadPage(QWebEnginePage):
    def __init__(self, browser_window, profile=None, parent=None):
        if profile is None:
            profile = QWebEngineProfile.defaultProfile()
        super().__init__(profile, parent or browser_window)
        self.browser_window = browser_window

    def createWindow(self, window_type):
        return self.browser_window.create_popup_page()

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        user_initiated = is_main_frame and nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
        source_url = self.url() if is_main_frame else QUrl()
        if self.browser_window.open_external_scheme(url, user_initiated, source_url):
            return False

        if is_main_frame and self.browser_window.looks_like_download(url):
            self.browser_window.open_download_url(url, self)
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
        source_action.triggered.connect(lambda: self.page().toHtml(self.browser_window.open_source_window))

        menu.exec(event.globalPos())
        menu.deleteLater()


class SourceWindow(QWidget):
    def __init__(self, html, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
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

        page = DownloadPage(browser_window, profile, self.browser)
        self.browser.setPage(page)
        browser_window.configure_settings(self.browser.settings())
        page.linkHovered.connect(browser_window.handle_link_hovered)
        page.windowCloseRequested.connect(self.close)

        self.browser.urlChanged.connect(self.update_title)

    def update_title(self, url):
        host = url.host() or url.toString()
        self.setWindowTitle(f"Login - {host}")


class MiniBrowser(QMainWindow):
    def __init__(self, initial_url=None):
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(QIcon(resource_path(*APP_ICON_RELATIVE_PATH)))
        self.resize(1280, 840)
        self.source_windows = []
        self.popup_windows = []
        self.active_downloads = []
        self.download_actions = {}
        self.download_history = []
        self.latest_download_status = ""
        self.external_prompt_open = False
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

        profile = QWebEngineProfile(APP_NAME, self)
        profile.setPersistentStoragePath(PROFILE_DIR)
        profile.setCachePath(CACHE_DIR)
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        profile.setPersistentPermissionsPolicy(
            QWebEngineProfile.PersistentPermissionsPolicy.StoreOnDisk
        )
        configure_profile_headers(profile)
        profile.downloadRequested.connect(self.handle_download)
        self.profile = profile
        QApplication.instance().aboutToQuit.connect(self.shutdown_profile)

        self.tabs = QTabWidget()
        self.tabs.setTabBar(TabBar(self.close_tab, self.tabs))
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabBar().setExpanding(False)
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

    def shutdown_profile(self):
        # Pages must be destroyed before their disk profile is flushed on exit.
        from PyQt6 import sip
        for page in self.findChildren(QWebEnginePage):
            sip.delete(page)
        if not sip.isdeleted(self.profile):
            sip.delete(self.profile)

    def create_actions(self):
        self.back_action = QAction(
            toolbar_icon("\ue72b", QStyle.StandardPixmap.SP_ArrowBack), "Back", self
        )
        self.back_action.setShortcut(QKeySequence("Alt+Left"))
        self.back_action.setToolTip("Go back (Alt+Left)")
        self.back_action.triggered.connect(lambda: self.current_browser().back())

        self.forward_action = QAction(
            toolbar_icon("\ue72a", QStyle.StandardPixmap.SP_ArrowForward), "Forward", self
        )
        self.forward_action.setShortcut(QKeySequence("Alt+Right"))
        self.forward_action.setToolTip("Go forward (Alt+Right)")
        self.forward_action.triggered.connect(lambda: self.current_browser().forward())

        self.reload_icon = toolbar_icon("\ue72c", QStyle.StandardPixmap.SP_BrowserReload)
        self.stop_icon = toolbar_icon("\ue711", QStyle.StandardPixmap.SP_BrowserStop)
        self.reload_action = QAction(self.reload_icon, "Reload", self)
        self.reload_action.setShortcuts([QKeySequence("F5"), QKeySequence("Ctrl+R")])
        self.reload_action.setToolTip("Reload page (F5, Ctrl+R)")
        self.reload_action.triggered.connect(self.reload_or_stop)

        self.home_action = QAction(
            toolbar_icon("\ue80f", QStyle.StandardPixmap.SP_DirHomeIcon), "Home", self
        )
        self.home_action.setShortcut(QKeySequence("Alt+Home"))
        self.home_action.setToolTip("Home (Alt+Home)")
        self.home_action.triggered.connect(self.navigate_home)

        self.new_tab_action = QAction(toolbar_icon("\ue710", QStyle.StandardPixmap.SP_FileIcon), "New Tab", self)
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

        self.stop_action = QAction("Stop Loading", self)
        self.stop_action.setShortcut(QKeySequence("Escape"))
        self.stop_action.triggered.connect(lambda: self.current_browser().stop())
        self.addAction(self.stop_action)

        for shortcut, offset in (("Ctrl+Tab", 1), ("Ctrl+Shift+Tab", -1)):
            action = QAction(self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(lambda checked=False, step=offset: self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count()))
            self.addAction(action)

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

        self.url_bar = UrlLineEdit()
        self.url_bar.setPlaceholderText("Search or enter address")
        self.url_bar.setAccessibleName("Address or search")
        self.url_bar.setClearButtonEnabled(True)
        self.url_bar.setMinimumWidth(120)
        self.url_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.url_bar.returnPressed.connect(self.navigate_to_url)
        navbar.addWidget(self.url_bar)

        self.download_menu = QMenu(self)
        self.download_menu.setToolTipsVisible(True)
        self.download_heading = self.download_menu.addAction("No downloads this session")
        self.download_heading.setEnabled(False)
        self.download_separator = self.download_menu.addSeparator()
        self.download_menu.addAction("Open downloads folder", lambda: self.open_download_folder(self.download_dir))
        self.downloads_button = QToolButton(navbar)
        self.downloads_button.setObjectName("DownloadsButton")
        self.downloads_button.setIcon(toolbar_icon("\ue896", QStyle.StandardPixmap.SP_ArrowDown))
        self.downloads_button.setIconSize(QSize(20, 20))
        self.downloads_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.downloads_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.downloads_button.setMenu(self.download_menu)
        self.downloads_button.setMinimumSize(36, 36)
        navbar.addWidget(self.downloads_button)
        self.downloads_action = QAction("Downloads", self)
        self.downloads_action.setShortcut(QKeySequence("Ctrl+J"))
        self.downloads_action.triggered.connect(self.show_downloads)
        self.addAction(self.downloads_action)
        self.refresh_download_button()

        corner = NewTabCorner(self.tabs)
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 0, 0, 0)
        corner_layout.setSpacing(0)
        self.new_tab_button = QToolButton(corner)
        self.new_tab_button.setObjectName("NewTabButton")
        self.new_tab_button.setDefaultAction(self.new_tab_action)
        self.new_tab_button.setAccessibleName("New tab")
        self.new_tab_button.setIconSize(QSize(20, 20))
        self.new_tab_button.setFixedSize(40, 32)
        corner_layout.addWidget(self.new_tab_button)
        corner_layout.addStretch()
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)

        for action in (self.back_action, self.forward_action, self.reload_action, self.home_action):
            navbar.widgetForAction(action).setFixedSize(36, 36)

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
        view_menu.addAction(self.downloads_action)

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

        settings_menu.addSeparator()
        default_browser_action = QAction("Default Browser Settings...", self)
        default_browser_action.triggered.connect(self.open_default_browser_settings)
        settings_menu.addAction(default_browser_action)

    def open_default_browser_settings(self):
        if not QDesktopServices.openUrl(QUrl("ms-settings:defaultapps")):
            QMessageBox.warning(self, "Default browser", "Open Windows Settings > Apps > Default apps and select MiniBrowser.")

    def open_requested_url(self, url):
        if url:
            self.create_tab(url)
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def create_tab(self, url=None, switch=True):
        browser = BrowserView(self, self.tabs)
        page = DownloadPage(self, self.profile, browser)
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
        self.update_navigation_actions()

    def update_navigation_actions(self):
        browser = self.tabs.currentWidget()
        self.back_action.setEnabled(browser is not None and browser.history().canGoBack())
        self.forward_action.setEnabled(browser is not None and browser.history().canGoForward())
        loading = browser is not None and bool(browser.property("is_loading"))
        self.reload_action.setIcon(self.stop_icon if loading else self.reload_icon)
        self.reload_action.setText("Stop" if loading else "Reload")
        self.reload_action.setToolTip("Stop loading (Esc)" if loading else "Reload page (F5, Ctrl+R)")

    def reload_or_stop(self):
        browser = self.current_browser()
        if browser.property("is_loading"):
            browser.stop()
        else:
            browser.reload()

    def tab_url_changed(self, browser, url):
        if browser is self.tabs.currentWidget():
            self.update_url(url)
            self.update_navigation_actions()

    def tab_title_changed(self, browser, title):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            self.tabs.setTabText(index, title or "New Tab")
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
            self.update_navigation_actions()

    def tab_load_progress(self, browser, value):
        if browser is self.tabs.currentWidget():
            self.progress_bar.setValue(value)

    def tab_load_finished(self, browser, ok):
        browser.setProperty("is_loading", False)
        if browser is self.tabs.currentWidget():
            self.progress_bar.hide()
            self.progress_bar.setValue(0)
            self.update_navigation_actions()

    def update_window_title(self, title):
        title = (title or "").strip()
        if title:
            self.setWindowTitle(f"{title} — {APP_DISPLAY_NAME}")
        else:
            self.setWindowTitle(APP_DISPLAY_NAME)

    def close_tab(self, index):
        if index < 0 or index >= self.tabs.count():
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
        # Let the page intercept auth redirects; external apps still require approval.
        settings.setUnknownUrlSchemePolicy(QWebEngineSettings.UnknownUrlSchemePolicy.AllowAllUnknownUrlSchemes)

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
            # Qt chooses a unique name in this directory; overriding it overwrites files.
            filename = download.downloadFileName()
            # Requests accepted in the same event loop can precede Qt's file creation.
            reserved = {
                os.path.normcase(os.path.join(item.downloadDirectory(), item.downloadFileName()))
                for item in self.active_downloads
            }
            stem, extension = os.path.splitext(filename)
            number = 1
            while os.path.normcase(os.path.join(self.download_dir, filename)) in reserved or os.path.exists(os.path.join(self.download_dir, filename)):
                filename = f"{stem} ({number}){extension}"
                number += 1
            if filename != download.downloadFileName():
                download.setDownloadFileName(filename)

            self.active_downloads.append(download)
            action = QAction(self.download_menu)
            path = os.path.join(download.downloadDirectory(), filename)
            action.setData(path)
            action.triggered.connect(lambda checked=False, folder=os.path.dirname(path): self.open_download_folder(folder))
            self.download_actions[download] = action
            self.download_history.insert(0, action)
            self.download_menu.insertAction(self.download_menu.actions()[1], action)
            download.stateChanged.connect(
                lambda state, active_download=download: self.download_state_changed(
                    state, active_download
                )
            )
            download.receivedBytesChanged.connect(lambda: self.update_download(download))
            download.totalBytesChanged.connect(lambda: self.update_download(download))
            self.update_download(download)
            download.accept()
        except Exception as error:
            action = self.download_actions.get(download)
            if action is not None:
                action.setText(f"{filename.replace('&', '&&')} — Failed to start")
                action.setToolTip(str(error))
                action.setEnabled(False)
            self.forget_download(download)
            try:
                download.cancel()
                download.deleteLater()
            except RuntimeError:
                pass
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
            self.update_download(download)
            if state in (
                QWebEngineDownloadRequest.DownloadState.DownloadCompleted,
                QWebEngineDownloadRequest.DownloadState.DownloadInterrupted,
                QWebEngineDownloadRequest.DownloadState.DownloadCancelled,
            ):
                self.forget_download(download)
                download.deleteLater()
        except RuntimeError:
            self.forget_download(download)

    def update_download(self, download):
        action = self.download_actions.get(download)
        if action is None:
            return
        state = download.state()
        states = QWebEngineDownloadRequest.DownloadState
        if state == states.DownloadCompleted:
            status = "Complete — click to open folder"
        elif state == states.DownloadInterrupted:
            status = f"Failed: {download.interruptReasonString()}"
        elif state == states.DownloadCancelled:
            status = "Cancelled"
        else:
            received, total = download.receivedBytes(), download.totalBytes()
            status = f"Downloading {received / 1048576:.1f} MB"
            if total > 0:
                status += f" / {total / 1048576:.1f} MB ({min(100, received * 100 // total)}%)"
        filename = download.downloadFileName()
        short_name = self.fontMetrics().elidedText(filename, Qt.TextElideMode.ElideMiddle, 280)
        action.setText(f"{short_name} — {status}".replace("&", "&&"))
        action.setToolTip(f"{action.data()}\n{status}")
        action.setEnabled(state == states.DownloadCompleted)
        self.refresh_download_button(f"{filename} — {status}")
        if state in (states.DownloadCompleted, states.DownloadInterrupted, states.DownloadCancelled):
            self.show_status_message(f"{filename} — {status}", 6000)

    def refresh_download_button(self, latest=""):
        if latest:
            self.latest_download_status = latest
        count = len(self.active_downloads)
        label = f"Downloads (Ctrl+J) — {count} in progress" if count else "Downloads (Ctrl+J)"
        self.downloads_button.setText(str(count) if count else "")
        self.downloads_button.setAccessibleName(label)
        self.downloads_button.setToolTip(f"{label}\n{self.latest_download_status}" if self.latest_download_status else label)
        busy = bool(count)
        if self.downloads_button.property("busy") != busy:
            self.downloads_button.setProperty("busy", busy)
            self.downloads_button.style().unpolish(self.downloads_button)
            self.downloads_button.style().polish(self.downloads_button)
        self.download_heading.setText("Recent downloads (this session)" if self.download_history else "No downloads this session")

    def show_downloads(self):
        position = self.downloads_button.mapToGlobal(self.downloads_button.rect().bottomRight())
        position.setX(position.x() - self.download_menu.sizeHint().width())
        self.download_menu.popup(position)

    def open_download_folder(self, folder):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(folder)):
            self.show_status_message("The download folder could not be opened.", 6000)

    def forget_download(self, download):
        if download in self.active_downloads:
            self.active_downloads.remove(download)
        self.download_actions.pop(download, None)
        # Keep all running downloads and the latest 20 finished entries in memory.
        finished = [action for action in self.download_history if action not in self.download_actions.values()]
        for action in finished[20:]:
            self.download_history.remove(action)
            self.download_menu.removeAction(action)
            action.deleteLater()
        self.refresh_download_button()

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

    def open_external_scheme(self, url, user_initiated=False, source_url=None):
        scheme = url.scheme().lower()
        if scheme and scheme not in WEB_SCHEMES:
            web_redirect = source_url is not None and source_url.scheme() in {"http", "https"}
            if not url.isValid() or not (user_initiated or web_redirect) or self.external_prompt_open:
                return True
            origin = "This page"
            if web_redirect:
                origin = source_url.adjusted(
                    QUrl.UrlFormattingOption.RemovePath | QUrl.UrlFormattingOption.RemoveQuery
                    | QUrl.UrlFormattingOption.RemoveFragment | QUrl.UrlFormattingOption.RemoveUserInfo
                ).toDisplayString()
            self.external_prompt_open = True
            try:
                if QMessageBox.question(
                    self, "Open external application?", f"{origin} wants to open a {scheme} link in another application.\n\nAllow this app to open?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                ) == QMessageBox.StandardButton.Yes:
                    if not QDesktopServices.openUrl(url):
                        self.show_status_message("No application could open this link.")
            finally:
                self.external_prompt_open = False
            return True

        return False

    def open_download_url(self, url, page=None):
        (page or self.current_browser().page()).download(url)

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
        settings = dict(self.settings_data, home_page=self.home_page, download_dir=self.download_dir)
        try:
            save_settings(settings)
        except OSError as error:
            self.home_page = self.settings_data["home_page"]
            self.download_dir = self.settings_data["download_dir"]
            QMessageBox.warning(self, "Settings not saved", str(error))
            return False
        self.settings_data = settings
        return True

    def set_current_page_as_home(self):
        current_url = self.current_browser().url().toString()
        if not current_url:
            return

        self.home_page = current_url
        if self.persist_user_settings():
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

        try:
            os.makedirs(selected, exist_ok=True)
        except OSError as error:
            QMessageBox.warning(self, "Download folder unavailable", str(error))
            return
        self.download_dir = selected
        self.persist_user_settings()


def main(argv=None):
    argv = sys.argv if argv is None else argv
    # Website-supplied arguments must never be interpreted as Qt command-line flags.
    app = QApplication([argv[0]])
    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(QIcon(resource_path(*APP_ICON_RELATIVE_PATH)))
    app.setStyleSheet(APP_STYLESHEET)

    instance = None
    try:
        initial_url = get_initial_url(argv)
        instance = BrowserInstance(APP_DATA_DIR, app)
        pending = []
        queue_url = pending.append
        instance.url_received.connect(queue_url)
        if not instance.start_or_forward(initial_url):
            return 0
        window = MiniBrowser(initial_url)
        instance.url_received.disconnect(queue_url)
        instance.url_received.connect(window.open_requested_url)
        window.showMaximized()
        for url in pending:
            window.open_requested_url(url)
        return app.exec()
    except (OSError, ValueError) as error:
        QMessageBox.warning(None, APP_NAME, str(error))
        return 1
    finally:
        if instance is not None:
            instance.close()


if __name__ == "__main__":
    sys.exit(main())
