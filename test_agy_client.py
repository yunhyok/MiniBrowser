"""Local, scripted ACP peer. Never starts a real service or reads login details."""
import contextlib
import sys
import unittest

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from agy_client import (
    AcpClient,
    error_text,
    label_text,
    permission_choices,
    supported_options,
)

CAPS = {
    "protocolVersion": 1, "agentInfo": {"version": "1.6.1"},
    "agentCapabilities": {
        "loadSession": True, "sessionCapabilities": {"list": {}, "fork": {}, "close": {}},
        "promptCapabilities": {"embeddedContext": True, "image": True, "audio": True},
    },
}
CONFIG = [
    {"id": "model", "currentValue": "neon", "options": [
        {"name": "Gemini", "options": [
            {"name": "Gemini Neon", "value": "neon"}, {"name": "Gemini Pro", "value": "pro"},
        ]},
    ]},
    {"id": "thought_level", "currentValue": "high", "options": [
        {"name": "Low", "value": "low"}, {"name": "High", "value": "high"},
    ]},
    {"id": "mode", "currentValue": "default", "options": [
        {"name": "Default", "value": "default"}, {"name": "Plan", "value": "plan"},
        {"name": "Accept edits", "value": "accept-edits"},
    ]},
]
CHOICES = [
    {"optionId": "persist", "kind": "allow_always"}, {"optionId": "yes", "kind": "allow_once"},
    {"optionId": "no", "kind": "reject_once"},
]


@contextlib.contextmanager
def slot_errors():
    """PyQt ends the process when a slot raises. Collect the error so that the test fails instead."""
    errors, previous = [], sys.excepthook
    sys.excepthook = lambda kind, error, trace: errors.append(error)
    try:
        yield errors
    finally:
        sys.excepthook = previous


class Wire(QObject):
    started = pyqtSignal()
    received = pyqtSignal(dict)
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.writes = []
        self.running = False
        self.blocked = False
        self.closed = 0

    def start(self, root):
        self.root = root
        self.running = True
        self.started.emit()

    def stop(self):
        self.running = False
        self.stopped.emit()

    def shutdown(self):
        self.closed += 1
        self.stop()

    def is_running(self):
        return self.running

    def send(self, message):
        if self.blocked or not self.running:
            return False
        self.writes.append(message)
        return True

    def sent(self, method):
        return [m for m in self.writes if m.get("method") == method]

    def reply(self, method, result, n=-1):
        request = self.sent(method)[n]
        self.received.emit({"jsonrpc": "2.0", "id": request["id"], "result": result})

    def update(self, sid, event, **data):
        self.received.emit({"jsonrpc": "2.0", "method": "session/update", "params": {
            "sessionId": sid, "update": {"sessionUpdate": event, **data}}})

    def ask(self, sid, ident, call=None, choices=None):
        self.received.emit({"jsonrpc": "2.0", "id": ident, "method": "session/request_permission",
                            "params": {"sessionId": sid, "options": CHOICES if choices is None else choices,
                                       "toolCall": call if call is not None else {
                                           "toolCallId": ident, "title": "파일 변경",
                                           "rawInput": {"file": "main.py", "value": "hello"}}}})

    def answers(self, ident):
        return [m["result"]["outcome"] for m in self.writes if m.get("id") == ident and "result" in m]


