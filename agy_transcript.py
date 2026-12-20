"""Native, selectable chat messages and tool cards. Never render agent HTML in WebEngine."""
import json

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QWidget,
)

from agy_client import label_text, object_list, permission_choices
from agy_widgets import ElideLabel, box, button, icon, label, row, symbol, tool

_LIMIT = 256_000
_DETAIL = 32_000


def _bounded(text, limit=_LIMIT):
    return text if len(text) <= limit else text[:limit] + "\n… 표시 한도를 초과했습니다."


def _plain(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, indent=2)


def tool_detail(data):
    sections = []
    raw = data.get("rawInput") or data.get("args")
    if raw:
        sections.append(_plain(raw))
    for item in object_list(data.get("content")):
        if item.get("type") == "content":
            val = item.get("content")
            if isinstance(val, dict) and val.get("type") == "text":
                sections.append(_plain(val.get("text")))
        elif item.get("type") == "diff":
            sections.append("파일  " + label_text(item.get("path"), 800))
    if data.get("rawOutput") and not data.get("content"):
        sections.append(_plain(data["rawOutput"]))
    return _bounded("\n\n".join(sections), _DETAIL)


class RichText(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setObjectName("Message")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(1)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(min(12000, max(24, int(size.height()) + 4))))
        self.setMinimumWidth(0)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def loadResource(self, kind, url):
        # Even Markdown can reference network URLs and local files. Never fetch them.
        return None

    def wheelEvent(self, event):
        if self.verticalScrollBar().maximum() > 5:
            super().wheelEvent(event)
        else:
            event.ignore()

    def render(self, text, markdown):
        if markdown:
            flags = QTextDocument.MarkdownFeature
            self.document().setMarkdown(text, flags.MarkdownDialectGitHub | flags.MarkdownNoHTML)
            # Qt gives Markdown file references the light browser's dark link color.
            references = []
            block = self.document().begin()
            while block.isValid():
                if block.blockFormat().hasProperty(QTextBlockFormat.Property.BlockCodeLanguage) or block.blockFormat().nonBreakableLines():
                    cursor = QTextCursor(block)
                    fmt = cursor.blockFormat()
                    fmt.setNonBreakableLines(False)
                    fmt.setBackground(QColor("#15181d"))
                    fmt.setLeftMargin(8)
                    cursor.setBlockFormat(fmt)
                spans = block.begin()
                while not spans.atEnd():
                    span = spans.fragment()
                    if span.charFormat().isAnchor():
                        references.append((span.position(), span.length()))
                    spans += 1
                block = block.next()
            if references:
                link = QTextCharFormat()
                link.setForeground(QColor("#8fc1ff"))
                cursor = QTextCursor(self.document())
                cursor.beginEditBlock()
                for start, length in references:
                    cursor.setPosition(start)
                    cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
                    cursor.mergeCharFormat(link)
                cursor.endEditBlock()
        else:
            self.setPlainText(text)


class Message(QFrame):
    quoteRequested = pyqtSignal(str, str)

    def __init__(self, role, ident, provider="Antigravity", glyph="mark"):
        super().__init__()
        self.provider = provider
        self.role, self.ident, self.source = role, ident, ""
        user = role == "user"
        if user:
            self.setObjectName("Card")
        layout = box(self, (14, 6, 14, 12) if user else (5, 0, 5, 2), 3)
        header = row(space=6)
        if not user:
            header.addWidget(symbol(glyph, 22, "#8fc1ff"))
        header.addWidget(label("나" if user else provider, "Caption" if user else "Strong"))
        header.addStretch()
        self.quote = tool("chat", "선택한 부분을 대화에 인용", self.quote_text, size=15)
        self.quote.hide()
        header.addWidget(self.quote)
        self.copy = tool("copy", "메시지 복사", self.copy_text, size=15)
        header.addWidget(self.copy)
        layout.addLayout(header)
        self.body = RichText()
        self.body.copyAvailable.connect(self.quote.setVisible)
        layout.addWidget(self.body)
        self.body.setAccessibleName("요청" if user else f"{provider} 답변")
        self.paint_timer = QTimer(self)
        self.paint_timer.setSingleShot(True)
        self.paint_timer.timeout.connect(self.paint_text)
        self.copy_timer = QTimer(self)
        self.copy_timer.setSingleShot(True)
        self.copy_timer.timeout.connect(lambda: self.copy.setIcon(icon("copy")))

    def append_text(self, chunk):
        if len(self.source) > _LIMIT:
            return
        self.source = _bounded(self.source + chunk)
        if not self.paint_timer.isActive():
            self.paint_timer.start(65 if len(self.source) < 5000 else 250)

    def paint_text(self):
        self.paint_timer.stop()
        self.body.render(self.source, self.role != "user")

    def quote_text(self):
        text = self.body.textCursor().selectedText().replace("\u2029", "\n")
        if text:
            self.quoteRequested.emit("내 요청" if self.role == "user" else f"{self.provider} 답변", text)

    def copy_text(self):
        QApplication.clipboard().setText(self.source)
        self.copy.setIcon(icon("check", "#93d8b3"))
        self.copy_timer.start(1300)


