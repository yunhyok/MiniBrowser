"""Connect to an installed native Codex app server over private stdio."""

import os
import platform
import re
from pathlib import Path

from agy_transport import StdioTransport


def _root(name):
    value = os.environ.get(name)
    return Path(value) if value and Path(value).is_absolute() else None


def _entries(folder):
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _binary(root, relative):
    """Check an exact installed path, rejecting a link into a workspace."""
    path = root / relative
    try:
        if path.is_file() and path.resolve(strict=True) == root.resolve(strict=True) / relative:
            return path
    except (OSError, RuntimeError):
        pass
    return None


def _desktop_binary(local):
    # An existing install can have both an old loose executable and a newer
    # version under a 16-character build ID. Never recursively search bin.
    folder = Path("OpenAI/Codex/bin")
    names = [folder / "codex.exe"]
    names.extend(folder / entry.name / "codex.exe" for entry in _entries(local / folder)
                 if re.fullmatch(r"[0-9a-fA-F]{16}", entry.name))
    candidates = []
    for name in names:
        if path := _binary(local, name):
            try:
                candidates.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue  # A concurrent app update may have removed the file.
    return max(candidates, default=(0, None), key=lambda item: item[0])[1]


def _extension_binary(home, arch):
    directory = Path(".vscode/extensions")
    versions = []
    for entry in _entries(home / directory):
        match = re.fullmatch(rf"openai\.chatgpt-([0-9]+\.[0-9]+\.[0-9]+)-win32-{arch}", entry.name)
        if match:
            versions.append((tuple(map(int, match[1].split("."))), entry.name))
    target = "aarch64" if arch == "arm64" else "x86_64"
    for _, name in sorted(versions, reverse=True):
        if path := _binary(home, directory / name / "bin" / f"windows-{target}" / "codex.exe"):
            return path
    return None


def _npm_binary(roaming, arch):
    root = Path("npm/node_modules/@openai")
    platform_package = f"codex-win32-{arch}"
    vendor = "aarch64" if arch == "arm64" else "x86_64"
    # npm can either hoist the platform package or nest it inside codex.
    for package in (root / "codex/node_modules/@openai" / platform_package,
                    root / platform_package, root / "codex"):
        if path := _binary(roaming, package / "vendor" / f"{vendor}-pc-windows-msvc" / "codex/codex.exe"):
            return path
    return None


def find_codex() -> str:
    """Never consult PATH, the current project, a shell or a .cmd wrapper."""
    if os.name != "nt":
        for path in (Path.home() / ".local/bin/codex", Path("/usr/local/bin/codex"), Path("/usr/bin/codex")):
            if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
                return str(path)
        return ""

    local = _root("LOCALAPPDATA")
    programs = _root("PROGRAMFILES")
    home = _root("USERPROFILE")
    roaming = _root("APPDATA")
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    binary = (
        (local and _binary(local, "Programs/OpenAI/Codex/bin/codex.exe"))
        or (programs and _binary(programs, "OpenAI/Codex/bin/codex.exe"))
        or (local and _desktop_binary(local))
        or (home and _extension_binary(home, arch))
        or (roaming and _npm_binary(roaming, arch))
    )
    return str(binary) if binary else ""


class CodexTransport(StdioTransport):
    """Codex app-server permits messages that omit the jsonrpc field."""

    cli_name = "Codex CLI"
    arguments = ("app-server", "--listen", "stdio://")
    require_jsonrpc = False
    # Keep the new server independent of a launching editor or agent session.
    exclude_environment = (
        "CODEX_THREAD_ID", "CODEX_TURN_ID", "CODEX_SESSION_ID", "CODEX_CONVERSATION_ID",
        "VSCODE_IPC_HOOK", "VSCODE_IPC_HOOK_CLI",
    )
    bad_frame = "Codex CLI의 응답 형식이 올바르지 않습니다. 버전을 확인한 뒤 다시 연결하세요."
    start_error = "Codex CLI를 시작할 수 없습니다. 설치와 실행 권한을 확인하세요."

    @staticmethod
    def _executable() -> str:
        return find_codex()
