"""Account quotas from agy usage, independent of any ACP session and kept current while the tab is in view."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QDateTime, QObject, QProcess, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QProgressBar, QScrollArea, QWidget

from agy_client import label_text, object_list
from agy_transport import START_ERROR, _child_environment, _launch, find_agy
from agy_widgets import box, button, frame, label, row

MAX_USAGE = 256 * 1024
REFRESH_MS = 5 * 60 * 1000
KEEP_SECONDS = 30 * 60
LOW = .1
FAILED = "사용량을 조회하지 못했습니다. 네트워크와 agy login 상태, CLI의 agy usage 지원 여부를 확인하세요."
EMPTY = ("표시할 한도 정보가 없습니다. CLI 버전과 로그인 방식을 확인하세요. "
         "Gemini API 키 사용량은 Google AI Studio에서 확인하세요.")
MISSING = "Antigravity CLI를 찾지 못했습니다. 공식 CLI를 설치한 뒤 새로 고침을 누르세요."
_COMMON = {"models", "model", "and", "the", "for"}


@dataclass(frozen=True)
class Limit:
    """One bucket of a group. The CLI leaves out what it does not know."""

    title: str
    left: float | None = None       # share that remains, 0 to 1
    amount: int | None = None       # what remains of a bucket that is counted instead of metered
    reset: QDateTime | None = None

    def remaining(self):
        if self.left is not None:
            return f"{percent(self.left)} 남음"
        return f"{self.amount:,} 남음" if self.amount is not None else "한도 정보 없음"

    def resets(self, now=None):
        if self.reset is None:
            return "초기화 시각 미제공"
        return f"{until(self.reset, now)}   ·   {self.reset.toLocalTime().toString('MM/dd HH:mm')}"


def quota_groups(raw):
    """Read only the account buckets, never the command's own token counters."""
    try:
        reply = json.loads(raw)
        if reply["status"] != "SUCCESS":
            return []
        groups = reply["command"]["data"]["groups"]
    except (KeyError, TypeError, ValueError, RecursionError):
        return []
    result = []
    for group in object_list(groups):
        name = label_text(group.get("name"), 80)
        limits = []
        for bucket in object_list(group.get("buckets")):
            window = label_text(bucket.get("window"), 24)
            title = {"weekly": "주간", "5h": "5시간"}.get(window, window or label_text(bucket.get("name"), 40))
            if not title:
                continue
            left = bucket.get("remaining_fraction")
            left = left if type(left) in (float, int) and 0 <= left <= 1 else None
            amount = bucket.get("remaining_amount")
            counted = left is None and type(amount) in (float, int) and 0 <= amount < 1e12
            reset = QDateTime.fromString(label_text(bucket.get("reset_time")), Qt.DateFormat.ISODate)
            limits.append(Limit(title, left, int(amount) if counted else None, reset if reset.isValid() else None))
        if name and limits:
            result.append((name, limits))
    return result


def percent(value):
    if 0 < value < .001:
        return "<0.1%"
    if .999 < value < 1:
        return ">99.9%"
    return f"{value:.1%}".replace(".0%", "%")


def brief(value):
    """A whole percentage for narrow places. It never rounds a remainder up, or a small one down to nothing."""
    return "<1%" if 0 < value < .01 else f"{int(value * 100)}%"


def until(reset, now=None):
    minutes = ((now or QDateTime.currentDateTime()).secsTo(reset) + 59) // 60
    if minutes <= 0:
        return "곧 초기화"
    days, rest = divmod(minutes, 1440)
    hours, rest = divmod(rest, 60)
    if days:
        text = f"{days}일 {hours}시간" if hours else f"{days}일"
    elif hours:
        text = f"{hours}시간 {rest}분" if rest else f"{hours}시간"
    else:
        text = f"{rest}분"
    return text + " 후 초기화"


def _words(text):
    return set(re.findall(r"[a-z]{3,}", text.casefold())) - _COMMON


def tightest(groups, model=""):
    """The metered limit with the least left: in the group named like the model, or else in the account."""
    wanted = _words(model)
    scores = [len(wanted & _words(name)) for name, _ in groups]
    best = max(scores, default=0)
    scope = [groups[scores.index(best)]] if best and scores.count(best) == 1 else groups
    metered = [(name, limit) for name, limits in scope for limit in limits if limit.left is not None]
    return min(metered, key=lambda pair: pair[1].left, default=None)


def plain(text):
    """Qt renders a tooltip that looks like HTML as HTML. Group names come from the server."""
    return text.replace("<", "‹")


