"""MiniBrowser's native Antigravity tab. Only local user actions can open a project."""
import json
import os
from pathlib import Path
from time import time_ns

from PyQt6.QtCore import QFile, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QWidget,
)

from agy_client import AcpClient, same_folder
from agy_files import checked_path
from agy_sidebar import ProjectSidebar
from agy_state import read_layout, save_layout, write_file
from agy_transport import find_agy
from agy_update import UpdateDialog, UpdateMonitor, order, version_of
from agy_usage import LOW, QuotaMonitor, UsageDialog, brief, tightest
from agy_widgets import (
    STYLE,
    ElideLabel,
    box,
    button,
    confirm,
    frame,
    icon,
    label,
    restyle,
    row,
    symbol,
    tool,
)
from agy_workspace import Workspace, allow_close, status


def project_file():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MiniBrowser" / "antigravity-projects.json"


def load_paths(file):
    try:
        with file.open("rb") as stream:
            roots = json.loads(stream.read(128 * 1024))
    except (ValueError, OSError, RecursionError):
        return []
    if not isinstance(roots, list):
        return []
    return [item for item in roots if isinstance(item, str) and Path(item).is_absolute()
            and not any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in item)][:8]


def save_paths(file, roots):
    try:
        return write_file(file, json.dumps(roots, ensure_ascii=False).encode("utf-8"))
    except UnicodeError:
        return False


class SessionIndex:
    """Index IDs by deliberately opened folder without exposing titles or drafts."""

    def __init__(self, file):
        self.file = file
        self.by_id = {}
        self.persisted = True
        try:
            with file.open("rb") as stream:
                items = json.loads(stream.read(1024 * 1024))
        except (ValueError, OSError, RecursionError):
            return
        if isinstance(items, dict):
            self.by_id = {sid: path for sid, path in items.items() if isinstance(path, str)
                          and 0 < len(sid) <= 256 and len(path) <= 4096 and Path(path).is_absolute()}

    def remember(self, root, sid):
        if (not sid or sid in self.by_id or len(sid) > 256 or len(root) > 4096):
            return
        if len(self.by_id) >= 1024:
            self.by_id.pop(next(iter(self.by_id)))
        self.by_id[sid] = root
        self.persisted = save_paths(self.file, self.by_id)

    def forget(self, root):
        self.by_id = {sid: path for sid, path in self.by_id.items() if not same_folder(path, root)}
        self.persisted = save_paths(self.file, self.by_id)


def menu_action(menu, text, callback, glyph=None, enabled=True):
    action = menu.addAction(text.replace("&", "&&"))
    if glyph:
        action.setIcon(icon(glyph))
    action.setEnabled(enabled)
    action.triggered.connect(lambda _: callback())
    return action


def popup(parent, name, tip, updater, text="", role=""):
    control = tool(name, tip, text=text, role=role)
    menu = QMenu(control)
    menu.aboutToShow.connect(lambda: updater(menu))
    control.setMenu(menu)
    control.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    return control