def make_client(root, parent=None):
    return AcpClient(root, parent, Wire)


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Protocol test"])

    def setUp(self):
        self.client = c = make_client("C:/test")
        self.wire = c.wire
        self.done, self.errors, self.permissions = [], [], []
        c.failed.connect(self.errors.append)
        c.permission.connect(lambda *p: self.permissions.append(p))
        c.start()
        self.addCleanup(c.deleteLater)
        self.addCleanup(c.shutdown)

    def prompt(self, sid):
        self.client.prompt(sid, [{"type": "text", "text": "hello"}], self.done.append, self.errors.append)

    def test_handshake_and_unadvertised_methods(self):
        self.assertEqual(self.wire.sent("initialize")[0]["params"]["clientCapabilities"], {})
        self.wire.reply("initialize", CAPS)
        self.assertTrue(self.client.connected)
        self.assertEqual(self.client.version, "1.6.1")
        self.assertTrue(all(self.client.can(k) for k in ("list", "load", "close", "fork")))
        self.assertFalse(self.client.can("delete"))
        for method in ("fs/read_text_file", "fs/write_text_file", "terminal/create", "new/method"):
            self.wire.received.emit({"id": 123, "method": method, "params": {}})
            self.assertEqual(self.wire.writes[-1]["error"]["code"], -32601)

    def test_invalid_handshake_does_not_connect(self):
        self.wire.reply("initialize", {"protocolVersion": 2})
        self.assertTrue(self.errors)
        self.assertFalse(self.client.connected)
        self.assertFalse(self.wire.is_running())

    def test_requests_are_matched_by_id_even_if_interleaved(self):
        self.wire.reply("initialize", CAPS)
        self.prompt("a")
        self.prompt("b")
        self.wire.reply("session/prompt", {"answer": "b"})
        self.wire.reply("session/prompt", {"answer": "b"})
        self.wire.reply("session/prompt", {"answer": "a"}, 0)
        self.assertEqual(self.done, [{"answer": "b"}, {"answer": "a"}])
        self.assertFalse(self.client._pending)
        self.assertFalse(self.client._turns)

    def test_permission_is_scoped_and_consumed_once(self):
        self.wire.reply("initialize", CAPS)
        self.prompt("project-A")
        self.prompt("project-B")
        self.wire.ask("project-A", "rpc-A")
        self.assertFalse(self.client.decide("project-B", "rpc-A", "allow_once"))
        self.assertEqual(self.wire.answers("rpc-A"), [])
        self.assertTrue(self.client.decide("project-A", "rpc-A", "allow_once"))
        self.assertFalse(self.client.decide("project-A", "rpc-A", "allow_once"))
        self.assertEqual(self.wire.answers("rpc-A"), [{"outcome": "selected", "optionId": "yes"}])
        self.wire.ask("project-A", "rpc-B")
        self.client.decide("project-A", "rpc-B", "allow_always")
        self.assertEqual(self.wire.answers("rpc-B"), [{"outcome": "cancelled"}])

    def test_no_prompt_or_no_safe_choices_rejects_immediately(self):
        self.wire.reply("initialize", CAPS)
        self.wire.ask("lost", "p")
        self.prompt("b")
        self.wire.ask("b", 51, choices=CHOICES[:1])
        self.assertEqual(self.permissions, [])
        self.assertEqual(self.wire.answers("p"), [{"outcome": "cancelled"}])
        self.assertEqual(self.wire.answers(51), [{"outcome": "cancelled"}])
        self.assertEqual(permission_choices({"options": ["bad", {"optionId": 3, "kind": "allow_once"}]}), {})

    def test_steering_keeps_permission_until_last_reply_and_cancel_is_local(self):
        self.wire.reply("initialize", CAPS)
        self.prompt("a")
        self.prompt("a")
        self.prompt("b")
        self.wire.ask("a", 902)
        self.wire.ask("b", 903)
        self.wire.reply("session/prompt", {}, 1)
        self.assertFalse(self.wire.answers(902))
        self.client.cancel("b")
        self.assertFalse(self.wire.answers(902))
        self.assertEqual(self.wire.answers(903), [{"outcome": "cancelled"}])
        self.assertEqual(self.wire.sent("session/cancel")[0]["params"]["sessionId"], "b")
        self.wire.reply("session/prompt", {}, 0)
        self.assertEqual(self.wire.answers(902), [{"outcome": "cancelled"}])

    def test_disconnect_clears_pending_timers_and_failed_send(self):
        self.wire.reply("initialize", CAPS)
        self.wire.blocked = True
        self.prompt("a")
        self.assertEqual(len(self.errors), 1)
        self.assertFalse(self.client._turns)
        self.wire.blocked = False
        self.prompt("b")
        self.wire.ask("b", 15)
        self.wire.failed.emit("disconnect")
        self.assertFalse(self.client._permissions)
        self.assertFalse(self.client._turns)
        self.assertFalse(self.client._pending)
        self.assertEqual(self.errors[-1], "disconnect")

    def test_timeout_and_redacted_error(self):
        self.wire.reply("initialize", CAPS)
        self.client.request("session/list", {}, self.done.append, self.errors.append, timeout=10)
        QTest.qWait(70)
        self.wire.reply("session/list", {"sessions": []})
        self.assertFalse(self.done)
        self.assertEqual(len(self.errors), 1)
        for code in (-32000, -32002, -32601, 123):
            self.assertNotIn("sensitive-text", error_text({"code": code, "message": "sensitive-text"}))

    def test_config_is_capability_driven(self):
        result = supported_options({"configOptions": CONFIG + [None, {"id": "unknown"}]})
        self.assertEqual(result["model"], ("neon", [("Gemini Neon", "neon"), ("Gemini Pro", "pro")]))
        self.assertEqual(len(result), 3)
        self.assertEqual(label_text("A\nB\u202eC"), "A B C")
