"""One local working directory, its CLI connection, and independent live conversations."""
import os
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from agy_chat import Conversation
from agy_client import AcpClient, label_text, object_list, same_folder
from agy_state import SavedChat
from agy_widgets import ElideLabel, box, button, confirm, icon, label, row, symbol, tool


def draft(chat):
    return bool(chat.composer.edit.toPlainText().strip() or chat.composer.files)


def status(chat):
    if chat.pending:
        return "승인 대기"
    if chat.cancelling:
        return "중지 중"
    if chat.turns:
        return "진행 중"
    if chat.loading:
        return "준비 중"
    if not chat.ready:
        return "연결 끊김"
    if chat.new_updates:
        return "새 답변"
    return ""


def allow_close(owner, chats, *, saved=False, extra_drafts=0):
    jobs = sum(bool(c.turns) for c in chats)
    drafts = sum(bool(c.composer.files) if saved else draft(c) for c in chats) + extra_drafts
    if not jobs and not drafts:
        return True
    lines = []
    if jobs:
        lines.append(f"진행 중인 작업 {jobs}개에 중지를 요청합니다. 이미 적용된 변경은 유지됩니다.")
    if drafts and saved:
        lines.append(f"대화 {drafts}개의 첨부는 다시 추가해야 합니다. 입력한 텍스트는 보관됩니다.")
    elif drafts:
        lines.append(f"보내지 않은 메시지 또는 첨부가 있는 대화 {drafts}개가 닫힙니다. 초안은 사라집니다.")
    return confirm(owner, f"{owner.provider} 닫기", "\n\n".join(lines), "닫기")


