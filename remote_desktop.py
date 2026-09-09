"""Launch the official web client in this package's portable full browser."""

from pathlib import Path
import subprocess
import sys


def runtime_executable():
    root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return root.resolve() / "runtime" / "chrome-win64" / "chrome.exe"


def launch_remote_desktop(app_data_dir, support=False):
    executable = runtime_executable()
    if not executable.is_file():
        raise FileNotFoundError(
            "This build does not include the portable Chrome runtime. "
            "Use the full portable package to open Chrome Remote Desktop."
        )
    profile = (Path(app_data_dir).resolve() / "remote-profile")
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([
        str(executable),
        f"--user-data-dir={profile}",
        "--new-window",
        "https://remotedesktop.google.com/" + ("support" if support else "access"),
    ])