class ToolCard(QFrame):
    showDiff = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        self.detail = ""
        layout = box(self, (8, 3, 9, 3), 5)
        top = row(space=5)
        self.expand = tool("next", "작업 세부 내용", self.toggle, size=15)
        self.expand.setCheckable(True)
        self.caption = ElideLabel("", "Caption")
        self.status = label("", "Quiet")
        self.changes = tool("diff", "변경 내용 보기", lambda: self.showDiff.emit(), size=16)
        self.changes.hide()
        top.addWidget(self.expand)
        top.addWidget(self.caption, 1)
        top.addWidget(self.status)
        top.addWidget(self.changes)
        layout.addLayout(top)
        self.details = None

    def toggle(self, checked):
        if self.details is None:
            self.details = QPlainTextEdit()
            self.details.setObjectName("Details")
            self.details.setReadOnly(True)
            self.details.setMaximumHeight(205)
            self.layout().addWidget(self.details)
        self.details.setPlainText(self.detail)
        self.details.setVisible(checked)
        self.expand.setIcon(icon("down" if checked else "next"))

    def update_card(self, data):
        if data.get("title") or not self.caption.full:
            self.caption.setText(label_text(data.get("title") or data.get("name") or "도구 실행", 600))
        if isinstance(data.get("status"), str):
            self.status.setText({"pending": "대기", "in_progress": "진행 중", "completed": "완료",
                                 "failed": "실패", "cancelled": "취소"}.get(data["status"], "작업"))
        text = tool_detail(data)
        if text:
            self.detail = text
        self.expand.setEnabled(bool(self.detail))
        if self.details:
            self.details.setPlainText(self.detail)


