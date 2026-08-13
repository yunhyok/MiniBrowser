import os
import subprocess
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import mini_browser
from installer import install_mini_browser as installer


class InstallerTests(unittest.TestCase):
    def make_payload(self, root, *, missing=(), extra_entries=()):
        payload = Path(root) / "payload.zip"
        missing = set(missing)
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for relative in installer.REQUIRED_PAYLOAD_FILES:
                if relative not in missing:
                    archive.writestr(relative, ("payload:" + relative).encode("utf-8"))
            archive.writestr("_internal/complete.marker", b"complete")
            for name, content in extra_entries:
                archive.writestr(name, content)
        return payload

    def assert_no_transaction_artifacts(self, root):
        root = Path(root)
        self.assertEqual(list(root.glob(".MiniBrowser.*-*")), [])
        self.assertFalse((root / installer.TRANSACTION_JOURNAL_NAME).exists())
        self.assertFalse(
            (root / (installer.TRANSACTION_JOURNAL_NAME + ".tmp")).exists()
        )

    def test_installer_and_application_versions_match(self):
        self.assertEqual(installer.VERSION, mini_browser.APP_VERSION)
        self.assertEqual(installer.VERSION, "0.3.0")

    def test_complete_payload_is_extracted_and_verified(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            payload = self.make_payload(temp_dir)
            destination = Path(temp_dir) / "staging"

            manifest = installer.extract_and_validate_payload(payload, destination)

            self.assertEqual(
                set(manifest),
                set(installer.REQUIRED_PAYLOAD_FILES) | {"_internal/complete.marker"},
            )
            self.assertTrue((destination / "_internal" / "complete.marker").is_file())

    def test_missing_qt_runtime_is_rejected(self):
        missing_file = "_internal/PyQt6/Qt6/bin/Qt6Core.dll"
        with tempfile.TemporaryDirectory() as temp_dir:
            payload = self.make_payload(temp_dir, missing={missing_file})

            with self.assertRaisesRegex(
                installer.PayloadValidationError, "Qt6Core.dll"
            ):
                installer.extract_and_validate_payload(
                    payload, Path(temp_dir) / "staging"
                )

    def test_unsafe_archive_path_is_rejected_without_writing_outside_staging(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            payload = self.make_payload(
                temp_dir, extra_entries=(("../escaped.txt", b"unsafe"),)
            )
            destination = Path(temp_dir) / "staging"

            with self.assertRaisesRegex(
                installer.PayloadValidationError, "Unsafe payload path"
            ):
                installer.extract_and_validate_payload(payload, destination)

            self.assertFalse((Path(temp_dir) / "escaped.txt").exists())

    def test_deploy_replaces_existing_install_only_after_validation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            (install_root / "old.marker").write_text("old", encoding="utf-8")

            installer.deploy_payload(
                payload,
                install_root,
                smoke_runner=lambda _staging: None,
            )

            self.assertFalse((install_root / "old.marker").exists())
            self.assertTrue((install_root / "MiniBrowser.exe").is_file())
            self.assertTrue((install_root / "_internal" / "complete.marker").is_file())
            self.assert_no_transaction_artifacts(root)

    def test_incomplete_payload_does_not_change_existing_install(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(
                temp_dir, missing={"_internal/PyQt6/Qt6/bin/Qt6Core.dll"}
            )
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            sentinel = install_root / "old.marker"
            sentinel.write_text("preserve me", encoding="utf-8")

            with self.assertRaises(installer.PayloadValidationError):
                installer.deploy_payload(
                    payload,
                    install_root,
                    smoke_runner=lambda _staging: None,
                )

            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve me")
            self.assertFalse((install_root / "MiniBrowser.exe").exists())
            self.assert_no_transaction_artifacts(root)

    def test_smoke_failure_does_not_change_existing_install(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            sentinel = install_root / "old.marker"
            sentinel.write_text("previous install", encoding="utf-8")

            def fail_smoke(_staging):
                raise RuntimeError("runtime smoke failure")

            with self.assertRaisesRegex(RuntimeError, "runtime smoke failure"):
                installer.deploy_payload(
                    payload,
                    install_root,
                    smoke_runner=fail_smoke,
                )

            self.assertEqual(sentinel.read_text(encoding="utf-8"), "previous install")
            self.assertFalse((install_root / "MiniBrowser.exe").exists())
            self.assert_no_transaction_artifacts(root)

    def test_second_swap_failure_restores_previous_install(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            sentinel = install_root / "old.marker"
            sentinel.write_text("previous install", encoding="utf-8")
            real_replace = installer.os.replace

            def fail_staging_activation(source, destination):
                if (
                    Path(source).name.startswith(".MiniBrowser.staging-")
                    and Path(destination) == install_root
                ):
                    raise OSError("simulated activation failure")
                return real_replace(source, destination)

            with patch.object(
                installer.os, "replace", side_effect=fail_staging_activation
            ):
                with self.assertRaisesRegex(OSError, "simulated activation failure"):
                    installer.deploy_payload(
                        payload,
                        install_root,
                        smoke_runner=lambda _staging: None,
                    )

            self.assertEqual(sentinel.read_text(encoding="utf-8"), "previous install")
            self.assertFalse((install_root / "MiniBrowser.exe").exists())
            self.assert_no_transaction_artifacts(root)

    def test_next_run_recovers_interrupted_swap_from_journal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            (install_root / "old.marker").write_text("previous", encoding="utf-8")
            transaction_id = uuid.uuid4().hex
            staging_root = root / f".MiniBrowser.staging-{transaction_id}"
            backup_root = root / f".MiniBrowser.backup-{transaction_id}"
            failed_root = root / f".MiniBrowser.failed-{transaction_id}"
            staging_root.mkdir()
            (staging_root / "new.marker").write_text("new", encoding="utf-8")
            os.replace(install_root, backup_root)
            journal_path = root / installer.TRANSACTION_JOURNAL_NAME
            installer._write_transaction_journal(
                journal_path,
                {
                    "version": 1,
                    "phase": "old_moved",
                    "install_root": str(install_root),
                    "staging_root": str(staging_root),
                    "backup_root": str(backup_root),
                    "failed_root": str(failed_root),
                },
            )

            recovered = installer.recover_incomplete_transaction(install_root)

            self.assertTrue(recovered)
            self.assertEqual(
                (install_root / "old.marker").read_text(encoding="utf-8"),
                "previous",
            )
            self.assertFalse((install_root / "new.marker").exists())
            self.assert_no_transaction_artifacts(root)

    def test_committed_transaction_keeps_new_install_and_cleans_backup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            (install_root / "new.marker").write_text("new", encoding="utf-8")
            transaction_id = uuid.uuid4().hex
            staging_root = root / f".MiniBrowser.staging-{transaction_id}"
            backup_root = root / f".MiniBrowser.backup-{transaction_id}"
            failed_root = root / f".MiniBrowser.failed-{transaction_id}"
            backup_root.mkdir()
            (backup_root / "old.marker").write_text("old", encoding="utf-8")
            journal_path = root / installer.TRANSACTION_JOURNAL_NAME
            installer._write_transaction_journal(
                journal_path,
                {
                    "version": 1,
                    "phase": "committed",
                    "install_root": str(install_root),
                    "staging_root": str(staging_root),
                    "backup_root": str(backup_root),
                    "failed_root": str(failed_root),
                },
            )

            recovered = installer.recover_incomplete_transaction(install_root)

            self.assertTrue(recovered)
            self.assertEqual(
                (install_root / "new.marker").read_text(encoding="utf-8"), "new"
            )
            self.assertFalse((install_root / "old.marker").exists())
            self.assert_no_transaction_artifacts(root)

    def test_next_run_rolls_back_new_tree_if_commit_was_interrupted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            (install_root / "new.marker").write_text("new", encoding="utf-8")
            transaction_id = uuid.uuid4().hex
            staging_root = root / f".MiniBrowser.staging-{transaction_id}"
            backup_root = root / f".MiniBrowser.backup-{transaction_id}"
            failed_root = root / f".MiniBrowser.failed-{transaction_id}"
            backup_root.mkdir()
            (backup_root / "old.marker").write_text("old", encoding="utf-8")
            journal_path = root / installer.TRANSACTION_JOURNAL_NAME
            installer._write_transaction_journal(
                journal_path,
                {
                    "version": 1,
                    "phase": "new_active",
                    "install_root": str(install_root),
                    "staging_root": str(staging_root),
                    "backup_root": str(backup_root),
                    "failed_root": str(failed_root),
                },
            )

            recovered = installer.recover_incomplete_transaction(install_root)

            self.assertTrue(recovered)
            self.assertEqual(
                (install_root / "old.marker").read_text(encoding="utf-8"), "old"
            )
            self.assertFalse((install_root / "new.marker").exists())
            self.assert_no_transaction_artifacts(root)

    def test_shell_integration_failure_keeps_valid_installed_app(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            (install_root / "old.marker").write_text("old", encoding="utf-8")
            isolated_environment = {
                "LOCALAPPDATA": str(root / "local-app-data"),
                "APPDATA": str(root / "roaming-app-data"),
            }

            with patch.dict(os.environ, isolated_environment), patch.object(
                installer, "create_shortcut", side_effect=OSError("shortcut denied")
            ):
                with self.assertRaises(installer.ShellIntegrationError):
                    installer.install(
                        no_launch=True,
                        install_root=install_root,
                        shell_integration=True,
                        payload=payload,
                        process_finder=lambda _root: [],
                        smoke_runner=lambda _staging: None,
                    )

            self.assertTrue((install_root / "MiniBrowser.exe").is_file())
            self.assertFalse((install_root / "old.marker").exists())
            self.assert_no_transaction_artifacts(root)

    def test_auto_launch_failure_reports_installed_application_separately(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME

            with patch.object(
                installer.subprocess, "Popen", side_effect=OSError("launch denied")
            ):
                with self.assertRaises(installer.AutoLaunchError):
                    installer.install(
                        no_launch=False,
                        install_root=install_root,
                        shell_integration=False,
                        payload=payload,
                        process_finder=lambda _root: [],
                        smoke_runner=lambda _staging: None,
                    )

            self.assertTrue((install_root / "MiniBrowser.exe").is_file())
            self.assert_no_transaction_artifacts(root)

    def test_running_install_is_preserved_before_extraction(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = self.make_payload(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()
            sentinel = install_root / "old.marker"
            sentinel.write_text("running install", encoding="utf-8")

            with self.assertRaises(installer.InstalledAppRunningError):
                installer.install(
                    no_launch=True,
                    install_root=install_root,
                    shell_integration=False,
                    payload=payload,
                    process_finder=lambda _root: [
                        {
                            "pid": 1234,
                            "name": "QtWebEngineProcess.exe",
                            "path": str(install_root / "_internal" / "QtWebEngineProcess.exe"),
                        }
                    ],
                    smoke_runner=lambda _staging: None,
                )

            self.assertEqual(sentinel.read_text(encoding="utf-8"), "running install")
            self.assertFalse((install_root / "MiniBrowser.exe").exists())
            self.assert_no_transaction_artifacts(root)

    def test_process_scan_is_fail_closed(self):
        failure = subprocess.CalledProcessError(1, ["powershell.exe"])
        with patch.object(installer.subprocess, "run", side_effect=failure) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                installer.find_running_install_processes(Path.cwd() / "MiniBrowser")

        powershell_script = run.call_args.args[0][-1]
        self.assertIn("Get-CimInstance Win32_Process -ErrorAction Stop", powershell_script)

    def test_generated_uninstaller_shares_mutex_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            install_root = root / installer.APP_NAME
            install_root.mkdir()

            uninstaller = installer.write_uninstaller(
                install_root,
                root / "start-menu",
                root / "desktop.lnk",
                root / "profile",
            )
            content = uninstaller.read_text(encoding="utf-8")

            self.assertIn(installer.INSTALLER_MUTEX_NAME, content)
            self.assertIn("Get-CimInstance Win32_Process -ErrorAction Stop", content)
            self.assertIn(f"MiniBrowser Uninstall {installer.VERSION}", content)
            if os.name == "nt":
                parser_script = (
                    "$tokens = $null; $errors = $null; "
                    "[System.Management.Automation.Language.Parser]::ParseFile("
                    f"{installer.powershell_quote(uninstaller)}, [ref]$tokens, "
                    "[ref]$errors) | Out-Null; "
                    "if ($errors.Count -gt 0) { $errors | ForEach-Object { "
                    "Write-Error $_.Message }; exit 1 }"
                )
                result = subprocess.run(
                    [
                        "powershell.exe",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-NoProfile",
                        "-Command",
                        parser_script,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    msg=f"stdout={result.stdout!r} stderr={result.stderr!r}",
                )

    @unittest.skipUnless(os.name == "nt", "Windows named mutex test")
    def test_named_mutex_rejects_a_second_setup_instance(self):
        mutex_name = rf"Global\MiniBrowserSetup-Test-{uuid.uuid4().hex}"
        with installer.installer_mutex(mutex_name):
            with self.assertRaises(installer.InstallerBusyError):
                with installer.installer_mutex(mutex_name):
                    self.fail("the second setup instance should not acquire the mutex")


if __name__ == "__main__":
    unittest.main()
