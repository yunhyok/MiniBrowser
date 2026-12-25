"""Codex app-server v2 over private stdio. Each project has its own connection."""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agy_client import RpcClient, label_text, object_list, same_folder
from agy_files import checked_path
from app_version import APP_VERSION
from codex_events import item_event, prompt_input, turn_event
from codex_transport import CodexTransport

READ = "codex-read"
WRITE = "codex-write"
LOGIN = "Codex 로그인이 필요합니다. PowerShell에서 codex login을 실행하고 다시 연결하세요."
INVALID = "Codex 응답을 확인할 수 없습니다. CLI를 업데이트한 뒤 프로젝트를 다시 연결하세요."


@dataclass
class Turn:
    done: Callable
    fail: Callable
    accepted: Callable | None = None
    ident: str = ""
    cancelled: bool = False
    streamed: set = field(default_factory=set)
    patches: dict = field(default_factory=dict)


def codex_error(error):
    # Raw protocol errors can contain credentials, URLs or user input.
    message = label_text(error.get("message"), 1200).lower()
    if any(k in message for k in ("login", "authentication", "unauthorized", "401")):
        return LOGIN
    if any(k in message for k in ("quota", "usage limit", "rate limit", "429")):
        return "Codex 사용 한도에 도달했습니다. 모델이나 계정의 사용량을 확인하세요."
    if "sandbox" in message or "permission" in message:
        return "Codex가 요청한 권한을 적용하지 못했습니다. CLI의 Windows 샌드박스 설정과 폴더 권한을 확인하세요."
    if "model" in message or "reasoning" in message:
        return "현재 계정에서 사용할 수 있는 모델과 사고 수준을 확인하세요."
    if "thread" in message or "rollout" in message:
        return "Codex 대화를 열지 못했습니다. 기록을 새로 고치거나 새 대화를 시작하세요."
    code = error.get("code")
    return INVALID if type(code) is not int else f"Codex 요청을 처리하지 못했습니다. 연결 상태를 확인하세요. ({code})"


def idle_thread(thread, root):
    return (isinstance(thread, dict) and isinstance(thread.get("id"), str) and bool(thread["id"])
            and same_folder(thread.get("cwd"), root) and isinstance(thread.get("status"), dict)
            and thread["status"].get("type") in ("notLoaded", "idle"))


def reviewable(root, changes):
    """Only offer one-time approval for complete patches inside the current folder."""
    if not changes or changes != object_list(changes):
        return False
    base = Path(root)
    for change in changes:
        kind = change.get("kind")
        if (not isinstance(kind, dict) or kind.get("type") not in ("add", "delete", "update")
                or not isinstance(change.get("diff"), str) or "\x00" in change["diff"]):
            return False
        if kind["type"] == "update" and not kind.get("move_path") and not change["diff"].strip():
            return False
        paths = [change.get("path")]
        if kind.get("move_path") is not None:
            if kind["type"] != "update":
                return False
            paths.append(kind["move_path"])
        for index, name in enumerate(paths):
            if not isinstance(name, str) or not name or any(ord(c) < 32 for c in name):
                return False
            path = Path(name)
            if not path.is_absolute():
                if path.anchor:
                    return False
                path = base / path
            try:
                new = kind["type"] == "add" or index == 1
                info = checked_path(base, path, allow_missing=new)
                if info is not None and (new or info.st_nlink != 1):
                    return False
            except (ValueError, OSError):
                return False
    return True


def patch_summary(root, changes, reason):
    parts = []
    labels = {"add": "새 파일", "update": "수정", "delete": "삭제"}
    for change in changes:
        kind = change["kind"]
        name = (Path(root) / change["path"]).relative_to(root)
        text = f"{labels[kind['type']]}   {name}"
        if kind.get("move_path"):
            target = (Path(root) / kind["move_path"]).relative_to(root)
            text += f"   →   {target}"
        parts.append(text + "\n" + change["diff"])
    if reason:
        parts.append(f"요청 사유   {reason}")
    return "\n\n".join(parts)