class PermissionCard(QFrame):
    """One live question, independent of chat text and tool output."""
    decided = pyqtSignal(object, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Permission")
        self.ident = None
        self.pressed_ident = None
        layout = box(self, (12, 9, 12, 9), 6)
        top = row()
        top.addWidget(label("승인 요청", "Warning"))
        self.heading = ElideLabel("", "Strong")
        top.addWidget(self.heading, 1)
        top.addWidget(tool("file", "요청 내용 크게 보기", self.expand, size=16))
        layout.addLayout(top)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("실행 요청 내용")
        self.details.setObjectName("Details")
        self.details.setMinimumHeight(42)
        self.details.setMaximumHeight(110)
        layout.addWidget(self.details)
        bottom = row()
        self.count = label("", "Caption")
        bottom.addWidget(self.count)
        bottom.addStretch()
        self.deny = button("거부", lambda: self.choose("reject_once"))
        self.allow = button("이번만 허용", lambda: self.choose("allow_once"), primary=True)
        self.deny.pressed.connect(self._pressed)
        self.allow.pressed.connect(self._pressed)
        bottom.addWidget(self.deny)
        bottom.addWidget(self.allow)
        layout.addLayout(bottom)
        self.hide()

    def present(self, ident, params, count):
        if self.ident != ident:
            self.pressed_ident = None
        self.ident = ident
        data = params.get("toolCall") or {}
        self.heading.setText(label_text(data.get("title", "작업 승인"), 800))
        # Display full arguments as plain text. Truncated or uninspectable input cannot be approved.
        raw = data.get("rawInput") or data.get("args")
        parts = [_plain(raw)]
        if not raw:
            parts.extend(_plain(data.get(field)) for field in ("command", "locations"))
        for c in object_list(data.get("content")):
            if c.get("type") == "diff":
                parts.extend([_plain(c.get("path")), _plain(c.get("newText")) if c.get("newText") is not None else "삭제"])
            elif c.get("type") == "content" and isinstance(c.get("content"), dict):
                parts.append(_plain(c["content"].get("text")))
        text = "\n".join(filter(None, parts)) or _plain(data.get("title"))
        readable = bool(text.strip()) and len(text) <= _LIMIT
        self.details.setPlainText(_bounded(text))
        self.count.setText(f"대기 {count}건" if count > 1 else "")
        self.allow.setEnabled(readable and "allow_once" in permission_choices(params))
        self.allow.setToolTip("이번 요청에만 적용" if self.allow.isEnabled() else "검토할 수 없는 요청입니다.")
        self.show()

    def expand(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("승인 요청 검토")
        dialog.resize(self.screen().availableGeometry().size().boundedTo(QSize(820, 620)) * .9)
        layout = box(dialog, (16, 14, 16, 14))
        layout.addWidget(label(self.heading.full, "Strong", True))
        doc = QPlainTextEdit()
        doc.setObjectName("Details")
        doc.setReadOnly(True)
        doc.setPlainText(self.details.toPlainText())
        layout.addWidget(doc, 1)
        layout.addWidget(button("닫기", dialog.accept), 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        dialog.deleteLater()

    def _pressed(self):
        self.pressed_ident = self.ident

    def choose(self, kind):
        # A CLI may resolve a request while the user is holding the button down.
        if self.pressed_ident != self.ident:
            return
        ident, self.ident = self.ident, None
        if ident is not None:
            self.hide()
            self.decided.emit(ident, kind)


class Transcript(QScrollArea):
    quoteRequested = pyqtSignal(str, str)
    inspectChange = pyqtSignal(str)
    hasContent = pyqtSignal()

    def __init__(self, provider="Antigravity", glyph="mark"):
        super().__init__()
        self.provider, self.glyph = provider, glyph
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(0)
        content = QWidget()
        self.setWidget(content)
        wrapper = row(content, (14, 0, 14, 0), 0)
        self.stack = QWidget()
        self.stack.setMaximumWidth(940)
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        wrapper.addWidget(self.stack)
        self.items = box(self.stack, (0, 16, 0, 10), 14)
        self.items.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.last = None
        self.tools = {}
        self.follow = True
        scrollbar = self.verticalScrollBar()
        self.end_button = tool("down", "최신 메시지로 이동", self.bottom, role="Selector")
        self.end_button.setParent(self.viewport())
        self.end_button.setFixedSize(34, 32)
        self.end_button.hide()
        scrollbar.valueChanged.connect(self.track)
        scrollbar.rangeChanged.connect(self._grow)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.end_button.move(max(0, self.viewport().width() - 52), max(0, self.viewport().height() - 45))

    def bottom(self):
        self.follow = True
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.end_button.hide()

    def _grow(self):
        if self.follow:
            self.bottom()

    def track(self, value):
        self.follow = self.verticalScrollBar().maximum() - value < 30
        self.end_button.setVisible(not self.follow)
        self.end_button.raise_()

    def add(self, w):
        if self.items.count() == 0:
            self.hasContent.emit()
        if self.items.count() >= 400:
            discard = self.items.takeAt(0).widget()
            if isinstance(discard, ToolCard):
                self.tools = {k: v for k, v in self.tools.items() if v is not discard}
            discard.hide()
            discard.deleteLater()
        self.items.addWidget(w)
        self.last = w

    def message(self, role, text, ident=None):
        if not isinstance(text, str) or not text:
            return
        if not isinstance(self.last, Message) or self.last.role != role or (ident and self.last.ident != ident):
            self.add(Message(role, ident, self.provider, self.glyph))
            self.last.quoteRequested.connect(self.quoteRequested)
        self.last.append_text(text)

    def notice(self, text, error=False):
        note = label(text, "Error" if error else "Caption", True)
        note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.add(note)

    def tool_update(self, data):
        key = data.get("toolCallId")
        if not isinstance(key, str):
            return
        card = self.tools.get(key)
        if not card:
            card = ToolCard()
            card.showDiff.connect(lambda: self.inspectChange.emit(key))
            self.add(card)
            self.tools[key] = card
        card.update_card(data)
        if "codexChanges" in data:
            card.changes.setVisible(bool(data["codexChanges"]))
        for item in object_list(data.get("content")):
            if item.get("type") == "diff":
                card.changes.show()

    def export_text(self):
        parts = []
        for i in range(self.items.count()):
            item = self.items.itemAt(i).widget()
            if isinstance(item, Message):
                role = "나" if item.role == "user" else self.provider
                parts.append(f"## {role}\n\n{item.source}")
            elif isinstance(item, ToolCard):
                parts.append(f"- {item.caption.full} ({item.status.text()})")
        return "\n\n".join(parts)
