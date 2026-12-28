import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
import urllib.parse

from PyQt6 import sip
from PyQt6.QtCore import QDir, QEvent, QLocale, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
)
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest,
    QWebEnginePage,
    QWebEnginePermission,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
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

from app_version import APP_VERSION
from browser_instance import BrowserInstance, valid_launch_url
from tec_relay import start_relay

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
CHATGPT_URL = "https://chatgpt.com/"
CLAUDE_URL = "https://claude.ai/"
# Web services with a toolbar button: the name their tabs show and the only host that counts as theirs.
WEB_SERVICES = (("ChatGPT", "chatgpt.com"), ("Claude", "claude.ai"))
APP_NAME = "MiniBrowser"
APP_DISPLAY_NAME = f"{APP_NAME} {APP_VERSION}"
APP_DATA_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "MiniBrowser",
)
PROFILE_DIR = os.path.join(APP_DATA_DIR, "profile")
CACHE_DIR = os.path.join(APP_DATA_DIR, "cache")
SETTINGS_FILE = os.path.join(APP_DATA_DIR, "settings.json")
CLEAR_SITE_DATA_FILE = os.path.join(APP_DATA_DIR, "clear-site-data.requested")
ERROR_LOG_FILE = os.path.join(APP_DATA_DIR, "error.log")
ERROR_LOG_LIMIT = 256 * 1024
WEB_SCHEMES = {"http", "https", "file", "view-source", "about", "data", "blob"}
APP_ICON_RELATIVE_PATH = ("assets", "minibrowser.ico")
LAUNCHER_WIDTH = 36
NARROW_LAUNCHER_WIDTH = 28
DOWNLOAD_PATH_MARKERS = (
    "/api/desktop/",
)
SEARCH_URL_TEMPLATE = "https://www.google.com/search?q={query}"
# The same steps as Chromium. Qt WebEngine accepts factors from 0.25 to 5.
ZOOM_LEVELS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0)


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

QToolBar#NavigationToolBar {
    padding: 4px;
    spacing: 2px;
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

QToolBar#BookmarksToolBar {
    background-color: #fafbfc;
    padding: 2px 6px;
    spacing: 2px;
}

QToolBar#BookmarksToolBar QToolButton {
    padding: 3px 8px;
    font-size: 12px;
}

QToolButton#DownloadsButton[busy="true"] {
    background-color: #dbeafe;
    color: #174ea6;
}

QToolBar QToolButton[launcher="true"] {
    background-color: #ffffff;
    border: 1px solid #d7dfeb;
    padding: 5px;
}

QToolBar QToolButton[launcher="true"]:hover {
    background-color: #e6eefb;
}

QToolBar QToolButton[launcher="true"]:pressed {
    background-color: #cadaf4;
}

QToolBar QToolButton[launcher="true"]:focus {
    border-color: #386cb0;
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
    background-color: #e6e9ef;
    color: #1a1d21;
    padding: 8px 15px;
    margin-right: 3px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    min-width: 80px;
    max-width: 220px;
}

QTabBar::tab:hover {
    background-color: #dbe5f4;
}

QTabBar::tab:selected {
    background-color: #ffffff;
    color: #184982;
    border-top: 2px solid #386cb0;
    padding-top: 6px;
}

QTabBar#BrowserTabBar::close-button {
    image: url(mbicons:tab-close.svg);
    width: 20px;
    height: 20px;
    border-radius: 10px;
}

QTabBar#BrowserTabBar::close-button:hover {
    background-color: #cdd8e8;
}

QWidget#FindBar {
    background-color: #ffffff;
    border-top: 1px solid #e0e2e6;
}

QWidget#FindBar QLabel {
    color: #5a6270;
    font-size: 12px;
}

QWidget#FindBar QToolButton {
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px;
}

QWidget#FindBar QToolButton:hover {
    background-color: #e8ecf3;
}

QLabel#FullScreenNote {
    background-color: #202124;
    color: #ffffff;
    border: 1px solid #5f6368;
    border-radius: 8px;
    padding: 10px 18px;
    font-size: 14px;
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


