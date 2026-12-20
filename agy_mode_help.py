"""Local, non-interactive help for the CLI execution mode selector."""
from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from agy_widgets import box, label

# English titles match the CLI modes or sandbox policies.
MODE_HELP = {
    "default": (
        "기본", "Default",
        "권한 설정에 따라 파일 변경 전 승인을 요청합니다.\n임시 폴더나 허용된 경로에서는 바로 저장될 수 있습니다.",
        "앱의 Request Review와 비슷합니다. 명령은 별도 권한을 따릅니다.",
    ),
    "accept-edits": (
        "편집 허용", "Accept edits",
        "작업 폴더의 파일은 승인 없이 만들고 수정합니다.\n명령 실행에는 별도 권한 규칙이 적용됩니다.",
        "",
    ),
    "plan": (
        "계획", "Plan",
        "코드를 먼저 살펴보고 파일을 수정하기 전에\n작업 계획을 제시합니다.",
        "앱의 Planning과 비슷합니다.",
    ),
    "auto": (
        "자동", "Auto",
        "파일 편집과 안전하다고 판단한 명령을 허용합니다.\n위험한 작업은 먼저 승인을 요청합니다.",
        "",
    ),
    "codex-read": (
        "읽기 전용", "Read-only",
        "Codex가 파일을 읽고 분석합니다.\n파일 쓰기와 추가 권한 요청은 차단합니다.",
        "파일을 바꾸려면 폴더 편집을 선택하세요.",
    ),
    "codex-write": (
        "폴더 편집", "Workspace write",
        "프로젝트 안에서 파일 생성·수정·삭제와 명령 실행이\n가능합니다. 일부 변경은 승인 없이 저장됩니다.",
        "CLI가 승인을 요청하면 내용을 확인하고 한 번만 허용할 수 있습니다.",
    ),
}


def mode_description(key):
    local, original, body, hint = MODE_HELP[key]
    return "\n".join(filter(None, (f"{local} · {original}", body, hint)))


class ModeBubble(QWidget):
    """A tooltip shared by the current setting and all rows of its popup menu."""

    def __init__(self, selector):
        flags = Qt.WindowType
        super().__init__(selector, flags.ToolTip | flags.FramelessWindowHint
                         | flags.WindowDoesNotAcceptFocus | flags.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.selector = selector
        self.current = ""
        self.choice = ""
        self.menu = None
        self.action = None
        self.side = ""
        self.tip = 0
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self._present)
        self.content = box(self, (21, 17, 21, 17), 5)
        self.title = label("", "Blue")
        self.text = label("")
        self.text.setStyleSheet("font-size:13px; color:#eceef1;")
        self.hint = label("", "Caption")
        for part in (self.title, self.text, self.hint):
            self.content.addWidget(part)
        selector.installEventFilter(self)

    def bind(self, menu, current):
        self.dismiss()
        self.current = current
        self.menu = menu
        menu.installEventFilter(self)
        menu.aboutToShow.connect(self.dismiss)
        menu.aboutToHide.connect(self.dismiss)
        menu.hovered.connect(self._row)

    def dismiss(self):
        self.delay.stop()
        self.action = None
        self.choice = ""
        self.hide()

    def _row(self, action):
        if self.sender() is self.menu:
            self._schedule(action.data(), action)

    def _schedule(self, key, action=None):
        if key not in MODE_HELP:
            self.dismiss()
            return
        if key == self.choice and action is self.action:
            return
        immediate = self.isVisible() and self.action is not None and action is not None
        self.choice, self.action = key, action
        self.delay.start(0 if immediate else 260)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.selector or obj is self.menu:
            if kind in (QEvent.Type.Hide, QEvent.Type.Leave, QEvent.Type.MouseButtonPress,
                        QEvent.Type.WindowDeactivate, QEvent.Type.Close):
                self.dismiss()
            elif obj is self.selector and kind == QEvent.Type.Enter and self.menu and not self.menu.isVisible():
                self._schedule(self.current)
            elif obj is self.menu and kind == QEvent.Type.MouseMove:
                action = self.menu.actionAt(event.position().toPoint())
                if action:
                    self._schedule(action.data(), action)
                else:
                    self.dismiss()
            elif kind == QEvent.Type.ToolTip and self.choice in MODE_HELP:
                # Avoid showing Qt's default rectangular tooltip on top of this bubble.
                return True
        return super().eventFilter(obj, event)

    def _present(self):
        if not self.selector.isVisible() or self.choice not in MODE_HELP or not self.menu:
            return
        if bool(self.action) != self.menu.isVisible():
            self.dismiss()
            return
        target = self.menu if self.action else self.selector
        rect = self.menu.actionGeometry(self.action) if self.action else target.rect()
        anchor = QRect(target.mapToGlobal(rect.topLeft()), rect.size())
        display = QGuiApplication.screenAt(anchor.center()) or target.screen()
        bounds = display.availableGeometry().adjusted(7, 7, -7, -7)
        local, original, body, extra = MODE_HELP[self.choice]
        self.title.setText(f"{local}   ·   {original}")
        self.text.setText(body)
        self.hint.setText(extra)
        self.hint.setVisible(bool(extra))
        self.ensurePolished()
        self.content.activate()
        self.setFixedSize(self.content.sizeHint())
        self._place(anchor, bounds)
        self.show()
        self.update()

    def _place(self, anchor, bounds):
        # Keep menu entries visible. On a narrow display float above or below the entire menu.
        w, h = self.width(), self.height()
        center = anchor.center()
        if self.action and bounds.right() - anchor.right() >= w + 5:
            self.side = "left"
            x, y = anchor.right() + 5, center.y() - h // 2
        elif self.action and anchor.left() - bounds.left() >= w + 5:
            self.side = "right"
            x, y = anchor.left() - w - 5, center.y() - h // 2
        else:
            full = self.menu.frameGeometry() if self.action else anchor
            x = center.x() - w // 2
            if full.top() - bounds.top() >= h + 4:
                self.side, y = "bottom", full.top() - h - 4
            else:
                self.side, y = "top", full.bottom() + 4
        x = max(bounds.left(), min(x, bounds.right() - w + 1))
        y = max(bounds.top(), min(y, bounds.bottom() - h + 1))
        self.move(QPoint(x, y))
        lateral = self.side in ("left", "right")
        self.tip = max(22, min((h if lateral else w) - 22, center.y() - y if lateral else center.x() - x))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, t = self.width(), self.height(), self.tip
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(7, 7, w - 14, h - 14), 9, 9)
        point = QPainterPath()
        a, b, c = {
            "left": ((8, t - 7), (1, t), (8, t + 7)),
            "right": ((w - 8, t - 7), (w - 1, t), (w - 8, t + 7)),
            "top": ((t - 7, 8), (t, 1), (t + 7, 8)),
            "bottom": ((t - 7, h - 8), (t, h - 1), (t + 7, h - 8)),
        }[self.side]
        point.moveTo(*a)
        point.lineTo(*b)
        point.lineTo(*c)
        point.closeSubpath()
        painter.setBrush(QColor("#292d34"))
        painter.setPen(QPen(QColor("#65758b"), 1))
        painter.drawPath(shape.united(point))
        painter.end()
