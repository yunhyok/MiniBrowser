"""One CLI conversation, with its own draft, activity and review panel."""
import time
from uuid import uuid4

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from agy_client import label_text, object_list, supported_options
from agy_composer import Composer
from agy_review import ReviewPanel
from agy_transcript import PermissionCard, Transcript
from agy_widgets import ElideLabel, box, button, icon, label, row, symbol, tool


def examples(general):
    if general:
        return (
            ("chat", "개념 설명", "다음 개념을 쉬운 예시와 함께 설명해 줘.\n"),
            ("file", "글 다듬기", "다음 글의 의미를 유지하면서 자연스럽게 다듬어 줘.\n"),
            ("plan", "요약", "다음 내용의 핵심을 세 줄로 요약해 줘.\n"),
        )
    return (
        ("folder", "구조 파악", "이 프로젝트의 폴더 구조와 주요 진입점, 실행 방법을 설명해 줘. 파일은 수정하지 마."),
        ("diff", "변경 검토", "현재 작업 중인 변경 사항을 검토하고 오류 가능성을 중요한 순서대로 알려 줘. 아직 수정하지 마."),
        ("plan", "구현 계획", "다음 기능의 구현 계획과 확인할 테스트를 먼저 정리해 줘.\n"),
    )


class Conversation(QWidget):
    changed = pyqtSignal()             # title or running/approval state
    reviewRequested = pyqtSignal(str)
    reloadRequested = pyqtSignal()

    def __init__(self, client, sid="", title="새 대화", *, general=False):
        super().__init__()
        self.client = client
        self.sid = sid
        self.title = title
        self.ready = False
        self.loading = True
        self.cancelling = False
        self.pending = {}
        self.turns = 0
        self.sending = None
        self.setting = ""
        self.activity = "대화 준비 중"
        self.started_at = 0
        self.options = {}
        self.has_turn = False
        self.new_updates = False
        self._review_visible = False
        self._narrow = False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(2)
        layout = box(self)
        layout.addWidget(self.split)
        self.center = QWidget()
        self.center.setObjectName("ChatView")
        self.center.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.split.addWidget(self.center)
        self.review = ReviewPanel(client.root)
        self.split.addWidget(self.review)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([640, 324])
        self.review.hide()
        center = box(self.center, space=0)
        self.body = QStackedWidget()
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.thread = Transcript(client.provider, client.glyph)
        self.thread.inspectChange.connect(self._show_change)
        self.thread.quoteRequested.connect(self.quote)
        self.body.addWidget(self._intro(general))
        self.body.addWidget(self.thread)
        self.thread.hasContent.connect(lambda: self.body.setCurrentWidget(self.thread))
        center.addWidget(self.body, 1)

        self.controls = QWidget()
        self.controls.setMaximumWidth(960)
        self.controls.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        panel = box(self.controls, (14, 4, 14, 8), 6)
        self.permission = PermissionCard()
        self.permission.decided.connect(self._decide)
        panel.addWidget(self.permission)
        self.alert = QFrame()
        note = row(self.alert, space=5)
        self.note = label("", "Warning", True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        note.addWidget(self.note, 1)
        self.retry = button("다시 열기", lambda: self.reloadRequested.emit())
        self.retry.hide()
        note.addWidget(self.retry)
        note.addWidget(tool("x", "안내 닫기", self.alert.hide, size=16))
        panel.addWidget(self.alert)
        self.alert.hide()

        self.composer = Composer(client.root)
        self.composer.edit.setAccessibleName(f"{client.provider} 메시지")
        if client.provider == "Codex":
            self.composer.edit.setPlaceholderText("Codex에 작업을 요청하세요.  Shift + Enter 줄바꿈")
        elif general:
            self.composer.edit.setPlaceholderText("메시지를 입력하세요.  Shift + Enter 줄바꿈")
        capabilities = client.caps.get("promptCapabilities")
        self.composer.capabilities = capabilities if isinstance(capabilities, dict) else {}
        self.composer.submitted.connect(self.send)
        self.composer.cancel.connect(self.cancel)
        self.composer.option.connect(self.configure)
        self.composer.warning.connect(self.warn)
        self.review.attachRequested.connect(self.add_file)
        self.review.quoteRequested.connect(self.quote)
        panel.addWidget(self.composer)
        footer = row(space=5)
        self.state = ElideLabel("", "Caption")
        self.usage = label("", "Quiet")
        self.stop = tool("stop", "작업 중지", self.cancel, "중지", role="Stop", size=14)
        self.stop.hide()
        self.action = tool("plan", "작업 계획", lambda: self.reviewRequested.emit("plan"), size=15)
        self.action.hide()
        self.diff = tool("diff", "파일 변경", lambda: self.reviewRequested.emit("diff"), size=15)
        self.diff.hide()
        footer.addWidget(self.state, 1)
        footer.addWidget(self.stop)
        footer.addWidget(self.action)
        footer.addWidget(self.diff)
        footer.addWidget(self.usage)
        panel.addLayout(footer)
        self.controls_box = QScrollArea()
        self.controls_box.setWidgetResizable(True)
        self.controls_box.setFrameShape(QFrame.Shape.NoFrame)
        self.controls_box.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.controls_box.setWidget(self.controls)
        self.controls_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.controls_box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        center.addWidget(self.controls_box)
        self.controls.installEventFilter(self)
        self.body.installEventFilter(self)
        self.setFocusProxy(self.composer.edit)
        self.ticker = QTimer(self)
        self.ticker.setInterval(1000)
        self.ticker.timeout.connect(self._show_status)
        self.watchdog = QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(self._slow_cancel)
        self._sync()

    def _intro(self, general):
        pane = QScrollArea()
        pane.setWidgetResizable(True)
        content = QWidget()
        pane.setWidget(content)
        layout = box(content, (10, 12, 10, 12), 10)
        middle = Qt.AlignmentFlag.AlignHCenter
        layout.addStretch(3)
        self.intro_mark = symbol(self.client.glyph, 54, "#8fc1ff")
        layout.addWidget(self.intro_mark, 0, middle)
        layout.addWidget(label("무엇이 궁금하세요?" if general else "어떤 작업을 시작할까요?", "Title"), 0, middle)
        note = ("일반 대화는 전용 폴더를 공유합니다. CLI 권한에 따라 파일 변경과 명령 실행이 가능합니다."
                if general else "파일을 검토하거나 프로젝트의 변경을 요청하세요.")
        self.intro_note = desc = label(note, "Caption", True)
        desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(desc)
        layout.addSpacing(9)
        samples = row()
        samples.addStretch()
        self.examples = []
        for name, title, prompt in examples(general):
            sample = button(title, lambda _, text=prompt: self.populate(text), name)
            self.examples.append((name, sample))
            sample.setToolTip(prompt)
            samples.addWidget(sample)
        samples.addStretch()
        layout.addLayout(samples)
        layout.addStretch(4)
        return pane

    def populate(self, prompt):
        self.composer.edit.insertPlainText(prompt)
        self.composer.edit.setFocus()

    def quote(self, name, text):
        if self._narrow:
            self.reviewRequested.emit("")
        if len(text) > 24000:
            self.warn("한 번에 24,000자까지 인용할 수 있습니다. 필요한 부분을 선택하세요.")
            return
        lines = "\n".join("> " + line for line in text.splitlines())
        self.populate(f"\n[{label_text(name, 260)}]\n{lines}\n\n")

    def add_file(self, path):
        self.composer.add_files([path])
        if self._narrow:
            self.reviewRequested.emit("")
        self.composer.edit.setFocus()

    def toggle_review(self, visible):
        self._review_visible = visible
        self._arrange()

    def _show_change(self, ident):
        self.reviewRequested.emit("diff")
        self.review.select_change(ident)

    def _arrange(self):
        self._narrow = self.width() < 670
        self.center.setVisible(not (self._narrow and self._review_visible))
        self.review.setVisible(self._review_visible)
        if self._review_visible and not self._narrow and self.split.sizes()[1] < 235:
            self.split.setSizes([max(390, self.width()-320), 320])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()
        self._fit_controls()

    def eventFilter(self, obj, event):
        if obj is self.body and event.type() == QEvent.Type.Resize:
            self.intro_mark.setVisible(self.body.height() >= 218)
            self.intro_note.setVisible(self.body.height() >= 157)
            for name, sample in self.examples:
                sample.setIcon(icon(name) if self.body.width() >= 374 else QIcon())
        elif obj is self.controls and event.type() == QEvent.Type.LayoutRequest:
            self._fit_controls()
        return super().eventFilter(obj, event)

    def _fit_controls(self):
        # Keep the conversation usable at high display scaling. Long approval requests scroll.
        compact = bool(self.pending) and self.height() < 500
        self.composer.setVisible(not compact)
        self.stop.setVisible(compact)
        h = self.controls.layout().sizeHint().height()
        desired = min(h + 2, max(126, self.height() - (60 if self.pending else 94)))
        self.controls_box.setFixedHeight(desired)

    def showEvent(self, event):
        super().showEvent(event)
        if self.new_updates:
            self.new_updates = False
            self.changed.emit()
        self._fit_controls()

    def warn(self, message, retry=False):
        self.note.setText(message)
        self.retry.setVisible(retry)
        self.alert.show()
        self._fit_controls()

    def opened(self, result):
        # Focus belongs to Workspace.activate. A delayed reply must not take
        # it back from the address bar or another control.
        for event in object_list(result.get("history")):
            self.update_event(event)
        self.ready = True
        self.loading = False
        self.options = supported_options(result)
        self.composer.set_options(self.options)
        self._sync()
        self.thread.bottom()

    def offline(self, reason):
        self.loading = self.ready = self.cancelling = False
        self.sending = None
        self.setting = ""
        self.turns = 0
        self.pending.clear()
        self.permission.hide()
        self.watchdog.stop()
        self.warn(reason, True)
        self._sync()
        self.changed.emit()

    def _show_status(self):
        if self.pending:
            message = "승인 대기 중"
        elif self.cancelling:
            message = "작업을 중지하는 중"
        elif self.setting:
            message = "설정 적용 중"
        elif self.loading:
            message = "대화를 불러오는 중…"
        elif not self.ready:
            message = "연결을 확인하세요."
        elif self.turns:
            seconds = int(time.monotonic() - self.started_at)
            message = f"{self.activity}   ·   {seconds // 60}:{seconds % 60:02}"
        else:
            modes = self.options.get("mode")
            mode = modes[0] if modes else ""
            message = {"default": "기본   ·   권한 규칙에 따라 변경 전 승인 요청",
                       "plan": "계획 모드", "auto": "자동 모드 · 일부 명령 자동 승인",
                       "codex-read": "읽기 전용   ·   Codex 파일 쓰기 차단",
                       "codex-write": "폴더 편집   ·   CLI가 요청할 때 승인",
                       "accept-edits": "편집 허용 · 파일 변경 자동 적용"}.get(mode, "로컬 작업   ·   CLI 권한 규칙 적용")
        self.state.setText(message)

    def _sync(self):
        self.composer.set_state(self.ready and not self.cancelling and not self.pending and self.sending is None,
                                bool(self.turns), self.cancelling, self.setting)
        if self.turns:
            self.ticker.start()
        else:
            self.ticker.stop()
        self._show_status()
        self._fit_controls()

    def configure(self, key, value):
        if not self.ready or self.turns or self.setting:
            return
        self.setting = key
        self._sync()

        def done(result):
            self.setting = ""
            options = supported_options(result)
            if options:
                self.options = options
            self.composer.set_options(self.options)
            self._sync()

        def failure(reason):
            done({})
            self.warn(reason)

        self.client.configure(self.sid, key, value, done, failure)

    def send(self):
        if not self.ready or self.cancelling or self.pending or self.setting or self.sending is not None:
            return
        try:
            blocks, display = self.composer.payload()
        except ValueError as exc:
            self.warn(str(exc))
            return
        if not blocks:
            return
        if self.turns == 0:
            self.started_at = time.monotonic()
        self.activity = "응답 대기 중"
        self.turns += 1
        self.sending = token = object()
        draft = self.composer.edit.toPlainText()
        files = list(self.composer.files)
        self.alert.hide()
        self._sync()

        def accepted():
            if self.sending is not token:
                return
            self.sending = None
            self._sent(display, draft, files)

        def failed(reason):
            if self.sending is token:
                self.sending = None
            self.prompt_error(reason)

        self.client.prompt(self.sid, blocks, self.done, failed, accepted)

    def _sent(self, display, draft, files):
        if not self.has_turn:
            self.title = label_text(display, 100) or self.title
        self.has_turn = True
        self.thread.message("user", display, uuid4().hex)
        self.thread.bottom()
        self.composer.clear_sent(draft, files)
        self._sync()
        self.changed.emit()

    def _finish(self):
        self.turns = max(0, self.turns - 1)
        if not self.turns:
            self.cancelling = False
            self.pending.clear()
            self.permission.hide()
            self.watchdog.stop()
            self.new_updates = not self.isVisible()
        self._sync()
        self.changed.emit()

    def done(self, result):
        reason = result.get("stopReason")
        note = {"cancelled": "작업을 중지했습니다.", "max_tokens": "응답 길이 한도에 도달했습니다.",
                "max_turn_requests": "작업 횟수 한도에 도달했습니다.", "refusal": "요청을 처리할 수 없습니다."}
        if isinstance(reason, str) and reason in note:
            self.thread.notice(note[reason])
        self._finish()

    def prompt_error(self, reason):
        self.thread.notice("작업을 중지했습니다." if self.cancelling else reason, not self.cancelling)
        self._finish()

    def cancel(self):
        if not self.turns or self.cancelling:
            return
        self.cancelling = True
        self.client.cancel(self.sid)
        self.pending.clear()
        self.permission.hide()
        self.watchdog.start(12000)
        self._sync()
        self.changed.emit()

    def _slow_cancel(self):
        if self.cancelling:
            self.warn("중지 응답이 지연되고 있습니다. 필요하면 상단 메뉴에서 다시 연결하세요.")

    def ask(self, ident, params):
        if self.cancelling or not self.turns or not isinstance(params.get("toolCall"), dict):
            self.client.decide(self.sid, ident, None)
            return
        self.pending[ident] = params
        self._proposals(params["toolCall"])
        self._next_request()

    def _decide(self, ident, kind):
        if ident not in self.pending:
            return
        del self.pending[ident]
        ok = self.client.decide(self.sid, ident, kind)
        if ok:
            self.thread.notice("이번 요청을 허용했습니다." if kind == "allow_once" else "요청을 거부했습니다.")
        else:
            self.warn("이미 끝난 요청이거나 연결이 끊겼습니다.")
        self._next_request()

    def _next_request(self):
        if self.pending:
            ident = next(iter(self.pending))
            self.permission.present(ident, self.pending[ident], len(self.pending))
            self.controls_box.verticalScrollBar().setValue(0)
        else:
            self.permission.hide()
        self._sync()
        self.changed.emit()

    def _proposals(self, data):
        if "codexChanges" in data and isinstance(data.get("toolCallId"), str):
            self.diff.setVisible(self.review.set_codex_changes(object_list(data["codexChanges"]), data["toolCallId"]))
        for item in object_list(data.get("content")):
            if item.get("type") == "diff" and isinstance(item.get("path"), str):
                old = item.get("oldText")
                new = item.get("newText")
                if all(isinstance(v, str) or v is None for v in (old, new)):
                    self.review.add_diff(item["path"], old, new, str(data.get("toolCallId", "")))
                    self.diff.show()

    def update_event(self, data):
        kind = data.get("sessionUpdate")
        if kind in ("agent_message_chunk", "user_message_chunk"):
            agent = kind == "agent_message_chunk"
            if not agent and not self.loading:
                return  # prompt already displayed locally
            content = data.get("content")
            if not isinstance(content, dict):
                return
            val = content.get("text") if content.get("type") == "text" else "[첨부 파일]"
            self.thread.message("agent" if agent else "user", val, data.get("messageId"))
            self.has_turn = True
            self.activity = "답변 작성 중"
        elif kind == "permission_resolved":
            # Also reaches here straight from the CLI, with any shape.
            request = data.get("requestId")
            if type(request) in (int, str):
                self.pending.pop(request, None)
            self._next_request()
        elif kind == "agent_thought_chunk":
            self.activity = "검토 중"
        elif kind in ("tool_call", "tool_call_update"):
            self.thread.tool_update(data)
            self._proposals(data)
            if (not self.loading and data.get("status") == "completed"
                    and (data.get("codexChanges") or data.get("kind") == "edit")):
                self.review.files_changed()
            self.activity = label_text(data.get("title")) or "도구 실행 중"
        elif kind == "plan":
            self.review.set_plan(object_list(data.get("entries")))
            self.action.show()
        elif kind == "session_info_update" and label_text(data.get("title")):
            self.title = label_text(data["title"])
            self.changed.emit()
        elif kind == "available_commands_update":
            self.composer.set_commands(data.get("availableCommands"))
        elif kind == "config_option_update":
            self.options = supported_options(data)
            self.composer.set_options(self.options)
        elif kind == "current_mode_update" and "mode" in self.options:
            self.options["mode"] = (label_text(data.get("currentModeId")), self.options["mode"][1])
            self.composer.set_options(self.options)
        elif kind == "usage_update":
            used, size = data.get("used"), data.get("size")
            if isinstance(used, int) and isinstance(size, int) and size > 0:
                self.usage.setText(f"문맥 {used * 100 // size}%")
                self.usage.setToolTip(f"사용한 문맥  {used:,} / {size:,} 토큰")

    def export(self):
        text = self.thread.export_text()
        if not text:
            self.warn("저장할 대화가 없습니다.")
            return
        name, _ = QFileDialog.getSaveFileName(self, "화면에 표시된 대화 저장",
                                              f"{self.client.provider}.md", "Markdown (*.md)")
        if name:
            try:
                with open(name, "w", encoding="utf-8") as stream:
                    stream.write(f"# {self.title}\n\n{text}\n")
            except OSError:
                self.warn("파일을 저장할 수 없습니다. 경로와 쓰기 권한을 확인하세요.")
