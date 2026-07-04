import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path


APP_NAME = "MiniBrowser"
VERSION = "1.0.0"


def resource_path(name):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def powershell_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def run_powershell(script):
    subprocess.run(
        [
            "powershell.exe",
            "-ExecutionPolicy",
            "Bypass",
            "-NoProfile",
            "-Command",
            script,
        ],
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def create_shortcut(path, target, working_dir):
    script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        f"$shortcut = $shell.CreateShortcut({powershell_quote(path)}); "
        f"$shortcut.TargetPath = {powershell_quote(target)}; "
        f"$shortcut.WorkingDirectory = {powershell_quote(working_dir)}; "
        f"$shortcut.IconLocation = {powershell_quote(str(target) + ',0')}; "
        "$shortcut.Save()"
    )
    run_powershell(script)


def write_uninstaller(install_root, start_menu_dir, desktop_shortcut):
    uninstall_script = install_root / "uninstall.ps1"
    content = f"""$ErrorActionPreference = "Stop"
Remove-Item -LiteralPath {powershell_quote(start_menu_dir)} -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath {powershell_quote(desktop_shortcut)} -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MiniBrowser" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath {powershell_quote(install_root)} -Recurse -Force -ErrorAction SilentlyContinue
"""
    uninstall_script.write_text(content, encoding="utf-8")
    return uninstall_script


def register_uninstall(install_root, app_exe, uninstall_script):
    uninstall_string = (
        "powershell.exe -ExecutionPolicy Bypass -NoProfile -File "
        f'"{uninstall_script}"'
    )
    script = (
        "$key = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MiniBrowser'; "
        "New-Item -Path $key -Force | Out-Null; "
        f"Set-ItemProperty -Path $key -Name DisplayName -Value {powershell_quote(APP_NAME)}; "
        f"Set-ItemProperty -Path $key -Name DisplayVersion -Value {powershell_quote(VERSION)}; "
        f"Set-ItemProperty -Path $key -Name Publisher -Value {powershell_quote(APP_NAME)}; "
        f"Set-ItemProperty -Path $key -Name InstallLocation -Value {powershell_quote(install_root)}; "
        f"Set-ItemProperty -Path $key -Name DisplayIcon -Value {powershell_quote(app_exe)}; "
        f"Set-ItemProperty -Path $key -Name UninstallString -Value {powershell_quote(uninstall_string)}"
    )
    run_powershell(script)


def install(no_launch=False):
    payload = resource_path("MiniBrowser-payload.zip")
    if not payload.exists():
        raise FileNotFoundError(f"Installer payload was not found: {payload}")

    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    app_data = Path(os.environ.get("APPDATA", local_app_data))
    install_root = local_app_data / "Programs" / APP_NAME
    app_exe = install_root / "MiniBrowser.exe"
    start_menu_dir = app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME
    desktop_shortcut = Path.home() / "Desktop" / "MiniBrowser.lnk"
    start_menu_shortcut = start_menu_dir / "MiniBrowser.lnk"

    if install_root.exists():
        shutil.rmtree(install_root)
    install_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(payload, "r") as archive:
        archive.extractall(install_root)

    if not app_exe.exists():
        raise FileNotFoundError(f"Installed app executable was not found: {app_exe}")

    start_menu_dir.mkdir(parents=True, exist_ok=True)
    create_shortcut(start_menu_shortcut, app_exe, install_root)
    create_shortcut(desktop_shortcut, app_exe, install_root)
    uninstall_script = write_uninstaller(install_root, start_menu_dir, desktop_shortcut)
    register_uninstall(install_root, app_exe, uninstall_script)

    if not no_launch:
        subprocess.Popen([str(app_exe)], cwd=str(install_root))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-launch", action="store_true")
    args = parser.parse_args()
    install(no_launch=args.no_launch)


if __name__ == "__main__":
    main()