class QuotaMonitor(QObject):
    """One agy usage query at a time. It starts no conversation and makes no model call."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.groups = []
        self.note = ""          # why the last query brought nothing new
        self.checked = None     # when self.groups was read
        self.tried = None       # when the last query ended, whatever its result
        self.busy = False
        self.failure = ""
        self.process = QProcess(self)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._limit)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(30000)
        self.deadline.timeout.connect(lambda: self._stop("조회 시간이 초과되었습니다. 연결을 확인하고 다시 시도하세요."))
        self.soon = QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.timeout.connect(self.refresh)
        self.every = QTimer(self)
        self.every.setInterval(REFRESH_MS)
        self.every.timeout.connect(self.refresh)

    def refresh(self):
        if self.busy:
            return
        self.soon.stop()
        executable = find_agy()
        if not executable:
            self._settle(MISSING, keep=False)
            return
        self.busy = True
        self.failure = ""
        self.process.setWorkingDirectory(str(Path(executable).parent))
        self.process.setProcessEnvironment(_child_environment())
        self.deadline.start()
        self.changed.emit()
        try:
            _launch(self.process, executable, ("usage", "--json"))
        except OSError:
            self._error(QProcess.ProcessError.FailedToStart)

    def expire(self, visible):
        """A finished turn has used quota. Ask again shortly, or when the tab next comes into view."""
        self.tried = None
        if visible and not self.busy:
            self.soon.start(2500)

    def wake(self):
        """The tab came into view. Ask again only if the last answer has had time to age."""
        self.every.start()
        if not self.busy and (self.tried is None or self.tried.msecsTo(QDateTime.currentDateTime()) >= REFRESH_MS):
            self.soon.start(800)

    def sleep(self):
        self.every.stop()
        self.soon.stop()

    def summary(self):
        """Every group and limit as plain lines, for a tooltip."""
        if not self.groups:
            return "사용량을 확인하고 있습니다…" if self.busy else self.note or "모델 그룹별 남은 한도와 초기화 시각"
        lines = []
        for name, limits in self.groups:
            lines.append(name)
            lines.extend(f"    {limit.title}   {limit.remaining()}   ·   {limit.resets()}" for limit in limits)
        lines.append(self.checked.toString("HH:mm") + (" 조회 결과 · 새로 고치지 못했습니다" if self.note else " 조회"))
        return plain("\n".join(lines))

    def _limit(self):
        if self.process.bytesAvailable() > MAX_USAGE:
            self._stop("사용량 응답이 너무 큽니다. CLI 버전을 확인하세요.")

    def _stop(self, message):
        self.failure = message
        self.process.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._settle(START_ERROR)

    def _finished(self, code, status):
        raw = bytes(self.process.readAllStandardOutput())
        if self.failure or code or status != QProcess.ExitStatus.NormalExit or len(raw) > MAX_USAGE:
            self._settle(self.failure or FAILED)
            return
        # The CLI answered. Its answer replaces what was shown, even when it names no limit.
        self.groups = quota_groups(raw)
        self.checked = QDateTime.currentDateTime()
        self._settle("" if self.groups else EMPTY)

    def _settle(self, note, keep=True):
        now = QDateTime.currentDateTime()
        self.deadline.stop()
        self.busy = False
        self.tried = now
        self.note = note
        # A failed query keeps the last answer on screen for a while, marked as old.
        if note and (not keep or self.checked is None or self.checked.secsTo(now) > KEEP_SECONDS):
            self.groups = []
        self.changed.emit()

    def shutdown(self):
        self.sleep()
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)


class UsageDialog(QDialog):
    def __init__(self, parent, monitor):
        super().__init__(parent)
        self.monitor = monitor
        self.setWindowTitle("Antigravity · 모델 한도")
        self.resize(min(456, max(300, parent.width() - 24)), min(480, max(270, parent.height() - 24)))
        layout = box(self, (16, 16, 16, 14), 10)
        layout.addWidget(label("모델 한도", "Title"))
        layout.addWidget(label("모델 그룹이 함께 쓰는 계정 한도 · 초기화 시각은 이 PC 기준", "Caption", True))
        self.old = label("", "Warning", True)
        self.old.hide()
        layout.addWidget(self.old)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.note = label("", "Caption", True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.note, 1)
        actions = row()
        self.retry = button("새로 고침", monitor.refresh, "refresh")
        actions.addWidget(self.retry)
        self.checked = label("", "Quiet")
        actions.addWidget(self.checked)
        actions.addStretch()
        actions.addWidget(button("닫기", self.reject))
        layout.addLayout(actions)
        monitor.changed.connect(self.render)
        self.render()

    def render(self):
        monitor = self.monitor
        self.retry.setEnabled(not monitor.busy)
        if self.scroll.widget():
            self.scroll.takeWidget().deleteLater()
        groups = monitor.groups
        self.scroll.setVisible(bool(groups))
        self.note.setVisible(not groups)
        self.old.setVisible(bool(groups and monitor.note))
        if not groups:
            self.checked.clear()
            self.note.setText("사용량을 확인하고 있습니다…" if monitor.busy else
                              monitor.note or "새로 고침을 누르면 사용량을 조회합니다.")
            return
        seen = monitor.checked.toString("HH:mm:ss")
        self.old.setText(f"새로 고치지 못해 {seen}에 조회한 결과를 표시합니다. {monitor.note}")
        self.checked.setText("확인 중…" if monitor.busy else seen + " 조회")
        now = QDateTime.currentDateTime()
        pane = QWidget()
        content = box(pane, (0, 0, 4, 0), 10)
        for name, limits in groups:
            card = frame("Card")
            content.addWidget(card)
            body = box(card, (12, 10, 12, 12), 6)
            body.addWidget(label(name, "Strong", True))
            for limit in limits:
                metered = limit.left is not None
                low = metered and limit.left <= LOW
                line = row(space=5)
                line.addWidget(label(f"{limit.title} 한도", "Caption", True))
                line.addStretch()
                line.addWidget(label(limit.remaining(), "Warning" if low else "Blue" if metered else "Quiet"))
                body.addLayout(line)
                if metered:
                    meter = QProgressBar()
                    meter.setAccessibleName(f"{name} {limit.title} 남은 한도")
                    meter.setTextVisible(False)
                    meter.setFixedHeight(6)
                    meter.setProperty("low", low)
                    meter.setValue(round(limit.left * 100))
                    body.addWidget(meter)
                body.addWidget(label(limit.resets(now), "Quiet"))
        content.addStretch()
        self.scroll.setWidget(pane)
