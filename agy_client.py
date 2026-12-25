"""Private CLI request handling and Antigravity Agent Client Protocol v1. No HTTP listener, web page or local RPC tools."""
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from agy_files import checked_path
from agy_transport import AcpTransport
from app_version import APP_VERSION

CHANGED_FOLDER = "작업 폴더가 바뀌었거나 접근할 수 없습니다. 위치를 확인한 후 다시 여세요."


def label_text(value, limit=160):
    """One line for untrusted titles, file names and server supplied labels."""
    value = value if isinstance(value, str) else ""
    return " ".join(re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", value).split())[:limit]


def error_text(error):
    code = error.get("code")
    message = label_text(error.get("message"), 1000)
    suffix = f" ({code})" if type(code) is int else ""
    lower = message.lower()
    if code == -32000 or "unauthenticated" in lower or "authentication required" in lower:
        return "Google 로그인이 필요합니다. PowerShell에서 agy login을 실행한 뒤 다시 연결하세요."
    if code == -32002 or "session not found" in lower:
        return "CLI에서 이 대화를 찾지 못했습니다. 목록을 새로 고치거나 새 대화를 시작하세요."
    if code == -32601:
        return "현재 CLI에서 지원하지 않는 기능입니다. agy 버전을 확인하세요."
    if "quota" in lower or "resource_exhausted" in lower or "rate limit" in lower:
        return "모델 사용 한도에 도달했습니다. 다른 모델을 선택하거나 잠시 후 다시 시도하세요."
    if "permission denied" in lower or "forbidden" in lower:
        return "요청이 거부되었습니다. 계정과 프로젝트 접근 권한을 확인하세요." + suffix
    if "deadline" in lower or "timeout" in lower or "timed out" in lower:
        return "CLI 응답 시간이 초과되었습니다. 연결 상태를 확인하세요." + suffix
    # Server errors can contain arguments, URLs or credentials. Do not echo them.
    return "Antigravity가 요청을 처리하지 못했습니다. 연결과 모델을 확인한 뒤 다시 시도하세요." + suffix


def same_folder(path, root):
    return (isinstance(path, str) and bool(path)
            and os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(root)))


def object_list(data):
    return [v for v in data if isinstance(v, dict)] if isinstance(data, list) else []


def supported_options(session):
    """Keep only selectors advertised by the CLI, preserving grouped entries."""
    result = {}
    for item in object_list(session.get("configOptions")):
        category = item.get("id")
        if category not in ("model", "mode", "thought_level"):
            continue
        values = []
        for group in object_list(item.get("options")):
            for entry in object_list(group.get("options")) or [group]:
                value = entry.get("value")
                if isinstance(value, str) and value:
                    caption = label_text(entry.get("name")) or label_text(value)
                    values.append((caption, value))
        if values:
            result[category] = (label_text(item.get("currentValue")), values)
    return result


def permission_choices(params):
    """Offer only explicit, one-time choices. Never guess an approval option."""
    by_kind = {}
    for item in object_list(params.get("options")):
        kind, oid = item.get("kind"), item.get("optionId")
        if kind in ("allow_once", "reject_once") and isinstance(oid, str) and oid:
            by_kind[kind] = oid
    return by_kind


@dataclass
class Pending:
    method: str
    success: Callable
    failure: Callable
    timer: QTimer | None


