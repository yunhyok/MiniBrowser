import io
import json
from email.message import Message
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import remote_desktop
from tools import prepare_remote_runtime as prepare


def google_hash_response(content):
    response = io.BytesIO()
    response.headers = Message()
    md5 = prepare.base64.b64encode(prepare.hashlib.md5(content, usedforsecurity=False).digest()).decode("ascii")
    response.headers["x-goog-hash"] = f"crc32c=ignored,md5={md5}"
    return response


class RemoteDesktopTests(unittest.TestCase):
    def test_launch_uses_fixed_url_full_window_and_separate_absolute_profile(self):
        with tempfile.TemporaryDirectory(prefix="remote test ") as temporary:
            executable = Path(temporary) / "runtime" / "chrome.exe"
            executable.parent.mkdir()
            executable.touch()
            with patch.object(remote_desktop, "runtime_executable", return_value=executable), patch.object(remote_desktop.subprocess, "Popen") as launch:
                for support in (False, True):
                    remote_desktop.launch_remote_desktop(temporary, support)
                    self.assertEqual(launch.call_args.args[0], [
                        str(executable), f"--user-data-dir={Path(temporary).resolve() / 'remote-profile'}",
                        "--new-window", "https://remotedesktop.google.com/" + ("support" if support else "access"),
                    ])
                    self.assertEqual(launch.call_args.kwargs, {})

    def test_missing_runtime_and_launch_failure_are_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "chrome.exe"
            with patch.object(remote_desktop, "runtime_executable", return_value=executable):
                with self.assertRaisesRegex(FileNotFoundError, "full portable package"):
                    remote_desktop.launch_remote_desktop(temporary)
                executable.touch()
                with patch.object(remote_desktop.subprocess, "Popen", side_effect=OSError("blocked")):
                    with self.assertRaisesRegex(OSError, "blocked"):
                        remote_desktop.launch_remote_desktop(temporary)

    def test_frozen_runtime_is_beside_executable(self):
        with patch.object(remote_desktop.sys, "frozen", True, create=True), patch.object(remote_desktop.sys, "executable", str(Path.cwd() / "portable" / "Mini Browser.exe")):
            self.assertEqual(remote_desktop.runtime_executable(), Path.cwd() / "portable/runtime/chrome-win64/chrome.exe")

    def test_metadata_only_accepts_exact_google_https_archive(self):
        for url in ("http://storage.googleapis.com/chrome.zip", "https://storage.googleapis.com.evil.test/chrome.zip", "https://evil.test/chrome.zip"):
            metadata = {"channels": {"Stable": {"version": "153.0.8010.36", "downloads": {"chrome": [{"platform": "win64", "url": url}]}}}}
            with self.assertRaises(ValueError):
                prepare.stable_download(metadata)

    def test_invalid_archive_cannot_replace_existing_runtime(self):
        version = "153.0.8010.36"
        url = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip"
        metadata = json.dumps({"channels": {"Stable": {"version": version, "downloads": {"chrome": [{"platform": "win64", "url": url}]}}}}).encode()
        for name in ("../outside.txt", "chrome-win64/../../outside.txt", "chrome-win64/C:bad", "chrome-win64\\bad", "chrome-win64/NUL"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                runtime = Path(temporary) / "runtime"
                runtime.mkdir()
                sentinel = runtime / "existing.txt"
                sentinel.write_text("preserve")
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w") as bundle:
                    bundle.writestr("chrome-win64/chrome.exe", b"MZfake")
                    member = zipfile.ZipInfo()
                    member.filename = name  # Preserve malformed Windows names in the archive.
                    bundle.writestr(member, b"bad")
                with patch.object(prepare.urllib.request, "build_opener") as opener, patch.object(prepare, "ensure_not_running"), patch.object(prepare, "verify_signature") as signature:
                    opener.return_value.open.side_effect = [io.BytesIO(metadata), google_hash_response(archive.getvalue()), io.BytesIO(archive.getvalue())]
                    with self.assertRaises(ValueError):
                        prepare.prepare_runtime(runtime)
                    signature.assert_not_called()
                self.assertEqual(sentinel.read_text(), "preserve")
                self.assertFalse((Path(temporary) / "outside.txt").exists())

    def test_preparation_records_hashes_and_reuses_verified_same_version(self):
        version = "153.0.8010.36"
        url = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip"
        metadata = json.dumps({"channels": {"Stable": {"version": version, "downloads": {"chrome": [{"platform": "win64", "url": url}]}}}}).encode()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("chrome-win64/chrome.exe", b"MZtest")
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime"
            cached = Path(temporary) / "build/chrome-official.zip"
            cached.parent.mkdir()
            cached.write_bytes(archive.getvalue())
            with patch.object(prepare.urllib.request, "build_opener") as opener, patch.object(prepare, "ensure_not_running"), patch.object(prepare, "verify_signature", return_value={"status": "NotSigned", "subject": None}):
                opener.return_value.open.side_effect = [io.BytesIO(metadata), google_hash_response(archive.getvalue()), io.BytesIO(metadata)]
                prepare.prepare_runtime(runtime)
                prepare.prepare_runtime(runtime)
                self.assertEqual(opener.return_value.open.call_count, 3)
                self.assertEqual(opener.return_value.open.call_args_list[1].args[0].get_method(), "HEAD")
            manifest = json.loads((runtime / "manifest.json").read_text())
            self.assertEqual(manifest["source_url"], url)
            self.assertEqual(manifest["archive_sha256"], prepare.hashlib.sha256(archive.getvalue()).hexdigest())
            self.assertEqual(manifest["executable_sha256"], prepare.sha256(runtime / "chrome-win64/chrome.exe"))
            self.assertEqual(manifest["authenticode"]["status"], "NotSigned")

    def test_signature_failure_preserves_existing_runtime(self):
        version = "153.0.8010.36"
        url = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip"
        metadata = json.dumps({"channels": {"Stable": {"version": version, "downloads": {"chrome": [{"platform": "win64", "url": url}]}}}}).encode()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("chrome-win64/chrome.exe", b"MZtest")
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime"
            runtime.mkdir()
            original = runtime / "original.txt"
            original.write_text("preserve")
            with patch.object(prepare.urllib.request, "build_opener") as opener, patch.object(prepare, "ensure_not_running"), patch.object(prepare, "verify_signature", side_effect=ValueError("invalid signature")):
                opener.return_value.open.side_effect = [io.BytesIO(metadata), google_hash_response(archive.getvalue()), io.BytesIO(archive.getvalue())]
                with self.assertRaisesRegex(ValueError, "invalid signature"):
                    prepare.prepare_runtime(runtime)
            self.assertEqual(original.read_text(), "preserve")

    def test_live_runtime_update_is_refused(self):
        with patch.object(prepare, "powershell", return_value="1"):
            with self.assertRaisesRegex(RuntimeError, "Close the portable Chrome"):
                prepare.ensure_not_running(Path.cwd() / "runtime")

    def test_authenticode_accepts_unsigned_cft_or_valid_google_only(self):
        cases = [
            ("NotSigned", None, True),
            ("Valid", "CN=Google LLC, O=Google LLC, C=US", True),
            ("Valid", "CN=Other Publisher, O=Google LLC", False),
            ("HashMismatch", "CN=Google LLC", False),
            ("NotTrusted", "CN=Google LLC", False),
            ("UnknownError", None, False),
        ]
        for status, subject, accepted in cases:
            result = {"status": status, "subject": subject}
            with self.subTest(status=status, subject=subject), patch.object(prepare, "powershell", return_value=json.dumps(result)):
                if accepted:
                    self.assertEqual(prepare.verify_signature(Path("chrome.exe")), result)
                else:
                    with self.assertRaises(ValueError):
                        prepare.verify_signature(Path("chrome.exe"))

    def test_powershell_drops_inherited_module_path_and_stops_on_error(self):
        with patch.dict(prepare.os.environ, {"PSModulePath": "PowerShell7-only", "REMOTE_TEST": "preserved"}), patch.object(prepare.subprocess, "run") as run:
            run.return_value.stdout = " result\n"
            self.assertEqual(prepare.powershell("Write-Output result"), "result")
            arguments = run.call_args
            self.assertTrue(arguments.args[0][-1].startswith("$ErrorActionPreference='Stop'; "))
            self.assertNotIn("PSMODULEPATH", {key.upper() for key in arguments.kwargs["env"]})
            self.assertEqual(arguments.kwargs["env"]["REMOTE_TEST"], "preserved")
            run.side_effect = prepare.subprocess.CalledProcessError(1, "powershell.exe", stderr="module load failed")
            with self.assertRaisesRegex(RuntimeError, "module load failed"):
                prepare.powershell("Get-AuthenticodeSignature")

    def test_missing_google_checksum_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing its expected MD5"):
            prepare.storage_md5({"x-goog-hash": "crc32c=abc"})

    def test_transport_md5_mismatch_preserves_existing_runtime(self):
        version = "153.0.8010.36"
        url = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip"
        metadata = json.dumps({"channels": {"Stable": {"version": version, "downloads": {"chrome": [{"platform": "win64", "url": url}]}}}}).encode()
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime"
            runtime.mkdir()
            original = runtime / "original.txt"
            original.write_text("preserve")
            with patch.object(prepare.urllib.request, "build_opener") as opener, patch.object(prepare, "ensure_not_running"), patch.object(prepare, "extract_runtime") as extract:
                opener.return_value.open.side_effect = [io.BytesIO(metadata), google_hash_response(b"expected"), io.BytesIO(b"damaged")]
                with self.assertRaisesRegex(ValueError, "does not match Google storage MD5"):
                    prepare.prepare_runtime(runtime)
                extract.assert_not_called()
            self.assertEqual(original.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
