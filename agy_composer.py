"""Prompt editor, explicit attachments and capability-driven selectors."""
import base64
from dataclasses import dataclass
from html import escape
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt, pyqtSignal
from PyQt6.QtGui import QImage, QTextCursor
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QTextEdit,
    QToolButton,
    QWidget,
)

from agy_client import label_text, object_list
from agy_files import decode_text, read_checked
from agy_mode_help import MODE_HELP, ModeBubble, mode_description
from agy_widgets import box, confirm, row, tool

MAX_BYTES = 8 * 1024 * 1024
MAX_FILES = 8
MAX_TEXT = 512 * 1024
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
         ".gif": "image/gif", ".pdf": "application/pdf", ".mp3": "audio/mpeg", ".wav": "audio/wav",
         ".mp4": "video/mp4", ".webm": "video/webm"}
MODES = {key: value[0] for key, value in MODE_HELP.items()}
LEVELS = {"low": "낮음", "medium": "보통", "high": "높음", "xhigh": "매우 높음", "max": "최대",
          "none": "없음", "minimal": "최소", "ultra": "울트라", "persistent": "지속"}
CAPTIONS = {"model": "모델", "thought_level": "사고 수준", "mode": "작업 모드"}


@dataclass
class Attachment:
    name: str
    size: int
    block: dict