def toolbar_icon(glyph, fallback, color="#374151"):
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
    painter.setPen(QColor(color))
    painter.drawText(0, 0, 20, 20, Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return QIcon(pixmap)


def service_logo(name):
    """A service's own mark. The 96-pixel picture stays sharp on displays scaled up to 400%."""
    return QIcon(QPixmap(resource_path("assets", "logos", f"{name.lower()}.png")))


def plain_tooltip(text):
    """Show page titles, bookmark names and file names literally.

    Qt renders a tooltip that looks like HTML as rich text, and rich text
    opens the files that its image tags name.
    """
    if not Qt.mightBeRichText(text):
        return text
    return f"<p style='white-space:pre'>{html.escape(text, quote=False)}</p>"


def next_zoom(current, step):
    """The nearest preset above (step > 0) or below the current zoom factor."""
    if step > 0:
        return next((level for level in ZOOM_LEVELS if level > current + 0.005), ZOOM_LEVELS[-1])
    return next((level for level in reversed(ZOOM_LEVELS) if level < current - 0.005), ZOOM_LEVELS[0])


def clear_requested_site_data(seconds=5):
    """Delete the web profile and cache if the user asked for it. Call before any page opens the profile."""
    if not os.path.exists(CLEAR_SITE_DATA_FILE):
        return False
    for folder in (PROFILE_DIR, CACHE_DIR):
        deadline = time.monotonic() + seconds
        while os.path.lexists(folder):
            try:
                shutil.rmtree(folder)
            except OSError as error:
                # Web processes of the window that just closed can hold their files for a moment.
                if time.monotonic() >= deadline:
                    raise OSError(
                        "Saved sign-ins could not be deleted. Close any remaining MiniBrowser "
                        f"processes and start MiniBrowser again.\n\n{error}"
                    ) from error
                time.sleep(0.1)
    # Removed last, so that an interrupted deletion continues at the next start.
    os.remove(CLEAR_SITE_DATA_FILE)
    return True


def site_address(url):
    """The scheme, host and port of an address, with an international host name in its ASCII form."""
    return url.adjusted(
        QUrl.UrlFormattingOption.RemovePath | QUrl.UrlFormattingOption.RemoveQuery
        | QUrl.UrlFormattingOption.RemoveFragment | QUrl.UrlFormattingOption.RemoveUserInfo
    ).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def may_ask_for_clipboard(origin):
    """Sites need HTTPS. Pages served by this computer do not leave it."""
    return bool(origin.host()) and (
        origin.scheme() == "https"
        or origin.scheme() == "http" and origin.host() in {"localhost", "127.0.0.1", "::1"}
    )


def log_unhandled_error(kind, trace, path=None):
    """Append where an unexpected error happened. Returns False if the log is not writable."""
    path = path or ERROR_LOG_FILE
    lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {APP_DISPLAY_NAME}  {kind.__name__}"]
    # The message can hold a page address, file name or CLI output. Record the location only.
    lines += [f"  {os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}"
              for frame in traceback.extract_tb(trace)[-12:]]
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        recent = os.path.exists(path) and os.path.getsize(path) < ERROR_LOG_LIMIT
        with open(path, "a" if recent else "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n\n")
    except OSError:
        return False
    return True


def report_unhandled_error(kind, error, trace):
    """PyQt ends the process when a slot raises. Keep tabs, downloads and CLI sessions alive instead."""
    sys.__excepthook__(kind, error, trace)
    if not issubclass(kind, Exception):
        return
    saved = log_unhandled_error(kind, trace)
    note = f"An unexpected error was recorded in {ERROR_LOG_FILE}." if saved else "An unexpected error occurred."
    for window in QApplication.topLevelWidgets():
        if isinstance(window, MiniBrowser):
            window.show_status_message(f"{note} Restart MiniBrowser if something stops responding.", 10000)


def is_service_url(url, host):
    # Compare the entire authority, including any userinfo and non-standard port.
    return (url.isValid() and url.scheme() == "https"
            and url.authority(QUrl.ComponentFormattingOption.FullyEncoded) in (host, host + ":443"))


def is_chatgpt_url(url):
    return is_service_url(url, "chatgpt.com")


def is_claude_url(url):
    return is_service_url(url, "claude.ai")


def web_service(url):
    """The name of the service whose own page this address is, or ""."""
    return next((name for name, host in WEB_SERVICES if is_service_url(url, host)), "")


def service_tab_title(name, title):
    """The service's name, then what its page title says beyond that name."""
    rest = title.strip()
    for mark in (" - ", " | ", " · "):
        if rest.casefold().endswith((mark + name).casefold()):
            rest = rest[:-len(mark + name)].rstrip()
    return name if not rest or rest.casefold() == name.casefold() else f"{name} · {rest}"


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


BOOKMARK_SCHEMES = {"http", "https", "file"}


def clean_bookmarks(raw):
    if not isinstance(raw, list):
        return []
    cleaned = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = item.get("url", "")
        if not isinstance(url, str) or "\0" in url:
            continue
        url = url.strip()
        parsed = QUrl(url)
        if not url or not parsed.isValid() or parsed.scheme().lower() not in BOOKMARK_SCHEMES:
            continue
        if url in seen:
            continue
        seen.add(url)
        title = item.get("title", "")
        title = title.strip() if isinstance(title, str) and "\0" not in title else ""
        cleaned.append({"title": title or parsed.host() or url, "url": url})
    return cleaned


def default_settings():
    return {
        "home_page": START_URL,
        "download_dir": DEFAULT_DOWNLOAD_DIR,
        "bookmarks": [],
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
        settings["bookmarks"] = clean_bookmarks(loaded.get("bookmarks"))
        if loaded.get("antigravity_tab") in ("active", "background"):
            settings["antigravity_tab"] = loaded["antigravity_tab"]

    return settings


def save_settings(settings, path=SETTINGS_FILE):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clean_settings = default_settings()
    clean_settings.update(settings or {})
    clean_settings["bookmarks"] = clean_bookmarks(clean_settings.get("bookmarks"))
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(path), delete=False) as handle:
            temp_path = handle.name
            json.dump(clean_settings, handle, indent=2, ensure_ascii=False)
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


class FindEdit(QLineEdit):
    """The find field keeps Enter and Esc for itself, ahead of the window shortcuts.

    As in Chromium, Esc closes the bar only from here. Elsewhere the key keeps its meaning.
    """

    step = pyqtSignal(bool)
    dismissed = pyqtSignal()

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.dismissed.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.step.emit(bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        else:
            super().keyPressEvent(event)


class FullScreenNote(QLabel):
    """Says who filled the screen and how to leave, as browsers do when the window frame disappears."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FullScreenNote")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.hide)
        window.installEventFilter(self)
        self.hide()

    def announce(self, origin):
        self.ensurePolished()
        # The end of a host name says whose site it is. Shorten a long one from the left.
        host = self.fontMetrics().elidedText(origin.host(), Qt.TextElideMode.ElideLeft, 360)
        self.setText(f"{host} is now full screen. Press Esc to exit." if host else "Press Esc to exit full screen.")
        self.place()
        self.show()
        self.raise_()
        self.timer.start()

    def dismiss(self):
        self.timer.stop()
        self.hide()

    def place(self):
        self.adjustSize()
        self.move(max(0, (self.parentWidget().width() - self.width()) // 2), 32)

    def eventFilter(self, watched, event):
        # The window reaches its fullscreen size after the note is shown.
        if event.type() == QEvent.Type.Resize and not self.isHidden():
            self.place()
        return False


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


class BookmarkButton(QToolButton):
    """A bookmark bar button that opens in a new tab when middle-clicked."""

    def __init__(self, on_middle_click, parent=None):
        super().__init__(parent)
        self._on_middle_click = on_middle_click

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton and self.rect().contains(event.pos()):
            self._on_middle_click()
            return
        super().mouseReleaseEvent(event)


class NewTabCorner(QWidget):
    def sizeHint(self):
        size = super().sizeHint()
        tabs = self.parentWidget()
        if tabs is not None:
            # Fill unused strip space so the button sits directly after the tabs.
            size.setWidth(max(size.width(), tabs.width() - tabs.tabBar().sizeHint().width()))
        return size


class DownloadPage(QWebEnginePage):
    def __init__(self, browser_window, profile=None, parent=None):
        if profile is None:
            profile = QWebEngineProfile.defaultProfile()
        super().__init__(profile, parent or browser_window)
        self.browser_window = browser_window
        self.permissionRequested.connect(self.handle_permission_request)

    def handle_permission_request(self, permission):
        if permission.permissionType() == QWebEnginePermission.PermissionType.ClipboardReadWrite:
            # The signal's object does not outlive this call, and the answer comes later.
            self.browser_window.queue_clipboard_request(self, QWebEnginePermission(permission))

    def createWindow(self, window_type):
        if window_type == QWebEnginePage.WebWindowType.WebBrowserTab:
            return self.browser_window.create_tab(url=None, switch=True, load_default=False).page()
        if window_type == QWebEnginePage.WebWindowType.WebBrowserBackgroundTab:
            return self.browser_window.create_tab(url=None, switch=False, load_default=False).page()
        return self.browser_window.create_popup_page()

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        user_initiated = is_main_frame and nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
        source_url = self.url() if is_main_frame else QUrl()
        if self.browser_window.open_external_scheme(url, user_initiated, source_url):
            return False

        # Requesting the address again would turn a submitted form into a plain GET without its fields.
        submitted = nav_type == QWebEnginePage.NavigationType.NavigationTypeFormSubmitted
        if is_main_frame and not submitted and self.browser_window.looks_like_download(url):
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
        self.setWindowTitle(APP_NAME)
        self.resize(1100, 800)

        self.browser = BrowserView(browser_window, self)
        self.setCentralWidget(self.browser)

        page = DownloadPage(browser_window, profile, self.browser)
        self.browser.setPage(page)
        browser_window.configure_settings(self.browser.settings())
        page.linkHovered.connect(browser_window.handle_link_hovered)
        page.windowCloseRequested.connect(self.close)
        page.fullScreenRequested.connect(self.handle_fullscreen_request)

        self.browser.titleChanged.connect(self.update_title)
        self.browser.urlChanged.connect(self.update_title)

        # Enabled in fullscreen only, so that pages receive Esc at other times.
        self.exit_fullscreen_action = QAction(self)
        self.exit_fullscreen_action.setShortcut(QKeySequence("Escape"))
        self.exit_fullscreen_action.setEnabled(False)
        self.exit_fullscreen_action.triggered.connect(self.leave_fullscreen)
        self.addAction(self.exit_fullscreen_action)
        self.fullscreen_note = FullScreenNote(self)
        self._page_fullscreen = False
        self._state_before_fullscreen = Qt.WindowState.WindowNoState

    def handle_fullscreen_request(self, request):
        request.accept()
        if not request.toggleOn():
            self.leave_fullscreen()
        elif not self._page_fullscreen:
            self._page_fullscreen = True
            self._state_before_fullscreen = self.windowState()
            self.showFullScreen()
            self.exit_fullscreen_action.setEnabled(True)
            self.fullscreen_note.announce(request.origin())

    def leave_fullscreen(self):
        if not self._page_fullscreen:
            return
        self._page_fullscreen = False
        self.exit_fullscreen_action.setEnabled(False)
        self.fullscreen_note.dismiss()
        # The window returns even if the page does not answer. Harmless when the page has already left.
        self.browser.triggerPageAction(QWebEnginePage.WebAction.ExitFullScreen)
        if self._state_before_fullscreen & Qt.WindowState.WindowMaximized:
            self.showMaximized()
        else:
            self.showNormal()

    def update_title(self, _value=None):
        title = (self.browser.title() or "").strip()
        host = self.browser.url().host() or self.browser.url().toString()
        self.setWindowTitle(f"{title or host} — {APP_NAME}" if (title or host) else APP_NAME)


class MiniBrowser(QMainWindow):
    def __init__(self, initial_url=None, *, watch_cli=False):
        super().__init__()
        self.setObjectName("MiniBrowser")
        # Whether the Antigravity tab may ask its CLI for quota and versions without a click.
        self.watch_cli = watch_cli
        QDir.setSearchPaths("mbicons", [resource_path("assets")])
        self.antigravity_tab = None
        self.codex_tab = None
        self._recent_web_tabs = []
        self._active_tab = None
        self._find_view = None
        self._find_request = None
        self.fullscreen_view = None
        self._hidden_for_fullscreen = []
        self._state_before_fullscreen = Qt.WindowState.WindowNoState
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
        self.clipboard_requests = []
        self.clipboard_prompt_open = False
        self.settings_data = load_settings()
        self.home_page = self.settings_data["home_page"]
        self.download_dir = self.settings_data["download_dir"]
        self.bookmarks = clean_bookmarks(self.settings_data.get("bookmarks"))
        self.bookmarks_bar_visible = True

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
        # Clipboard access lasts until MiniBrowser closes. There is no list to withdraw it from.
        profile.setPersistentPermissionsPolicy(
            QWebEngineProfile.PersistentPermissionsPolicy.StoreInMemory
        )
        configure_profile_headers(profile)
        profile.downloadRequested.connect(self.handle_download)
        self.profile = profile
        QApplication.instance().aboutToQuit.connect(self.shutdown_profile)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("BrowserTabs")
        self.tabs.setTabBar(TabBar(self.close_tab, self.tabs))
        self.tabs.tabBar().setObjectName("BrowserTabBar")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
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
        # Loading or switching tabs must not move the tab strip under the pointer.
        progress_size = self.progress_bar.sizePolicy()
        progress_size.setRetainSizeWhenHidden(True)
        self.progress_bar.setSizePolicy(progress_size)
        self.progress_bar.hide()

        central_widget = QWidget()
        central_layout = QVBoxLayout(central_widget)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self.progress_bar)
        central_layout.addWidget(self.tabs)
        central_layout.addWidget(self.create_find_bar())
        self.setCentralWidget(central_widget)
        self.fullscreen_note = FullScreenNote(self)

        self.status_bar = self.statusBar()
        self.status_bar.setObjectName("BrowserStatus")
        self.menuBar().setObjectName("BrowserMenu")

        self.create_actions()
        self.create_toolbar()
        self.create_menus()
        self.refresh_bookmarks()
        self.create_tab(normalize_url(initial_url or self.home_page))
        previous = self.settings_data.get("antigravity_tab")
        if previous:
            self._open_agent(codex=False, switch=previous == "active" and not initial_url)

    def _remember_antigravity(self, *, closing_tab=False):
        if self.antigravity_tab is None:
            return
        state = "active" if self.tabs.currentWidget() is self.antigravity_tab else "background"
        if closing_tab:
            state = None
        if self.settings_data.get("antigravity_tab") != state:
            if state:
                self.settings_data["antigravity_tab"] = state
            else:
                self.settings_data.pop("antigravity_tab", None)
            self.persist_user_settings()

    def closeEvent(self, event):
        # Do not tear down either workspace if another one vetoes window closure.
        panels = self.agent_panels()
        if not self.confirm_abandon_downloads() or not all(panel.can_close() for panel in panels):
            event.ignore()
            return
        self._remember_antigravity()
        for panel in panels:
            self.shutdown_agent(panel)
        # Close owned child windows so they do not keep the profile lock alive after exit.
        for window in list(self.popup_windows) + list(self.source_windows):
            window.close()
        super().closeEvent(event)

    def confirm_abandon_downloads(self):
        count = len(self.active_downloads)
        if not count:
            return True
        return QMessageBox.question(
            self, "Downloads in progress",
            f"{count} download{'s are' if count > 1 else ' is'} still in progress.\n\n"
            "Close MiniBrowser and stop downloading?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def shutdown_profile(self):
        # Pages must be destroyed before their disk profile is flushed on exit.
        self._remember_antigravity()
        for panel in self.agent_panels():
            self.shutdown_agent(panel)
        for page in self.findChildren(QWebEnginePage):
            sip.delete(page)
        if not sip.isdeleted(self.profile):
            sip.delete(self.profile)

    def launcher_action(self, icon, name, shortcut, callback):
        action = QAction(icon, name, self)
        action.setShortcut(QKeySequence(shortcut))
        action.setAutoRepeat(False)
        action.setToolTip(f"Open {name} ({shortcut})")
        action.triggered.connect(callback)
        return action

    def create_actions(self):
        self.back_action = QAction(
            toolbar_icon("\ue72b", QStyle.StandardPixmap.SP_ArrowBack), "Back", self
        )
        self.back_action.setShortcut(QKeySequence("Alt+Left"))
        self.back_action.setToolTip("Go back (Alt+Left)")
        self.back_action.triggered.connect(lambda: self.trigger_browser_action(QWebEnginePage.WebAction.Back))

        self.forward_action = QAction(
            toolbar_icon("\ue72a", QStyle.StandardPixmap.SP_ArrowForward), "Forward", self
        )
        self.forward_action.setShortcut(QKeySequence("Alt+Right"))
        self.forward_action.setToolTip("Go forward (Alt+Right)")
        self.forward_action.triggered.connect(lambda: self.trigger_browser_action(QWebEnginePage.WebAction.Forward))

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

        self.bookmark_empty_icon = toolbar_icon("\ue734", QStyle.StandardPixmap.SP_DialogSaveButton)
        self.bookmark_filled_icon = toolbar_icon("\ue735", QStyle.StandardPixmap.SP_DialogApplyButton, "#4d88ff")
        self.bookmark_action = QAction(self.bookmark_empty_icon, "Bookmark This Page", self)
        self.bookmark_action.setShortcut(QKeySequence("Ctrl+D"))
        self.bookmark_action.setToolTip("Bookmark this page (Ctrl+D)")
        self.bookmark_action.triggered.connect(self.toggle_current_bookmark)

        self.toggle_bookmarks_bar_action = QAction("Show Bookmarks Bar", self)
        self.toggle_bookmarks_bar_action.setCheckable(True)
        self.toggle_bookmarks_bar_action.setChecked(True)
        self.toggle_bookmarks_bar_action.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.toggle_bookmarks_bar_action.toggled.connect(self.set_bookmarks_bar_visible)

        self.new_tab_action = QAction(toolbar_icon("\ue710", QStyle.StandardPixmap.SP_FileIcon), "New Tab", self)
        self.new_tab_action.setShortcut(QKeySequence("Ctrl+T"))
        self.new_tab_action.setToolTip("New tab (Ctrl+T)")
        self.new_tab_action.triggered.connect(lambda: self.create_tab(self.home_page))

        self.service_icons = {name: service_logo(name) for name in ("ChatGPT", "Claude", "Codex", "Antigravity")}
        self.agent_icon = self.service_icons["Antigravity"]
        self.codex_icon = self.service_icons["Codex"]
        self.web_icon = toolbar_icon("\ue774", QStyle.StandardPixmap.SP_ArrowBack, "#1d4d89")
        self.chatgpt_action = self.launcher_action(
            self.service_icons["ChatGPT"], "ChatGPT", "Ctrl+Shift+G", self.open_chatgpt
        )
        self.claude_action = self.launcher_action(
            self.service_icons["Claude"], "Claude", "Ctrl+Shift+L", self.open_claude
        )
        self.codex_action = self.launcher_action(
            self.codex_icon, "Codex", "Ctrl+Shift+K", lambda: self.switch_agent_web(codex=True)
        )
        self.antigravity_action = self.launcher_action(
            self.agent_icon, "Antigravity", "Ctrl+Shift+A", self.switch_agent_web
        )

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

        # Esc belongs to the page. This action is enabled only while it has something to stop.
        self.stop_action = QAction("Stop Loading", self)
        self.stop_action.setShortcut(QKeySequence("Escape"))
        self.stop_action.triggered.connect(self.handle_escape)
        self.addAction(self.stop_action)

        self.find_action = QAction("Find in Page...", self)
        self.find_action.setShortcut(QKeySequence("Ctrl+F"))
        self.find_action.triggered.connect(self.show_find_bar)
        self.find_next_action = QAction("Find Next", self)
        self.find_next_action.setShortcut(QKeySequence("F3"))
        self.find_next_action.triggered.connect(lambda: self.find_step(False))
        self.find_previous_action = QAction("Find Previous", self)
        self.find_previous_action.setShortcut(QKeySequence("Shift+F3"))
        self.find_previous_action.triggered.connect(lambda: self.find_step(True))

        self.zoom_in_action = QAction("Zoom In", self)
        self.zoom_in_action.setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        self.zoom_in_action.triggered.connect(lambda: self.change_zoom(1))
        self.zoom_out_action = QAction("Zoom Out", self)
        self.zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self.zoom_out_action.triggered.connect(lambda: self.change_zoom(-1))
        self.zoom_reset_action = QAction("Actual Size", self)
        self.zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self.zoom_reset_action.triggered.connect(lambda: self.change_zoom(0))
        self.web_view_actions = (
            self.find_action, self.find_next_action, self.find_previous_action,
            self.zoom_in_action, self.zoom_out_action, self.zoom_reset_action,
        )
        # Added to the window as well, so that the shortcuts do not depend on a visible menu bar.
        self.addActions(self.web_view_actions)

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
        self.url_bar.setMinimumWidth(84)
        self.url_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.url_bar.returnPressed.connect(self.navigate_to_url)
        self.url_widget = navbar.addWidget(self.url_bar)
        navbar.addAction(self.bookmark_action)

        self.download_menu = QMenu(self)
        self.download_menu.setToolTipsVisible(True)
        self.download_heading = self.download_menu.addAction("No downloads this session")
        self.download_heading.setEnabled(False)
        self.download_separator = self.download_menu.addSeparator()
        self.cancel_downloads_action = self.download_menu.addAction("Cancel downloads in progress", self.cancel_active_downloads)
        self.cancel_downloads_action.setVisible(False)
        self.download_menu.addAction("Open downloads folder", lambda: self.open_download_folder(self.download_dir))
        self.downloads_button = QToolButton(navbar)
        self.downloads_button.setObjectName("DownloadsButton")
        self.downloads_button.setIcon(toolbar_icon("\ue896", QStyle.StandardPixmap.SP_ArrowDown))
        self.downloads_button.setIconSize(QSize(20, 20))
        self.downloads_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.downloads_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.downloads_button.setMenu(self.download_menu)
        self.downloads_button.setMinimumSize(36, 36)
        self.downloads_widget = navbar.addWidget(self.downloads_button)
        self.downloads_action = QAction("Downloads", self)
        self.downloads_action.setShortcut(QKeySequence("Ctrl+J"))
        self.downloads_action.triggered.connect(self.show_downloads)
        self.addAction(self.downloads_action)
        self.refresh_download_button()

        self.launchers = []
        self.chatgpt_button = self.add_launcher(navbar, self.chatgpt_action)
        self.claude_button = self.add_launcher(navbar, self.claude_action)
        self.codex_button = self.add_launcher(navbar, self.codex_action)
        self.antigravity_button = self.add_launcher(navbar, self.antigravity_action)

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

        for action in (self.back_action, self.forward_action, self.reload_action, self.home_action, self.bookmark_action):
            navbar.widgetForAction(action).setFixedSize(34, 36)

        self.navbar = navbar

        self.addToolBarBreak()
        self.bookmarks_bar = QToolBar("Bookmarks")
        self.bookmarks_bar.setObjectName("BookmarksToolBar")
        self.bookmarks_bar.setMovable(False)
        self.bookmarks_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.bookmarks_bar.hide()
        self.addToolBar(self.bookmarks_bar)

    def add_launcher(self, navbar, action):
        navbar.addAction(action)
        button = navbar.widgetForAction(action)
        button.setObjectName(action.text() + "Button")
        button.setProperty("launcher", True)
        button.setAccessibleName(f"Open {action.text()}")
        # The service's own mark stands for its name. The tooltip and the File menu spell the name out.
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setFixedSize(LAUNCHER_WIDTH, 36)
        self.launchers.append(button)
        return button

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "navbar"):
            return
        # Preserve the address field and all launchers at small logical widths.
        # Removing actions from the toolbar leaves their menus and shortcuts intact.
        width = event.size().width()
        for action, anchor, minimum in (
            (self.home_action, self.url_widget, 410),
            (self.bookmark_action, self.downloads_widget, 450),
        ):
            if width < minimum and action in self.navbar.actions():
                self.navbar.removeAction(action)
            elif width >= minimum and action not in self.navbar.actions():
                self.navbar.insertAction(anchor, action)
                self.navbar.widgetForAction(action).setFixedSize(34, 36)
        self.downloads_widget.setVisible(width >= 500)
        self.downloads_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if width < 600 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # The four launchers at full width leave the address field no room in the smallest windows.
        for button in self.launchers:
            button.setFixedWidth(NARROW_LAUNCHER_WIDTH if width < 360 else LAUNCHER_WIDTH)
        self.url_bar.setMinimumWidth(64 if width < 450 else 84)

    def create_menus(self):
        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction(self.new_tab_action)
        file_menu.addAction(self.chatgpt_action)
        file_menu.addAction(self.claude_action)
        file_menu.addAction(self.codex_action)
        file_menu.addAction(self.antigravity_action)
        file_menu.addAction(self.close_tab_action)
        file_menu.addSeparator()
        file_menu.addAction(self.exit_action)

        view_menu = self.menuBar().addMenu("View")
        view_menu.addAction(self.reload_action)
        view_menu.addAction(self.page_source_action)
        view_menu.addSeparator()
        view_menu.addAction(self.find_action)
        view_menu.addAction(self.find_next_action)
        view_menu.addAction(self.find_previous_action)
        view_menu.addSeparator()
        view_menu.addAction(self.zoom_in_action)
        view_menu.addAction(self.zoom_out_action)
        view_menu.addAction(self.zoom_reset_action)
        view_menu.addSeparator()
        view_menu.addAction(self.focus_url_action)
        view_menu.addAction(self.downloads_action)

        self.bookmarks_menu = self.menuBar().addMenu("Bookmarks")
        self.bookmarks_menu.setToolTipsVisible(True)
        self.remove_bookmark_menu = QMenu("Remove Bookmark", self)

        settings_menu = self.menuBar().addMenu("Settings")
        settings_menu.addAction(self.home_action)

        self.set_current_home_action = QAction("Set Current Page as Home", self)
        self.set_current_home_action.triggered.connect(self.set_current_page_as_home)
        settings_menu.addAction(self.set_current_home_action)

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

        settings_menu.addSeparator()
        self.clear_sign_ins_action = QAction("Clear Saved Sign-ins...", self)
        self.clear_sign_ins_action.triggered.connect(self.clear_saved_sign_ins)
        settings_menu.addAction(self.clear_sign_ins_action)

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

    def previous_web_tab(self, matches=None):
        # Keep references to pages, not tab indices. Tabs may have been dragged,
        # closed, or opened in the background without ever receiving focus.
        for page in reversed(self._recent_web_tabs):
            if matches is None or matches(page.url()):
                return page
        for index in range(self.tabs.count()):
            page = self.tabs.widget(index)
            if isinstance(page, BrowserView) and (matches is None or matches(page.url())):
                return page
        return None

    def focus_web_tab(self, page, fallback_url):
        if page is None:
            page = self.create_tab(fallback_url)
        else:
            self.tabs.setCurrentWidget(page)
        page.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return page

    def open_chatgpt(self):
        # Reuse a conversation without navigating away, reloading or inspecting its contents.
        return self.focus_web_tab(self.previous_web_tab(is_chatgpt_url), CHATGPT_URL)

    def open_claude(self):
        return self.focus_web_tab(self.previous_web_tab(is_claude_url), CLAUDE_URL)

    def agent_panels(self):
        return tuple(panel for panel in (self.antigravity_tab, self.codex_tab) if panel is not None)

    def switch_agent_web(self, *, codex=False):
        panel = self.codex_tab if codex else self.antigravity_tab
        if panel is not None and self.tabs.currentWidget() is panel:
            self.focus_web_tab(self.previous_web_tab(), self.home_page)
        else:
            self._open_agent(codex=codex)

    def update_tab_switch(self):
        for panel, action, button, icon, name in (
            (self.antigravity_tab, self.antigravity_action, self.antigravity_button, self.agent_icon, "Antigravity"),
            (self.codex_tab, self.codex_action, self.codex_button, self.codex_icon, "Codex"),
        ):
            if panel is not None and self.tabs.currentWidget() is panel:
                existing = self.previous_web_tab() is not None
                action.setIcon(self.web_icon)
                action.setText("웹 탭으로" if existing else "새 웹 탭")
                tip = "마지막으로 보던 웹 탭으로 돌아가기" if existing else "새 웹 탭 열기"
            else:
                action.setIcon(icon)
                action.setText(name)
                tip = f"Open {name}"
            button.setAccessibleName(tip)
            action.setToolTip(f"{tip} ({action.shortcut().toString()})")

    def open_antigravity(self):
        return self._open_agent(codex=False)

    def open_codex(self):
        return self._open_agent(codex=True)

    def _open_agent(self, *, codex, switch=True):
        # Restoring the panel only shows its saved list. Starting a CLI needs a local action.
        panel = self.codex_tab if codex else self.antigravity_tab
        if panel is None:
            name = "Codex" if codex else "Antigravity"
            try:
                if codex:
                    from codex_tab import CodexTab

                    self.codex_tab = panel = CodexTab(self.tabs)
                else:
                    from antigravity_tab import AntigravityTab

                    self.antigravity_tab = panel = AntigravityTab(self.tabs)
                    if self.watch_cli:
                        panel.keep_current()
            except (ImportError, OSError) as error:
                QMessageBox.warning(self, name, f"{name} 탭을 열 수 없습니다.\n{error}")
                return None
            icon = self.codex_icon if codex else self.agent_icon
            index = self.tabs.insertTab(self.tabs.currentIndex() + 1, panel, icon, name)
            self.tabs.setTabToolTip(index, name)
            panel.setProperty("tab_title", name)
            panel.titleChanged.connect(self.agent_title_changed)
        if switch:
            self.tabs.setCurrentWidget(panel)
            panel.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return panel

    def agent_title_changed(self, title):
        panel = self.sender()
        if panel not in self.agent_panels():
            return
        title = title.strip() or ("Codex" if panel is self.codex_tab else "Antigravity")
        index = self.tabs.indexOf(panel)
        panel.setProperty("tab_title", title)
        self.tabs.setTabText(index, title.replace("&", "&&"))
        self.tabs.setTabToolTip(index, plain_tooltip(title))
        if self.tabs.currentWidget() is panel:
            self.update_window_title(title)

    def shutdown_antigravity(self):
        self.shutdown_agent(self.antigravity_tab)

    def shutdown_codex(self):
        self.shutdown_agent(self.codex_tab)

    def shutdown_agent(self, panel):
        if panel not in self.agent_panels():
            return
        if panel is self.antigravity_tab:
            self.antigravity_tab = None
        else:
            self.codex_tab = None
        panel.shutdown()
        self.tabs.removeTab(self.tabs.indexOf(panel))
        panel.deleteLater()

    def create_tab(self, url=None, switch=True, load_default=True):
        browser = BrowserView(self, self.tabs)
        page = DownloadPage(self, self.profile, browser)
        browser.setPage(page)
        self.configure_settings(browser.settings())
        page.linkHovered.connect(self.handle_link_hovered)

        index = self.tabs.addTab(browser, "New Tab")
        if switch:
            self.tabs.setCurrentIndex(index)
        elif self.tabs.currentWidget() in self.agent_panels():
            self.update_tab_switch()

        browser.urlChanged.connect(lambda changed_url, view=browser: self.tab_url_changed(view, changed_url))
        browser.titleChanged.connect(lambda title, view=browser: self.tab_title_changed(view, title))
        browser.iconChanged.connect(lambda icon, view=browser: self.tab_icon_changed(view, icon))
        browser.loadStarted.connect(lambda view=browser: self.tab_load_started(view))
        browser.loadProgress.connect(lambda value, view=browser: self.tab_load_progress(view, value))
        browser.loadFinished.connect(lambda ok, view=browser: self.tab_load_finished(view, ok))
        page.windowCloseRequested.connect(lambda view=browser: self.close_requested_tab(view))
        page.fullScreenRequested.connect(lambda request, view=browser: self.handle_fullscreen_request(view, request))
        # Ctrl+wheel changes the zoom inside Qt WebEngine. Report that as well.
        page.zoomFactorChanged.connect(lambda factor, view=browser: self.zoom_changed(view, factor))
        if url or load_default:
            browser.setUrl(QUrl(normalize_url(url or self.home_page)))
        return browser

    def current_browser(self):
        browser = self.tabs.currentWidget()
        return browser if isinstance(browser, BrowserView) else None

    def trigger_browser_action(self, action):
        browser = self.current_browser()
        if browser is not None:
            browser.triggerPageAction(action)

    def current_tab_changed(self, index):
        widget = self.tabs.widget(index)
        # Reordering tabs or closing a preceding tab can change only the index.
        if widget is self._active_tab:
            return
        self._active_tab = widget
        # A search and a fullscreen video belong to the tab that was left.
        searching = self.focusWidget() is self.find_edit
        self.hide_find_bar(focus=False)
        if self.fullscreen_view is not None:
            self.leave_fullscreen()
        native = widget in self.agent_panels()
        self.status_bar.clearMessage()
        # A shortcut from the URL field must never leave a prompt in web search.
        if widget is not None and (native or searching or self.focusWidget() is self.url_bar):
            widget.setFocus(Qt.FocusReason.OtherFocusReason)
        self.url_bar.setPlaceholderText("새 웹 탭에서 검색 또는 주소 열기" if native else "Search or enter address")
        browser = self.current_browser()
        if browser is not None:
            if browser in self._recent_web_tabs:
                self._recent_web_tabs.remove(browser)
            self._recent_web_tabs.append(browser)
            self.update_url(browser.url())
            self.update_window_title(browser.title())
            if browser.property("is_loading"):
                self.progress_bar.setValue(0)
                self.progress_bar.setVisible(self.fullscreen_view is None)
            else:
                self.progress_bar.hide()
        else:
            self.url_bar.clear()
            self.update_window_title((widget.property("tab_title") or "") if native else "")
            self.progress_bar.hide()
        self.update_tab_switch()
        self.update_navigation_actions()

    def update_navigation_actions(self):
        browser = self.current_browser()
        self.back_action.setEnabled(browser is not None and browser.history().canGoBack())
        self.forward_action.setEnabled(browser is not None and browser.history().canGoForward())
        for action in (self.page_source_action, self.set_current_home_action, self.reload_action, *self.web_view_actions):
            action.setEnabled(browser is not None)
        loading = browser is not None and bool(browser.property("is_loading"))
        # While idle, Esc must reach the page: dialogs, editors and players close with it.
        self.stop_action.setEnabled(loading or self.fullscreen_view is not None)
        # A fullscreen page hides the address field. As in Chromium, it then takes no focus.
        self.focus_url_action.setEnabled(self.fullscreen_view is None)
        self.reload_action.setIcon(self.stop_icon if loading else self.reload_icon)
        self.reload_action.setText("Stop" if loading else "Reload")
        self.reload_action.setToolTip("Stop loading (Esc)" if loading else "Reload page (F5, Ctrl+R)")
        self.update_bookmark_button()

    def reload_or_stop(self):
        browser = self.current_browser()
        if browser is None:
            return
        if browser.property("is_loading"):
            browser.stop()
        else:
            browser.reload()

    def tab_url_changed(self, browser, url):
        if browser is self.tabs.currentWidget():
            self.update_url(url)
            self.update_navigation_actions()
        # Entering or leaving ChatGPT or Claude changes the tab's mark and name without a new title or icon.
        if web_service(url) != (browser.property("service") or ""):
            self.tab_title_changed(browser, browser.title())
            self.tab_icon_changed(browser, browser.icon())

    def tab_title_changed(self, browser, title):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            service = web_service(browser.url())
            browser.setProperty("service", service)
            # Until a page names itself, the engine gives its address without the scheme as the title.
            address = browser.url().toString()
            named = "" if title in (address, address.partition("://")[2]) else title
            text = service_tab_title(service, named) if service else title or "New Tab"
            # The tab bar treats "&" as a keyboard mnemonic and the tooltip treats tags as HTML.
            self.tabs.setTabText(index, text.replace("&", "&&"))
            self.tabs.setTabToolTip(index, plain_tooltip(title or text))
            if browser is self.tabs.currentWidget():
                self.update_window_title(title)

    def tab_icon_changed(self, browser, icon):
        index = self.tabs.indexOf(browser)
        if index >= 0:
            self.tabs.setTabIcon(index, self.service_icons.get(web_service(browser.url()), icon))

    def tab_load_started(self, browser):
        browser.setProperty("is_loading", True)
        if browser is self.tabs.currentWidget():
            # The matches belong to the page that is being replaced.
            self.hide_find_bar()
            self.progress_bar.setValue(0)
            self.progress_bar.setVisible(self.fullscreen_view is None)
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

        widget = self.tabs.widget(index)
        if widget in self.agent_panels():
            if widget.can_close():
                if widget is self.antigravity_tab:
                    self._remember_antigravity(closing_tab=True)
                if widget is self.tabs.currentWidget():
                    previous = self.previous_web_tab()
                    # With just two local panels, let Qt select the remaining one.
                    if previous is not None or self.tabs.count() == 1:
                        self.focus_web_tab(previous, self.home_page)
                self.shutdown_agent(widget)
            return

        if self.tabs.count() <= 1:
            widget.setUrl(QUrl(self.home_page))
            return

        if widget in self._recent_web_tabs:
            self._recent_web_tabs.remove(widget)
        focused = self.focusWidget()
        held_focus = focused is not None and (focused is widget or widget.isAncestorOf(focused))
        self.tabs.removeTab(index)
        shown = self.tabs.currentWidget()
        if held_focus and shown is not None:
            # Qt leaves the focus of a removed page on the tab strip. It belongs to the page shown now.
            shown.setFocus(Qt.FocusReason.OtherFocusReason)
        if shown in self.agent_panels():
            self.update_tab_switch()
        if widget is not None:
            if widget.page() is not None:
                widget.page().deleteLater()
            widget.deleteLater()

    def close_requested_tab(self, browser):
        """A page that calls window.close() closes its own tab. The last tab stays as it is."""
        index = self.tabs.indexOf(browser)
        if index >= 0 and self.tabs.count() > 1:
            self.close_tab(index)

    def create_find_bar(self):
        self.find_bar = QWidget()
        self.find_bar.setObjectName("FindBar")
        self.find_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self.find_bar)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)
        self.find_edit = FindEdit()
        self.find_edit.setPlaceholderText("Find in page")
        self.find_edit.setAccessibleName("Find in page")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.setMaximumWidth(320)
        self.find_edit.textChanged.connect(lambda: self.find_in_page())
        self.find_edit.step.connect(self.find_in_page)
        self.find_edit.dismissed.connect(self.hide_find_bar)
        layout.addWidget(self.find_edit, 1)
        self.find_count = QLabel()
        self.find_count.setMinimumWidth(72)
        layout.addWidget(self.find_count)
        for name, glyph, fallback, callback in (
            ("Previous match (Shift+Enter)", "\ue70e", QStyle.StandardPixmap.SP_ArrowUp, lambda: self.find_in_page(True)),
            ("Next match (Enter)", "\ue70d", QStyle.StandardPixmap.SP_ArrowDown, lambda: self.find_in_page(False)),
            ("Close find bar (Esc)", "\ue711", QStyle.StandardPixmap.SP_TitleBarCloseButton, lambda: self.hide_find_bar()),
        ):
            button = QToolButton(self.find_bar)
            button.setIcon(toolbar_icon(glyph, fallback))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.clicked.connect(callback)
            layout.addWidget(button)
        layout.addStretch(2)
        self.find_bar.hide()
        return self.find_bar

    def show_find_bar(self):
        if self.current_browser() is None or self.fullscreen_view is not None:
            return
        self.find_bar.show()
        self.find_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.find_edit.selectAll()
        if self.find_edit.text():
            self.find_in_page()

    def hide_find_bar(self, focus=True):
        view, self._find_view, self._find_request = self._find_view, None, None
        if view is not None and not sip.isdeleted(view):
            view.page().findText("")  # removes the highlights
        if self.find_bar.isHidden():
            return
        # The window's own focus, which also holds while another program is in front.
        searching = self.focusWidget() is self.find_edit
        self.find_bar.hide()
        self.find_count.clear()
        browser = self.current_browser()
        # Focus returns to the page from the find field, and stays wherever else it was.
        if focus and searching and browser is not None:
            browser.setFocus(Qt.FocusReason.OtherFocusReason)

    def find_step(self, backward):
        if self.find_bar.isHidden() or not self.find_edit.text():
            self.show_find_bar()
        else:
            self.find_in_page(backward)

    def find_in_page(self, backward=False):
        browser = self.current_browser()
        if browser is None or self.find_bar.isHidden():
            return
        text = self.find_edit.text()
        self._find_view = browser if text else None
        self._find_request = request = object() if text else None
        if not text:
            self.find_count.clear()
        flags = QWebEnginePage.FindFlag.FindBackward if backward else QWebEnginePage.FindFlag(0)
        browser.page().findText(text, flags, lambda result: self.find_finished(request, result))

    def find_finished(self, request, result):
        # Qt answers a search that newer typing replaced with an empty result. Show the latest only.
        if request is None or request is not self._find_request:
            return
        total = result.numberOfMatches()
        self.find_count.setText(f"{result.activeMatch()} / {total}" if total else "No matches")

    def change_zoom(self, step):
        browser = self.current_browser()
        if browser is not None:
            browser.setZoomFactor(next_zoom(browser.zoomFactor(), step) if step else 1.0)

    def zoom_changed(self, browser, factor):
        previous = browser.property("zoom_factor") or 1.0
        browser.setProperty("zoom_factor", factor)
        # Ctrl+wheel bypasses the factor that Qt applies again after a move to another site. Keep it as well.
        browser.setZoomFactor(factor)
        if browser is self.tabs.currentWidget() and abs(factor - previous) > 0.001:
            self.show_status_message(f"Zoom {round(factor * 100)}%", 2500)

    def handle_escape(self):
        if self.fullscreen_view is not None:
            self.leave_fullscreen()
        else:
            self.trigger_browser_action(QWebEnginePage.WebAction.Stop)

    def fullscreen_chrome(self):
        return (self.menuBar(), self.navbar, self.tabs.tabBar(),
                self.tabs.cornerWidget(Qt.Corner.TopRightCorner), self.status_bar)

    def handle_fullscreen_request(self, browser, request):
        """Pages ask to fill the screen for video. Only the tab in front may do so."""
        if not request.toggleOn():
            request.accept()
            if browser is self.fullscreen_view:
                self.leave_fullscreen()
        elif browser is self.tabs.currentWidget() and self.fullscreen_view in (None, browser):
            request.accept()
            self.enter_fullscreen(browser, request.origin())
        else:
            request.reject()

    def enter_fullscreen(self, browser, origin):
        if self.fullscreen_view is not None:
            return
        self.hide_find_bar(focus=False)
        self.fullscreen_view = browser
        self._state_before_fullscreen = self.windowState()
        self._hidden_for_fullscreen = [widget for widget in self.fullscreen_chrome() if not widget.isHidden()]
        for widget in self._hidden_for_fullscreen:
            widget.hide()
        self.sync_bookmarks_bar()
        # The loading strip keeps its height while hidden. Give that back to the page as well.
        self.set_progress_space(False)
        self.showFullScreen()
        self.fullscreen_note.announce(origin)
        self.update_navigation_actions()

    def leave_fullscreen(self):
        browser, self.fullscreen_view = self.fullscreen_view, None
        if browser is None:
            return
        self.fullscreen_note.dismiss()
        if not sip.isdeleted(browser):
            # The window returns even if the page does not answer. Harmless when the page has already left.
            browser.triggerPageAction(QWebEnginePage.WebAction.ExitFullScreen)
        for widget in self._hidden_for_fullscreen:
            widget.show()
        self._hidden_for_fullscreen = []
        self.sync_bookmarks_bar()
        self.set_progress_space(True)
        if self._state_before_fullscreen & Qt.WindowState.WindowMaximized:
            self.showMaximized()
        else:
            self.showNormal()
        current = self.current_browser()
        self.progress_bar.setVisible(current is not None and bool(current.property("is_loading")))
        self.update_navigation_actions()

    def set_progress_space(self, reserved):
        policy = self.progress_bar.sizePolicy()
        policy.setRetainSizeWhenHidden(reserved)
        self.progress_bar.setSizePolicy(policy)
        if not reserved:
            self.progress_bar.hide()

    def configure_settings(self, settings):
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        # Video players and slides ask for the whole screen. Esc leaves it again.
        settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        # Let the page intercept auth redirects; external apps still require approval.
        settings.setUnknownUrlSchemePolicy(QWebEngineSettings.UnknownUrlSchemePolicy.AllowAllUnknownUrlSchemes)

    def navigate_to_url(self):
        text = self.url_bar.text().strip()
        if not text:
            return

        self.open_web_url(normalize_url(text))

    def open_web_url(self, url):
        browser = self.current_browser()
        if browser is None:
            self.create_tab(url)
        else:
            browser.setUrl(QUrl(url))

    def navigate_home(self):
        self.open_web_url(self.home_page)

    def focus_url_bar(self):
        self.url_bar.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.url_bar.selectAll()

    def update_url(self, url):
        self.url_bar.setText(url.toString())
        self.url_bar.setCursorPosition(0)

    def show_status_message(self, text, timeout=4000):
        try:
            self.statusBar().showMessage(text, timeout)
        except RuntimeError:
            pass

    def handle_link_hovered(self, url):
        if self.current_browser() is None:
            return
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
            filename = download.downloadFileName() or filename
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
                action.setToolTip(plain_tooltip(str(error)))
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

        self.close_blank_origin(download)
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
        action.setToolTip(plain_tooltip(f"{action.data()}\n{status}"))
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
        self.downloads_button.setToolTip(plain_tooltip(f"{label}\n{self.latest_download_status}".strip()))
        self.cancel_downloads_action.setVisible(bool(count))
        busy = bool(count)
        if self.downloads_button.property("busy") != busy:
            self.downloads_button.setProperty("busy", busy)
            self.downloads_button.style().unpolish(self.downloads_button)
            self.downloads_button.style().polish(self.downloads_button)
        self.download_heading.setText("Recent downloads (this session)" if self.download_history else "No downloads this session")

    def cancel_active_downloads(self):
        for download in list(self.active_downloads):
            try:
                download.cancel()
            except RuntimeError:
                self.forget_download(download)

    def close_blank_origin(self, download):
        """Close the tab or popup that a site opened only to hand over a download."""
        page = download.page()
        view = QWebEngineView.forPage(page) if isinstance(page, DownloadPage) else None
        if isinstance(view, BrowserView) and view.history().count() == 0:
            source = download.url()
            # The request is still being delivered by this page. Let the signal return first.
            QTimer.singleShot(0, lambda: self.close_blank_view(view, source))

    def close_blank_view(self, view, source):
        if sip.isdeleted(view) or view.history().count():
            return
        window = view.window()
        if isinstance(window, PopupWindow):
            window.close()
            return
        index = self.tabs.indexOf(view)
        if index < 0:
            return
        if self.tabs.count() > 1:
            self.close_tab(index)
        elif source != QUrl(normalize_url(self.home_page)) and not view.property("sent_home"):
            # The only tab shows the home page instead. Once, in case home itself leads to a download.
            view.setProperty("sent_home", True)
            self.close_tab(index)

    def show_downloads(self):
        anchor = self.downloads_button if self.downloads_button.isVisible() else self.menuBar()
        position = anchor.mapToGlobal(anchor.rect().bottomRight())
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

    def queue_clipboard_request(self, page, permission):
        self.clipboard_requests.append((page, permission))
        # A dialog must not run inside the page's own signal.
        QTimer.singleShot(0, self.answer_clipboard_requests)

    def answer_clipboard_requests(self):
        if self.clipboard_prompt_open:
            return
        self.clipboard_prompt_open = True
        try:
            while self.clipboard_requests:
                page, permission = self.clipboard_requests.pop(0)
                if sip.isdeleted(page) or not permission.isValid():
                    continue
                state = permission.state()
                if state == QWebEnginePermission.State.Ask:
                    allowed = self.confirm_clipboard_access(page, permission.origin())
                else:
                    # The same site asked again while its first question was open.
                    allowed = state == QWebEnginePermission.State.Granted
                if sip.isdeleted(page) or not permission.isValid():
                    continue
                if allowed:
                    permission.grant()
                else:
                    permission.deny()
        finally:
            self.clipboard_prompt_open = False

    def confirm_clipboard_access(self, page, origin):
        if not may_ask_for_clipboard(origin):
            return False
        site, shown_page = site_address(origin), site_address(page.url())
        embedded = f"\nIt is part of the page {shown_page}." if shown_page != site else ""
        view = QWebEngineView.forPage(page)
        return QMessageBox.question(
            view.window() if view is not None else self, "Clipboard access",
            f"{site} wants to read and change the clipboard.{embedded}\n\n"
            "It can then read anything you copy, in any program, while you use the page. "
            "Your answer applies until MiniBrowser closes.\n\nAllow this site?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def open_download_url(self, url, page=None):
        if page is None:
            browser = self.current_browser()
            if browser is None:
                return
            page = browser.page()
        page.download(url)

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
        browser = self.current_browser()
        if browser is not None:
            browser.page().toHtml(self.open_source_window)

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
        settings = dict(
            self.settings_data,
            home_page=self.home_page,
            download_dir=self.download_dir,
            bookmarks=list(self.bookmarks),
        )
        try:
            save_settings(settings)
        except OSError as error:
            self.home_page = self.settings_data["home_page"]
            self.download_dir = self.settings_data["download_dir"]
            self.bookmarks = clean_bookmarks(self.settings_data.get("bookmarks"))
            if hasattr(self, "bookmarks_bar"):
                self.refresh_bookmarks()
            QMessageBox.warning(self, "Settings not saved", str(error))
            return False
        self.settings_data = settings
        return True

    def find_bookmark_index(self, url):
        return next((i for i, item in enumerate(self.bookmarks) if item["url"] == url), -1)

    def update_bookmark_button(self):
        browser = self.current_browser()
        url = browser.url() if browser is not None else QUrl()
        url_str = url.toString() if url.isValid() else ""
        can_bookmark = bool(url_str) and url.scheme().lower() in BOOKMARK_SCHEMES
        bookmarked = can_bookmark and self.find_bookmark_index(url_str) >= 0
        self.bookmark_action.setEnabled(can_bookmark)
        self.bookmark_action.setIcon(self.bookmark_filled_icon if bookmarked else self.bookmark_empty_icon)
        self.bookmark_action.setText("Remove This Bookmark" if bookmarked else "Bookmark This Page")
        self.bookmark_action.setToolTip("Remove bookmark (Ctrl+D)" if bookmarked else "Bookmark this page (Ctrl+D)")

    def toggle_current_bookmark(self):
        browser = self.current_browser()
        if browser is None:
            return
        url = browser.url()
        url_str = url.toString()
        if not url.isValid() or url.scheme().lower() not in BOOKMARK_SCHEMES:
            return
        index = self.find_bookmark_index(url_str)
        if index >= 0:
            removed = self.bookmarks.pop(index)
            if self.persist_user_settings():
                self.refresh_bookmarks()
                self.show_status_message(f"Removed bookmark: {removed['title']}")
            return
        title = (browser.title() or "").strip() or url.host() or url_str
        self.bookmarks.append({"title": title, "url": url_str})
        if self.persist_user_settings():
            self.refresh_bookmarks()
            self.show_status_message(f"Bookmarked: {title}")

    def remove_bookmark(self, url_str):
        index = self.find_bookmark_index(url_str)
        if index < 0:
            return
        removed = self.bookmarks.pop(index)
        if self.persist_user_settings():
            self.refresh_bookmarks()
            self.show_status_message(f"Removed bookmark: {removed['title']}")

    def rename_bookmark(self, url_str):
        index = self.find_bookmark_index(url_str)
        if index < 0:
            return
        current = self.bookmarks[index]
        title, accepted = QInputDialog.getText(self, "Rename Bookmark", "Bookmark title:", text=current["title"])
        title = title.strip()
        if not accepted or not title or title == current["title"]:
            return
        self.bookmarks[index] = {"title": title, "url": url_str}
        if self.persist_user_settings():
            self.refresh_bookmarks()

    def set_bookmarks_bar_visible(self, visible):
        self.bookmarks_bar_visible = bool(visible)
        self.sync_bookmarks_bar()

    def sync_bookmarks_bar(self):
        self.bookmarks_bar.setVisible(
            self.bookmarks_bar_visible and bool(self.bookmarks) and self.fullscreen_view is None
        )

    def show_bookmark_context_menu(self, button, url_str, pos):
        menu = QMenu(self)
        menu.addAction("Open in New Tab", lambda: self.create_tab(url_str))
        menu.addAction("Rename...", lambda: self.rename_bookmark(url_str))
        menu.addAction("Delete", lambda: self.remove_bookmark(url_str))
        menu.exec(button.mapToGlobal(pos))
        menu.deleteLater()

    def refresh_bookmarks(self):
        self.bookmarks_menu.clear()
        self.bookmarks_menu.addAction(self.bookmark_action)
        self.bookmarks_menu.addAction(self.toggle_bookmarks_bar_action)
        self.bookmarks_menu.addSeparator()

        self.remove_bookmark_menu.clear()
        self.bookmarks_bar.clear()
        metrics = self.fontMetrics()
        if not self.bookmarks:
            empty = self.bookmarks_menu.addAction("No bookmarks yet")
            empty.setEnabled(False)
        else:
            for item in self.bookmarks:
                title, url_str = item["title"], item["url"]
                menu_label = metrics.elidedText(title, Qt.TextElideMode.ElideRight, 280).replace("&", "&&")
                action = self.bookmarks_menu.addAction(menu_label)
                action.setToolTip(plain_tooltip(f"{title}\n{url_str}"))
                action.triggered.connect(lambda checked=False, u=url_str: self.open_web_url(u))

                remove_action = self.remove_bookmark_menu.addAction(menu_label)
                remove_action.triggered.connect(lambda checked=False, u=url_str: self.remove_bookmark(u))

                button = BookmarkButton(lambda u=url_str: self.create_tab(u, switch=False), self.bookmarks_bar)
                button.setText(metrics.elidedText(title, Qt.TextElideMode.ElideRight, 150).replace("&", "&&"))
                button.setToolTip(plain_tooltip(f"{title}\n{url_str}"))
                button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                button.clicked.connect(lambda checked=False, u=url_str: self.open_web_url(u))
                button.customContextMenuRequested.connect(
                    lambda pos, b=button, u=url_str: self.show_bookmark_context_menu(b, u, pos)
                )
                self.bookmarks_bar.addWidget(button)
            self.bookmarks_menu.addSeparator()
            self.bookmarks_menu.addMenu(self.remove_bookmark_menu)

        self.sync_bookmarks_bar()
        self.update_bookmark_button()

    def set_current_page_as_home(self):
        browser = self.current_browser()
        if browser is None:
            return
        current_url = browser.url().toString()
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

    def clear_saved_sign_ins(self):
        if QMessageBox.question(
            self, "Clear saved sign-ins",
            "Sign out of every website and delete all cookies, website data and cache?\n\n"
            "MiniBrowser closes now and deletes them the next time it starts. "
            "Bookmarks, settings, downloaded files and the Codex and Antigravity sign-ins stay.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with open(CLEAR_SITE_DATA_FILE, "w", encoding="utf-8"):
                pass
        except OSError as error:
            QMessageBox.warning(self, "Clear saved sign-ins", f"Nothing was deleted.\n\n{error}")
            return
        # A running download or CLI task can keep the window open. Then nothing may be deleted later.
        if not self.close():
            os.remove(CLEAR_SITE_DATA_FILE)
            self.show_status_message("Saved sign-ins were kept because MiniBrowser stayed open.")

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
    sys.excepthook = report_unhandled_error

    instance = None
    relay = None
    try:
        initial_url = get_initial_url(argv)
        instance = BrowserInstance(APP_DATA_DIR, app)
        pending = []
        queue_url = pending.append
        instance.url_received.connect(queue_url)
        if not instance.start_or_forward(initial_url):
            return 0
        clear_requested_site_data()
        relay = start_relay(app)
        window = MiniBrowser(initial_url, watch_cli=True)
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
        if relay is not None:
            relay.close()
        if instance is not None:
            instance.close()


if __name__ == "__main__":
    sys.exit(main())
