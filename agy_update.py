"""The installed Antigravity CLI version, the one its updater offers, and that updater run on request."""
import json
import platform
import re
import sys
from pathlib import Path

from PyQt6.QtCore import QDateTime, QObject, QProcess, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import QDialog, QPlainTextEdit

from agy_transport import START_ERROR, _child_environment, _launch, find_agy
from agy_widgets import ElideLabel, box, button, confirm, frame, icon, label, restyle, row

# The address that Google's install script and the CLI's own updater read: one small JSON object for each platform,
# whose "version" is what agy update installs. Google's storage can hold a newer build that is not offered here yet,
# so a version read from anywhere else would announce an update that the CLI then declines.
MANIFEST_URL = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/{platform}.json"
MANIFEST_LIMIT = 4096
CHECK_MS = 6 * 60 * 60 * 1000
VERSION_MS = 10000
UPDATE_MS = 10 * 60 * 1000
_VERSION = rb"\d{1,4}\.\d{1,4}\.\d{1,4}"
_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def version_of(raw):
    """The first x.y.z of a short answer such as "agy version 1.6.1"."""
    match = re.search(rb"(?<![\d.])" + _VERSION + rb"(?![\d.])", bytes(raw)[:512])
    return match[0].decode("ascii") if match else ""


def manifest_platform():
    """The name Google's install script gives this computer, such as windows_amd64."""
    system = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
    return f"{system}_{arch}"


def offered(body):
    """The version an updater manifest names, or "" for anything that is not such a manifest."""
    try:
        value = json.loads(body)["version"] if len(body) < MANIFEST_LIMIT else ""
    except (ValueError, LookupError, TypeError, RecursionError):
        return ""
    return value if isinstance(value, str) and re.fullmatch(_VERSION, value.encode()) else ""


def order(version):
    return tuple(map(int, version.split(".")))


def newer(version, than):
    return order(version) > order(than)


def clean(raw):
    """One line of updater output without colors, cursor movement or direction overrides."""
    text = _ESCAPES.sub("", raw.decode("utf-8", "replace")).replace("\t", "    ")
    return _CONTROLS.sub("", text).rstrip()[:500]