def attachment(path):
    """Only attach after explicit file selection. Snapshot bytes before sending."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("절대 경로의 파일을 선택하세요.")
    data = read_checked(Path(path.anchor), path, MAX_BYTES, "첨부 한도는 총 8 MiB입니다.")
    mime = MEDIA.get(path.suffix.lower())
    if mime and mime.startswith(("image/", "audio/")):
        return binary_attachment(path.name, data, mime)
    resource = {"uri": path.as_uri()}
    if mime:
        resource.update(blob=base64.b64encode(data).decode("ascii"), mimeType=mime)
    else:
        if len(data) > MAX_TEXT:
            raise ValueError("텍스트 첨부는 파일당 512 KiB까지 가능합니다. 큰 파일은 경로로 지정하세요.")
        resource.update(text=decode_text(data), mimeType="text/plain")
    return Attachment(path.name, len(data), {"type": "resource", "resource": resource})


def binary_attachment(name, data, mime):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("이미지 또는 오디오 파일 크기를 확인하세요. 최대 8 MiB입니다.")
    return Attachment(name, len(data), {"type": mime.split("/")[0], "mimeType": mime,
                                      "data": base64.b64encode(data).decode("ascii")})


class Draft(QTextEdit):
    send = pyqtSignal()
    files = pyqtSignal(list)
    image = pyqtSignal(QImage)
    focus = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("Draft")
        self.setAccessibleName("Antigravity 메시지")
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setPlaceholderText("작업을 요청하세요.  / 명령어   ·   Shift + Enter 줄바꿈")
        self.setMinimumHeight(42)
        self.setMaximumHeight(138)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.document().documentLayout().documentSizeChanged.connect(self.adjust_lines)
        self.adjust_lines(self.document().size())
        self.composing = False

    def adjust_lines(self, size):
        self.setFixedHeight(min(138, max(58, int(size.height()) + 9)))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus.emit(False)

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier)
                and not self.composing):
            if not event.isAutoRepeat():
                self.send.emit()
            return
        super().keyPressEvent(event)

    def canInsertFromMimeData(self, source):
        return source.hasText() or source.hasImage() or source.hasUrls()

    def insertFromMimeData(self, source):
        if source.hasUrls() and any(u.isLocalFile() for u in source.urls()):
            self.files.emit([u.toLocalFile() for u in source.urls() if u.isLocalFile()])
        elif source.hasImage():
            self.image.emit(QImage(source.imageData()))
        elif source.hasText():
            self.insertPlainText(source.text())


class CommandPicker(QDialog):
    def __init__(self, commands, parent):
        super().__init__(parent)
        self.setWindowTitle("Antigravity 명령어")
        self.resize(520, 420)
        layout = box(self, (14, 14, 14, 14))
        query = QLineEdit()
        query.setPlaceholderText("명령어 검색")
        layout.addWidget(query)
        self.listing = QListWidget()
        layout.addWidget(self.listing, 1)
        for cmd in commands:
            name = label_text(cmd.get("name")).lstrip("/")
            if not name:
                continue
            desc = label_text(cmd.get("description"), 260)
            item = QListWidgetItem(f"/{name}\n{desc}")
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.listing.addItem(item)
        query.textChanged.connect(self.find)
        query.returnPressed.connect(self.accept)
        self.listing.itemActivated.connect(self.accept)
        self.find("")

    def find(self, text):
        first = None
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            item.setHidden(text.lower() not in item.text().lower())
            if first is None and not item.isHidden():
                first = item
        self.listing.setCurrentItem(first)


class Composer(QFrame):
    submitted = pyqtSignal()
    cancel = pyqtSignal()
    option = pyqtSignal(str, str)
    warning = pyqtSignal(str)

    def __init__(self, root):
        super().__init__()
        self.setObjectName("Composer")
        self.root = root
        self.files = []
        self.capabilities = {}
        self.commands = []
        self.options = {}
        self.busy = self.enabled = False
        self.setting = ""
        layout = box(self, (10, 8, 10, 9), 4)
        self.file_strip = QWidget()
        self.file_row = row(self.file_strip, space=4)
        self.file_strip.hide()
        layout.addWidget(self.file_strip)
        self.edit = Draft()
        layout.addWidget(self.edit)
        self.edit.send.connect(self.submit)
        self.edit.focus.connect(self.highlight)
        self.edit.files.connect(self.add_files)
        self.edit.image.connect(self.add_image)
        self.edit.textChanged.connect(self.sync)
        self.controls = controls = row(space=4)
        self.attach = tool("attach", "파일 첨부 또는 이미지 붙여넣기", self.pick_files)
        self.slash = tool("command", "CLI 명령어 찾기", self.pick_command)
        self.slash.hide()
        controls.addWidget(self.attach)
        controls.addWidget(self.slash)
        self.compact = False
        self.choices = QWidget()
        choices = row(self.choices, space=4)
        controls.addWidget(self.choices, 1)
        self.selectors = {}
        for key, caption in CAPTIONS.items():
            w = tool("down", caption, role="Selector", size=13)
            w.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            w.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            w.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            w.hide()
            choices.addWidget(w, 3 if key == "model" else 2)
            self.selectors[key] = w
        self.mode_help = ModeBubble(self.selectors["mode"])
        controls.addStretch()
        self.stop = tool("stop", "응답 중지", lambda: self.cancel.emit(), role="Stop")
        self.stop.setFixedSize(32, 32)
        self.stop.hide()
        controls.addWidget(self.stop)
        self.send = tool("send", "보내기 (Enter)", self.submit, role="Primary", size=20)
        self.send.setFixedSize(34, 32)
        controls.addWidget(self.send)
        layout.addLayout(controls)
        self.setFocusProxy(self.edit)
        self.sync()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 412
        if compact != self.compact:
            self.compact = compact
            if compact:
                self.controls.removeWidget(self.choices)
                self.layout().insertWidget(2, self.choices)
            else:
                self.layout().removeWidget(self.choices)
                self.controls.insertWidget(2, self.choices, 1)
            self.selectors["model"].setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextOnly if compact else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def highlight(self, active):
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "전송할 파일 선택", self.root)
        self.add_files(paths)

    def add_files(self, paths):
        for path in paths:
            try:
                self.add(attachment(path))
            except (OSError, ValueError) as exc:
                why = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else "내용을 읽을 수 없습니다."
                self.warning.emit(f"{Path(path).name} · {why}")
                break

    def add_image(self, image):
        if image.isNull() or image.width() * image.height() > 32_000_000:
            self.warning.emit("이미지를 붙여넣지 못했습니다. 크기를 확인하세요.")
            return
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        ok = image.save(buffer, "PNG")
        buffer.close()
        try:
            if ok:
                self.add(binary_attachment("클립보드.png", bytes(data), "image/png"))
        except ValueError as exc:
            self.warning.emit(str(exc))

    def add(self, file):
        if len(self.files) >= MAX_FILES or sum(f.size for f in self.files) + file.size > MAX_BYTES:
            raise ValueError("파일은 최대 8개, 총 8 MiB까지 첨부할 수 있습니다.")
        self.files.append(file)
        self.refresh_files()

    def refresh_files(self):
        while self.file_row.count():
            item = self.file_row.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for i, file in enumerate(self.files):
            w = tool("x", f"{escape(file.name)} 첨부 취소",
                     lambda _, n=i: self.remove(n), file.name.replace("&", "&&"), "Selector", 14)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            w.setMaximumWidth(195)
            self.file_row.addWidget(w, 1)
        self.file_strip.setVisible(bool(self.files))
        self.sync()

    def remove(self, index):
        self.files.pop(index)
        self.refresh_files()

    def set_commands(self, commands):
        self.commands = object_list(commands)
        self.slash.setVisible(bool(self.commands))

    def pick_command(self):
        dlg = CommandPicker(self.commands, self)
        if dlg.exec() and (item := dlg.listing.currentItem()) and not item.isHidden():
            cursor = self.edit.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.insertText("/" + item.data(Qt.ItemDataRole.UserRole) + " ")
            self.edit.setTextCursor(cursor)
            self.edit.setFocus()
        dlg.deleteLater()

    def set_options(self, options):
        self.options = options
        for key, w in self.selectors.items():
            w.setVisible(key in options)
            if key not in options:
                continue
            current, values = options[key]
            previous = w.menu()
            menu = QMenu(w)
            w.setMenu(menu)
            if previous:
                previous.deleteLater()
            display = CAPTIONS[key]
            for name, value in values:
                caption = (MODES if key == "mode" else LEVELS if key == "thought_level" else {}).get(value, name)
                action = menu.addAction(caption.replace("&", "&&"))
                if key == "mode" and value in MODE_HELP:
                    action.setData(value)
                    action.setToolTip(mode_description(value))
                action.setCheckable(True)
                action.setChecked(current == value)
                if current == value:
                    display = caption
                action.triggered.connect(lambda _, k=key, v=value: self.pick_option(k, v))
            w.setText(display.replace("&", "&&"))
            w.setMaximumWidth(max(62, w.fontMetrics().horizontalAdvance(display) + 43))
            if key != "model":
                w.setMinimumWidth(min(w.maximumWidth(), 108))
            w.setToolTip(f"{CAPTIONS[key]} · {escape(display)}")
            w.setAccessibleName(f"{CAPTIONS[key]} {display}")
            if key == "mode":
                self.mode_help.bind(menu, current)
                w.setAccessibleDescription(mode_description(current) if current in MODE_HELP else "")
                if current in MODE_HELP:
                    w.setToolTip(mode_description(current))
        shown = [w for k, w in self.selectors.items() if k in options]
        self.choices.setVisible(bool(shown))
        self.choices.setMaximumWidth(sum(w.maximumWidth() + 4 for w in shown))
        self.sync()

    def pick_option(self, key, value):
        if key not in self.options or not any(v == value for _, v in self.options[key][1]):
            return
        if self.options[key][0] == value:
            self.set_options(self.options)
            return
        if key == "mode" and value in ("auto", "accept-edits", "codex-write") and not confirm(
            self, "작업 모드 변경", mode_description(value), "모드 변경"
        ):
            self.set_options(self.options)
            return
        self.option.emit(key, value)

    def set_state(self, enabled, busy, cancelling=False, setting=""):
        self.enabled = enabled
        self.busy = busy
        self.setting = setting
        self.stop.setVisible(busy)
        self.stop.setEnabled(not cancelling)
        self.send.setToolTip("진행 중인 작업에 지시 추가" if busy else "보내기 (Enter)")
        for w in self.selectors.values():
            w.setEnabled(enabled and not setting and not busy)
        self.sync()

    def sync(self):
        self.send.setEnabled(self.enabled and not self.setting and
                             (bool(self.edit.toPlainText().strip()) or bool(self.files)))

    def submit(self):
        if self.send.isEnabled():
            self.submitted.emit()

    def payload(self):
        text = self.edit.toPlainText().strip()
        if len(text) > 100_000:
            raise ValueError("메시지가 너무 깁니다. 10만 자 이하로 나누어 보내세요.")
        blocks = [{"type": "text", "text": text}] if text else []
        for file in self.files:
            cap = {"resource": "embeddedContext", "audio": "audio", "image": "image"}[file.block["type"]]
            if not self.capabilities.get(cap):
                raise ValueError("연결된 CLI가 이 첨부 형식을 지원하지 않습니다.")
            blocks.append(file.block)
        display = "\n".join([text] + [f"📎 {f.name}" for f in self.files]).strip()
        return blocks, display

    def clear_sent(self, draft, files):
        # A late server reply must not clear newer edits or steal focus from a different tab.
        if self.edit.toPlainText() == draft:
            self.edit.clear()
        self.files[:] = [file for file in self.files if not any(file is sent for sent in files)]
        self.refresh_files()
