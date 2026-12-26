"""Visual building blocks for MiniBrowser's native, non-web Antigravity surface."""
from functools import lru_cache

from PyQt6.QtCore import QByteArray, QSize, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
)

STYLE = """
QWidget {color:#eceef1; font-family:"Segoe UI","Malgun Gothic";font-size:14px;}
QWidget#AgyTab, QWidget#ChatView, QWidget#Welcome, QMessageBox, QDialog {background:#202226;}
QFrame#Header {background:#272a30; border-bottom:1px solid #393c43;}
QWidget#Rail {background:#1a1c20; border-right:1px solid #383b42;}
QFrame#Card {background:#292c32;border:1px solid #3d4149;border-radius:10px;}
QFrame#Permission {background:#302c26;border:1px solid #967342;border-radius:9px;}
QFrame#Composer {background:#2b2e34; border:1px solid #515660; border-radius:13px;}
QFrame#Composer[active="true"] {border-color:#8fc1ff;}
QWidget:disabled {color:#929ba8;}
QLabel {background:transparent;border:none;}
QLabel#Title {font-size:24px;font-weight:700;}
QLabel#Hero {font-size:33px;font-weight:700;}
QLabel#Caption {color:#b5bdc9;font-size:13px;}
QLabel#Quiet {color:#aab3c1;font-size:12px;}
QLabel#Strong {font-weight:600;}
QLabel#Section {color:#bac3ce;font-weight:600;font-size:12px;}
QLabel#Blue {color:#9fcaff;font-weight:600;}
QLabel#Warning {color:#ffc389;}
QLabel#Error {color:#ffabac;}
QLabel#Ready {color:#93d8b3;font-size:13px;}
QPushButton, QToolButton {color:#e5eaf1;background:#343840;border:1px solid #464c55;border-radius:6px;padding:5px 10px;min-height:20px;}
QToolButton {padding:4px; min-height:18px;}
QPushButton[flat="true"], QToolButton {background:transparent;border-color:transparent;}
QToolButton:hover, QPushButton:hover {background:#40454f;border-color:#505967;}
QToolButton:pressed, QPushButton:pressed, QToolButton:checked {background:#364963;}
QPushButton#Primary, QToolButton#Primary {background:#386cb0;border-color:#4d80c4;color:#fff;font-weight:600;}
QPushButton#Primary:hover, QToolButton#Primary:hover {background:#437bc2;}
QPushButton#Primary:pressed, QToolButton#Primary:pressed {background:#2d5d96;}
QToolButton#Stop {background:#4a3539;border-color:#8e5e62;}
QToolButton#Notice {color:#ffd9a8;background:#3a3226;border-color:#967342;font-weight:600;padding:4px 8px;}
QToolButton#Notice:hover {background:#4a3f2e;border-color:#b58a4f;}
QPushButton:disabled, QToolButton:disabled, QToolButton#Primary:disabled, QPushButton#Primary:disabled
 {color:#a4abba;background:#30343b;border-color:#40454c;}
QToolButton::menu-indicator, QPushButton::menu-indicator {image:none;width:0;}
QToolButton#Selector {background:#22252a; border:1px solid #434954; padding:4px 7px; font-size:13px;}
QToolButton#Selector:hover {background:#383e47; border-color:#657184;}
QToolButton#Selector:checked {background:#2c405a;}
QToolButton#Project {font-weight:600;padding:4px 8px;}
QToolButton#Group {font-weight:600;text-align:left;padding:4px 3px;}
QToolButton#Group:checked {color:#a9d1ff;background:#263447;}
QToolButton#Group:focus {border-color:#8fc1ff;}
QLineEdit {background:#1d2025;border:1px solid #424650;border-radius:6px;padding:6px 9px;color:#eceef1;}
QTextEdit, QTextBrowser, QPlainTextEdit {background:#15181d;color:#eceef1;border:1px solid #40454c;selection-background-color:#345d8c;}
QTextEdit#Draft, QTextBrowser#Message {background:transparent;border:0;padding:0;}
QTextBrowser#Message {font-size:15px;}
QPlainTextEdit#Details {font-family:Consolas,"Malgun Gothic";font-size:13px;border-radius:5px;padding:6px;}
QToolButton:focus, QPushButton:focus, QLineEdit:focus, QToolButton#Selector:focus,
QToolButton#Project:focus, QToolButton#Primary:focus, QPushButton#Primary:focus {border:1px solid #8fc1ff;}
QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;border:none;}
QProgressBar {background:#15181d;border:0;border-radius:3px;}
QProgressBar::chunk {background:#8fc1ff;border-radius:3px;}
QProgressBar[low="true"]::chunk {background:#ffc389;}
QScrollBar:vertical {background:transparent;width:10px;}
QScrollBar:horizontal {background:transparent;height:10px;}
QScrollBar::handle {background:#555e69;min-width:22px;min-height:22px;border-radius:4px;}
QScrollBar::handle:hover {background:#798595;}
QScrollBar::add-line, QScrollBar::sub-line {height:0;width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QSplitter::handle {background:#363a40;}
QSplitter::handle:hover {background:#668ec0;}
QListWidget {border:none;background:transparent;outline:none;}
QListWidget::item {border:1px solid transparent;border-radius:6px;padding:5px 8px;margin:1px 0;}
QListWidget::item:hover {background:#2b2f36;}
QListWidget::item:selected {color:#e5f2ff;background:#2a4463;border:1px solid #456489;}
QListWidget:focus::item:selected {border-color:#8fc1ff;}
QMenu {background:#292d34;color:#eceef1;border:1px solid #4c525d;padding:5px;}
QMenu::item {padding:7px 20px 7px 12px;border-radius:4px;}
QMenu::item:selected {background:#34577f;color:white;}
QMenu::item:disabled {color:#9ba4b1;}
QMenu::separator {height:1px;background:#444952;margin:4px 7px;}
QToolTip {background:#14171c;color:#eceef1;border:1px solid #5a6470;padding:4px;}
"""