class RpcClient(QObject):
    """One trusted workspace per CLI process. Many conversations can share the pipe."""

    ready = pyqtSignal()
    failed = pyqtSignal(str)
    updated = pyqtSignal(str, dict)
    permission = pyqtSignal(str, object, dict)
    stopped = pyqtSignal()

    def __init__(self, root, parent, transport_type):
        super().__init__(parent)
        self.root = root
        self.identity = None
        self.wire = transport_type(self)
        self.wire.started.connect(self._init)
        self.wire.received.connect(self._receive)
        self.wire.failed.connect(self._fail)
        self.wire.stopped.connect(self._stopped)
        self.version = ""
        self.caps = {}
        self.connected = False
        self.starting = False
        self.closing = False
        self._sequence = 0
        self._pending = {}
        self._permissions = {}
        self._turns = {}

    def same_project(self):
        if self.identity is None:
            return True
        folder = Path(self.root)
        try:
            return os.path.samestat(self.identity, checked_path(folder, folder, directory=True))
        except (OSError, ValueError):
            return False

    def start(self):
        if self.connected or self.starting or self.closing or self.wire.is_running():
            return
        if not self.same_project():
            self.failed.emit(CHANGED_FOLDER)
            return
        self.starting = True
        self.wire.start(self.root)

    def _queued(self, method, params, ident):
        pass

    def request(self, method, params, success, failure, timeout=60000):
        if self.closing or not self.wire.is_running():
            failure("연결이 끊겼습니다. CLI를 다시 연결하세요.")
            return False
        if method not in ("session/close", "thread/unsubscribe", "turn/interrupt") and not self.same_project():
            failure(CHANGED_FOLDER)
            return False
        self._sequence += 1
        ident = self._sequence
        timer = None
        if timeout:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self._timeout(ident))
            timer.start(timeout)
        self._pending[ident] = Pending(method, success, failure, timer)
        self._queued(method, params, ident)
        message = {"id": ident, "method": method, "params": params}
        if self.jsonrpc:
            message["jsonrpc"] = "2.0"
        if not self.wire.send(message):
            item = self._pop(ident)
            if item:
                item.failure("CLI에 전송하지 못했습니다. 첨부 크기와 연결 상태를 확인하세요.")
            return False
        return True

    def _pop(self, ident):
        item = self._pending.pop(ident, None)
        if not item:
            return None
        if item.timer:
            item.timer.stop()
            item.timer.deleteLater()
        return item

    def _timeout(self, ident):
        item = self._pop(ident)
        if item:
            item.failure("CLI가 응답하지 않습니다. 작업 상태를 확인한 후 다시 연결하세요.")

    def _receive(self, msg):
        if self.closing:
            return
        ident = msg.get("id")
        method = msg.get("method")
        if method:
            params = msg.get("params")
            if not isinstance(params, dict):
                params = {}
            self._event(method, ident, params)
            return
        if type(ident) is not int:
            return
        item = self._pop(ident)
        if item:
            if "error" in msg:
                item.failure(self.error_text(msg["error"] if isinstance(msg["error"], dict) else {}))
            elif isinstance(msg.get("result"), dict):
                item.success(msg["result"])
            elif msg.get("result") is None and item.method in ("session/close", "thread/unsubscribe", "turn/interrupt"):
                item.success({})
            else:
                item.failure("CLI가 예상과 다른 응답을 보냈습니다.")

    def dismiss_all(self, sid):
        for ident, (session_id, _) in list(self._permissions.items()):
            if session_id == sid:
                self.decide(sid, ident, None)

    def _fail(self, message):
        if self.closing:
            return
        self.connected = self.starting = False
        self.closing = True
        self.failed.emit(message)
        self.wire.stop()

    def _stopped(self):
        self.connected = self.starting = self.closing = False
        for ident in list(self._pending):
            self._pop(ident)
        self._permissions.clear()
        self._turns.clear()
        self.stopped.emit()

    def shutdown(self):
        if self.connected:
            for sid in list(self._turns):
                self.cancel(sid)
        self.closing = True
        self.wire.shutdown()