class UpdateMonitor(QObject):
    """Reads the installed version and the one the updater offers. It never changes the installation."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = self.installed = self.latest = ""
        self.hint = ""          # the version a connected conversation named, for a CLI that does not answer --version
        self.reached = False    # whether the last check could read the version the updater offers
        self.checked = None
        self.busy = False
        self._open = 0
        self._reading = False
        self.process = QProcess(self)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._limit)
        self.process.finished.connect(self._version_read)
        self.process.errorOccurred.connect(self._version_error)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(VERSION_MS)
        self.deadline.timeout.connect(self.process.kill)
        self.net = QNetworkAccessManager(self)
        self.reply = None
        self.soon = QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.timeout.connect(self.check)
        self.every = QTimer(self)
        self.every.setInterval(CHECK_MS)
        self.every.timeout.connect(self.check)

    @property
    def current(self):
        return self.installed or self.hint

    @property
    def available(self):
        return bool(self.current and self.latest and newer(self.latest, self.current))

    def wake(self):
        """Check once when the tab first comes into view, then four times a day while the tab stays open."""
        if not self.every.isActive():
            self.every.start()
            if self.checked is None and not self.busy:
                self.soon.start(1500)

    def check(self):
        if self.busy:
            return
        self.soon.stop()
        self.path = find_agy()
        if not self.path:
            self.installed = self.latest = ""
            self.reached = False
            self.checked = QDateTime.currentDateTime()
            self.changed.emit()
            return
        self.busy = True
        self._open = 2
        self._reading = True
        self.changed.emit()
        self.process.setWorkingDirectory(str(Path(self.path).parent))
        self.process.setProcessEnvironment(_child_environment())
        self.deadline.start()
        try:
            _launch(self.process, self.path, ("--version",))
        except OSError:
            self._version("")
        self._fetch()

    def _limit(self):
        if self.process.bytesAvailable() > 65536:
            self.process.kill()

    def _version_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._version("")

    def _version_read(self, code, status):
        raw = bytes(self.process.readAllStandardOutput())
        self._version(version_of(raw) if not code and status == QProcess.ExitStatus.NormalExit else "")

    def _version(self, value):
        if self._reading:
            self._reading = False
            self.deadline.stop()
            self.installed = value
            self._part()

    def _fetch(self):
        request = QNetworkRequest(QUrl(MANIFEST_URL.format(platform=manifest_platform())))
        request.setTransferTimeout(15000)
        attribute = QNetworkRequest.Attribute
        request.setAttribute(attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(attribute.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
        request.setAttribute(attribute.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
        self.reply = self.net.get(request)
        self.reply.setReadBufferSize(MANIFEST_LIMIT)
        self.reply.finished.connect(self._fetched)

    def _fetched(self):
        reply, self.reply = self.reply, None
        if reply is None:
            return
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        good = reply.error() == QNetworkReply.NetworkError.NoError and status == 200
        body = bytes(reply.read(MANIFEST_LIMIT)) if good else b""
        reply.deleteLater()
        self._latest(offered(body))

    def _latest(self, value):
        # A check that cannot reach the address keeps the version an earlier check read.
        self.reached = bool(value)
        self.latest = value or self.latest
        self._part()

    def _part(self):
        self._open -= 1
        if not self._open:
            self.busy = False
            self.checked = QDateTime.currentDateTime()
            self.changed.emit()

    def shutdown(self):
        self.soon.stop()
        self.every.stop()
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)


class UpdateDialog(QDialog):
    """Runs agy update when asked, then reports the version the installation answers with."""

    def __init__(self, tab, monitor):
        super().__init__(tab)
        self.tab = tab
        self.monitor = monitor
        self.before = None      # the installed version when an update began. None while no update runs.
        self.code = None
        self.failure = ""
        self.result = None      # (message, style) of the last update, until the next check or update
        self.pending = self.verifying = self.closing = False
        self._rest = b""
        self._last = ""
        self.setWindowTitle("Antigravity · CLI 업데이트")
        self.resize(min(480, max(300, tab.width() - 24)), min(440, max(270, tab.height() - 24)))
        layout = box(self, (16, 16, 16, 14), 10)
        layout.addWidget(label("CLI 업데이트", "Title"))
        layout.addWidget(label(
            "agy update로 Antigravity CLI를 최신 버전으로 바꿉니다. 새 실행 파일을 내려받으므로 네트워크 연결이 필요하고, "
            "보안 프로그램이 내려받기나 새 파일을 막으면 실패할 수 있습니다.", "Caption", True))
        card = frame("Card")
        layout.addWidget(card)
        facts = box(card, (12, 10, 12, 10), 6)
        self.installed = self._fact(facts, "설치된 버전")
        self.latest = self._fact(facts, "최신 버전")
        self.where = self._fact(facts, "설치 위치", Qt.TextElideMode.ElideMiddle)
        self.state = label("", "Caption", True)
        self.state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.state)
        self.log = QPlainTextEdit()
        self.log.setObjectName("Details")
        self.log.setAccessibleName("agy update 출력")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        self.log.hide()
        layout.addWidget(self.log, 1)
        self.spacer = label("")
        layout.addWidget(self.spacer, 1)
        actions = row()
        self.again = button("지금 확인", self.check_now, "refresh")
        actions.addWidget(self.again)
        self.checked = label("", "Quiet")
        actions.addWidget(self.checked)
        actions.addStretch()
        self.start = button("업데이트", self.run, "update")
        actions.addWidget(self.start)
        actions.addWidget(button("닫기", self.reject))
        layout.addLayout(actions)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._output)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(UPDATE_MS)
        self.timer.timeout.connect(lambda: self._stop("업데이트 시간이 초과되어 중단했습니다. 네트워크 연결을 확인한 뒤 다시 시도하세요."))
        monitor.changed.connect(self._checked)
        self.render()

    def _fact(self, layout, name, mode=Qt.TextElideMode.ElideRight):
        line = row(space=10)
        caption = label(name, "Caption")
        caption.setFixedWidth(84)
        line.addWidget(caption)
        value = ElideLabel("", "Strong", mode)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        line.addWidget(value, 1)
        layout.addLayout(line)
        return value

    @property
    def running(self):
        return self.before is not None

    def check_now(self):
        if not self.running:
            self.result = None
            self.monitor.check()
            self.render()

    def render(self):
        monitor = self.monitor
        waiting = "확인 중…" if monitor.busy else "확인할 수 없음"
        named = monitor.installed or (monitor.hint and f"{monitor.hint}   ·   연결된 대화 기준")
        self.installed.setText(named or (waiting if monitor.path or monitor.busy else "CLI 없음"))
        self.latest.setText(monitor.latest or waiting)
        self.where.setText(monitor.path or "찾지 못함")
        if self.running:
            message, style = "업데이트하는 중입니다. 끝날 때까지 이 창을 열어 두세요.", "Blue"
        elif self.result:
            message, style = self.result
        elif monitor.busy:
            message, style = "버전을 확인하고 있습니다…", "Caption"
        elif not monitor.path:
            message, style = "Antigravity CLI를 찾지 못했습니다. 공식 CLI를 설치한 뒤 지금 확인을 누르세요.", "Warning"
        elif not monitor.current:
            message, style = ("CLI가 버전을 알려 주지 않았습니다. 설치 상태와 실행 권한, 보안 프로그램의 차단 여부를 "
                              "확인하세요."), "Warning"
        elif monitor.available:
            message, style = f"새 버전이 나왔습니다: {monitor.latest}", "Blue"
        elif not monitor.reached:
            message, style = ("최신 버전을 확인하지 못했습니다. 네트워크 연결을 확인하세요. 업데이트를 누르면 CLI가 직접 "
                              "새 버전을 확인합니다."), "Caption"
        else:
            message, style = "최신 버전을 사용하고 있습니다.", "Ready"
        self.state.setText(message)
        restyle(self.state, style)
        idle = not self.running and not monitor.busy
        self.again.setEnabled(idle)
        self.start.setEnabled(idle and bool(monitor.path))
        restyle(self.start, "Primary" if monitor.available else "")
        self.start.setIcon(icon("update", "#ffffff" if monitor.available else "#ced6e1"))
        self.checked.setText(monitor.checked.toString("HH:mm:ss") + " 확인" if monitor.checked and idle else "")

    def run(self):
        monitor = self.monitor
        if self.running or monitor.busy or not monitor.path:
            return
        jobs = sum(bool(chat.turns) for chat in self.tab.all_chats())
        if jobs and not confirm(self, "CLI 업데이트", f"진행 중인 작업이 {jobs}개 있습니다.\n\n업데이트하는 동안 CLI 연결이 "
                                "끊기면 그 작업이 중단될 수 있습니다. 이미 적용된 변경은 유지됩니다.", "업데이트"):
            return
        self.before = monitor.installed
        self.code = self.result = None
        self.failure = self._last = ""
        self._rest = b""
        self.log.clear()
        self.log.show()
        self.spacer.hide()
        self.process.setWorkingDirectory(str(Path(monitor.path).parent))
        self.process.setProcessEnvironment(_child_environment())
        self.timer.start()
        self.render()
        try:
            _launch(self.process, monitor.path, ("update",))
        except OSError:
            self._error(QProcess.ProcessError.FailedToStart)

    def _output(self, last=False):
        self._rest += bytes(self.process.readAllStandardOutput())
        *lines, self._rest = re.split(rb"\r\n|\r|\n", self._rest)
        if last or len(self._rest) > 8192:
            lines.append(self._rest)
            self._rest = b""
        for raw in lines:
            line = clean(raw)
            # A progress display redraws one line many times.
            if line and line != self._last:
                self._last = line
                self.log.appendPlainText(line)

    def _stop(self, message):
        self.failure = message
        self.process.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failure = START_ERROR
            self._ended()

    def _finished(self, code, status):
        self._output(last=True)
        self.code = code if status == QProcess.ExitStatus.NormalExit else -1
        self._ended()

    def _ended(self):
        """Ask the installation which version it is now. A check that began earlier does not count."""
        self.timer.stop()
        if self.closing:
            return
        self.pending = True
        self._checked()

    def _checked(self):
        monitor = self.monitor
        if self.pending and not monitor.busy:
            self.pending = False
            self.verifying = True
            monitor.check()
            return
        if self.verifying and not monitor.busy:
            self.verifying = False
            self._report()
        self.render()

    def _report(self):
        before, after, code = self.before, self.monitor.installed, self.code
        self.before = None
        if self.failure:
            self.result = self.failure, "Warning"
        elif before and not after:
            self.result = ("업데이트 명령이 끝난 뒤 CLI가 버전을 알려 주지 않습니다. 보안 프로그램이 새 실행 파일을 막았는지 "
                           "확인하세요. 계속 실행되지 않으면 Google의 공식 설치 스크립트로 다시 설치하세요."), "Warning"
        elif before and newer(after, before):
            self.result = (f"{before} → {after} 업데이트를 마쳤습니다. 열려 있는 대화는 … 메뉴에서 다시 연결하면 "
                           "새 버전으로 실행됩니다."), "Ready"
        elif code:
            self.result = (f"업데이트하지 못했습니다(종료 코드 {code}). 아래 출력과 네트워크 연결, 보안 프로그램의 차단 여부를 "
                           "확인하세요. 설치 폴더에 쓸 권한이 없으면 PowerShell에서 agy update를 직접 실행하세요."), "Warning"
        elif not after:
            # This CLI did not name its version before the update either.
            self.result = ("업데이트 명령이 끝났습니다. CLI가 버전을 알려 주지 않아 결과는 확인하지 못했습니다. 아래 출력을 "
                           "확인하세요. 대화를 다시 연결하면 왼쪽 아래에 연결된 CLI의 버전이 표시됩니다."), "Caption"
        elif self.monitor.available:
            self.result = (f"업데이트 명령은 끝났지만 설치된 버전은 {after} 그대로입니다. 아래 출력을 확인하세요."), "Warning"
        elif self.monitor.reached:
            self.result = f"이미 최신 버전입니다. 설치된 버전 {after}", "Ready"
        else:
            self.result = (f"업데이트 명령이 끝났습니다. 설치된 버전은 {after}입니다. 최신 버전은 확인하지 못했으므로 "
                           "아래 출력을 확인하세요."), "Caption"

    def done(self, result):
        # Stopping the updater half way could leave the installation incomplete.
        if self.running and not self.closing:
            self.checked.setText("업데이트가 끝난 뒤 닫을 수 있습니다.")
            return
        super().done(result)

    def shutdown(self):
        """The tab or the application is closing."""
        self.closing = True
        self.timer.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        self.before = None
        self.pending = self.verifying = False
        self.close()