# Local vector strokes stay crisp on Windows fractional scaling.
_PATHS = {
    "folder": "M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M3 10h18",
    "add": "M12 5v14M5 12h14",
    "new": "M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7 M10 14l1-4 8-8 3 3-8 8z",
    "left": "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM9 4v16",
    "right": "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM15 4v16",
    "send": "M5 12l7-7 7 7 M12 5v15",
    "stop": "M6 6h12v12H6Z",
    "copy": "M9 8h10a1 1 0 0 1 1 1v11H9zM15 5V3H4v12h2",
    "attach": "M19 11l-8 8a5 5 0 1 1-7-7L14 2a3.5 3.5 0 0 1 5 5L9 17a1.8 1.8 0 0 1-2.5-2.5L15 6",
    "x": "M6 6l12 12M18 6L6 18",
    "check": "M4 12l5 5L20 6",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l4 2",
    "chat": "M6 4h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H9l-6 3V7a3 3 0 0 1 3-3z",
    "refresh": "M21 5v6h-6M21 11a9 9 0 1 0-2 7",
    "more": "M5 12h.3M12 12h.3M19 12h.3",
    "down": "M6 9l6 6 6-6",
    "next": "M9 6l6 6-6 6",
    "diff": "M3 6h7M6.5 2.5v7M14 17h7M18 4L6 20",
    "tools": "M4 6l6 6-6 6M12 18h8",
    "codex": "M8 6L2 12l6 6M16 6l6 6-6 6M14 3l-4 18",
    "command": "M8 21L16 3",
    "file": "M5 3h9l5 5v13H5z M14 3v6h5M9 13h6M9 17h5",
    "plan": "M4 5l2 2 3-4M12 6h8M4 12l2 2 3-4M12 13h8M5 19h2M12 19h8",
    "jobs": "M2 12h5l3-8 4 16 3-8h5",
    "usage": "M4 19h16M6 15v-4M12 15V5M18 15V8",
    "update": "M12 16V4M7 9l5-5 5 5M5 20h14",
    "fork": "M6 4v11c0 3 2 5 5 5h2M6 10h6q6 0 6-5V4M4 5a2 2 0 1 0 4 0 2 2 0 1 0-4 0M16 4a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "pin": "M9 3l11 0-2 3v5l3 3H6l3-3V6L7 3z M13 14v7",
}