class AntigravityTab(QWidget):
    provider = "Antigravity"
    glyph = "mark"
    shortcut = "Ctrl+Shift+A"
    titleChanged = pyqtSignal(str)

    def __init__(self, parent=None, *, state_path=None, client_factory=AcpClient):
        super().__init__(parent)
        self.setObjectName("AgyTab")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.state_path = Path(state_path) if state_path else project_file()
        self.recent = load_paths(self.state_path)
        self.sessions = SessionIndex(self.state_path.with_suffix(".sessions.json"))
        self.client_factory = client_factory
        self.chat_dir = self.state_path.with_name("antigravity-chat") if self.provider == "Antigravity" else None
        # Only the Antigravity CLI reports account quota and is updated from here.
        self.quota = QuotaMonitor(self) if self.chat_dir else None
        self.updates = UpdateMonitor(self) if self.chat_dir else None
        self.usage_dialog = self.update_dialog = None
        self.watch = False
        self.working = 0
        self.projects = []
        self.closed = False
        self.last_title = self.provider
        self.keybindings = []
        layout = box(self, space=0)
        layout.addWidget(self._header())
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.sidebar = None
        self.left_pref = None
        self.overlay = False
        self.left = False
        if self.chat_dir:
            self.layout_path = self.state_path.with_suffix(".state")
            self.sidebar = ProjectSidebar(self)
            self.split = QSplitter(Qt.Orientation.Horizontal)
            self.split.setHandleWidth(2)
            self.split.setChildrenCollapsible(False)
            self.split.addWidget(self.sidebar)
            self.split.addWidget(self.pages)
            self.split.setStretchFactor(1, 1)
            layout.addWidget(self.split, 1)
        else:
            layout.addWidget(self.pages, 1)
        self.home = self._welcome()
        self.pages.addWidget(self.home)
        self.setFocusProxy(self.start_btn)
        self._render_recent()
        if self.sidebar:
            self._restore_layout()
        self._sync()
        self._key("Ctrl+O", self.choose_project)
        self._key("Ctrl+N", self.new_chat)
        self._key("Ctrl+B", self.toggle_left)
        self._key("Ctrl+Alt+B", self.toggle_right)
        self._key("Ctrl+Shift+F", self.search)
        self._key("Ctrl+Shift+S", self.export)
        if self.quota:
            self.quota.changed.connect(self._sync)
            self.updates.changed.connect(self._sync)

    def keep_current(self):
        """Let the tab ask the CLI for quota and versions by itself while it is in view."""
        self.watch = bool(self.quota)
        if self.watch and self.isVisible():
            self.quota.wake()
            self.updates.wake()

    def showEvent(self, event):
        super().showEvent(event)
        if self.watch and not self.closed:
            self.quota.wake()
            self.updates.wake()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.quota:
            self.quota.sleep()

    def _restore_layout(self):
        state = read_layout(self.layout_path)
        self.has_layout = bool(state)
        self.unreadable_layout = state is None
        if state is None:
            self.save_note.setText("이전 상태를 읽을 수 없습니다. 폴더를 다시 열면 기존 상태 파일을 별도로 보관합니다.")
            self.save_note.show()
            state = {}
        width = state.get("width")
        self.rail_width = max(212, min(396, width)) if type(width) is int else 266
        self.split.setSizes([self.rail_width, 900])
        self.split.splitterMoved.connect(self._remember_width)
        if type(state.get("left")) is bool:
            self.left_pref = state["left"]
        active = None
        for group in state.get("groups", []):
            project = self._add_workspace(group["root"], restored=group)
            if same_folder(state.get("active"), project.root):
                active = project
        if self.projects:
            self.activate(active)

    def _remember_width(self):
        if self.left and self.width() >= 690:
            self.rail_width = self.sidebar.width()

    def _save_layout(self):
        if not self.sidebar or not self.projects and not self.has_layout:
            return True
        if self.unreadable_layout:
            if not QFile.copy(str(self.layout_path), f"{self.layout_path}.{time_ns()}.bak"):
                return False
            self.unreadable_layout = False
        project = self.current()
        saved = save_layout(self.layout_path, {
            "version": 1, "active": project.root if project else None,
            "width": self.rail_width, "left": self.left_pref,
            "groups": [p.snapshot() for p in self.projects],
        })
        self.has_layout |= saved
        return saved

    def _add_workspace(self, root, identity=None, restored=None):
        project = Workspace(root, self.sessions, self.client_factory, identity,
                            general=Path(root) == self.chat_dir, navigator=self if self.sidebar else None,
                            restored=restored)
        project.changed.connect(self._sync)
        self.projects.append(project)
        self.pages.addWidget(project)
        if self.sidebar:
            self.sidebar.add(project)
        return project

    def _key(self, binding, callback):
        key = QShortcut(QKeySequence(binding), self)
        key.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        key.activated.connect(callback)
        self.keybindings.append(key)

    def _header(self):
        header = frame("Header")
        header.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout = row(header, (9, 6, 9, 6), 5)
        self.toggle_history = tool("left", "대화 목록 (Ctrl+B)", self.toggle_left)
        self.toggle_history.setCheckable(True)
        layout.addWidget(self.toggle_history)
        self.folders = popup(self, "folder", "프로젝트 전환", self._project_menu, "프로젝트", "Project")
        layout.addWidget(self.folders)
        self.create = tool("new", "새 대화 (Ctrl+N)", self.new_chat)
        layout.addWidget(self.create)
        layout.addSpacing(5)
        self.title = ElideLabel("", "Caption")
        layout.addWidget(self.title, 1)
        if self.quota:
            self.update_chip = tool("update", "", self.show_update, "업데이트", "Notice", 16)
            self.update_chip.hide()
            layout.addWidget(self.update_chip)
            self.quota_chip = tool("usage", "", self.show_usage, "한도")
            layout.addWidget(self.quota_chip)
        self.jobs = popup(self, "jobs", "모든 프로젝트의 작업 보기", self._jobs_menu, "작업")
        layout.addWidget(self.jobs)
        self.review = tool("right", "파일 · 변경 · 계획 (Ctrl+Alt+B)", self.toggle_right)
        self.review.setCheckable(True)
        layout.addWidget(self.review)
        self.more = popup(self, "more", "대화와 프로젝트 관리", self._more_menu)
        layout.addWidget(self.more)
        self.header = header
        return header

    def _welcome(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        pane = QWidget()
        pane.setObjectName("Welcome")
        scroll.setWidget(pane)
        wrap = row(pane, (20, 12, 20, 12))
        column = QWidget()
        column.setMaximumWidth(520)
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        wrap.addWidget(column)
        main = box(column, space=10)
        center = Qt.AlignmentFlag.AlignHCenter
        main.addStretch(4)
        main.addWidget(symbol(self.glyph, 66, "#8fc1ff"), 0, center)
        main.addWidget(label(self.provider, "Hero"), 0, center)
        intro = ("바로 대화하거나 작업할 프로젝트를 선택하세요." if self.chat_dir else
                 "내 PC의 프로젝트를 열어 코드 작성과 검토를 시작하세요.")
        desc = label(intro, "Caption", True)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main.addWidget(desc)
        main.addSpacing(11)
        self.open_btn = button("프로젝트 폴더 열기", self.choose_project, "folder", not self.chat_dir)
        self.open_btn.setToolTip("폴더 선택 (Ctrl+O)")
        actions = [self.open_btn]
        if self.chat_dir:
            chat = button("프로젝트 없이 대화", self.open_general_chat, "chat", True)
            chat.setToolTip("일반 대화 열기 · 전용 폴더에서 CLI 권한 규칙 적용")
            actions.insert(0, chat)
        self.start_btn = actions[0]
        for action in actions:
            action.setMinimumWidth(218)
            action.setStyleSheet("QPushButton {min-height:30px; padding:6px 18px; font-size:15px;}")
            main.addWidget(action, 0, center)
        if self.chat_dir:
            self.usage_link = tool("usage", "", self.show_usage, "사용량 확인")
            main.addWidget(self.usage_link, 0, center)
        main.addSpacing(12)
        self.recent_card = frame("Card")
        self.recent_layout = box(self.recent_card, (12, 10, 12, 10), 4)
        main.addWidget(self.recent_card)
        self.save_note = label("최근 프로젝트 목록을 저장할 수 없습니다.", "Warning", True)
        self.save_note.hide()
        main.addWidget(self.save_note)
        self.cli_note = label("", "Caption", True)
        self.cli_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main.addWidget(self.cli_note)
        if self.chat_dir:
            self.update_link = tool("update", "", self.show_update, "CLI 업데이트 확인", size=16)
            main.addWidget(self.update_link, 0, center)
        help_btn = tool("tools", "CLI 설치 경로와 로그인, 권한 설정 안내", self.help, "연결 방법 및 단축키", size=16)
        main.addWidget(help_btn, 0, center)
        main.addStretch(5)
        return scroll

    def _render_recent(self):
        while self.recent_layout.count():
            item = self.recent_layout.takeAt(0).widget()
            item.hide()
            item.deleteLater()
        self.recent_card.setVisible(bool(self.recent))
        if self.recent:
            self.recent_layout.addWidget(label("최근 프로젝트", "Section"))
        for root in self.recent:
            line = QWidget()
            layout = row(line, space=4)
            name = (Path(root).name or root).replace("&", "&&")
            launch = tool("folder", root, lambda _, p=root: self.open_project(p), name)
            launch.setMaximumWidth(220)
            layout.addWidget(launch)
            layout.addWidget(ElideLabel(str(Path(root).parent), "Quiet"), 1)
            layout.addWidget(tool("x", "최근 목록에서만 지우기", lambda _, p=root: self._forget(p), size=15))
            self.recent_layout.addWidget(line)
        if self.cli_path():
            note = "일반 대화에도 CLI 권한 규칙이 적용됩니다." if self.chat_dir else "폴더를 열면 연결됩니다."
            self.cli_note.setText(f"{self.provider} CLI 설치 확인   ·   {note}")
        else:
            self.cli_note.setText(f"{self.provider} CLI를 찾지 못했습니다. 설치 경로를 확인하세요.")

    def _forget(self, root):
        self.recent = [p for p in self.recent if not same_folder(p, root)]
        if not self.sidebar or not any(same_folder(p.root, root) for p in self.projects):
            self.sessions.forget(root)
        self.save_note.setVisible(not save_paths(self.state_path, self.recent) or not self.sessions.persisted)
        self._render_recent()

    def choose_project(self):
        path = QFileDialog.getExistingDirectory(
            self, f"{self.provider} 프로젝트 폴더 선택", str(Path.home()),
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks)
        if path:
            self.open_project(path)

    def current(self):
        page = self.pages.currentWidget()
        return page if isinstance(page, Workspace) else None

    def open_general_chat(self):
        if self.chat_dir:
            self.open_project(self.chat_dir)

    def open_project(self, path, *, saved=None, new=False):
        if self.closed:
            return
        folder = Path(path)
        root = str(folder)
        general = folder == self.chat_dir
        existing = next((p for p in self.projects if same_folder(p.root, root)), None)
        if existing:
            if new or saved:
                existing.folded = False
            if saved and not existing.client:
                existing.show_saved(saved)
            self.activate(existing)
        if existing and existing.client:
            if saved:
                existing.resume(saved)
            elif new:
                existing.new_chat()
            return
        try:
            if general and not existing:
                # ACP needs an absolute cwd. Keep it separate from the browser profile and user projects.
                checked_path(folder.parent.parent, folder, directory=True, allow_missing=True)
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            identity = checked_path(folder, folder, directory=True)
            if existing and existing.previous_identity != [identity.st_dev, identity.st_ino]:
                raise ValueError("이전과 다른 폴더입니다. 저장한 초안을 확인한 후 이 항목을 닫고 폴더를 다시 선택하세요.")
            needs_trust = not general or any(folder.iterdir())
        except (OSError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "폴더 위치와 접근 권한을 확인하세요."
            QMessageBox.warning(self, "일반 대화 열기" if general else "프로젝트 열기", reason)
            return
        if needs_trust and not confirm(
            self, "일반 대화 폴더에 기존 파일이 있습니다." if general else f"이 폴더에서 {self.provider} CLI를 실행할까요?",
            f"{root}\n\nCLI가 폴더 설정을 불러오고 파일 수정과 명령 실행을 할 수 있습니다. "
            "파일 내용과 요청은 AI 서비스로 전달될 수 있습니다.\n\n"
            f"{self.permission_note(folder)}사용이 허용된 신뢰할 수 있는 폴더만 여세요.",
            "일반 대화 열기" if general else "프로젝트 열기",
        ):
            return
        project = existing or self._add_workspace(root, identity)
        project.identity = identity
        if new:
            project.selected = None
        if not general:
            self.recent = [root] + [p for p in self.recent if not same_folder(p, root)][:7]
            self.save_note.setVisible(not save_paths(self.state_path, self.recent))
        if not existing:
            self.activate(project)
        project.start()

    def activate(self, project, chat=None):
        if project is None:
            self._render_recent()
            self.pages.setCurrentWidget(self.home)
            self.setFocusProxy(self.start_btn)
        elif project in self.projects:
            project.review_overlay = False
            self.pages.setCurrentWidget(project)
            if chat:
                project.activate(chat)
            if not self.sidebar and project.current() and (chat or project.current().pending) and project.width() < 670:
                project.show_review("")
            self.setFocusProxy(project)
        if self.sidebar:
            self.overlay = False
            if project and chat:
                project.folded = False
            self.sidebar.select(project)
            self._arrange()
        self._sync()
        self.setFocus()

    def all_chats(self):
        return [chat for project in self.projects for chat in project.chats]

    def _sync(self):
        if self.closed:
            return
        project = self.current()
        active = project is not None
        chat = project.current() if project else None
        self.header.setVisible(bool(self.projects))
        self.toggle_history.setVisible(active or bool(self.sidebar))
        self.create.setVisible(active)
        self.review.setVisible(active)
        self.create.setEnabled(bool(project and (not project.client or project.client.connected)))
        self.review.setEnabled(bool(chat))
        self.toggle_history.setChecked(self.left if self.sidebar else bool(project and project.left))
        if self.sidebar:
            self.sidebar.status.setText(project.connection.full if project else "")
        self.review.setChecked(bool(project and project.right))
        name = project.name if project else "프로젝트"
        compact = self.width() < 400
        style = Qt.ToolButtonStyle
        self.folders.setToolButtonStyle(style.ToolButtonTextOnly if compact else style.ToolButtonTextBesideIcon)
        self.jobs.setToolButtonStyle(style.ToolButtonIconOnly if compact else style.ToolButtonTextBesideIcon)
        width = max(68, min(220, int(self.width() * .26) - 30))
        name = self.folders.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, width)
        self.folders.setText(name.replace("&", "&&") + "  ▾")
        self.folders.setIcon(icon("chat" if project and project.general else "folder"))
        self.folders.setToolTip(project.root if project else "프로젝트 전환")
        self.title.setText(chat.title if chat else project.selected.title if project and project.selected else "")
        chats = self.all_chats()
        waiting = sum(len(c.pending) for c in chats)
        working = sum(bool(c.turns) for c in chats)
        unread = sum(c.new_updates for c in chats)
        summary = f"승인 {waiting}" if waiting else f"진행 {working}" if working else f"답변 {unread}" if unread else ""
        self.jobs.setText(summary or "작업")
        self.jobs.setToolTip(summary or "모든 작업 보기")
        self.jobs.setIcon(icon("clock", "#ffc389") if waiting else icon("jobs"))
        if self.quota:
            self._show_cli(chat)
            if self.watch and working < self.working:
                self.quota.expire(self.isVisible())
        self.working = working
        title = self.provider + (" · " + summary if summary else "")
        if title != self.last_title:
            self.last_title = title
            self.titleChanged.emit(title)

    def _show_cli(self, chat):
        """Account quota and CLI version in the header, the sidebar and the start screen."""
        style = Qt.ToolButtonStyle
        beside = style.ToolButtonIconOnly if self.width() < 560 else style.ToolButtonTextBesideIcon
        models = chat.options.get("model") if chat else None
        model = next((caption for caption, value in models[1] if value == models[0]), "") if models else ""
        found = tightest(self.quota.groups, model)
        shade = "#ffc389" if found and found[1].left <= LOW else "#8f98a6" if self.quota.note else "#ced6e1"
        tip = self.quota.summary()
        for control, text in ((self.quota_chip, f"한도 {brief(found[1].left)}" if found else "한도"),
                              (self.sidebar.usage, brief(found[1].left) if found else "")):
            control.setText(text)
            control.setIcon(icon("usage", shade))
            control.setToolTip(tip)
            control.setToolButtonStyle(beside if text else style.ToolButtonIconOnly)
        # The start screen has no conversation, so it names the group that its figure belongs to.
        overall = tightest(self.quota.groups)
        self.usage_link.setText(f"사용량 확인   ·   {overall[0].replace('&', '&&')} {brief(overall[1].left)} 남음"
                                if overall else "사용량 확인")
        self.usage_link.setToolTip(tip)
        updates = self.updates
        # A connected CLI names its version. The newest one named stands in while --version tells nothing.
        named = [version_of(project.client.version.encode()) for project in self.projects if project.client]
        updates.hint = max(filter(None, named), key=order, default="")
        installed, latest = updates.current, updates.latest
        self.update_chip.setVisible(updates.available)
        self.update_chip.setText(f"업데이트 {latest}")
        self.update_chip.setToolButtonStyle(beside)
        if updates.available:
            note = f"Antigravity CLI {installed} → {latest} 업데이트"
            text = f"CLI {installed} → {latest} 업데이트"
        else:
            note = "설치된 Antigravity CLI의 버전과 최신 버전 확인"
            text = (f"CLI {installed}   ·   최신 버전" if installed and updates.reached else
                    f"CLI {installed}   ·   업데이트 확인" if installed else "CLI 업데이트 확인")
        self.update_chip.setToolTip(note)
        self.update_link.setText(text)
        self.update_link.setToolTip(note)
        restyle(self.update_link, "Notice" if updates.available else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.sidebar:
            self._arrange()
        self._sync()

    def _arrange(self):
        narrow = self.width() < 690
        self.left = bool(self.projects) and (self.overlay if narrow else self.left_pref is not False)
        self.sidebar.setMaximumWidth(16777215 if narrow else min(396, max(212, self.width() - 410)))
        self.sidebar.setVisible(self.left)
        self.pages.setVisible(not (self.left and narrow))
        if self.left and not narrow:
            self.split.setSizes([self.rail_width, max(410, self.width() - self.rail_width - 2)])
        if project := self.current():
            project._arrange()

    def show_sidebar(self, visible):
        if self.width() < 690:
            self.overlay = visible
        else:
            self.left_pref = visible
        if visible and self.width() < 960 and self.current():
            self.current().right_pref = False
        self._arrange()
        self._sync()
        if self.left:
            self.sidebar.search.setFocus()
            self.sidebar._reveal_selection()
        else:
            self.setFocus()

    def toggle_left(self):
        if self.sidebar:
            self.show_sidebar(not self.left)
        elif project := self.current():
            project.show_history(not project.left)

    def toggle_right(self):
        if (project := self.current()) and project.current():
            if self.sidebar and self.width() < 960:
                self.show_sidebar(False)
            project.show_review("" if project.right else "current")

    def new_chat(self):
        if not self.current():
            if not self.chat_dir:
                return self.choose_project()
            self.open_project(self.chat_dir, new=True)
        elif self.sidebar:
            self.open_project(self.current().root, new=True)
        elif project := self.current():
            project.new_chat()

    def search(self):
        if self.sidebar and self.projects:
            self.show_sidebar(True)
            self.sidebar.search.selectAll()
        elif project := self.current():
            project.show_history(True)
            project.search.selectAll()

    def export(self):
        if (project := self.current()) and project.current():
            project.current().export()

    def _project_menu(self, menu):
        menu.clear()
        if self.chat_dir:
            action = menu_action(menu, "프로젝트 없이 대화", self.open_general_chat, "chat")
            action.setCheckable(True)
            action.setChecked(bool(self.current() and self.current().general))
        menu_action(menu, "프로젝트 폴더 열기    Ctrl+O", self.choose_project, "add")
        menu_action(menu, "최근 프로젝트", lambda: self.activate(None), "clock")
        for project in self.projects:
            if project.general:
                continue
            text = menu.fontMetrics().elidedText(project.root, Qt.TextElideMode.ElideMiddle, 430)
            action = menu_action(menu, text, lambda p=project: self.open_project(p.root), "folder")
            action.setCheckable(True)
            action.setChecked(project is self.current())
        if project := self.current():
            menu.addSeparator()
            menu_action(menu, "대화 폴더 경로 복사" if project.general else "프로젝트 경로 복사",
                        lambda: QApplication.clipboard().setText(project.root), "copy")
            menu_action(menu, project.close_label, self.close_project, "x")

    def _jobs_menu(self, menu):
        menu.clear()
        entries = [(p, c) for p in self.projects for c in p.chats if c.has_turn or c.turns or c.pending]
        if not entries:
            menu_action(menu, "진행 중인 작업이 없습니다.", lambda: None, enabled=False)
        for project, chat in sorted(entries, key=lambda pair: (not pair[1].pending, not pair[1].turns)):
            title = menu.fontMetrics().elidedText(f"{project.name}  /  {chat.title}", Qt.TextElideMode.ElideRight, 360)
            menu_action(menu, f"{status(chat) or '완료'}    {title}", lambda p=project, c=chat: self.activate(p, c),
                        "clock" if chat.pending else "jobs" if chat.turns else "chat")

    def _more_menu(self, menu):
        menu.clear()
        project = self.current()
        chat = project.current() if project else None
        if self.chat_dir:
            menu_action(menu, "사용량 확인", self.show_usage, "usage")
            menu_action(menu, f"CLI {self.updates.latest} 업데이트" if self.updates.available else "CLI 업데이트 확인",
                        self.show_update, "update")
            menu.addSeparator()
        if chat:
            idle = not chat.turns and not chat.loading and not chat.setting
            menu_action(menu, "대화 검색    Ctrl+Shift+F", self.search, "left")
            menu_action(menu, "현재 대화에서 분기", project.fork, "fork",
                        idle and chat.ready and chat.has_turn and project.client.can("fork"))
            menu_action(menu, "대화 저장    Ctrl+Shift+S", self.export, "file", chat.has_turn)
            menu_action(menu, "대화 닫기", project.close_chat, "x", idle)
            menu.addSeparator()
            files = "일반 대화 파일" if project.general else "프로젝트 파일"
            for key, name, glyph in (("files", files, "folder"), ("diff", "변경 비교", "diff"),
                                     ("plan", "작업 계획", "plan")):
                menu_action(menu, name, lambda s=key: project.show_review(s), glyph)
            menu.addSeparator()
        if project:
            menu_action(menu, "일반 대화 다시 연결" if project.general else "프로젝트 다시 연결",
                        project.reconnect, "refresh", not project.client or not project.client.starting)
            menu_action(menu, project.close_label, self.close_project, "x")
        menu_action(menu, "연결 방법 및 단축키", self.help, "tools")

    def show_usage(self):
        if self.closed or not self.quota:
            return
        if not self.usage_dialog:
            self.usage_dialog = UsageDialog(self, self.quota)
        if not self.usage_dialog.isVisible():
            self.quota.refresh()
            self.usage_dialog.show()
        self.usage_dialog.raise_()
        self.usage_dialog.activateWindow()

    def show_update(self):
        if self.closed or not self.updates:
            return
        if not self.update_dialog:
            self.update_dialog = UpdateDialog(self, self.updates)
        if not self.update_dialog.isVisible():
            self.update_dialog.check_now()
            self.update_dialog.show()
        self.update_dialog.raise_()
        self.update_dialog.activateWindow()

    def cli_path(self):
        return find_agy()

    def permission_note(self, folder):
        temp = os.environ.get("TEMP")
        if temp and folder.is_relative_to(Path(temp)):
            return "Windows 임시 폴더입니다. 기본 모드에서도 파일 변경이 승인 없이 저장될 수 있습니다. "
        return "기존 CLI 권한 규칙이 적용되므로 모든 동작에 승인을 묻지는 않습니다. "

    def cli_help(self):
        path = find_agy()
        return [
            ("Antigravity CLI", path or "공식 CLI를 설치해 주세요. 기본 설치 위치는 %LOCALAPPDATA%\\agy\\bin\\agy.exe입니다."),
            ("로그인과 연결", ("PowerShell에서 agy login으로 로그인하세요. 일반 대화나 프로젝트를 열면 agy acp가 시작됩니다. "
             "연결이 끊기면 오른쪽 위 메뉴에서 다시 연결하세요.")),
            ("프로젝트 없이 대화", ("시작 화면이나 왼쪽 위 폴더 메뉴에서 여세요. 일반 대화는 아래 폴더의 파일을 공유하며 "
             f"기존 CLI 권한 규칙이 적용됩니다.\n{self.chat_dir}")),
            ("프로젝트와 대화 전환", ("왼쪽에서 프로젝트 추가를 누르면 여러 폴더를 함께 열 수 있습니다. "
             "일반 대화나 프로젝트 아래에서 제목을 선택하세요. ＋로 새 대화를 열고 Ctrl+B로 목록을 표시합니다.")),
            ("재시작 후 이어가기", ("탭을 열어 둔 채 종료하면 프로젝트와 선택한 대화, 텍스트 초안이 복원됩니다. "
             "대화를 선택해 CLI에 다시 연결하세요. 첨부는 다시 추가해야 하며 작업과 승인은 자동 재개되지 않습니다.")),
            ("사용량 확인", ("위쪽의 한도 표시는 선택한 모델이 속한 그룹에서 가장 적게 남은 한도입니다. 탭이 보이는 동안 "
             "5분마다, 그리고 답변이 끝난 뒤 다시 조회합니다. 눌러서 그룹별 한도와 초기화까지 남은 시간을 확인하세요. "
             "입력란 아래의 문맥 비율은 현재 대화가 차지하는 토큰 비율입니다.")),
            ("CLI 업데이트", ("탭을 처음 볼 때와 그 뒤 6시간마다 설치된 버전과 CLI 업데이트가 설치해 주는 버전을 비교합니다. "
             "새 버전이 있으면 위쪽에 업데이트 버튼이 나타납니다. 버튼이나 … 메뉴의 CLI 업데이트 확인에서 agy update를 "
             "실행하고, 끝나면 대화를 다시 연결하세요. Antigravity 앱은 사용하지 않습니다.")),
            ("로컬 프로젝트와 권한", ("CLI가 파일을 읽고 수정하며 명령을 실행합니다. 각 작업에는 기존 CLI 권한 규칙이 적용됩니다. "
             "표시된 승인 요청은 이번 한 번만 허용하거나 거부할 수 있습니다. 기본 모드도 임시 폴더나 허용된 경로에서는 변경이 바로 저장될 수 있습니다.")),
            ("대화 기록과 변경", ("MiniBrowser에서 연 대화는 폴더별로 표시합니다. 그 외 대화는 CLI 기록에서 선택하세요. "
             "데스크톱 앱 기록은 CLI의 /resume → Other에서 가져올 수 있는지 확인하세요. "
             "변경 비교와 작업 계획은 CLI가 전달한 항목만 표시합니다.")),
        ]

    def help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(f"MiniBrowser · {self.provider}")
        dlg.resize(min(525, max(310, self.width() - 32)), min(550, max(252, self.height() - 20)))
        layout = box(dlg, (14, 14, 14, 14))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        pane = QWidget()
        scroll.setWidget(pane)
        layout.addWidget(scroll)
        content = box(pane, (6, 6, 9, 6), 7)
        sections = self.cli_help() + [
            ("웹 탭 전환", ("위쪽에서 원하는 탭을 클릭하세요. ‘웹 탭으로’를 누르면 직전에 보던 페이지로 돌아갑니다. "
                       "대화와 작업은 계속 유지됩니다. 여기서 주소를 입력하면 새 웹 탭에서 열립니다.")),
            ("작업 모드", ("입력란 아래의 현재 모드나 펼친 메뉴 항목에 마우스를 올리면 원래 이름과 승인 범위가 표시됩니다.")),
            ("단축키", (f"{self.shortcut}    {self.provider}와 직전 웹 탭 전환\nCtrl+Tab    다음 탭\n"
                     "Ctrl+O    프로젝트 열기\nCtrl+N    새 대화\nCtrl+B    대화 목록\nCtrl+Alt+B    파일 · 변경 · 계획\n"
             "Ctrl+Shift+F    대화 검색\nCtrl+Shift+S    대화 저장\nEnter    전송 또는 지시 추가\nShift+Enter    줄바꿈")),
        ]
        for heading, desc in sections:
            content.addWidget(label(heading, "Strong"))
            body = label(desc, "Caption", True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            content.addWidget(body)
            content.addSpacing(8)
        content.addStretch()
        layout.addWidget(button("닫기", dlg.accept), 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()
        dlg.deleteLater()

    def close_project(self):
        project = self.current()
        if not project or not allow_close(self, project.chats, extra_drafts=sum(bool(e.draft) for e in project.saved)):
            return
        project.shutdown()
        self.projects.remove(project)
        if self.sidebar:
            self.sidebar.remove(project)
        self.pages.removeWidget(project)
        project.deleteLater()
        self.activate(self.projects[-1] if self.projects else None)

    def can_close(self):
        if self.closed:
            return True
        if not allow_close(self, self.all_chats(), saved=bool(self.sidebar and os.name == "nt")):
            return False
        if self.update_dialog and self.update_dialog.running and not confirm(
                self, f"{self.provider} 닫기", "CLI 업데이트가 진행 중입니다. 닫으면 업데이트를 중단하므로 CLI 설치가 "
                "완전하지 않을 수 있습니다.", "중단하고 닫기"):
            return False
        if not self._save_layout():
            return confirm(self, "상태 저장 실패", "프로젝트와 초안을 저장하지 못했습니다. 닫으면 진행 중인 작업이 중단되고 "
                           "저장하지 못한 초안이 사라집니다.", "저장하지 않고 닫기")
        return True

    def shutdown(self):
        if self.closed:
            return
        self._save_layout()
        self.closed = True
        if self.usage_dialog:
            self.usage_dialog.close()
        if self.update_dialog:
            self.update_dialog.shutdown()
        if self.quota:
            self.quota.shutdown()
            self.updates.shutdown()
        for project in self.projects:
            project.shutdown()

    def closeEvent(self, event):
        if self.can_close():
            self.shutdown()
            super().closeEvent(event)
        else:
            event.ignore()
