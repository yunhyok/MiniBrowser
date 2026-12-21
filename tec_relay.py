"""Connect the primary MiniBrowser window to the installed Windows web relay."""

import os
import re
import sys
from pathlib import Path

from PyQt6.QtCore import QDeadlineTimer, QProcess

from agy_transport import _child_environment, _launch

_INSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{CA78C24A-7964-4F3A-8F40-DA64E9D82A11}_is1"
_FLAGS = "QTWEBENGINE_CHROMIUM_FLAGS"
# Accept only the relay's host comparisons, local proxy and DIRECT fallback.
_PAC = re.compile(
    rb"--disable-quic --proxy-pac-url=data:application/x-ns-proxy-autoconfig,"
    rb"function%20FindProxyForURL\(url,h\)\{if\("
    rb"\(url\.indexOf\('https:'\)==0\|\|url\.indexOf\('wss:'\)==0\)&&url\.split\('/'\)\[2\]==h&&\("
    rb"(?:(?:h=='[a-z0-9.-]+'|dnsDomainIs\(h,'\.[a-z0-9.-]+'\))\|\|)+"
    rb"false\)\)return%20'PROXY%20127\.0\.0\.1:([1-9][0-9]{0,4});%20DIRECT';return%20'DIRECT';\}\r?\n"
)


def _relay_path():
    if os.name != "nt" or Path(sys.executable).name.lower() != "minibrowser.exe":
        return None
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _INSTALL_KEY, 0,
                        winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        if winreg.QueryValueEx(key, "TECMiniBrowserRelay") != (1, winreg.REG_DWORD):
            return None
        folder, kind = winreg.QueryValueEx(key, "InstallLocation")
        if kind != winreg.REG_SZ or not re.match(r"^[a-zA-Z]:[\\/]", folder):
            return None
    policy = r"Software\Policies\Microsoft\Windows\CurrentVersion\Internet Settings"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, policy) as key:
            if winreg.QueryValueEx(key, "ProxySettingsPerUser")[0] == 0:
                return None
    except FileNotFoundError:
        pass
    settings = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, settings) as key:
        for name in ("ProxyEnable", "AutoConfigURL"):
            try:
                if winreg.QueryValueEx(key, name)[0]:
                    return None
            except FileNotFoundError:
                pass
    path = Path(folder) / "ToggleExternalConnection.exe"
    return path if path.is_file() else None


def _read_flags(process):
    deadline = QDeadlineTimer(2500)
    while not process.canReadLine() and process.bytesAvailable() < 8192:
        if not process.waitForReadyRead(deadline.remainingTime()):
            return None
    if process.bytesAvailable() > 8192 or process.state() != QProcess.ProcessState.Running:
        return None
    line = bytes(process.readAllStandardOutput())
    match = _PAC.fullmatch(line)
    if match and int(match[1]) <= 65535:
        return line.rstrip().decode("ascii")
    return None


def start_relay(app):
    """Set Chromium flags before the first web profile, or leave them untouched."""
    flags = os.environ.get(_FLAGS, "")
    if "--proxy-" in flags or "--no-proxy-server" in flags:
        return None
    try:
        path = _relay_path()
    except OSError:
        return None
    if not path:
        return None

    process = QProcess(app)
    process.setWorkingDirectory(str(path.parent))
    process.setProcessEnvironment(_child_environment())
    process.setStandardErrorFile(QProcess.nullDevice())
    try:
        _launch(process, str(path), ["--minibrowser-relay"])
        pac = _read_flags(process)
        if pac:
            os.environ[_FLAGS] = (flags + " " + pac).strip()
            return process
    except OSError:
        pass
    process.close()
    return None
