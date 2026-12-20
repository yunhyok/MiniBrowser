"""Translate public Codex v2 messages to the native transcript and composer."""
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from agy_client import label_text, object_list


def prompt_input(blocks, images):
    result = []
    for block in blocks:
        kind = block.get("type")
        if kind == "text" and isinstance(block.get("text"), str):
            result.append({"type": "text", "text": block["text"]})
        elif kind == "image" and block.get("mimeType") in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            if not images:
                raise ValueError("선택한 모델이 이미지를 지원하지 않습니다. 다른 모델을 선택하세요.")
            result.append({"type": "image", "url": f"data:{block['mimeType']};base64,{block['data']}"})
        elif kind == "resource" and isinstance(block.get("resource", {}).get("text"), str):
            # Use the selected snapshot, never let a later path lookup change the attachment.
            resource = block["resource"]
            name = PurePosixPath(unquote(urlsplit(resource["uri"]).path)).name
            result.append({"type": "text", "text": f"\n[첨부 파일 · {label_text(name, 260)}]\n{resource['text']}"})
        else:
            raise ValueError("Codex에는 텍스트 파일과 이미지만 첨부할 수 있습니다.")
    return result


def message(ident, text, role="agent"):
    return {"sessionUpdate": role + "_message_chunk", "messageId": ident,
            "content": {"type": "text", "text": text}}


def item_event(item, *, replay=False):
    kind, ident = item.get("type"), item.get("id")
    if not isinstance(ident, str) or not ident:
        return
    if kind == "userMessage" and replay:
        parts = [c["text"] if c.get("type") == "text" and isinstance(c.get("text"), str) else "[첨부 파일]"
                 for c in object_list(item.get("content"))]
        return message(ident, "\n".join(parts), "user")
    if kind in ("agentMessage", "plan") and isinstance(item.get("text"), str) and item["text"]:
        return message(ident, item["text"])
    status = item.get("status")
    event = {"sessionUpdate": "tool_call_update", "toolCallId": ident,
             "status": "in_progress" if status == "inProgress" else "failed" if status in ("failed", "declined")
             else "cancelled" if status == "cancelled" else "completed"}
    if kind == "commandExecution":
        command = label_text(item.get("command"), 400)
        event.update(title=command or "명령 실행", rawInput={"command": item.get("command"), "cwd": item.get("cwd")},
                     rawOutput=item.get("aggregatedOutput"))
    elif kind == "fileChange":
        changes = object_list(item.get("changes"))
        paths = [label_text(c.get("path"), 512) for c in changes]
        title = f"파일 변경  ·  {len(paths)}개"
        if len(paths) == 1:
            title = "파일 변경  ·  " + paths[0].replace("\\", "/").rsplit("/", 1)[-1]
        event.update(title=title, codexChanges=changes, rawInput="\n".join(paths))
    elif kind == "mcpToolCall":
        event.update(title=f"{label_text(item.get('server'))}  ·  {label_text(item.get('tool'))}")
    elif kind == "webSearch":
        event.update(title="웹 검색  ·  " + label_text(item.get("query")))
    else:
        return
    return event


def turn_event(method, data, streamed):
    ident = data.get("itemId")
    if method == "item/agentMessage/delta" and isinstance(ident, str):
        delta = data.get("delta")
        if isinstance(delta, str) and delta:
            streamed.add(ident)
            return message(ident, delta)
    elif method in ("item/started", "item/completed") and isinstance(data.get("item"), dict):
        item = data["item"]
        if item.get("type") in ("agentMessage", "plan") and (
            method != "item/completed" or not isinstance(item.get("id"), str) or item["id"] in streamed
        ):
            return
        result = item_event(item)
        if result and method == "item/started":
            result["status"] = "in_progress"
        return result
    elif method == "item/fileChange/patchUpdated":
        return item_event({"id": ident, "type": "fileChange", "status": "inProgress", "changes": data.get("changes")})
    elif method == "turn/plan/updated":
        entries = [{"content": part["step"], "status": "in_progress" if part.get("status") == "inProgress"
                    else "completed" if part.get("status") == "completed" else "pending"}
                   for part in object_list(data.get("plan")) if isinstance(part.get("step"), str)]
        return {"sessionUpdate": "plan", "entries": entries}
    elif method == "thread/tokenUsage/updated" and isinstance(data.get("tokenUsage"), dict):
        usage = data["tokenUsage"]
        if isinstance(usage.get("last"), dict):
            return {"sessionUpdate": "usage_update", "used": usage["last"].get("totalTokens"),
                    "size": usage.get("modelContextWindow")}
