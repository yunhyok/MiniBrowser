"""Local projects, explicit user edits, and read-only changes and plans from coding agents."""

import difflib
import html
import os
import re
import stat
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFontDatabase,
    QKeySequence,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from agy_files import TextFile, checked_path, ordinary, read_text
from agy_widgets import button, confirm, icon, label, tool
from codex_changes import compare_sections, sections

_DIFF_LIMIT = 256 * 1024
_DIFF_HISTORY = 4 * 1024 * 1024
_ROLE = Qt.ItemDataRole.UserRole


@dataclass(frozen=True)
class _Change:
    old: str | None = None
    new: str | None = None
    patch: str | None = None
    move: str | None = None

    @property
    def size(self):
        return len(self.old or "") + len(self.new or "") + len(self.patch or "")

    @property
    def label(self):
        if self.move:
            return "이동"
        if self.patch is not None:
            return "수정"
        if self.old is None:
            return "추가" if self.new is not None else "변경"
        return "수정" if self.new is not None else "삭제"

    def title(self, path, *, short=False):
        names = [path, self.move] if self.move else [path]
        if short:
            names = [name.replace("\\", "/").rsplit("/", 1)[-1] for name in names]
        return " → ".join(names)


def _valid_name(value):
    # Reject instead of silently truncating or rewriting the path used for comparison.
    return (isinstance(value, str) and 0 < len(value) <= 4096
            and not re.search(r"[\x00-\x1f\x7f\u2028\u2029]", value))


def _diff_text(old, new):
    """Do not use the ACP path for I/O. Bound both output and quadratic matching work."""
    if old is None and new is None:
        return "변경 본문을 표시할 수 없습니다."
    if old == new:
        return "변경된 내용이 없습니다."
    before, after = (old or "").splitlines(True), (new or "").splitlines(True)
    if (len(before) + len(after) > 6000 or len(before) * len(after) > 2500000
            or any(len(line) > 16000 for lines in (before, after) for line in lines)):
        return "변경 범위가 커서 줄 단위 비교를 생략했습니다."
    lines = []
    for i, line in enumerate(difflib.unified_diff(before, after, lineterm="")):
        if i < 2:
            continue
        lines.append(line.rstrip("\r\n"))
        if line[:1] in ("+", "-") and not line.endswith(("\r", "\n")):
            lines.append("  ↳ 파일 끝에 줄 바꿈 없음")
    return "\n".join(lines) or "빈 파일입니다."


class _DiffColors(QSyntaxHighlighter):
    def highlightBlock(self, text):
        colors = {
            "+": ("#9ae8b4", "#19382c"),
            "-": ("#ffabab", "#472428"),
            "@": ("#a9ccff", "#1f3048"),
        }.get(text[:1])
        if colors:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(colors[0]))
            fmt.setBackground(QColor(colors[1]))
            self.setFormat(0, self.currentBlock().length() - 1, fmt)


def _reader(parent, diff=False):
    view = QPlainTextEdit(parent)
    view.setReadOnly(True)
    view.setAccessibleName("변경 제안" if diff else "파일 미리 보기")
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPixelSize(13)
    view.setFont(font)
    view.setTabStopDistance(view.fontMetrics().horizontalAdvance(" ") * 4)
    if diff:
        view.colors = _DiffColors(view.document())
    return view


