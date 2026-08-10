import argparse
import contextlib
import ctypes
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import traceback
import uuid
import zipfile
from datetime import datetime
from pathlib import Path


APP_NAME = "MiniBrowser"
VERSION = "0.3.0"
INSTALLER_MUTEX_NAME = r"Global\MiniBrowserSetup"
ERROR_ALREADY_EXISTS = 183
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TRANSACTION_JOURNAL_NAME = f".{APP_NAME}.transaction.json"
REQUIRED_PAYLOAD_FILES = (
    "MiniBrowser.exe",
    "_internal/PyQt6/QtCore.pyd",
    "_internal/PyQt6/Qt6/bin/Qt6Core.dll",
    "_internal/PyQt6/Qt6/plugins/platforms/qwindows.dll",
    "_internal/PyQt6/Qt6/bin/QtWebEngineProcess.exe",
    "_internal/PyQt6/Qt6/resources/qtwebengine_resources.pak",
    "_internal/PyQt6/Qt6/resources/icudtl.dat",
)


class InstallerBusyError(RuntimeError):
    pass


class InstalledAppRunningError(RuntimeError):
    def __init__(self, processes):
        self.processes = processes
        super().__init__("MiniBrowser is using files in the installation folder.")


class PayloadValidationError(RuntimeError):
    pass


class TransactionRecoveryError(RuntimeError):
    pass


class ShellIntegrationError(RuntimeError):
    def __init__(self, install_root, error):
        self.install_root = Path(install_root)
        self.original_error = error
        super().__init__(f"Shell integration could not be completed: {error}")


class AutoLaunchError(RuntimeError):
    def __init__(self, install_root, error):
        self.install_root = Path(install_root)
        self.original_error = error
        super().__init__(f"MiniBrowser was installed but could not be started: {error}")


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
        creationflags=CREATE_NO_WINDOW,
    )


def show_message(title, message, style=0x40):
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, title, style | 0x40000)
    else:
        print(f"{title}: {message}", file=sys.stderr)


def write_installer_log(error):
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    log_dir = local_app_data / APP_NAME
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "installer.log").open("a", encoding="utf-8") as handle:
            handle.write(
                f"\n[{datetime.now().isoformat(timespec='seconds')}] "
                f"MiniBrowser Setup {VERSION}\n"
            )
            handle.write("".join(traceback.format_exception(error)))
    except OSError:
        pass


@contextlib.contextmanager
def installer_mutex(name=INSTALLER_MUTEX_NAME):
    if os.name != "nt":
        yield
        return

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, True, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        raise InstallerBusyError("Another MiniBrowser installation is already running.")

    try:
        yield
    finally:
        kernel32.ReleaseMutex(handle)
        kernel32.CloseHandle(handle)


