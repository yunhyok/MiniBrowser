"""Private Qt stdio transport shared by the local coding agents."""

import json
import os
import sys
from pathlib import Path

from PyQt6.QtCore import (
    QCoreApplication,
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    pyqtSignal,
)

MAX_LINE = 32 * 1024 * 1024
SHUTDOWN_MS = 1500
BAD_FRAME = "Antigravity CLI의 응답 형식이 올바르지 않습니다. 버전을 확인한 뒤 다시 연결하세요."
START_ERROR = "Antigravity CLI를 시작할 수 없습니다. 설치와 실행 권한을 확인하세요."


def find_agy() -> str:
    """Do not search the current project, relative paths, or shell shims."""
    if os.name == "nt":
        candidates = [
            Path(root) / "agy" / "bin" / "agy.exe"
            for root in (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES"))
            if root and Path(root).is_absolute()
        ]
    else:
        candidates = [Path.home() / ".local/bin/agy", Path("/usr/local/bin/agy"), Path("/usr/bin/agy")]
    for path in candidates:
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return ""


def _child_environment(exclude=()):
    env = QProcessEnvironment.systemEnvironment()
    for key in exclude:
        env.remove(key)
    # A subprocess might itself run GUI applications or PyInstaller tools.
    for key in env.keys():  # noqa: SIM118 - QProcessEnvironment does not implement iteration
        if key.startswith(("_PYI_", "QTWEBENGINE_")) or key in (
            "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH", "QML_IMPORT_PATH"
        ):
            env.remove(key)
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        root = os.path.normcase(os.path.normpath(bundle))
        parts = env.value("PATH").split(os.pathsep)
        env.insert("PATH", os.pathsep.join(
            part for part in parts
            if part and not (os.path.normcase(os.path.normpath(part.strip('"'))) + os.sep).startswith(root + os.sep)
        ))
        if sys.platform.startswith("linux"):
            if env.contains("LD_LIBRARY_PATH_ORIG"):
                env.insert("LD_LIBRARY_PATH", env.value("LD_LIBRARY_PATH_ORIG"))
            else:
                env.remove("LD_LIBRARY_PATH")
    return env


def _launch(process, executable, arguments):
    # Qt starts the process synchronously on Windows, using CREATE_NO_WINDOW
    # when the GUI has no console. Drop PyInstaller's inherited DLL directory
    # for CreateProcess only, then restore it before processing Qt events.
    if os.name != "nt" or not hasattr(sys, "_MEIPASS"):
        process.start(executable, list(arguments))
        return
    import ctypes

    kernel = ctypes.windll.kernel32
    old = ctypes.create_unicode_buffer(32768)
    if kernel.GetDllDirectoryW(len(old), old) >= len(old) or not kernel.SetDllDirectoryW(None):
        raise OSError("Cannot reset DLL search directory")
    try:
        process.start(executable, list(arguments))
    finally:
        kernel.SetDllDirectoryW(old.value or None)


def _invalid_constant(_):
    raise ValueError("Non-JSON constant")


def _decode(frame, *, require_jsonrpc=True):
    message = json.loads(frame.decode("utf-8"), parse_constant=_invalid_constant)
    if not isinstance(message, dict):
        raise ValueError("Invalid JSON-RPC envelope")  # noqa: TRY004 - malformed bytes, not a caller type error
    if (require_jsonrpc or "jsonrpc" in message) and message.get("jsonrpc") != "2.0":
        raise ValueError("Invalid JSON-RPC envelope")
    if "id" in message and type(message["id"]) not in (str, int, type(None)):
        raise ValueError("Invalid JSON-RPC identifier")
    if "method" in message:
        if (not isinstance(message["method"], str) or not message["method"]
                or "result" in message or "error" in message
                or not isinstance(message.get("params"), (dict, list, type(None)))):
            raise ValueError("Invalid JSON-RPC request")
    elif "id" not in message or ("result" in message) == ("error" in message):
        raise ValueError("Invalid JSON-RPC reply")
    elif "error" in message:
        error = message["error"]
        if (not isinstance(error, dict) or type(error.get("code")) is not int
                or not isinstance(error.get("message"), str)):
            raise ValueError("Invalid JSON-RPC error")
    return message


class StdioTransport(QObject):
    """One connection at a time. Wait for stopped before restarting."""

    cli_name: str
    arguments: tuple[str, ...]
    bad_frame: str
    start_error: str
    require_jsonrpc = True
    exclude_environment: tuple[str, ...] = ()

    started = pyqtSignal()
    received = pyqtSignal(dict)
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    @staticmethod
    def _executable() -> str:
        raise NotImplementedError

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._closing = False
        self._failure = ""
        self._buffer = bytearray()
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(self._kill)
        app = QCoreApplication.instance()
        if app:
            app.aboutToQuit.connect(self.shutdown)

    def start(self, cwd: str):
        if self._process is not None:
            return
        executable = self._executable()
        if not executable:
            self.failed.emit(f"{self.cli_name}를 찾을 수 없습니다. 공식 CLI를 설치한 뒤 다시 연결하세요.")
            self.stopped.emit()
            return
        if not cwd or not Path(cwd).is_absolute() or not os.path.isdir(cwd):
            self.failed.emit("프로젝트 폴더를 열 수 없습니다. 폴더 위치와 접근 권한을 확인하세요.")
            self.stopped.emit()
            return
        process = self._process = QProcess(self)
        self._failure = ""
        self._closing = False
        self._buffer.clear()
        process.setWorkingDirectory(cwd)
        process.setProcessEnvironment(_child_environment(self.exclude_environment))
        # Diagnostic streams may contain tokens, private paths or prompts.
        process.setStandardErrorFile(QProcess.nullDevice())
        process.started.connect(self._on_started)
        process.readyReadStandardOutput.connect(self._read)
        process.errorOccurred.connect(self._process_error)
        process.finished.connect(self._finished)
        try:
            _launch(process, executable, self.arguments)
        except OSError:
            self._abort(self.start_error)

    def is_running(self) -> bool:
        return (self._process is not None and not self._closing
                and self._process.state() == QProcess.ProcessState.Running)

    def send(self, message: dict) -> bool:
        if not self.is_running() or not isinstance(message, dict):
            return False
        try:
            data = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
        except (ValueError, TypeError, RecursionError):
            return False
        if len(data) > MAX_LINE or self._process.bytesToWrite() + len(data) > 2 * MAX_LINE:
            return False
        if self._process.write(data) != len(data):
            self._abort(f"{self.cli_name}에 요청을 보낼 수 없습니다. 다시 연결하세요.")
            return False
        return True

    def _on_started(self):
        if self._closing:
            self._process.closeWriteChannel()
        else:
            self.started.emit()

    def _read(self):
        process = self._process
        while process is not None and process is self._process and process.bytesAvailable():
            # Keep later records in Qt's buffer while a receiver handles the
            # previous one (e.g. a modal dialog that starts a nested event loop).
            chunk = bytes(process.readLine(65536))
            if not chunk:
                break
            if self._closing:
                continue
            self._buffer.extend(chunk)
            if len(self._buffer) > MAX_LINE:
                self._abort("CLI 응답 한 건이 허용 크기를 초과했습니다. 첨부 파일을 줄여 다시 시도하세요.")
                return
            if not chunk.endswith(b"\n"):
                continue
            try:
                message = _decode(self._buffer, require_jsonrpc=self.require_jsonrpc)
            except (ValueError, RecursionError):
                self._abort(self.bad_frame)
                return
            self._buffer.clear()
            self.received.emit(message)

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._abort(self.start_error)
        elif error != QProcess.ProcessError.Timedout:
            self._abort(f"{self.cli_name} 연결이 끊겼습니다. 다시 연결하세요.")

    def _abort(self, reason):
        if self._process is None or self._closing:
            return
        self._failure = reason
        self.stop()

    def stop(self):
        """Send EOF, leaving the event loop free while the CLI shuts down."""
        if self._process is None or self._closing:
            return
        self._closing = True
        if self._process.state() == QProcess.ProcessState.NotRunning:
            self._finished()
        else:
            self._deadline.start(SHUTDOWN_MS)
            self._process.closeWriteChannel()

    def _kill(self):
        if self._process is not None:
            self._process.kill()

    def shutdown(self):
        """For final window/app teardown, where timers may no longer run."""
        process = self._process
        self.stop()
        if process is None or process is not self._process:
            return
        if not process.waitForFinished(SHUTDOWN_MS) and process is self._process:
            process.kill()
            process.waitForFinished(1000)

    def _finished(self):
        process = self._process
        if process is None:
            return
        if not self._closing:
            self._read()
            if self._process is not process:
                return
            if not self._closing:
                self._failure = self.bad_frame if self._buffer else f"{self.cli_name}가 종료됐습니다. 다시 연결하세요."
        self._closing = True
        self._deadline.stop()
        self._buffer.clear()
        # A crashed process can signal both errorOccurred and finished. Never
        # let its late events reach a replacement started by a stopped handler.
        process.disconnect()
        process.deleteLater()
        if self._failure:
            self.failed.emit(self._failure)
        self._process = None
        self.stopped.emit()


class AcpTransport(StdioTransport):
    """One official Antigravity ACP server with mandatory JSON-RPC 2.0 frames."""

    cli_name = "Antigravity CLI"
    arguments = ("acp",)
    bad_frame = BAD_FRAME
    start_error = START_ERROR

    @staticmethod
    def _executable() -> str:
        return find_agy()