class _PathLabel(QLabel):
    """Keep the file name visible when panel width is limited."""

    def __init__(self):
        super().__init__()
        self.path = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def display(self, path):
        self.path = path
        self.setToolTip(html.escape(path))
        self.setAccessibleName(path)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(
            self.path, Qt.TextElideMode.ElideMiddle, self.contentsRect().width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


_STYLE = """
QWidget#AgyReview {background:#202226; border-left:1px solid #393d45;}
QWidget#AgyReview QWidget {color:#eceef1; font-size:13px;}
QWidget#AgyReview QLabel {background:transparent; border:none; color:#c1c9d4;}
QWidget#AgyReview QPushButton {
    min-height:25px; padding:1px 8px; border:1px solid #4c515b;
    border-radius:5px; color:#e8ebf0; background:#2b2e34;
}
QWidget#AgyReview QPushButton:hover {background:#393e46;}
QWidget#AgyReview QPushButton:disabled {color:#979ead; border-color:#383d46; background:#22252b;}
QWidget#AgyReview QPushButton[section="true"] {
    border:none; border-radius:0; border-bottom:2px solid #383d45;
    padding:3px; min-height:28px; color:#bdc5d1; background:transparent;
}
QWidget#AgyReview QPushButton[section="true"]:hover {background:#2b2e34;}
QWidget#AgyReview QPushButton[section="true"]:checked {
    color:#edf4ff; border-bottom:2px solid #8fc1ff; font-weight:bold;
}
QWidget#AgyReview QPushButton:focus {border:1px solid #8fc1ff;}
QWidget#AgyReview QPushButton[section="true"]:focus {border:none; border-bottom:2px solid #383d45; background:#2b3645;}
QWidget#AgyReview QPushButton[section="true"]:focus:checked {border-bottom-color:#8fc1ff;}
QWidget#AgyReview QTreeWidget, QWidget#AgyReview QListWidget, QWidget#AgyReview QTextEdit {
    border:none; outline:none; background:#202226; padding:0;
}
QWidget#AgyReview QTreeWidget::item, QWidget#AgyReview QListWidget::item {
    padding:4px 3px; border-radius:4px;
}
QWidget#AgyReview QTreeWidget::item:hover, QWidget#AgyReview QListWidget::item:hover {background:#2c3037;}
QWidget#AgyReview QTreeWidget::item:selected, QWidget#AgyReview QListWidget::item:selected {
    background:#314b6b; color:#fff;
}
QWidget#AgyReview QPlainTextEdit {
    background:#15181d; color:#e5e9ef; border:1px solid #393e46; border-radius:4px;
    padding:5px; selection-background-color:#386cb0; selection-color:#fff; font-family:Consolas,"Malgun Gothic";
}
QWidget#AgyReview QPlainTextEdit:focus {border-color:#8fc1ff;}
QWidget#AgyReview QSplitter::handle {background:#383d45; height:3px;}
QWidget#AgyReview QSplitter::handle:hover {background:#8fc1ff;}
QWidget#AgyReview QProgressBar {min-height:4px; max-height:4px; border:0; background:#3a414a;}
QWidget#AgyReview QProgressBar::chunk {background:#8fc1ff;}
"""


class FileEditor(QDialog):
    """Opened from a user's tree selection. An agent cannot supply the edit target."""

    def __init__(self, file, parent):
        super().__init__(parent)
        self.file = file
        self.saved = False
        self.setWindowTitle(f"{file.path.name} · 파일 편집")
        self.resize(self.screen().availableGeometry().size().boundedTo(QSize(960, 740)) * 0.95)
        self.setStyleSheet("QDialog {background:#202226;}")
        layout = QVBoxLayout(self)
        self.name = _PathLabel()
        self.name.display(str(file.path))
        layout.addWidget(self.name)
        self.editor = _reader(self)
        self.editor.setReadOnly(False)
        self.editor.setAccessibleName("파일 편집기")
        self.editor.setPlainText(file.text)
        self.editor.setFocus()
        layout.addWidget(self.editor, 1)
        self.note = label("Ctrl+S로 저장할 수 있습니다.", "Caption", True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        line = "CRLF" if file.newline == "\r\n" else "LF"
        actions.addWidget(label(f"{file.encoding.upper()}   ·   {line}", "Caption"))
        actions.addStretch()
        self.save_button = button("저장", self.save, primary=True)
        self.save_button.setEnabled(False)
        actions.addWidget(self.save_button)
        actions.addWidget(button("닫기", self.reject))
        layout.addLayout(actions)
        self.shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self.shortcut.activated.connect(self.save)
        self.editor.document().modificationChanged.connect(self.save_button.setEnabled)

    def save(self):
        if not self.editor.document().isModified():
            return
        try:
            self.file.save(self.editor.document().toRawText().replace("\u2029", "\n"))
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc) if isinstance(exc, ValueError) else "저장할 수 없습니다. 파일과 쓰기 권한을 확인하세요.")
            return
        self.saved = True
        self.editor.document().setModified(False)
        self.note.setText("파일을 저장했습니다.")

    def reject(self):
        if self.editor.document().isModified() and not confirm(
            self, "파일 편집", "저장하지 않은 편집 내용을 버릴까요?", "버리고 닫기"
        ):
            return
        super().reject()