def find_running_install_processes(install_root):
    install_prefix = str(Path(install_root).resolve()).rstrip("\\/") + os.sep
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$installPrefix = [System.IO.Path]::GetFullPath({powershell_quote(install_prefix)}); "
        "$processes = Get-CimInstance Win32_Process -ErrorAction Stop | "
        "Where-Object { $_.ExecutablePath -and "
        "$_.ExecutablePath.StartsWith($installPrefix, "
        "[System.StringComparison]::OrdinalIgnoreCase) }; "
        "$processes | ForEach-Object { "
        "Write-Output ($_.ProcessId.ToString() + \"`t\" + $_.Name + \"`t\" + "
        "$_.ExecutablePath) }"
    )
    result = subprocess.run(
        [
            "powershell.exe",
            "-ExecutionPolicy",
            "Bypass",
            "-NoProfile",
            "-Command",
            script,
        ],
        check=True,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    processes = []
    for line in result.stdout.splitlines():
        parts = line.strip().split("\t", 2)
        if len(parts) != 3:
            continue
        try:
            process_id = int(parts[0])
        except ValueError:
            continue
        processes.append(
            {"pid": process_id, "name": parts[1], "path": parts[2]}
        )
    return processes


def ensure_install_is_idle(install_root, process_finder=find_running_install_processes):
    processes = process_finder(install_root)
    if processes:
        raise InstalledAppRunningError(processes)


def _safe_archive_parts(filename):
    normalized = filename.replace("\\", "/")
    raw_parts = normalized.split("/")
    if normalized.startswith("/") or any(part == ".." for part in raw_parts):
        raise PayloadValidationError(f"Unsafe payload path: {filename}")
    parts = tuple(part for part in raw_parts if part not in {"", "."})
    if not parts or any(":" in part for part in parts):
        raise PayloadValidationError(f"Unsafe payload path: {filename}")
    return parts


def extract_and_validate_payload(payload, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    expected_files = {}
    seen_paths = set()

    try:
        with zipfile.ZipFile(payload, "r") as archive:
            for info in archive.infolist():
                parts = _safe_archive_parts(info.filename)
                relative = "/".join(parts)
                path_key = relative.casefold()
                if path_key in seen_paths:
                    raise PayloadValidationError(
                        f"Duplicate payload path: {info.filename}"
                    )
                seen_paths.add(path_key)

                mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(mode):
                    raise PayloadValidationError(
                        f"Symbolic links are not allowed in the payload: {info.filename}"
                    )

                target = destination.joinpath(*parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue

                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                expected_files[relative] = info.file_size
    except zipfile.BadZipFile as error:
        raise PayloadValidationError(f"The installer payload is damaged: {error}") from error

    actual_files = {
        path.relative_to(destination).as_posix(): path.stat().st_size
        for path in destination.rglob("*")
        if path.is_file()
    }
    if actual_files != expected_files:
        missing = sorted(set(expected_files) - set(actual_files))
        unexpected = sorted(set(actual_files) - set(expected_files))
        wrong_size = sorted(
            path
            for path in set(expected_files) & set(actual_files)
            if expected_files[path] != actual_files[path]
        )
        raise PayloadValidationError(
            "Extracted payload verification failed. "
            f"Missing={missing[:5]}, unexpected={unexpected[:5]}, "
            f"wrong_size={wrong_size[:5]}"
        )

    missing_required = [
        relative
        for relative in REQUIRED_PAYLOAD_FILES
        if relative not in expected_files or expected_files[relative] <= 0
    ]
    if missing_required:
        raise PayloadValidationError(
            "The installer payload is missing required runtime files: "
            + ", ".join(missing_required)
        )
    return expected_files


def run_staged_smoke_test(staging_root):
    app_exe = Path(staging_root) / "MiniBrowser.exe"
    profile_root = Path(tempfile.mkdtemp(prefix="MiniBrowserSetup-Smoke-"))
    environment = os.environ.copy()
    environment["MINIBROWSER_APP_DATA_DIR"] = str(profile_root)
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment["QT_OPENGL"] = "software"
    try:
        result = subprocess.run(
            [str(app_exe), "about:blank", "--smoke-test"],
            cwd=str(staging_root),
            env=environment,
            timeout=25,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PayloadValidationError(
            f"The staged MiniBrowser runtime could not be verified: {error}"
        ) from error
    finally:
        shutil.rmtree(profile_root, ignore_errors=True)

    if result.returncode != 0:
        raise PayloadValidationError(
            f"The staged MiniBrowser smoke test failed with exit code {result.returncode}."
        )


def _best_effort_remove_tree(path):
    path = Path(path)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    return not path.exists()


def _best_effort_unlink(path):
    path = Path(path)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return not path.exists()


def _write_transaction_journal(journal_path, transaction):
    journal_path = Path(journal_path)
    temporary_path = journal_path.with_name(journal_path.name + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as handle:
            json.dump(transaction, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, journal_path)
    finally:
        _best_effort_unlink(temporary_path)


def _set_transaction_phase(journal_path, transaction, phase):
    transaction["phase"] = phase
    _write_transaction_journal(journal_path, transaction)


def _validated_transaction_artifact(value, parent, artifact_kind):
    candidate = Path(value)
    expected_prefix = f".{APP_NAME}.{artifact_kind}-"
    resolved_parent = Path(parent).resolve()
    resolved_candidate = candidate.resolve()
    if (
        candidate.name != resolved_candidate.name
        or not candidate.name.startswith(expected_prefix)
        or resolved_candidate.parent != resolved_parent
    ):
        raise TransactionRecoveryError(
            f"The installer transaction contains an unsafe {artifact_kind} path."
        )
    return resolved_candidate


def recover_incomplete_transaction(install_root):
    install_root = Path(install_root).resolve()
    parent = install_root.parent
    journal_path = parent / TRANSACTION_JOURNAL_NAME
    temporary_journal = journal_path.with_name(journal_path.name + ".tmp")
    _best_effort_unlink(temporary_journal)
    if not journal_path.exists():
        return False

    try:
        transaction = json.loads(journal_path.read_text(encoding="utf-8"))
        if transaction.get("version") != 1:
            raise ValueError("unsupported transaction version")
        if Path(transaction["install_root"]).resolve() != install_root:
            raise ValueError("installation path mismatch")
        phase = transaction["phase"]
        if phase not in {"extracting", "prepared", "old_moved", "new_active", "committed"}:
            raise ValueError("unknown transaction phase")
        staging_root = _validated_transaction_artifact(
            transaction["staging_root"], parent, "staging"
        )
        backup_root = _validated_transaction_artifact(
            transaction["backup_root"], parent, "backup"
        )
        failed_root = _validated_transaction_artifact(
            transaction["failed_root"], parent, "failed"
        )
    except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise TransactionRecoveryError(
            f"The previous installer transaction could not be read safely: {error}"
        ) from error

    if phase == "committed":
        cleanup_results = [
            _best_effort_remove_tree(path)
            for path in (staging_root, backup_root, failed_root)
        ]
        cleanup_ok = all(cleanup_results)
        if not cleanup_ok:
            raise TransactionRecoveryError(
                "The previous installation succeeded, but its temporary backup is still "
                "locked. Close MiniBrowser and try again."
            )
        if not _best_effort_unlink(journal_path):
            raise TransactionRecoveryError(
                "The completed installer transaction record could not be removed."
            )
        return True

    if backup_root.exists():
        displaced_current = False
        if install_root.exists():
            if not _best_effort_remove_tree(failed_root):
                raise TransactionRecoveryError(
                    "The interrupted installation could not be prepared for recovery."
                )
            os.replace(install_root, failed_root)
            displaced_current = True
        try:
            os.replace(backup_root, install_root)
        except OSError as error:
            if displaced_current and failed_root.exists() and not install_root.exists():
                try:
                    os.replace(failed_root, install_root)
                except OSError:
                    pass
            raise TransactionRecoveryError(
                "The previous MiniBrowser installation is preserved in a backup folder, "
                "but it could not be restored automatically."
            ) from error

    cleanup_results = [
        _best_effort_remove_tree(path) for path in (staging_root, failed_root)
    ]
    cleanup_ok = all(cleanup_results)
    if not cleanup_ok:
        raise TransactionRecoveryError(
            "Temporary files from the interrupted installation are still locked."
        )
    if not _best_effort_unlink(journal_path):
        raise TransactionRecoveryError(
            "The recovered installer transaction record could not be removed."
        )
    return True


def _rollback_deployment(
    install_root,
    staging_root,
    backup_root,
    failed_root,
    journal_path,
    old_install_moved,
    new_install_active,
):
    try:
        if new_install_active and install_root.exists():
            if not _best_effort_remove_tree(failed_root):
                raise OSError(f"Rollback folder is locked: {failed_root}")
            os.replace(install_root, failed_root)
        if old_install_moved:
            if install_root.exists() or not backup_root.exists():
                raise OSError("The previous installation backup is not restorable.")
            os.replace(backup_root, install_root)
    except OSError as error:
        raise TransactionRecoveryError(
            "Installation failed and automatic rollback could not finish. The previous "
            f"installation remains preserved at: {backup_root}"
        ) from error

    cleanup_results = [
        _best_effort_remove_tree(path) for path in (staging_root, failed_root)
    ]
    cleanup_ok = all(cleanup_results)
    if cleanup_ok:
        _best_effort_unlink(journal_path)


def deploy_payload(
    payload,
    install_root,
    preflight=None,
    smoke_runner=run_staged_smoke_test,
):
    payload = Path(payload)
    install_root = Path(install_root)
    parent = install_root.parent
    parent.mkdir(parents=True, exist_ok=True)
    transaction_id = uuid.uuid4().hex
    staging_root = parent / f".{APP_NAME}.staging-{transaction_id}"
    backup_root = parent / f".{APP_NAME}.backup-{transaction_id}"
    failed_root = parent / f".{APP_NAME}.failed-{transaction_id}"
    journal_path = parent / TRANSACTION_JOURNAL_NAME
    old_install_moved = False
    new_install_active = False

    if preflight is not None:
        preflight()

    recover_incomplete_transaction(install_root)
    if preflight is not None:
        preflight()

    transaction = {
        "version": 1,
        "phase": "extracting",
        "install_root": str(install_root.resolve()),
        "staging_root": str(staging_root.resolve()),
        "backup_root": str(backup_root.resolve()),
        "failed_root": str(failed_root.resolve()),
    }
    _write_transaction_journal(journal_path, transaction)

    try:
        manifest = extract_and_validate_payload(payload, staging_root)
        if smoke_runner is not None:
            smoke_runner(staging_root)
        if preflight is not None:
            preflight()

        _set_transaction_phase(journal_path, transaction, "prepared")

        if install_root.exists():
            os.replace(install_root, backup_root)
            old_install_moved = True
            _set_transaction_phase(journal_path, transaction, "old_moved")

        os.replace(staging_root, install_root)
        new_install_active = True
        _set_transaction_phase(journal_path, transaction, "new_active")
        _set_transaction_phase(journal_path, transaction, "committed")
    except Exception as install_error:
        try:
            _rollback_deployment(
                install_root,
                staging_root,
                backup_root,
                failed_root,
                journal_path,
                old_install_moved,
                new_install_active,
            )
        except TransactionRecoveryError as rollback_error:
            raise rollback_error from install_error
        raise

    cleanup_results = [
        _best_effort_remove_tree(path)
        for path in (staging_root, backup_root, failed_root)
    ]
    cleanup_ok = all(cleanup_results)
    if cleanup_ok:
        _best_effort_unlink(journal_path)
    return manifest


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


def write_uninstaller(install_root, start_menu_dir, desktop_shortcut, profile_root):
    uninstall_script = install_root / "uninstall.ps1"
    content = f"""$ErrorActionPreference = "Stop"
$popup = New-Object -ComObject WScript.Shell
$createdNew = $false
$setupMutex = [System.Threading.Mutex]::new($true, {powershell_quote(INSTALLER_MUTEX_NAME)}, [ref]$createdNew)
if (-not $createdNew) {{
    $null = $popup.Popup("MiniBrowser setup or uninstall is already running. Wait for it to finish and try again.`n`nNo files were changed.", 0, "MiniBrowser Uninstall {VERSION}", 48)
    $setupMutex.Dispose()
    exit 2
}}

$exitCode = 0
try {{
    $installPrefix = [System.IO.Path]::GetFullPath({powershell_quote(str(install_root) + os.sep)})
    $runningApp = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith($installPrefix, [System.StringComparison]::OrdinalIgnoreCase) }})
    if ($runningApp.Count -gt 0) {{
        $null = $popup.Popup("Close every MiniBrowser window before uninstalling.`n`nNo files were changed.", 0, "MiniBrowser Uninstall {VERSION}", 48)
        $exitCode = 1
    }} else {{
        Remove-Item -LiteralPath {powershell_quote(start_menu_dir)} -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath {powershell_quote(desktop_shortcut)} -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath {powershell_quote(profile_root)}) {{
            Remove-Item -LiteralPath {powershell_quote(profile_root)} -Recurse -Force
        }}
        if (Test-Path -LiteralPath {powershell_quote(install_root)}) {{
            Remove-Item -LiteralPath {powershell_quote(install_root)} -Recurse -Force
        }}
        Remove-Item -LiteralPath "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MiniBrowser" -Recurse -Force -ErrorAction SilentlyContinue
    }}
}} catch {{
    $null = $popup.Popup(("Uninstall could not be completed.`n`n" + $_.Exception.Message), 0, "MiniBrowser Uninstall {VERSION}", 16)
    $exitCode = 1
}} finally {{
    $setupMutex.ReleaseMutex()
    $setupMutex.Dispose()
}}
exit $exitCode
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


def validate_install_root(install_root):
    install_root = Path(install_root).resolve()
    if install_root.name.casefold() != APP_NAME.casefold():
        raise ValueError(f"The installation folder must end with {APP_NAME}.")
    if install_root == Path(install_root.anchor):
        raise ValueError("The installation folder cannot be a drive root.")
    return install_root


def install(
    no_launch=False,
    install_root=None,
    shell_integration=True,
    payload=None,
    process_finder=find_running_install_processes,
    smoke_runner=run_staged_smoke_test,
):
    payload = Path(payload) if payload is not None else resource_path("MiniBrowser-payload.zip")
    if not payload.exists():
        raise FileNotFoundError(f"Installer payload was not found: {payload}")

    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    app_data = Path(os.environ.get("APPDATA", local_app_data))
    default_install_root = local_app_data / "Programs" / APP_NAME
    install_root = validate_install_root(install_root or default_install_root)
    profile_root = local_app_data / APP_NAME
    app_exe = install_root / "MiniBrowser.exe"
    start_menu_dir = app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME
    desktop_shortcut = Path.home() / "Desktop" / "MiniBrowser.lnk"
    start_menu_shortcut = start_menu_dir / "MiniBrowser.lnk"

    def preflight():
        ensure_install_is_idle(install_root, process_finder)

    def configure_shell_integration():
        if not shell_integration:
            return
        start_menu_dir.mkdir(parents=True, exist_ok=True)
        create_shortcut(start_menu_shortcut, app_exe, install_root)
        create_shortcut(desktop_shortcut, app_exe, install_root)
        uninstall_script = write_uninstaller(
            install_root, start_menu_dir, desktop_shortcut, profile_root
        )
        register_uninstall(install_root, app_exe, uninstall_script)

    deploy_payload(
        payload,
        install_root,
        preflight=preflight,
        smoke_runner=smoke_runner,
    )

    try:
        configure_shell_integration()
    except Exception as error:
        raise ShellIntegrationError(install_root, error) from error

    if not no_launch:
        try:
            subprocess.Popen([str(app_exe)], cwd=str(install_root))
        except OSError as error:
            raise AutoLaunchError(install_root, error) from error
    return install_root


def _running_process_message(error):
    details = "\n".join(
        f"- {process['name']} (PID {process['pid']})"
        for process in error.processes[:8]
    )
    return (
        "MiniBrowser is currently running. Close every MiniBrowser window and try "
        "the setup again.\n\nNo installed files were changed.\n\n" + details
    )


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-launch", action="store_true")
    parser.add_argument("--install-root")
    parser.add_argument("--no-shell-integration", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    try:
        with installer_mutex():
            install(
                no_launch=args.no_launch,
                install_root=args.install_root,
                shell_integration=not args.no_shell_integration,
            )
    except InstallerBusyError as error:
        if not args.quiet:
            show_message(
                f"{APP_NAME} Setup {VERSION}",
                "Another MiniBrowser installation is already running. Wait for it to "
                "finish before starting setup again.\n\nNo installed files were changed.",
                0x30,
            )
        write_installer_log(error)
        return 2
    except InstalledAppRunningError as error:
        if not args.quiet:
            show_message(
                f"{APP_NAME} Setup {VERSION}",
                _running_process_message(error),
                0x30,
            )
        write_installer_log(error)
        return 3
    except ShellIntegrationError as error:
        if not args.quiet:
            show_message(
                f"{APP_NAME} Setup {VERSION}",
                "MiniBrowser was installed successfully, but its shortcuts or uninstall "
                "registration could not be completed. The installed application was kept "
                f"at:\n{error.install_root}\n\nDetails: {error.original_error}",
                0x30,
            )
        write_installer_log(error)
        return 4
    except AutoLaunchError as error:
        if not args.quiet:
            show_message(
                f"{APP_NAME} Setup {VERSION}",
                "MiniBrowser was installed successfully, but it could not be started "
                f"automatically. Start it from:\n{error.install_root}\n\n"
                f"Details: {error.original_error}",
                0x30,
            )
        write_installer_log(error)
        return 5
    except Exception as error:
        if not args.quiet:
            show_message(
                f"{APP_NAME} Setup {VERSION}",
                "Installation could not be completed. The previous installation was "
                "preserved when possible.\n\n"
                f"Details: {error}\n\n"
                "A diagnostic log was written to the MiniBrowser data folder.",
                0x10,
            )
        write_installer_log(error)
        return 1

    if args.no_launch and not args.quiet:
        show_message(
            f"{APP_NAME} Setup {VERSION}",
            "MiniBrowser was installed successfully.",
            0x40,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
