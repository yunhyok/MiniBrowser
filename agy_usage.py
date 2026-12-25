"""On-demand account quotas from agy usage, independent of any ACP session."""
import json
from pathlib import Path

from PyQt6.QtCore import QDateTime, QProcess, Qt, QTimer
from PyQt6.QtWidgets import QDialog, QProgressBar, QScrollArea, QWidget

from agy_client import label_text, object_list
from agy_transport import START_ERROR, _child_environment, _launch, find_agy
from agy_widgets import box, button, frame, label, row

MAX_USAGE = 256 * 1024
FAILED = "사용량을 조회하지 못했습니다. 네트워크와 agy login 상태, CLI의 agy usage 지원 여부를 확인하세요."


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
            left = bucket.get("remaining_fraction")
            if not title or type(left) not in (float, int) or not 0 <= left <= 1:
                continue
            reset = QDateTime.fromString(label_text(bucket.get("reset_time")), Qt.DateFormat.ISODate)
            limits.append((title, left, reset.toLocalTime().toString("MM/dd HH:mm")))
        if name and limits:
            result.append((name, limits))
    return result


def percent(value):
    if 0 < value < .001:
        return "<0.1%"
    if .999 < value < 1:
        return ">99.9%"
    return f"{value:.1%}".replace(".0%", "%")


class UsageDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Antigravity · 사용량")
        self.resize(min(456, max(300, parent.width() - 24)), min(480, max(270, parent.height() - 24)))
        layout = box(self, (16, 16, 16, 14), 10)
        layout.addWidget(label("계정 사용량", "Title"))
        layout.addWidget(label("모델 그룹별 한도 · 초기화 시각은 이 PC 기준", "Caption", True))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.note = label("", "Caption", True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.note, 1)
        actions = row()
        self.retry = button("새로 고침", self.refresh, "refresh")
        actions.addWidget(self.retry)
        self.checked = label("", "Quiet")
        actions.addWidget(self.checked)
        actions.addStretch()
        actions.addWidget(button("닫기", self.reject))
        layout.addLayout(actions)
        self.process = QProcess(self)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._limit)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self._stop("조회 시간이 초과되었습니다. 연결을 확인하고 다시 시도하세요."))

    def refresh(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self.scroll.hide()
        if self.scroll.widget():
            self.scroll.takeWidget().deleteLater()
        self.checked.clear()
        self.note.show()
        self.note.setText("사용량을 확인하고 있습니다…")
        executable = find_agy()
        if not executable:
            self.note.setText("Antigravity CLI를 찾지 못했습니다. 공식 CLI를 설치한 뒤 새로 고침을 누르세요.")
            return
        self.retry.setEnabled(False)
        self.failure = ""
        self.process.setWorkingDirectory(str(Path(executable).parent))
        self.process.setProcessEnvironment(_child_environment())
        self.timer.start(30000)
        try:
            _launch(self.process, executable, ("usage", "--json"))
        except OSError:
            self._error(QProcess.ProcessError.FailedToStart)

    def _limit(self):
        if self.process.bytesAvailable() > MAX_USAGE:
            self._stop("사용량 응답이 너무 큽니다. CLI 버전을 확인하세요.")

    def _stop(self, message):
        self.failure = message
        self.process.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timer.stop()
            self.retry.setEnabled(True)
            self.note.setText(START_ERROR)

    def _finished(self, code, status):
        self.timer.stop()
        self.retry.setEnabled(True)
        raw = bytes(self.process.readAllStandardOutput())
        if self.failure or code or status != QProcess.ExitStatus.NormalExit or len(raw) > MAX_USAGE:
            self.note.setText(self.failure or FAILED)
            return
        groups = quota_groups(raw)
        if not groups:
            self.note.setText("표시할 한도 정보가 없습니다. CLI 버전과 로그인 방식을 확인하세요. "
                              "Gemini API 키 사용량은 Google AI Studio에서 확인하세요.")
            return
        pane = QWidget()
        content = box(pane, (0, 0, 4, 0), 10)
        for name, limits in groups:
            card = frame("Card")
            content.addWidget(card)
            body = box(card, (12, 10, 12, 12), 6)
            body.addWidget(label(name, "Strong", True))
            for title, left, reset in limits:
                line = row(space=5)
                line.addWidget(label(f"{title}   ·   {percent(1 - left)} 사용", "Caption", True))
                line.addStretch()
                line.addWidget(label(f"{percent(left)} 남음", "Blue" if left > .1 else "Warning"))
                body.addLayout(line)
                meter = QProgressBar()
                meter.setAccessibleName(f"{name} {title} 남은 한도")
                meter.setTextVisible(False)
                meter.setFixedHeight(6)
                meter.setValue(round(left * 100))
                body.addWidget(meter)
                body.addWidget(label(f"{reset} 초기화" if reset else "초기화 시각 미제공", "Quiet"))
        content.addStretch()
        self.scroll.setWidget(pane)
        self.note.clear()
        self.note.hide()
        self.scroll.show()
        self.checked.setText(QDateTime.currentDateTime().toString("HH:mm:ss") + " 조회")

    def done(self, result):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        super().done(result)