class ReviewPanel(QWidget):
    """Lazy session-local inspector. Only manual file actions can read local content."""

    attachRequested = pyqtSignal(str)
    quoteRequested = pyqtSignal(str, str)

    def __init__(self, root: str, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self.setObjectName("AgyReview")
        self.setStyleSheet(_STYLE)
        self.setMinimumWidth(225)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self._section = "files"
        self._buttons = {}
        self._pages = {}
        self._diffs = OrderedDict()
        self._trimmed_diffs = False
        self._plan = []
        self._plan_size = 0
        self._dirty = set()
        self._update = QTimer(self)
        self._update.setSingleShot(True)
        self._update.timeout.connect(self._render)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 3, 10, 10)
        layout.setSpacing(10)
        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        for name, title in (("files", "파일"), ("diff", "변경"), ("plan", "계획")):
            btn = button(title, lambda checked, s=name: self.select_section(s))
            btn.setCheckable(True)
            btn.setChecked(name == self._section)
            btn.setProperty("section", True)
            self._buttons[name] = btn
            tabs.addWidget(btn, 1)
        layout.addLayout(tabs)
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)

    def showEvent(self, event):
        super().showEvent(event)
        self._render()

    def select_section(self, name: str):
        if name not in self._buttons:
            raise ValueError(name)
        self._section = name
        if any(btn.hasFocus() for btn in self._buttons.values()):
            self._buttons[name].setFocus()
        for key, btn in self._buttons.items():
            btn.setChecked(key == name)
        self._render()

    def _render(self):
        if not self.isVisible():
            return
        name = self._section
        if name not in self._pages:
            page = QWidget()
            body = QVBoxLayout(page)
            body.setContentsMargins(0, 0, 0, 0)
            body.setSpacing(8)
            {"files": self._build_files, "diff": self._build_diff, "plan": self._build_plan}[name](body)
            self._pages[name] = page
            self._stack.addWidget(page)
            self._dirty.add(name)
        self._stack.setCurrentWidget(self._pages[name])
        if name in self._dirty:
            self._dirty.discard(name)
            {"files": self._refresh, "diff": self._show_changes, "plan": self._show_plan}[name]()

    def _invalidate(self, name):
        self._dirty.add(name)
        if self._section == name and self.isVisible() and not self._update.isActive():
            self._update.start(45)

    def _build_files(self, body):
        header = QHBoxLayout()
        label = _PathLabel()
        label.display(str(self.root))
        header.addWidget(label, 1)
        header.addWidget(tool("refresh", "파일 목록 새로 고침", self._refresh))
        body.addLayout(header)
        self._icons = {True: icon("folder", "#9bc8ff"), False: icon("file", "#b4bfce")}
        self.tree = QTreeWidget()
        self.tree.setAccessibleName("프로젝트 파일")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setIndentation(15)
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemSelectionChanged.connect(self._select_file)
        self.tree.itemActivated.connect(self._open_file)
        self.files = QSplitter(Qt.Orientation.Vertical)
        self.files.setChildrenCollapsible(False)
        self.files.addWidget(self.tree)
        self._file_preview = self._preview(False)
        self.files.addWidget(self._file_preview)
        self._file_preview.hide()
        body.addWidget(self.files, 1)
        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self._hint)
        buttons = QHBoxLayout()
        self.open_button = button("미리 보기", self._open_file)
        self.attach_button = button("대화에 첨부", self._attach, "attach")
        buttons.addWidget(self.open_button, 1)
        buttons.addWidget(self.attach_button, 1)
        body.addLayout(buttons)

    def files_changed(self):
        # Keep a selected preview in place until the user returns to the file list.
        if "files" in self._pages and self.tree.currentItem():
            self._dirty.add("files")
        else:
            self._invalidate("files")

    def _refresh(self):
        self.tree.clear()
        self._select_file()
        self._children(self.tree.invisibleRootItem(), self.root)

    def _expand(self, item):
        if not item.childCount():
            self._children(item, item.data(0, _ROLE))

    def _children(self, item, folder):
        children = []
        note = ""
        try:
            checked_path(self.root, folder, directory=True)
            with os.scandir(folder) as entries:
                for i, entry in enumerate(entries):
                    if i >= 2000:
                        note = "목록은 폴더별로 2,000개까지 표시합니다."
                        break
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if ordinary(info) and (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                        children.append((stat.S_ISDIR(info.st_mode), entry.name))
        except (OSError, ValueError):
            note = "이 폴더를 열 수 없습니다."
        for is_dir, name in sorted(children, key=lambda child: (not child[0], child[1].casefold())):
            row = QTreeWidgetItem(item, [name])
            row.setIcon(0, self._icons[is_dir])
            row.setToolTip(0, html.escape(str(folder / name)))
            row.setData(0, _ROLE, folder / name)
            if is_dir:
                row.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        if note or not children:
            hint = QTreeWidgetItem(item, [note or "표시할 항목 없음"])
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setToolTip(0, hint.text(0))

    def _file(self):
        row = self.tree.currentItem()
        if row and row.isSelected() and row.childIndicatorPolicy() != QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator:
            return row.data(0, _ROLE)
        return None

    def _select_file(self):
        self._file_preview.hide()
        self._hint.setText("파일을 두 번 클릭하면 미리 볼 수 있습니다.")
        selected = self._file() is not None
        self.open_button.setEnabled(selected)
        self.attach_button.setEnabled(selected)

    def _open_file(self, *_):
        path = self._file()
        if path is None:
            return
        try:
            text = read_text(self.root, path)
        except (OSError, ValueError) as err:
            self._file_preview.hide()
            self._hint.setText(str(err) if isinstance(err, ValueError) else "파일을 열 수 없습니다.")
            return
        self._hint.clear()
        self._file_preview.name.display(str(path.relative_to(self.root)))
        self._file_preview.editor.setPlaceholderText("빈 파일입니다.")
        self._file_preview.editor.setPlainText(text)
        self._file_preview.show()
        self.files.setSizes([200, 300])
        self.tree.scrollToItem(self.tree.currentItem())

    def _attach(self):
        path = self._file()
        if path is not None:
            try:
                checked_path(self.root, path)
            except (OSError, ValueError):
                self._hint.setText("파일을 다시 확인해 주세요.")
            else:
                self.attachRequested.emit(str(path))

    def _edit(self):
        path = self._file()
        if path is None:
            return
        try:
            snapshot = TextFile(self.root, path)
        except (OSError, ValueError) as err:
            self._hint.setText(str(err) if isinstance(err, ValueError) else "파일을 열 수 없습니다.")
            return
        dialog = FileEditor(snapshot, self)
        dialog.exec()
        if dialog.saved and self._file() == path:
            self._open_file()
        dialog.deleteLater()

    def _quote(self, pane):
        selection = pane.editor.textCursor().selectedText().replace("\u2029", "\n")
        if selection:
            self.quoteRequested.emit(pane.name.path, selection)

    def _preview(self, diff):
        pane = QWidget()
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        pane.name = _PathLabel()
        header.addWidget(pane.name, 1)
        quote = tool("chat", "선택한 부분을 대화에 인용", lambda: self._quote(pane), size=16)
        quote.setEnabled(False)
        header.addWidget(quote)
        if not diff:
            header.addWidget(tool("new", "직접 편집", self._edit, size=16))
        header.addWidget(button("확대", lambda: self._enlarge(pane, diff)))
        layout.addLayout(header)
        pane.editor = _reader(pane, diff)
        pane.editor.copyAvailable.connect(quote.setEnabled)
        layout.addWidget(pane.editor, 1)
        return pane

    def _enlarge(self, pane, diff, comparison=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("변경 제안" if diff else "파일 미리 보기")
        if comparison is not None:
            partial = self._displayed_change and self._displayed_change[1].patch is not None
            dialog.setWindowTitle("디스크(−)와 제안(+)의 변경 구간 비교" if partial else "디스크 파일(−)과 변경 제안(+) 비교")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.resize(self.screen().availableGeometry().size().boundedTo(QSize(940, 680)) * 0.95)
        dialog.setStyleSheet("QDialog {background:#202226;}")
        layout = QVBoxLayout(dialog)
        name = _PathLabel()
        name.display(pane.name.path)
        layout.addWidget(name)
        content = _reader(dialog, diff)
        content.setPlaceholderText(pane.editor.placeholderText())
        content.setPlainText(comparison if comparison is not None else pane.editor.toPlainText())
        layout.addWidget(content, 1)
        layout.addWidget(button("닫기", dialog.close), 0, Qt.AlignmentFlag.AlignRight)
        dialog.show()

    def _build_diff(self, body):
        self._diff_note = QLabel()
        self._diff_note.setWordWrap(True)
        body.addWidget(self._diff_note)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        self.changes = QListWidget()
        self.changes.setAccessibleName("도구가 제공한 변경 제안")
        self.changes.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.changes.currentItemChanged.connect(self._show_diff)
        self.changes.itemActivated.connect(lambda: self._enlarge(self._diff_preview, True))
        splitter.addWidget(self.changes)
        self._diff_preview = self._preview(True)
        self._displayed_change = None
        splitter.addWidget(self._diff_preview)
        splitter.setSizes([100, 300])
        body.addWidget(splitter, 1)
        self.compare = button("디스크 파일과 비교", self._compare, "diff")
        self.compare.setEnabled(False)
        body.addWidget(self.compare)

    def add_diff(self, path: str, old: str | None, new: str | None, tool_id: str):
        if not _valid_name(path) or any(value is not None and not isinstance(value, str) for value in (old, new)):
            return
        # Approval uses C:\... and completion uses /C:/... for the same tool.
        # Preserve ".." for checked_path to reject at comparison time.
        if os.name == "nt":
            if re.match(r"^/[a-zA-Z]:/", path):
                path = path[1:]
            path = path.replace("\\", "/")
        self._remember(path, tool_id, _Change(old, new))

    def set_codex_changes(self, changes: list[dict], tool_id: str) -> bool:
        # patchUpdated replaces the entire list, including removal of prior paths.
        paths = {c["path"] for c in changes if _valid_name(c.get("path"))}
        for key in list(self._diffs):
            if key[0] == tool_id[:256] and key[1] not in paths:
                del self._diffs[key]
                self._invalidate("diff")
        for change in changes:
            self.add_codex_change(change, tool_id)
        self._buttons["diff"].setText(f"변경 {len(self._diffs)}")
        return bool(self._diffs)

    def add_codex_change(self, change: dict, tool_id: str):
        """Accept a single fileChange entry. Started and completed events share one row."""
        if not isinstance(change, dict):
            return
        path, kind = change.get("path"), change.get("kind")
        if not _valid_name(path) or not isinstance(kind, dict):
            return
        operation = kind.get("type")
        move = kind.get("move_path")
        if move is not None and (operation != "update" or not _valid_name(move)):
            return
        diff = change.get("diff")
        if not isinstance(diff, str) or len(diff) > _DIFF_LIMIT or "\x00" in diff:
            diff = None
        if operation == "update":
            lines = diff.splitlines() if diff else []
            if len(lines) > 6000 or any(len(line) > 16000 for line in lines):
                diff = None
            value = _Change(patch=diff, move=move)
        elif operation == "add":
            value = _Change(new=diff)
        elif operation == "delete":
            value = _Change(old=diff)
        else:
            return
        self._remember(path, tool_id, value)

    def _remember(self, path, tool_id, value):
        key = (str(tool_id)[:256], path)
        if value.size > _DIFF_LIMIT:
            value = _Change()
        if self._diffs.get(key) == value:
            return
        self._diffs[key] = value
        self._diffs.move_to_end(key)
        total = sum(item.size for item in self._diffs.values())
        while len(self._diffs) > 128 or total > _DIFF_HISTORY:
            total -= self._diffs.popitem(last=False)[1].size
            self._trimmed_diffs = True
        self._buttons["diff"].setText(f"변경 {len(self._diffs)}")
        self._invalidate("diff")

    def _show_changes(self):
        current = self.changes.currentItem()
        key = current.data(_ROLE) if current else None
        self.changes.blockSignals(True)
        self.changes.clear()
        if not self._diffs:
            self._show_diff(None)
            self._diff_note.setText("아직 표시할 변경 제안이 없습니다.")
        if self._trimmed_diffs:
            self._buttons["diff"].setToolTip(f"최근 변경 제안 {len(self._diffs)}건만 표시합니다.")
        active = 0
        for index, (ident, value) in enumerate(reversed(self._diffs.items())):
            path = ident[1]
            item = QListWidgetItem(f"{value.label}   {value.title(path, short=True)}")
            item.setToolTip(html.escape(value.title(path)))
            item.setData(_ROLE, ident)
            self.changes.addItem(item)
            if ident == key:
                active = index
        self.changes.blockSignals(False)
        self._diff_preview.setVisible(bool(self._diffs))
        if self._diffs:
            self.changes.setCurrentRow(active)

    def select_change(self, tool_id):
        self.select_section("diff")
        if not self.isVisible():
            return
        for index in range(self.changes.count()):
            item = self.changes.item(index)
            if item.data(_ROLE)[0] == str(tool_id)[:256]:
                self.changes.setCurrentItem(item)
                return
        self._diff_note.setText("이 도구의 변경 기록이 더 이상 표시 목록에 없습니다.")
        self.changes.setCurrentRow(-1)

    def _show_diff(self, item):
        if not item:
            self._displayed_change = None
            self.compare.setEnabled(False)
            self._diff_preview.hide()
            return
        key = item.data(_ROLE)
        if key in self._diffs:
            # Keep the reader's selection and scroll position when other changes arrive.
            change = (key, self._diffs[key])
            if self._displayed_change == change:
                return
            self._displayed_change = change
            value = self._diffs[key]
            self._diff_preview.show()
            self._diff_preview.name.display(value.title(key[1]))
            if value.patch is not None:
                target = "이동 대상 파일의 " if value.move else "패치에 표시된 "
                self._diff_note.setText(f"{target}변경 구간만 비교합니다.")
                self.compare.setEnabled(bool(value.patch))
                self._diff_preview.editor.setPlainText(value.patch or "비교할 변경 구간이 없습니다.")
            else:
                self._diff_note.setText("도구가 보낸 변경 제안입니다. 실제 저장 결과와 다를 수 있습니다.")
                self.compare.setEnabled(value.old is not None or value.new is not None)
                self._diff_preview.editor.setPlainText(_diff_text(value.old, value.new))

    def _comparison_path(self, name):
        path = Path(name)
        if path.is_absolute():
            return path
        if path.anchor:  # A drive-relative name like C:file must not be rebased.
            raise ValueError
        return self.root / path

    def _compare(self):
        # Explicit read only. Always check the path again at the point of use.
        if not self._displayed_change or not self.compare.isEnabled():
            return
        key, value = self._displayed_change
        if self._diffs.get(key) != value:
            self._render()
            return
        try:
            hunks = sections(value.patch) if value.patch is not None else None
        except ValueError as err:
            self._diff_note.setText(str(err))
            return
        deletion = value.old is not None and value.new is None
        try:
            path = self._comparison_path(key[1])
            if deletion or value.move:
                # A missing root/parent is not evidence that a deletion succeeded.
                checked_path(self.root, path.parent, directory=True)
            if value.move:
                try:
                    checked_path(self.root, path)
                except FileNotFoundError:
                    pass  # The source may already have been moved.
                path = self._comparison_path(value.move)
        except (ValueError, OSError):
            self._diff_note.setText("프로젝트 안의 경로인지 확인할 수 없어 비교할 수 없습니다.")
            return
        try:
            disk = read_text(self.root, path)
        except FileNotFoundError:
            self._diff_note.setText("디스크에 파일이 없습니다. 삭제 제안과 일치합니다." if deletion
                                    else "디스크에 해당 파일이 없습니다.")
            return
        except (ValueError, OSError):
            self._diff_note.setText("프로젝트 안의 일반 텍스트 파일만 비교할 수 있습니다.")
            return
        if hunks is not None:
            delta = compare_sections(disk, hunks)
            target = "이동 대상 파일의 " if value.move else ""
            status = "다릅니다" if delta else "일치합니다"
            self._diff_note.setText(f"{target}변경 구간의 줄 내용이 {status}.")
            if delta:
                self._enlarge(self._diff_preview, True, delta)
            return
        if disk == value.new:
            self._diff_note.setText("현재 디스크 파일과 제안 내용이 일치합니다.")
            return
        if value.new is not None and disk.replace("\r\n", "\n") == value.new.replace("\r\n", "\n"):
            self._diff_note.setText("줄바꿈 형식만 다릅니다. 줄 내용은 일치합니다.")
            return
        self._diff_note.setText("현재 디스크 파일과 제안 내용이 다릅니다.")
        self._enlarge(self._diff_preview, True, _diff_text(disk, value.new))

    def _build_plan(self, body):
        self._plan_label = QLabel()
        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setAccessibleName("작업 진행률")
        self.plan = QTextEdit()
        self.plan.setReadOnly(True)
        self.plan.setAccessibleName("작업 계획")
        self.plan.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        body.addWidget(self._plan_label)
        body.addWidget(self._progress)
        body.addWidget(self.plan, 1)

    def set_plan(self, entries: list[dict]):
        self._plan_size = len(entries)
        self._plan = [
            (str(e.get("content", ""))[:2000], str(e.get("status", ""))[:24], str(e.get("priority", ""))[:24])
            for e in entries[:100] if isinstance(e, dict)
        ]
        done = sum(status == "completed" for _, status, _ in self._plan)
        title = f"계획 {done}/{len(self._plan)}" if self._plan else "계획"
        self._buttons["plan"].setText(title if len(self._plan) < 100 else "계획 100")
        self._invalidate("plan")

    def _show_plan(self):
        done = sum(status == "completed" for _, status, _ in self._plan)
        count = len(self._plan)
        note = f"전체 {count}개 중 {done}개 완료" if count else "아직 전달된 작업 계획이 없습니다."
        if self._plan_size > count:
            note = f"처음 {count}개 항목 중 {done}개 완료"
        self._plan_label.setText(note)
        self._progress.setVisible(bool(count))
        self._progress.setRange(0, max(count, 1))
        self._progress.setValue(done)
        parts = []
        for index, (content, status, priority) in enumerate(self._plan, 1):
            label, color = {"completed": ("완료", "#90dbaa"), "in_progress": ("진행 중", "#8fc1ff")}.get(
                status, ("대기", "#b3bdc9"))
            rank = {"high": "높음", "medium": "보통", "low": "낮음"}.get(priority)
            info = f" · 우선순위 {rank}" if rank else ""
            text = html.escape(content).replace("\n", "<br>")
            parts.append(
                f'<p style="margin-top:10px; margin-bottom:3px; color:{color}"><b>{index:02}. {label}</b>'
                f'<span style="color:#adb8c7">{info}</span></p>'
                f'<p style="margin-top:0; margin-bottom:14px">{text}</p>'
            )
        self.plan.setHtml("".join(parts))
