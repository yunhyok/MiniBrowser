"""Antigravity's open workspaces. Only the CLI keeps the conversation transcript."""
import ctypes
import json
import os
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile

from agy_client import label_text

MAX_STATE = 16 * 1024 * 1024


@dataclass(eq=False)
class SavedChat:
    sid: str
    title: str
    draft: str = ""


def _protect(data, *, decrypt=False):
    # Windows DPAPI, scoped to the current user. Never substitute plaintext on failure.
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.addressof(source))
    out = Blob()
    api = ctypes.windll.crypt32
    transform = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not transform(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.memset(out.data, 0, out.size)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


def write_file(file, data):
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        out = QSaveFile(str(file))
        return (out.open(QIODevice.OpenModeFlag.WriteOnly)
                and out.write(data) == len(data) and out.commit())
    except (OSError, UnicodeError):
        return False


def _validate(layout):
    if not isinstance(layout, dict) or layout.get("version") != 1:
        raise ValueError
    groups = layout.get("groups")
    if not isinstance(groups, list) or len(groups) > 256:
        raise ValueError
    seen = set()
    for group in groups:
        root = group["root"]
        if (not isinstance(root, str) or not Path(root).is_absolute() or Path(root) in seen
                or ".." in Path(root).parts or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in root)):
            raise ValueError
        seen.add(Path(root))
        records = group["chats"]
        if not isinstance(records, list) or len(records) > 4096:
            raise ValueError
        for item in records:
            sid = item["sid"]
            if (not isinstance(sid, str) or len(sid) > 256
                    or not isinstance(item["draft"], str) or not isinstance(item["title"], str)):
                raise ValueError


def save_layout(file, layout):
    try:
        _validate(layout)
        data = json.dumps(layout, ensure_ascii=False).encode("utf-8")
        if len(data) > MAX_STATE:
            return False
        if os.name == "nt":
            data = _protect(data)
        return len(data) <= MAX_STATE and write_file(file, data)
    except (OSError, TypeError, KeyError, ValueError, RecursionError, OverflowError):
        return False


def read_layout(file):
    try:
        with file.open("rb") as stream:
            data = stream.read(MAX_STATE + 1)
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    try:
        if len(data) > MAX_STATE:
            raise ValueError
        layout = json.loads(_protect(data, decrypt=True) if os.name == "nt" else data)
        _validate(layout)
        for group in layout["groups"]:
            chats = [SavedChat(item["sid"], label_text(item["title"]) or "이전 대화", item["draft"])
                     for item in group["chats"]]
            group["chats"] = chats
            index = group.get("selected")
            group["selected"] = chats[index] if type(index) is int and 0 <= index < len(chats) else None
        return layout
    except (OSError, TypeError, KeyError, ValueError, RecursionError, OverflowError):
        return None
