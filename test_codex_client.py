"""App-server transcripts with no real account, network, model or CLI process."""
import tempfile
import unittest
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from codex_client import READ, WRITE, CodexClient, codex_error, reviewable
from codex_events import prompt_input
from test_agy_client import Wire, slot_errors

MODELS = [
    {"model": "visible", "isDefault": True, "defaultReasoningEffort": "low", "inputModalities": ["text", "image"],
     "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "high"}]},
    {"model": "text-only", "defaultReasoningEffort": "medium", "inputModalities": ["text"],
     "supportedReasoningEfforts": [{"reasoningEffort": "medium"}]},
    {"model": "hidden", "hidden": True},
]
TEXT = [{"type": "text", "text": "작업 시작"}]
PATCH = {"path": "설명.txt", "kind": {"type": "add"}, "diff": "내용\n"}
APPROVE = "item/commandExecution/requestApproval"
FILE = "item/fileChange/requestApproval"


class LocalCodex(CodexClient):
    def __init__(self, root, parent=None):
        super().__init__(root, parent, Wire)


def login(wire):
    wire.reply("initialize", {"userAgent": "Codex"})
    wire.reply("account/read", {"account": {"type": "chatgpt", "email": "private@example.invalid"}})
    wire.reply("model/list", {"data": MODELS})


def opened(root, sid="first"):
    return {"cwd": root, "sandbox": {"type": "readOnly", "networkAccess": False},
            "approvalPolicy": "never", "approvalsReviewer": "user", "model": "visible", "reasoningEffort": "high",
            "thread": {"id": sid, "cwd": root, "status": {"type": "idle"}, "preview": "시험"}}


class CodexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["Codex tests"])

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = str(Path(tmp) / "작업")
        Path(self.root).mkdir()
        self.client = c = LocalCodex(self.root)
        self.addCleanup(c.shutdown)
        self.wire = c.wire
        self.events, self.approvals, self.errors, self.done = [], [], [], []
        c.updated.connect(lambda sid, data: self.events.append((sid, data)))
        c.permission.connect(lambda *args: self.approvals.append(args))
        c.failed.connect(self.errors.append)
        c.start()

    def open(self, write=False):
        login(self.wire)
        self.client.open_session(self.done.append, self.errors.append)
        self.wire.reply("thread/start", opened(self.root))
        self.assertFalse(self.errors)
        if write:
            self.client.configure("first", "mode", WRITE, self.done.append, self.errors.append)
        self.done.clear()

    def start(self, write=False):
        self.open(write)
        self.assertTrue(self.client.prompt("first", TEXT, self.done.append, self.errors.append))
        self.wire.reply("turn/start", {"turn": {"id": "t"}})

    def event(self, method, ident=None, **params):
        msg = {"method": method, "params": {"threadId": "first", "turnId": "t", "itemId": "item", **params}}
        if ident is not None:
            msg["id"] = ident
        self.wire.received.emit(msg)

    def decisions(self, ident):
        return [w["result"] for w in self.wire.writes if w.get("id") == ident and "result" in w]

    def test_handshake_read_only_and_per_turn_enforcement(self):
        self.start()
        self.assertEqual(len(self.wire.sent("initialized")), 1)
        self.assertEqual(self.wire.sent("account/read")[0]["params"], {"refreshToken": False})
        self.assertNotIn("private", self.client.version)
        self.assertEqual(list(self.client.models), ["visible", "text-only"])
        start = self.wire.sent("thread/start")[0]["params"]
        self.assertEqual(start["sandbox"], "read-only")
        turn = self.wire.sent("turn/start")[0]["params"]
        self.assertEqual(turn["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})
        self.assertEqual(turn["approvalPolicy"], "never")
        self.assertEqual(turn["approvalsReviewer"], "user")
        self.assertEqual(turn["effort"], "high")
        self.event(APPROVE, 701, cwd=self.root, command="echo hi")
        self.event(FILE, 702)
        self.assertFalse(self.approvals)
        self.assertEqual(self.decisions(701), [{"decision": "decline"}])
        self.assertEqual(self.decisions(702), [{"decision": "decline"}])

    def test_no_login_or_model_fails_closed_without_leaking_error(self):
        self.wire.reply("initialize", {})
        self.wire.reply("account/read", {"account": None})
        self.assertIn("codex login", self.errors.pop())
        self.assertFalse(self.client.connected)
        self.assertFalse(self.wire.sent("thread/start"))
        self.assertNotIn("private", codex_error({"message": "error private", "code": -1}))
        self.client.start()
        self.wire.reply("initialize", {})
        self.wire.reply("account/read", {"account": {"type": "apiKey"}})
        self.wire.reply("model/list", {"data": []})
        self.assertFalse(self.client.connected)
        self.assertIn("모델", self.errors.pop())

    def test_reject_unexpected_sandbox_workspace_and_automated_reviewer(self):
        login(self.wire)
        for override in ({"cwd": str(Path(self.root).parent)}, {"sandbox": {"type": "dangerFullAccess"}},
                         {"sandbox": {"type": "readOnly", "networkAccess": True}},
                         {"approvalsReviewer": "auto_review"}, {"approvalPolicy": "on-request"}):
            self.client.open_session(self.done.append, self.errors.append)
            self.wire.reply("thread/start", {**opened(self.root), **override})
            self.assertTrue(self.errors.pop())
            self.assertFalse(self.done)
            self.assertFalse(self.client.settings)

    def test_model_options_image_text_and_reject_binary(self):
        self.open()
        c = self.client
        c.configure("first", "model", "hidden", self.done.append, self.errors.append)
        self.assertTrue(self.errors.pop())
        c.configure("first", "model", "text-only", self.done.append, self.errors.append)
        self.assertEqual(c.settings["first"]["thought_level"], "medium")
        picture = {"type": "image", "mimeType": "image/png", "data": "QQ=="}
        self.assertFalse(c.prompt("first", [picture], self.done.append, self.errors.append))
        self.assertIn("이미지", self.errors.pop())
        text = {"type": "resource", "resource": {"uri": "file:///C:/users/private/%ED%95%9C.txt", "text": "내용"}}
        payload = prompt_input([text, picture], True)
        self.assertIn("한.txt", payload[0]["text"])
        self.assertNotIn("private", payload[0]["text"])
        self.assertEqual(payload[1]["url"], "data:image/png;base64,QQ==")
        with self.assertRaises(ValueError):
            prompt_input([{"type": "resource", "resource": {"blob": "binary"}}], True)
        self.assertFalse(self.wire.sent("turn/start"))

    def test_malformed_model_and_patch_fields_are_ignored(self):
        errors = self.enterContext(slot_errors())
        self.wire.reply("initialize", {"userAgent": "Codex"})
        self.wire.reply("account/read", {"account": {"type": "chatgpt"}})
        self.wire.reply("model/list", {"data": [{**MODELS[0], "inputModalities": True}]})
        self.client.open_session(self.done.append, self.errors.append)
        self.wire.reply("thread/start", opened(self.root))
        self.client.configure("first", "mode", WRITE, self.done.append, self.errors.append)
        picture = {"type": "image", "mimeType": "image/png", "data": "QQ=="}
        self.assertFalse(self.client.prompt("first", [picture], self.done.append, self.errors.append))
        self.assertIn("이미지", self.errors.pop())
        self.assertTrue(self.client.prompt("first", TEXT, self.done.append, self.errors.append))
        self.wire.reply("turn/start", {"turn": {"id": "t"}})
        # A stray field never replaces the patch that the screen shows and the approval covers.
        for stray in (True, 7, "x", ["x"], {"changes": []}):
            self.event("item/fileChange/patchUpdated", changes=[PATCH], item=stray)
            self.assertEqual(self.events[-1][1]["codexChanges"], [PATCH])
        self.event(FILE, "approve")
        self.assertEqual(self.approvals[-1][-1]["toolCall"]["codexChanges"], [PATCH])
        self.assertEqual(errors, [])
        self.assertFalse(self.errors)

    def test_stream_and_turn_ids_keep_separate_requests_separate(self):
        self.start()
        self.event("item/agentMessage/delta", threadId="another", delta="wrong")
        self.event("item/agentMessage/delta", turnId="old", delta="wrong")
        self.event("item/agentMessage/delta", delta="한")
        self.event("item/agentMessage/delta", delta="글")
        self.event("item/completed", item={"type": "agentMessage", "id": "item", "text": "한글"})
        self.event("item/completed", item={"type": "agentMessage", "id": "next", "text": "!"})
        self.event("item/completed", item={"type": "reasoning", "id": "ignore", "text": "private"})
        self.assertEqual("".join(event["content"]["text"] for _, event in self.events), "한글!")
        self.event("turn/plan/updated", plan=[{"step": "첫 단계", "status": "inProgress"}])
        self.assertEqual(self.events[-1][1]["entries"][0]["status"], "in_progress")
        self.event("thread/tokenUsage/updated", tokenUsage={"last": {"totalTokens": 43}, "modelContextWindow": 100})
        self.assertEqual(self.events[-1][1]["used"], 43)
        self.event("turn/completed", turn={"id": "old", "status": "completed"})
        self.assertFalse(self.done)
        self.client.prompt("first", TEXT, self.done.append, self.errors.append)
        self.assertEqual(self.wire.sent("turn/steer")[0]["params"]["expectedTurnId"], "t")
        self.wire.reply("turn/steer", {"turnId": "t"})
        self.event("turn/completed", turn={"id": "t", "status": "completed"})
        self.assertEqual(self.done, [{"turnId": "t"}, {"stopReason": "end_turn"}])

    def test_workspace_command_decisions_are_single_use_and_bound_to_turn(self):
        self.start(True)
        params = self.wire.sent("turn/start")[0]["params"]
        self.assertEqual(params["approvalPolicy"], "on-request")
        self.assertEqual(params["sandboxPolicy"], {"type": "workspaceWrite", "networkAccess": False,
                         "writableRoots": [self.root], "excludeTmpdirEnvVar": True, "excludeSlashTmp": True})
        for index, extra in enumerate([{"turnId": "old"}, {"threadId": "unknown"}, {"kind": "writeStdin"},
                                       {"networkApprovalContext": {"host": "remote"}}, {"cwd": "elsewhere"},
                                       {"command": ""}, {"grantRoot": self.root}]):
            self.event(APPROVE, 800 + index, **{"cwd": self.root, "command": "echo test", **extra})
            self.assertEqual(self.decisions(800 + index), [{"decision": "decline"}])
        self.assertFalse(self.approvals)
        self.event(APPROVE, 850, command="echo test", cwd=self.root, proposedExecpolicyAmendment=["echo"])
        self.assertEqual(len(self.approvals), 1)
        self.assertFalse(self.client.decide("wrong", 850, "allow_once"))
        self.assertFalse(self.decisions(850))
        self.assertTrue(self.client.decide("first", 850, "allow_once"))
        self.assertFalse(self.client.decide("first", 850, "allow_once"))
        self.assertEqual(self.decisions(850), [{"decision": "accept"}])
        self.event("item/permissions/requestApproval", 851, permissions={"network": {"enabled": True}})
        self.assertEqual(self.decisions(851), [{"permissions": {}, "scope": "turn"}])
        self.event("account/chatgptAuthTokens/refresh", 852)
        self.assertEqual(self.wire.writes[-1]["error"]["code"], -32601)

    def test_patch_must_be_visible_stable_and_inside_project(self):
        self.start(True)
        self.assertTrue(reviewable(self.root, [{**PATCH, "path": "src/new/main.py"}]))
        self.assertFalse((Path(self.root) / "src").exists())
        self.assertFalse(reviewable(self.root, [{**PATCH, "path": "src/../outside"}]))
        for changes in ([], [None], [PATCH, 7], [{**PATCH, "path": "../x"}], [{**PATCH, "diff": None}],
                        [{**PATCH, "kind": {"type": "update", "move_path": "../x"}}]):
            self.assertFalse(reviewable(self.root, changes))
        self.event(FILE, "unknown")
        self.assertEqual(self.decisions("unknown"), [{"decision": "decline"}])
        self.event("item/started", item={"id": "item", "type": "fileChange", "changes": [PATCH]})
        self.event(FILE, "root", grantRoot=self.root)
        self.assertEqual(self.decisions("root"), [{"decision": "decline"}])
        self.event(FILE, "approve")
        call = self.approvals[-1][-1]["toolCall"]
        self.assertEqual(call["codexChanges"], [PATCH])
        self.assertIn("설명.txt\n내용", call["rawInput"])
        self.event("item/fileChange/patchUpdated", changes=[{**PATCH, "diff": "다른 내용"}])
        self.assertFalse(self.client.decide("first", "approve", "allow_once"))
        self.assertEqual(self.decisions("approve"), [{"decision": "decline"}])
        self.event(FILE, "new")
        self.assertTrue(self.client.decide("first", "new", "allow_once"))
        self.assertEqual(self.decisions("new"), [{"decision": "accept"}])
        self.assertFalse((Path(self.root) / "설명.txt").exists())

    def test_cannot_overwrite_a_file_that_appeared_while_reviewing(self):
        self.start(True)
        self.event("item/started", item={"id": "item", "type": "fileChange", "changes": [PATCH]})
        self.event(FILE, "add")
        self.assertEqual(len(self.approvals), 1)
        path = Path(self.root) / PATCH["path"]
        path.write_bytes(b"original")
        self.assertFalse(reviewable(self.root, [{**PATCH, "kind": {"type": "update"}, "diff": ""}]))
        self.assertFalse(self.client.decide("first", "add", "allow_once"))
        self.assertEqual(self.decisions("add"), [{"decision": "decline"}])
        self.assertFalse(reviewable(self.root, [PATCH]))
        (path.parent / "existing").touch()
        self.assertFalse(reviewable(self.root, [{**PATCH, "kind": {"type": "update", "move_path": "existing"}}]))
        self.assertEqual(path.read_bytes(), b"original")

    def test_started_notification_keeps_turn_cancellable_after_reply_timeout(self):
        self.open()
        self.client.prompt("first", TEXT, self.done.append, self.errors.append)
        self.event("turn/started", turn={"id": "t"})
        self.client._timeout(self.wire.sent("turn/start")[-1]["id"])
        self.assertFalse(self.errors)
        self.client.shutdown()
        self.assertEqual(self.wire.sent("turn/interrupt")[-1]["params"], {"threadId": "first", "turnId": "t"})

    def test_cancel_before_start_then_server_resolution_and_cleanup(self):
        self.open(True)
        self.client.prompt("first", TEXT, self.done.append, self.errors.append)
        self.client.cancel("first")
        self.assertFalse(self.wire.sent("turn/interrupt"))
        self.event("turn/started", turn={"id": "t"})
        self.wire.reply("turn/start", {"turn": {"id": "t"}})
        self.assertEqual(len(self.wire.sent("turn/interrupt")), 1)
        self.event("turn/completed", turn={"id": "t", "status": "interrupted"})
        self.assertEqual(self.done, [{"stopReason": "cancelled"}])
        self.client.prompt("first", TEXT, self.done.append, self.errors.append)
        self.wire.reply("turn/start", {"turn": {"id": "t2"}})
        self.event(APPROVE, 901, turnId="t2", command="echo ok", cwd=self.root)
        self.event("serverRequest/resolved", requestId=901)
        self.assertFalse(self.client.decide("first", 901, "allow_once"))
        self.event(APPROVE, 902, turnId="t2", command="echo ok", cwd=self.root)
        self.client.shutdown()
        self.assertEqual(self.decisions(902), [{"decision": "decline"}])
        self.assertFalse(self.client.settings)
        self.assertEqual(len(self.wire.sent("turn/interrupt")), 2)

    def test_history_filters_cwd_account_and_active_turns_before_resume(self):
        self.open()
        self.client.list_sessions("next", self.done.append, self.errors.append)
        filters = self.wire.sent("thread/list")[0]["params"]
        self.assertTrue(filters["currentAccountOnly"])
        self.assertEqual(filters["cwd"], self.root)
        t = opened(self.root, "old")["thread"]
        self.wire.reply("thread/list", {"data": [t, {**t, "id": "other", "cwd": "elsewhere"},
                                                 {**t, "id": "busy", "status": {"type": "active"}}]})
        self.assertEqual([entry["sessionId"] for entry in self.done.pop()["sessions"]], ["old"])
        self.client.open_session(self.done.append, self.errors.append, "old")
        self.wire.reply("thread/list", {"data": [{**t, "cwd": "elsewhere"}]})
        self.assertFalse(self.wire.sent("thread/resume"))
        self.assertTrue(self.errors.pop())
        self.client.open_session(self.done.append, self.errors.append, "old")
        self.wire.reply("thread/list", {"data": [t]})
        self.assertEqual(self.wire.sent("thread/resume")[0]["params"]["sandbox"], "read-only")
        self.wire.reply("thread/resume", opened(self.root, "old"))
        self.wire.reply("thread/turns/list", {"data": [
            {"items": [{"id": "new", "type": "agentMessage", "text": "답변"}]},
            {"items": [{"id": "before", "type": "userMessage", "content": TEXT}]}]})
        self.assertEqual([e["content"]["text"] for e in self.done[-1]["history"]], ["작업 시작", "답변"])
        self.assertEqual(self.client.settings["old"]["mode"], READ)
        self.client.close_session("old")
        self.assertEqual(self.wire.sent("thread/unsubscribe")[-1]["params"], {"threadId": "old"})
        self.assertNotIn("old", self.client.settings)
        self.assertFalse(self.wire.sent("thread/archive"))