class AcpClient(RpcClient):
    provider = "Antigravity"
    glyph = "mark"
    cli = "agy"
    jsonrpc = True
    error_text = staticmethod(error_text)

    def __init__(self, root, parent=None, transport_type=AcpTransport):
        super().__init__(root, parent, transport_type)

    def _queued(self, method, params, ident):
        if method == "session/prompt":
            self._turns.setdefault(params["sessionId"], set()).add(ident)

    def _pop(self, ident):
        item = super()._pop(ident)
        if item and item.method == "session/prompt":
            for sid, ids in list(self._turns.items()):
                if ident in ids:
                    ids.remove(ident)
                    if not ids:
                        self.dismiss_all(sid)
                        del self._turns[sid]
                    break
        return item

    def _event(self, method, ident, params):
        sid = params.get("sessionId")
        if ident is not None:
            if method == "session/request_permission" and isinstance(sid, str):
                if sid not in self._turns or ident in self._permissions or not permission_choices(params):
                    self._cancelled(ident)
                else:
                    self._permissions[ident] = (sid, permission_choices(params))
                    self.permission.emit(sid, ident, params)
            else:
                # The CLI handles its own filesystem and terminal. No delegated access.
                self.wire.send({"jsonrpc": "2.0", "id": ident,
                                "error": {"code": -32601, "message": "Unsupported client method"}})
        elif method == "session/update" and isinstance(sid, str) and isinstance(params.get("update"), dict):
            self.updated.emit(sid, params["update"])

    def _init(self):
        self.request("initialize", {
            "protocolVersion": 1, "clientCapabilities": {},
            "clientInfo": {"name": "MiniBrowser", "version": APP_VERSION},
        }, self._initialized, self._fail)

    def _initialized(self, data):
        if data.get("protocolVersion") != 1 or not isinstance(data.get("agentCapabilities"), dict):
            self._fail("이 CLI는 ACP 버전 1을 지원하지 않습니다. agy를 업데이트하세요.")
            return
        self.caps = data["agentCapabilities"]
        agent = data.get("agentInfo")
        self.version = label_text(agent.get("version"), 28) if isinstance(agent, dict) else ""
        self.connected = True
        self.starting = False
        self.ready.emit()

    def can(self, name):
        options = self.caps.get("sessionCapabilities") or self.caps.get("session_capabilities") or {}
        return (name == "load" and bool(self.caps.get("loadSession"))
                or isinstance(options, dict) and isinstance(options.get(name), dict))

    def list_sessions(self, cursor, done, fail):
        params = {"cwd": self.root}
        if cursor:
            params["cursor"] = cursor
        return self.request("session/list", params, done, fail)

    def open_session(self, done, fail, sid="", fork=False):
        method = "session/fork" if fork else "session/load" if sid else "session/new"
        params = {"cwd": self.root, "mcpServers": []}
        if sid:
            params["sessionId"] = sid
        return self.request(method, params, done, fail, timeout=90000)

    def prompt(self, sid, blocks, done, fail, accepted=None):
        sent = self.request("session/prompt", {"sessionId": sid, "prompt": blocks},
                            done, fail, timeout=0)
        if sent and accepted:
            accepted()
        return sent

    def _cancelled(self, ident):
        return self.wire.send({"jsonrpc": "2.0", "id": ident, "result": {"outcome": {"outcome": "cancelled"}}})

    def decide(self, sid, ident, kind):
        saved = self._permissions.get(ident)
        if not saved or saved[0] != sid:
            return False
        del self._permissions[ident]
        if kind == "allow_once" and not self.same_project():
            self._cancelled(ident)
            return False
        option = saved[1].get(kind)
        if option is None:
            return self._cancelled(ident)
        return self.wire.send({"jsonrpc": "2.0", "id": ident,
                               "result": {"outcome": {"outcome": "selected", "optionId": option}}})

    def configure(self, sid, key, value, done, fail):
        return self.request("session/set_config_option", {
            "sessionId": sid, "configId": key, "value": value}, done, fail)

    def cancel(self, sid):
        self.dismiss_all(sid)
        return self.wire.send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": sid}})

    def close_session(self, sid):
        self.dismiss_all(sid)
        if self.connected and self.can("close"):
            self.request("session/close", {"sessionId": sid}, lambda _: None, lambda _: None, timeout=6000)