class Workspace(QWidget):
    changed = pyqtSignal()

    def __init__(self, root, sessions, client_factory=AcpClient, identity=None, *, general=False,
                 navigator=None, restored=None):
        super().__init__()
        self.root = root
        self.identity = identity
        self.sessions = sessions
        self.general = general
        self.navigator = navigator
        restored = restored or {}
        self.saved = restored.get("chats", [])
        self.selected = restored.get("selected")
        self.previous_identity = restored.get("identity")
        self.folded = restored.get("folded") is True
        self.name = "일반 대화" if general else Path(root).name or root
        self.close_label = "일반 대화 모두 닫기" if general else "현재 프로젝트 닫기"
        self.factory = client_factory
        self.provider = getattr(client_factory, "provider", "Antigravity")
        self.client = None
        self.closed = False
        self.chats = []
        self.history = {}
        self.cursor = ""
        self.early = {}
        self.listing = False
        self.left_pref = None
        self.right_pref = restored.get("right") if type(restored.get("right")) is bool else (False if general else None)
        self.left = self.right = False
        self.review_overlay = False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.rail = self._sidebar()
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        if navigator:
            box(self).addWidget(self.stack)
        else:
            self.split = QSplitter(Qt.Orientation.Horizontal)
            self.split.setHandleWidth(2)
            self.split.setChildrenCollapsible(False)
            box(self).addWidget(self.split)
            self.split.addWidget(self.rail)
            self.split.addWidget(self.stack)
            self.split.setStretchFactor(0, 0)
            self.split.setStretchFactor(1, 1)
            self.split.setSizes([230, 820])
        self.cover = QScrollArea()
        self.cover.setWidgetResizable(True)
        pane = QWidget()
        self.cover.setWidget(pane)
        content = QWidget()
        content.setMaximumWidth(560)
        row(pane, (14, 14, 14, 14)).addWidget(content)
        layout = box(content, space=10)
        layout.addStretch()
        center = Qt.AlignmentFlag.AlignHCenter
        self.cover_icon = symbol(getattr(self.factory, "glyph", "mark"), 54, "#8fc1ff")
        layout.addWidget(self.cover_icon, 0, center)
        self.headline = ElideLabel(f"{self.provider} 연결 중…", "Title")
        self.headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.headline)
        self.location = ElideLabel(self.root, "Caption", Qt.TextElideMode.ElideMiddle)
        self.location.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.location.hide()
        layout.addWidget(self.location)
        self.info = label("", "Caption", True)
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.info)
        self.preview = QPlainTextEdit()
        self.preview.setAccessibleName("저장한 초안")
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(96)
        self.preview.hide()
        layout.addWidget(self.preview)
        self.retry = button("다시 연결", self._retry, "refresh", True)
        self.retry.hide()
        layout.addWidget(self.retry, 0, center)
        layout.addStretch()
        self.stack.addWidget(self.cover)
        self.setFocusProxy(self.stack)
        if restored:
            self.show_saved(self.selected)
        self._refresh_view()

    def show_saved(self, entry):
        self.selected = entry
        self.stack.setCurrentWidget(self.cover)
        self.headline.setText(entry.title if entry else self.name)
        self.location.show()
        self.info.setText("저장된 초안이 있습니다. 폴더를 확인한 뒤 연결하세요." if entry and entry.draft
                          else "폴더를 확인한 뒤 연결하세요.")
        self.preview.setPlainText(entry.draft if entry else "")
        self.preview.setVisible(bool(entry and entry.draft))
        if not self.client:
            self.connection.setText("연결 전")
        self.retry.setText("대화 이어가기" if entry else "연결하기")
        self.retry.show()
        self.setFocusProxy(self.retry)

    def _sidebar(self):
        rail = QWidget(self.navigator.sidebar if self.navigator else None)
        self.refresh = tool("refresh", "CLI 대화 기록 새로 고침", self.refresh_history, size=16)
        if self.navigator:
            self.search = self.navigator.sidebar.search
            outer = box(rail, space=1)
            heading = row(space=1)
            outer.addLayout(heading)
            self.fold = tool("down", f"{self.name} 대화 목록 접기 또는 펼치기", self._toggle_group, size=13)
            heading.addWidget(self.fold)
            self.group_name = tool("chat" if self.general else "folder", self.root,
                                   lambda: self.navigator.open_project(self.root), self.name, "Group", 16)
            self.group_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.group_name.setCheckable(True)
            heading.addWidget(self.group_name, 1)
            self.new_btn = tool("add", f"{self.name}에서 새 대화", lambda: self.navigator.open_project(
                self.root, new=True), size=16)
            heading.addWidget(self.new_btn)
            self.body = QWidget()
            outer.addWidget(self.body)
            layout = box(self.body, (13, 0, 0, 3), 4)
        else:
            rail.setObjectName("Rail")
            rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            rail.setMinimumWidth(175)
            rail.setMaximumWidth(396)
            layout = box(rail, (10, 12, 10, 9), 8)
            self.new_btn = button("새 대화", self.new_chat, "new", True)
            self.new_btn.setToolTip("새 대화 (Ctrl+N)")
            layout.addWidget(self.new_btn)
            self.search = QLineEdit()
            self.search.setPlaceholderText("대화 검색")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self._filter)
            self.search.returnPressed.connect(self._first_match)
            layout.addWidget(self.search)
            heading = row(margins=(5, 2, 0, 0))
            heading.addWidget(label("프로젝트 대화", "Section"))
            heading.addStretch()
            layout.addLayout(heading)
        heading.addWidget(self.refresh)
        self.list = QListWidget()
        self.list.setAccessibleName(self.name if self.general else f"{self.name} 대화")
        if self.navigator:
            self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.list.setUniformItemSizes(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._choose)
        self.list.itemActivated.connect(self._choose)
        layout.addWidget(self.list, 1)
        self.archive = button("CLI 기록", self._refresh_view, "clock")
        self.archive.setCheckable(True)
        self.archive.setToolTip("기존 CLI 기록은 작업 폴더를 확인한 뒤 가져오세요.")
        self.archive.hide()
        layout.addWidget(self.archive)
        self.history_note = label("", "Caption", True)
        self.history_note.hide()
        layout.addWidget(self.history_note)
        self.older = button("이전 대화 더 보기", lambda: self.refresh_history(True))
        self.older.hide()
        layout.addWidget(self.older)
        self.connection = ElideLabel("연결 중", "Quiet")
        if self.navigator:
            self.connection.setParent(rail)
            self.connection.hide()
        else:
            layout.addWidget(self.connection)
        return rail

    def _toggle_group(self):
        self.folded = not self.folded
        self._filter(self.search.text())

    def current(self):
        page = self.stack.currentWidget()
        return page if isinstance(page, Conversation) else None

    def lookup(self, sid):
        return next((c for c in self.chats if sid and c.sid == sid), None)

    def _connect(self):
        self.client = self.factory(self.root, self)
        self.client.identity = self.identity
        self.client.ready.connect(self._ready)
        self.client.failed.connect(self._failed)
        self.client.updated.connect(self._update)
        self.client.permission.connect(self._permission)
        self.headline.setText(f"{self.provider} 연결 중…")
        self.info.setText("일반 대화 전용 폴더에서 CLI를 시작합니다." if self.general else "선택한 프로젝트에서 로컬 CLI를 시작합니다.")
        self.preview.hide()
        self.connection.setText("연결 중…")
        self.retry.setText("다시 연결")
        self.retry.hide()
        self.listing = False
        self.early.clear()
        self._refresh_view()
        self.client.start()

    def start(self):
        if not self.client and not self.closed:
            self._connect()

    def _retry(self):
        if self.client and self.client.connected:
            if self.selected and self.selected.draft:
                entry, self.selected = self.selected, None
                self.open_chat(restored=SavedChat("", "새 대화", entry.draft))
                entry.draft = ""
                self._refresh_view()
            else:
                self.new_chat()
        else:
            self.reconnect()

    def reconnect(self):
        if self.closed or self.client and self.client.starting:
            return
        if self.navigator and not self.client:
            self.navigator.open_project(self.root)
            return
        if any(c.turns for c in self.chats) and not confirm(
            self, "일반 대화 다시 연결" if self.general else "프로젝트 다시 연결", "이 폴더에서 진행 중인 모든 작업에 중지를 요청합니다.\n"
            "이미 적용된 변경은 유지됩니다. 다른 프로젝트의 작업은 계속됩니다.", "다시 연결"
        ):
            return
        if self.client:
            self.client.shutdown()
            self.client.deleteLater()
        for chat in self.chats:
            chat.offline("CLI에 다시 연결한 후 대화를 다시 열 수 있습니다.")
        self._connect()

    def _ready(self):
        if self.closed:
            return
        self.connection.setText(f"●   {self.client.cli} {self.client.version}  ·  연결됨")
        self.refresh_history()
        if self.selected:
            self.resume(self.selected)
        elif self.current():
            self._reload(self.current())
        else:
            self.new_chat()

    def _failed(self, message):
        if self.closed:
            return
        if self.selected:
            self.show_saved(self.selected)
        self.headline.setText("연결을 확인하세요")
        self.info.setText(message)
        self.retry.show()
        self.connection.setText("연결 끊김")
        self.listing = False
        self.early.clear()
        for chat in self.chats:
            chat.offline(message)
        self._refresh_view()

    def refresh_history(self, more=False):
        client = self.client
        if not client or not client.connected or self.listing or not client.can("list"):
            return
        self.listing = True
        self.refresh.setEnabled(False)
        self.older.setEnabled(False)
        self.history_note.hide()

        def loaded(result):
            if not more:
                self.history.clear()
            for item in object_list(result.get("sessions")):
                sid = item.get("sessionId")
                if isinstance(sid, str) and sid and same_folder(item.get("cwd"), self.root):
                    title = label_text(item.get("title"))
                    if title:
                        self.history[sid] = (title, label_text(item.get("updatedAt"), 10))
            cursor = result.get("nextCursor")
            self.cursor = cursor if isinstance(cursor, str) else ""
            self.listing = False
            self._refresh_view()

        def failed(message):
            self.history_note.setText(message)
            self.history_note.show()
            self.listing = False
            self._refresh_view()

        client.list_sessions(self.cursor if more else "", loaded, failed)

    def _refresh_view(self):
        if self.closed:
            return
        client = self.client
        ready = bool(client and client.connected)
        self.new_btn.setEnabled(ready or client is None)
        if self.navigator:
            self.refresh.setVisible(bool(ready and client.can("list")))
        self.refresh.setEnabled(ready and client.can("list") and not self.listing)
        self.older.setVisible(ready and bool(self.cursor))
        self.older.setEnabled(not self.listing)
        active = not self.navigator or self.navigator.current() is self
        here = self.current() if active else None
        bar = self.list.verticalScrollBar()
        old_scroll = bar.value()
        self.list.clear()
        for chat in self.chats:
            if chat.ready and chat.has_turn:
                self.sessions.remember(self.root, chat.sid)
            note = status(chat)
            title = f"{note}  ·  {chat.title}" if note else chat.title
            glyph, color = ("clock", "#ffc389") if chat.pending else ("jobs", "#98c9ff") if chat.turns else (
                "chat", "#9fcaff" if chat.new_updates or chat is here else "#aab3c1")
            item = QListWidgetItem(icon(glyph, color), title)
            item.setData(Qt.ItemDataRole.UserRole, chat)
            if "<" not in title:
                item.setToolTip(title)
            self.list.addItem(item)
            if chat is here:
                self.list.setCurrentItem(item)
        live = {c.sid for c in self.chats if c.sid}
        for entry in self.saved:
            if entry.sid:
                live.add(entry.sid)
            title = f"초안  ·  {entry.title}" if entry.draft else entry.title
            item = QListWidgetItem(icon("new" if entry.draft else "chat"), title)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            if "<" not in title:
                item.setToolTip(title)
            self.list.addItem(item)
            if active and entry is self.selected:
                self.list.setCurrentItem(item)
        others = 0
        for sid, (title, date) in self.history.items():
            if sid not in live:
                owner = self.sessions.by_id.get(sid)
                if owner and not same_folder(owner, self.root):
                    continue
                if not owner:
                    others += 1
                    if not self.archive.isChecked():
                        continue
                item = QListWidgetItem(icon("clock", "#939eae"), title if owner else "CLI  ·  " + title)
                if "<" not in title + date:
                    item.setToolTip(f"{title}\n{date}".strip())
                item.setData(Qt.ItemDataRole.UserRole, sid)
                self.list.addItem(item)
        self.archive.setVisible(bool(others))
        self.archive.setText(("CLI 기록 접기" if self.archive.isChecked() else "CLI 기록 보기") + f" ({others})")
        if not self.sessions.persisted:
            self.history_note.setText("대화와 폴더의 연결 정보를 저장할 수 없습니다.")
            self.history_note.show()
        self._filter(self.search.text())
        if self.navigator and self.search.text():
            self.navigator.sidebar.update_groups()
        bar.setValue(old_scroll)
        self.changed.emit()

    def _filter(self, query):
        query = query.casefold().strip()
        match = bool(self.navigator and query in self.name.casefold())
        visible = []
        for n in range(self.list.count()):
            item = self.list.item(n)
            show = match or query in item.text().casefold()
            item.setHidden(not show)
            if show:
                visible.append(n)
        if self.navigator:
            expanded = not self.folded or bool(query)
            self.fold.setIcon(icon("down" if expanded else "next"))
            self.body.setVisible(expanded)
            self.list.setVisible(bool(visible))
            if visible:
                height = max(28, self.list.sizeHintForRow(visible[0]))
                self.list.setFixedHeight(height * len(visible) + self.list.frameWidth() * 2)
            self.rail.setVisible(match or bool(visible))

    def _first_match(self):
        for n in range(self.list.count()):
            item = self.list.item(n)
            if not item.isHidden():
                self._choose(item)
                return True
        return False

    def _choose(self, item):
        key = item.data(Qt.ItemDataRole.UserRole)
        if self.navigator:
            if isinstance(key, SavedChat):
                self.navigator.open_project(self.root, saved=key)
                return
            if isinstance(key, Conversation):
                self.navigator.activate(self, key)
                return
        if isinstance(key, Conversation):
            self.activate(key)
        elif key in self.history and self.client.connected and self.client.can("load"):
            owner = self.sessions.by_id.get(key)
            if owner and not same_folder(owner, self.root):
                self._refresh_view()
                return
            if not owner and not confirm(
                self, "CLI 대화 불러오기",
                f"{self.history[key][0]}\n\n이전 CLI 기록은 원래 프로젝트 정보가 없을 수 있습니다.\n"
                f"아래 폴더에서 이어갈 대화인지 확인하세요.\n\n{self.root}", "이 폴더에서 열기"
            ):
                self._refresh_view()
                return
            if not self.closed and self.client.connected:
                if self.navigator:
                    self.navigator.activate(self)
                self.open_chat(key)

    def activate(self, chat):
        if chat not in self.chats:
            return
        self.selected = None
        self.review_overlay = False
        self.stack.setCurrentWidget(chat)
        self.setFocusProxy(chat)
        chat.new_updates = False
        if not self.navigator:
            self.search.clear()
            if self.width() < 690:
                self.left_pref = False
        self._arrange()
        # Connection and reconnect callbacks can complete while the user types a URL.
        focus = self.window().focusWidget()
        if chat.isVisible() and (not isinstance(focus, QLineEdit) or self.isAncestorOf(focus)):
            chat.setFocus()
        self._refresh_view()

    def new_chat(self):
        if not self.client or not self.client.connected:
            return
        self.selected = None
        for chat in self.chats:
            if self.provider == "Codex" and chat.ready and chat.options.get("mode", ("",))[0] != "codex-read":
                continue
            if (chat.ready or chat.loading) and not chat.has_turn and not draft(chat) and not chat.turns and not chat.setting:
                self.activate(chat)
                return
        empty = next((e for e in self.saved if not e.sid and not e.draft), None)
        if empty:
            self.resume(empty)
        else:
            self.open_chat()

    def resume(self, entry):
        if entry not in self.saved:
            return
        self.selected = entry
        if not self.client.connected:
            self.reconnect()
            return
        self.selected = None
        sid = entry.sid
        if sid and (not self.client.can("load") or not same_folder(self.sessions.by_id.get(sid), self.root)):
            self.show_saved(entry)
            self.info.setText("원래 대화의 폴더나 CLI 지원 여부를 확인할 수 없습니다. 새 대화를 시작하세요.")
            self.retry.setText("초안으로 새 대화" if entry.draft else "새 대화")
            self._refresh_view()
            return
        self.saved.remove(entry)
        self.open_chat(sid, restored=entry)

    def fork(self):
        chat = self.current()
        if (chat and chat.ready and chat.has_turn and not chat.turns
                and not chat.setting and self.client.can("fork")):
            self.open_chat(chat.sid, fork=True)

    def _reload(self, chat):
        if chat not in self.chats or chat.loading or chat.ready:
            return
        if not self.client.connected:
            self.reconnect()
            return
        if self.provider != "Codex":
            self.open_chat(chat.sid, replace=chat)
            return

        # Codex returns history with the reply. Keep the previous transcript until it arrives.
        sid = chat.sid if chat.has_turn else ""
        chat.loading = True
        chat.alert.hide()
        chat.changed.emit()

        def resumed(result):
            if chat in self.chats and not self.closed:
                self.open_chat(sid, replace=chat, preloaded=result)

        self.client.open_session(resumed, chat.offline, sid)

    def open_chat(self, sid="", *, fork=False, replace=None, preloaded=None, restored=None):
        if not self.client.connected:
            return
        live = self.lookup(sid)
        if live and not fork and not replace:
            self.activate(live)
            return
        title = replace.title if replace else self.history.get(sid, ("새 대화", ""))[0]
        if fork:
            title = "분기 · " + (live.title if live else title)
        chat = Conversation(self.client, "" if fork else sid, title, general=self.general)
        chat.has_turn = bool(sid or fork)
        if restored:
            chat.title = restored.title
            chat.composer.edit.setPlainText(restored.draft)
        activate = not replace or replace is self.current()
        if replace:
            chat.composer.edit.setPlainText(replace.composer.edit.toPlainText())
            for file in replace.composer.files:
                chat.composer.add(file)
            self._remove(replace)
        self.stack.addWidget(chat)
        self.chats.insert(0, chat)
        chat.changed.connect(self._refresh_view)
        chat.reloadRequested.connect(lambda: self._reload(chat))
        chat.reviewRequested.connect(lambda section: self.show_review(section))
        if activate:
            self.activate(chat)

        def loaded(result):
            actual = result.get("sessionId", chat.sid)
            if (not isinstance(actual, str) or not actual or (chat.sid and actual != chat.sid)
                    or self.lookup(actual) not in (None, chat)):
                fail("CLI가 대화 식별자를 확인하지 못했습니다. 다시 연결하세요.")
                return
            chat.sid = actual
            for update in self.early.pop(actual, []):
                chat.update_event(update)
            if fork:
                chat.has_turn = True
                chat.thread.notice("원본의 대화 문맥을 이어받았습니다. 이곳에서 보낸 메시지는 새 대화에만 남습니다.")
            chat.opened(result)
            if sid and not fork:
                self.sessions.remember(self.root, chat.sid)
            self._refresh_view()

        def fail(message):
            chat.offline(message)

        if preloaded is not None:
            loaded(preloaded)
        else:
            self.client.open_session(loaded, fail, sid, fork)

    def _remove(self, chat):
        self.chats.remove(chat)
        self.stack.removeWidget(chat)
        chat.deleteLater()

    def close_chat(self):
        chat = self.current()
        if not chat or chat.turns or chat.loading or chat.setting or not allow_close(self, [chat]):
            return
        if chat.sid:
            self.client.close_session(chat.sid)
            if chat.has_turn:
                self.history[chat.sid] = (chat.title, "")
        self._remove(chat)
        if self.chats:
            self.activate(self.chats[0])
        elif self.client.connected:
            self.new_chat()
        else:
            self._refresh_view()

    def _update(self, sid, data):
        if self.closed:
            return
        chat = self.lookup(sid)
        if chat:
            chat.update_event(data)
        elif (any(c.loading and not c.sid for c in self.chats) and len(self.early) < 10
              and data.get("sessionUpdate") in ("available_commands_update", "config_option_update", "current_mode_update")):
            # Some versions of agy publish their command list before answering session/new.
            queue = self.early.setdefault(sid, [])
            if len(queue) < 8:
                queue.append(data)

    def _permission(self, sid, ident, params):
        chat = self.lookup(sid)
        if chat and not self.closed:
            chat.ask(ident, params)
        else:
            self.client.decide(sid, ident, None)

    def show_history(self, visible):
        self.left_pref = visible
        if visible and self.width() < 960:
            self.right_pref = False
        self._arrange()
        if visible:
            self.search.setFocus()
        elif self.current():
            self.current().setFocus()

    def show_review(self, section):
        self.right_pref = bool(section)
        self.review_overlay = bool(section) and self.width() < 670
        if self.navigator and self.navigator.current() is self and section and self.navigator.width() < 960:
            self.navigator.show_sidebar(False)
        if section and self.width() < 960:
            self.left_pref = False
        self._arrange()
        if self.current():
            if section and section != "current":
                self.current().review.select_section(section)
            elif not section:
                self.current().setFocus()

    def _arrange(self):
        if self.navigator:
            self.right = self.navigator.width() >= 1120 if self.right_pref is None else self.right_pref
            if self.width() < 670 and not self.review_overlay:
                self.right = False
            if self.current():
                self.current().toggle_review(self.right)
            self.changed.emit()
            return
        width = self.width()
        self.left = width >= 800 if self.left_pref is None else self.left_pref
        self.right = width >= 1120 if self.right_pref is None else self.right_pref
        if self.left and self.right and width < 960:
            self.left = False
        self.rail.setMaximumWidth(16777215 if width < 690 else 396)
        self.rail.setVisible(self.left)
        self.stack.setVisible(not (self.left and width < 690))
        if self.current():
            self.current().toggle_review(self.right)
        self.changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.cover_icon.setVisible(self.height() >= 370)
        self._arrange()

    def snapshot(self):
        entries = []
        selected = None
        for chat in self.chats:
            if chat is self.current():
                selected = len(entries)
            entries.append(SavedChat(chat.sid if chat.has_turn else "", chat.title, chat.composer.edit.toPlainText()))
        if self.selected in self.saved:
            selected = len(entries) + self.saved.index(self.selected)
        entries.extend(self.saved)
        live = {item.sid for item in entries}
        for sid, (title, _) in self.history.items():
            if sid not in live and same_folder(self.sessions.by_id.get(sid), self.root):
                entries.append(SavedChat(sid, title))
        identity = [self.identity.st_dev, self.identity.st_ino] if self.identity else self.previous_identity
        return {"root": self.root, "identity": identity, "folded": self.folded, "right": self.right_pref,
                "selected": selected, "chats": [
                    {"sid": e.sid, "title": e.title if os.name == "nt" else "이전 대화",
                     "draft": e.draft if os.name == "nt" else ""} for e in entries
                ]}

    def shutdown(self):
        if self.closed:
            return
        self.closed = True
        if self.client:
            self.client.shutdown()