def folder_policy(root, write):
    if not write:
        return {"type": "readOnly", "networkAccess": False}
    return {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [root],
            "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}


class CodexClient(RpcClient):
    provider = "Codex"
    glyph = "codex"
    cli = "Codex"
    jsonrpc = False
    error_text = staticmethod(codex_error)

    def __init__(self, root, parent=None, transport_type=CodexTransport):
        super().__init__(root, parent, transport_type)
        self.models = {}
        self.settings = {}
        self.caps = {"promptCapabilities": {"image": True, "embeddedContext": True}}

    def _init(self):
        self.request("initialize", {"clientInfo": {"name": "minibrowser", "title": "MiniBrowser", "version": APP_VERSION}},
                     self._initialized, self._fail)

    def _initialized(self, result):
        if not self.wire.send({"method": "initialized", "params": {}}):
            self._fail(INVALID)
            return
        self.request("account/read", {"refreshToken": False}, self._account, self._fail)

    def _account(self, data):
        account = data.get("account")
        if not isinstance(account, dict):
            self._fail(LOGIN)
            return
        self.version = "· ChatGPT" if account.get("type") in ("chatgpt", "chatgptAuthTokens") else "· API"
        self.request("model/list", {"limit": 100, "includeHidden": False}, self._models, self._fail)

    def _models(self, result):
        self.models.clear()
        for model in object_list(result.get("data")):
            key = model.get("model")
            if isinstance(key, str) and key and not model.get("hidden"):
                self.models[key] = model
        if not self.models:
            self._fail("사용 가능한 모델이 없습니다. Codex 계정과 CLI 버전을 확인하세요.")
            return
        self.connected = True
        self.starting = False
        self.ready.emit()

    def can(self, name):
        return name in ("list", "load", "fork", "close")

    def _options(self, settings):
        key = settings["model"]
        model = self.models[key]
        levels = [opt["reasoningEffort"] for opt in object_list(model.get("supportedReasoningEfforts"))
                  if isinstance(opt.get("reasoningEffort"), str) and opt["reasoningEffort"]]
        if settings.get("thought_level") not in levels:
            default = model.get("defaultReasoningEffort")
            settings["thought_level"] = default if default in levels else next(iter(levels), "")
        choices = {"model": list(self.models), "thought_level": levels, "mode": [READ, WRITE]}
        return [{"id": k, "currentValue": settings[k],
                 "options": [{"name": name, "value": name} for name in values]}
                for k, values in choices.items() if values]

    def configure(self, sid, key, value, done, fail):
        settings = self.settings.get(sid)
        if not settings or sid in self._turns or not any(
            opt["id"] == key and any(v["value"] == value for v in opt["options"]) for opt in self._options(settings)
        ):
            fail("이 대화에 적용할 수 없는 설정입니다.")
            return False
        settings[key] = value
        done({"configOptions": self._options(settings)})
        return True

    def _threads(self, filters, done, fail):
        params = {"cwd": self.root, "archived": False, "currentAccountOnly": True, "limit": 50, **filters}
        return self.request("thread/list", params, done, fail)

    def list_sessions(self, cursor, done, fail):
        def loaded(data):
            sessions = []
            for thread in object_list(data.get("data")):
                if not idle_thread(thread, self.root):
                    continue
                ts = thread.get("updatedAt")
                date = datetime.fromtimestamp(ts).date().isoformat() if type(ts) is int and 0 < ts < 10**10 else ""
                title = label_text(thread.get("name")) or label_text(thread.get("preview"))
                if title:
                    sessions.append({"sessionId": thread["id"], "cwd": self.root, "title": title, "updatedAt": date})
            done({"sessions": sessions, "nextCursor": data.get("nextCursor")})
        return self._threads({"cursor": cursor} if cursor else {}, loaded, fail)

    def open_session(self, done, fail, sid="", fork=False):
        params = {"cwd": self.root, "sandbox": "read-only", "approvalPolicy": "never", "approvalsReviewer": "user"}

        def opened(data):
            thread, sandbox = data.get("thread"), data.get("sandbox")
            if (not idle_thread(thread, self.root) or not same_folder(data.get("cwd"), self.root)
                    or not isinstance(sandbox, dict) or sandbox.get("type") != "readOnly"
                    or sandbox.get("networkAccess") or data.get("approvalPolicy") != "never"
                    or data.get("approvalsReviewer") != "user"):
                fail("Codex의 읽기 전용 권한이나 프로젝트 위치를 확인하지 못해 대화를 중단했습니다.")
                return
            actual = thread["id"]
            if (sid and (actual == sid) == fork) or actual in self.settings:
                fail(INVALID)
                return
            model = data.get("model")
            if not isinstance(model, str) or model not in self.models:
                model = next((k for k, m in self.models.items() if m.get("isDefault")), next(iter(self.models)))
            settings = {"mode": READ, "model": model, "thought_level": data.get("reasoningEffort")}

            def finish(result):
                history = []
                for turn in reversed(object_list(result.get("data"))):
                    for item in object_list(turn.get("items")):
                        if event := item_event(item, replay=True):
                            history.append(event)
                self.settings[actual] = settings
                done({"sessionId": actual, "configOptions": self._options(settings), "history": history})

            if sid:
                self.request("thread/turns/list", {"threadId": actual, "itemsView": "full", "limit": 40,
                                                   "sortDirection": "desc"}, finish, fail)
            else:
                finish({})

        def resume(result):
            if not any(t.get("id") == sid and idle_thread(t, self.root) for t in object_list(result.get("data"))):
                fail("현재 계정과 폴더에 있는 대기 중인 대화만 열 수 있습니다.")
                return
            self.request("thread/fork" if fork else "thread/resume", {**params, "threadId": sid, "excludeTurns": True},
                         opened, fail, timeout=90000)

        if sid:
            return self._threads({"includedThreadIds": [sid]}, resume, fail)
        return self.request("thread/start", params, opened, fail, timeout=90000)

    def prompt(self, sid, blocks, done, fail, accepted=None):
        settings = self.settings.get(sid)
        if not settings:
            fail("프로젝트를 다시 연결하세요.")
            return False
        model = settings["model"]
        modalities = self.models[model].get("inputModalities")
        try:
            inputs = prompt_input(blocks, isinstance(modalities, list) and "image" in modalities)
        except ValueError as exc:
            fail(str(exc))
            return False
        params = {"threadId": sid, "input": inputs}
        active = self._turns.get(sid)
        if active:
            if active.cancelled or not active.ident:
                fail("작업 시작을 확인한 후 다시 보내세요.")
                return False
            def steered(data):
                if accepted:
                    accepted()
                done(data)

            return self.request("turn/steer", {**params, "expectedTurnId": active.ident}, steered, fail)

        turn = self._turns[sid] = Turn(done, fail, accepted)
        write = settings["mode"] == WRITE
        params.update(model=model, cwd=self.root, approvalPolicy="on-request" if write else "never",
                      approvalsReviewer="user", sandboxPolicy=folder_policy(self.root, write))
        if settings["thought_level"]:
            params["effort"] = settings["thought_level"]

        def started(data):
            if self._turns.get(sid) is turn:
                self._started(sid, turn, data.get("turn"))

        def failed(reason):
            # A turn/started event can precede the reply. Keep that turn cancellable.
            if self._turns.get(sid) is turn and not turn.ident:
                self.dismiss_all(sid)
                del self._turns[sid]
                fail(reason)
        return self.request("turn/start", params, started, failed)

    def _started(self, sid, turn, data):
        ident = data.get("id") if isinstance(data, dict) else None
        if not isinstance(ident, str) or not ident:
            self._fail(INVALID)
        elif not turn.ident:
            turn.ident = ident
            if turn.accepted:
                turn.accepted()
                turn.accepted = None
            if turn.cancelled:
                self._interrupt(sid, turn)

    def _event(self, method, ident, params):
        sid = params.get("threadId")
        turn = self._turns.get(sid) if isinstance(sid, str) else None
        if ident is not None:
            self._approval(sid, turn, method, ident, params)
            return
        if not turn:
            return
        if method == "serverRequest/resolved":
            request_id = params.get("requestId")
            if type(request_id) in (int, str) and self._permissions.get(request_id, (None,))[0] == sid:
                del self._permissions[request_id]
                self.updated.emit(sid, {"sessionUpdate": "permission_resolved", "requestId": request_id})
            return
        if method == "turn/started":
            self._started(sid, turn, params.get("turn"))
            return
        if method == "turn/completed":
            data = params.get("turn")
            if not isinstance(data, dict) or not turn.ident or data.get("id") != turn.ident:
                return
            self.dismiss_all(sid)
            del self._turns[sid]
            if data.get("status") == "completed":
                turn.done({"stopReason": "end_turn"})
            elif data.get("status") == "interrupted":
                turn.done({"stopReason": "cancelled"})
            else:
                turn.fail(codex_error(data["error"]) if isinstance(data.get("error"), dict) else INVALID)
            return
        if not turn.ident or params.get("turnId") != turn.ident:
            return
        event = turn_event(method, params, turn.streamed)
        if event:
            if "codexChanges" in event:
                item = event["toolCallId"]
                # A patch update carries the changes itself; item events carry them in the item.
                changes = (params if method == "item/fileChange/patchUpdated" else params["item"]).get("changes")
                if method == "item/completed" or changes != turn.patches.get(item):
                    for request, owner in list(self._permissions.items()):
                        if owner == (sid, item):
                            self.decide(sid, request, None)
                            self.updated.emit(sid, {"sessionUpdate": "permission_resolved", "requestId": request})
                    turn.patches.pop(item, None)
                if method != "item/completed":
                    turn.patches[item] = changes
            self.updated.emit(sid, event)

    def _approval(self, sid, turn, method, ident, data):
        if method == "item/permissions/requestApproval":
            self.wire.send({"id": ident, "result": {"permissions": {}, "scope": "turn"}})
            return
        if method not in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            self.wire.send({"id": ident, "error": {"code": -32601, "message": "Unsupported client method"}})
            return
        # Only answer a live request for the reviewed item. Never grant lasting rules.
        item, command = data.get("itemId"), data.get("command")
        call = None
        if (turn and turn.ident and not turn.cancelled and turn.ident == data.get("turnId")
                and self.settings[sid]["mode"] == WRITE and ident not in self._permissions
                and isinstance(item, str) and item and not data.get("networkApprovalContext")
                and not data.get("additionalPermissions") and not data.get("grantRoot")):
            if method == "item/fileChange/requestApproval":
                changes = turn.patches.get(item)
                if reviewable(self.root, changes):
                    call = {"toolCallId": item, "title": "프로젝트 파일 변경", "codexChanges": changes,
                            "rawInput": patch_summary(self.root, changes, data.get("reason"))}
            elif (isinstance(command, str) and command.strip() and data.get("kind", "command") == "command"
                  and same_folder(data.get("cwd"), self.root)):
                call = {"toolCallId": item, "title": "샌드박스 밖에서 실행될 수 있는 명령입니다",
                        "rawInput": {"명령": command, "작업 폴더": self.root, "이유": data.get("reason")}}
        if not call:
            self.wire.send({"id": ident, "result": {"decision": "decline"}})
            return
        options = {"allow_once": "accept", "reject_once": "decline"}
        self._permissions[ident] = (sid, item)
        self.permission.emit(sid, ident, {
            "options": [{"kind": k, "optionId": v} for k, v in options.items()],
            "toolCall": call,
        })

    def decide(self, sid, ident, kind):
        saved = self._permissions.get(ident)
        if not saved or saved[0] != sid:
            return False
        del self._permissions[ident]
        turn = self._turns.get(sid)
        allowed = bool(turn and not turn.cancelled and kind == "allow_once" and self.same_project())
        if turn and saved[1] in turn.patches:
            allowed = allowed and reviewable(self.root, turn.patches[saved[1]])
        sent = self.wire.send({"id": ident, "result": {"decision": "accept" if allowed else "decline"}})
        return sent and (allowed or kind != "allow_once")

    def _interrupt(self, sid, turn):
        return self.request("turn/interrupt", {"threadId": sid, "turnId": turn.ident},
                            lambda _: None, lambda _: None, timeout=10000)

    def cancel(self, sid):
        self.dismiss_all(sid)
        turn = self._turns.get(sid)
        if not turn or turn.cancelled:
            return False
        turn.cancelled = True
        return not turn.ident or self._interrupt(sid, turn)

    def close_session(self, sid):
        self.dismiss_all(sid)
        self.settings.pop(sid, None)
        if self.connected:
            self.request("thread/unsubscribe", {"threadId": sid}, lambda _: None, lambda _: None, timeout=6000)

    def _stopped(self):
        self.settings.clear()
        super()._stopped()