@lru_cache(maxsize=96)
def icon(name, color="#ced6e1"):
    if name == "mark":
        content = """<defs><linearGradient id="g" x1="0" x2="1" y1="1" y2="0">
        <stop offset="0" stop-color="#7bcffe"/><stop offset=".48" stop-color="#88aaff"/>
        <stop offset="1" stop-color="#b9a6ff"/></linearGradient></defs>
        <path d="M2 18.5 C6 18 7.5 5 12 5 S18 18 22 18.5" stroke="url(#g)" stroke-width="3.5"/>
        <path d="M9 18 L12 13 L15 18" stroke="#9fc7ff" stroke-width="2"/>"""
    else:
        width = 3.6 if name == "more" else 1.8
        content = f'<path d="{_PATHS[name]}" stroke="{color}" stroke-width="{width}"/>'
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           'stroke-linecap="round" stroke-linejoin="round">' + content + '</svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode("ascii")))
    ico = QIcon()
    for side in (16, 20, 24, 32, 48, 64, 112, 160):
        pixmap = QPixmap(side, side)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        ico.addPixmap(pixmap)
    return ico


def symbol(name, size=20, color="#ced6e1"):
    w = label("")
    w.setPixmap(icon(name, color).pixmap(QSize(size, size), w.devicePixelRatioF()))
    w.setFixedSize(size, size)
    return w


def label(text, role="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    w.setText(text)
    if role:
        w.setObjectName(role)
    return w


class ElideLabel(QLabel):
    def __init__(self, text="", role="", mode=Qt.TextElideMode.ElideRight):
        super().__init__()
        self.mode = mode
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setObjectName(role)
        self.setText(text)

    def setText(self, value):
        self.full = value
        self._elide()

    def _elide(self):
        text = self.fontMetrics().elidedText(self.full, self.mode, max(1, self.width()))
        super().setText(text)
        self.setToolTip(self.full if text != self.full and "<" not in self.full else "")

    def resizeEvent(self, event):
        self._elide()
        super().resizeEvent(event)


def frame(role):
    result = QFrame()
    result.setObjectName(role)
    return result


def box(owner=None, margins=(0, 0, 0, 0), space=8, horizontal=False):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(owner)
    layout.setContentsMargins(*margins)
    layout.setSpacing(space)
    return layout


def row(owner=None, margins=(0, 0, 0, 0), space=8):
    return box(owner, margins, space, True)


def tool(name, tip, callback=None, text="", role="", size=18):
    w = QToolButton()
    w.setAutoRaise(True)
    w.setObjectName(role)
    w.setIcon(icon(name, "#ffffff" if role == "Primary" else "#ced6e1"))
    w.setIconSize(QSize(size, size))
    w.setToolTip(tip)
    w.setAccessibleName(tip)
    if text:
        w.setText(text)
        w.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if callback:
        w.clicked.connect(callback)
    return w


def button(text, callback, name=None, primary=False):
    w = QPushButton(text)
    if primary:
        w.setObjectName("Primary")
    if name:
        w.setIcon(icon(name, "#ffffff" if primary else "#ced6e1"))
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(callback)
    return w


def restyle(widget, role):
    """Change the style role of a widget that is already on screen."""
    if widget.objectName() != role:
        widget.setObjectName(role)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def confirm(parent, title, text, action):
    prompt = QMessageBox(parent)
    prompt.setWindowTitle(title)
    prompt.setTextFormat(Qt.TextFormat.PlainText)
    prompt.setText(text)
    yes = prompt.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    no = prompt.addButton("취소", QMessageBox.ButtonRole.RejectRole)
    prompt.setDefaultButton(no)
    prompt.setEscapeButton(no)
    prompt.exec()
    return prompt.clickedButton() is yes
