"""Prepare an experimental, manually updated CfT runtime for a local personal build.

This downloads from Google; it does not establish permission to redistribute Chrome.
Run again to check Stable. Close the portable browser before replacing its runtime.
"""

from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.request
import zipfile


METADATA_URL = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json"
RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"
MAX_DOWNLOAD = 600 * 1024 * 1024


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        raise ValueError("Unexpected download redirect; runtime was not changed.")


def stable_download(metadata):
    stable = metadata["channels"]["Stable"]
    version = stable["version"]
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version):
        raise ValueError("Invalid Chrome Stable version.")
    url = next(item["url"] for item in stable["downloads"]["chrome"] if item["platform"] == "win64")
    expected = f"https://storage.googleapis.com/chrome-for-testing-public/{version}/win64/chrome-win64.zip"
    if url != expected:
        raise ValueError("Chrome download URL is not the expected official Google HTTPS URL.")
    return version, url


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def powershell(script):
    environment = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
    try:
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script],
            check=True, capture_output=True, text=True, env=environment,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=60,
        ).stdout.strip()
    except subprocess.CalledProcessError as error:
        detail = re.sub(r"\x1b\[[0-9;]*m", "", error.stderr or "").strip()
        raise RuntimeError(f"Windows PowerShell check failed: {detail[:600] or error.returncode}") from None


def verify_signature(executable):
    """CfT can be unsigned; reject damaged signatures and unexpected publishers."""
    quoted = str(executable).replace("'", "''")
    result = json.loads(powershell(
        f"$s=Get-AuthenticodeSignature -LiteralPath '{quoted}'; "
        "@{status=[string]$s.Status; subject=$s.SignerCertificate.Subject} | ConvertTo-Json -Compress"
    ))
    if result.get("status") == "NotSigned" and not result.get("subject"):
        return result
    if result.get("status") != "Valid" or not re.search(r"(?:^|,\s*)CN=Google LLC(?:,|$)", result.get("subject") or ""):
        raise ValueError("Portable Chrome has an invalid Authenticode status or unexpected publisher.")
    return result


def storage_md5(headers):
    values = headers.get_all("x-goog-hash", []) if hasattr(headers, "get_all") else [headers.get("x-goog-hash", "")]
    match = re.search(r"(?:^|,)\s*md5=([A-Za-z0-9+/]{22}==)(?:\s*,|\s*$)", ",".join(values))
    if not match:
        raise ValueError("Official Google storage response is missing its expected MD5 checksum.")
    return match[1]


def archive_md5(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, lambda: hashlib.md5(usedforsecurity=False))
    return base64.b64encode(digest.digest()).decode("ascii")


def ensure_not_running(runtime):
    quoted = str(runtime.resolve()).replace("'", "''") + "\\"
    result = powershell(
        f"$root='{quoted}'; "
        "$p=@(Get-CimInstance Win32_Process | Where-Object { "
        "$_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) }); "
        "$p.Count"
    )
    if int(result):
        raise RuntimeError("Close the portable Chrome windows before updating this runtime.")


def extract_runtime(archive, destination):
    """Validate the whole archive before writing any member."""
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > 10000 or sum(item.file_size for item in members) > 2 * 1024**3:
            raise ValueError("Chrome archive exceeds the extraction limit.")
        seen = set()
        for item in members:
            path = PurePosixPath(item.filename)
            parts = path.parts
            invalid_part = any(
                part in (".", "..") or any(char in part for char in ':<>"|?*')
                or any(ord(char) < 32 for char in part) or part.endswith((" ", "."))
                or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
                for part in parts
            )
            key = item.filename.rstrip("/").casefold()
            if (not parts or parts[0] != "chrome-win64" or path.is_absolute()
                    or item.orig_filename != item.filename or "\\" in item.filename
                    or str(path) != item.filename.rstrip("/") or invalid_part or key in seen
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError(f"Unsafe Chrome archive member: {item.filename!r}")
            seen.add(key)
        if "chrome-win64/chrome.exe" not in seen:
            raise ValueError("Chrome archive does not contain chrome.exe.")
        bundle.extractall(destination)
    executable = destination / "chrome-win64" / "chrome.exe"
    if not executable.is_file():
        raise ValueError("Chrome archive executable is missing.")
    return executable


def prepare_runtime(runtime=RUNTIME_DIR):
    runtime = Path(runtime).resolve()
    opener = urllib.request.build_opener(NoRedirects())
    with opener.open(METADATA_URL, timeout=60) as response:
        payload = response.read(2 * 1024 * 1024 + 1)
    if len(payload) > 2 * 1024 * 1024:
        raise ValueError("Chrome metadata exceeds the size limit.")
    version, url = stable_download(json.loads(payload))
    executable = runtime / "chrome-win64" / "chrome.exe"
    try:
        manifest = json.loads((runtime / "manifest.json").read_text(encoding="utf-8"))
        if (manifest["version"] == version and manifest["source_url"] == url
                and manifest["executable_sha256"] == sha256(executable)
                and manifest["authenticode"] == verify_signature(executable)
                and manifest["archive_md5"]):
            print(f"Verified existing Chrome for Testing {version}; Authenticode: {manifest['authenticode']['status']}: {runtime}")
            return runtime
    except (OSError, ValueError, KeyError, TypeError):
        pass

    runtime.parent.mkdir(parents=True, exist_ok=True)
    ensure_not_running(runtime)
    with opener.open(urllib.request.Request(url, method="HEAD"), timeout=60) as response:
        expected_md5 = storage_md5(response.headers)
    with tempfile.TemporaryDirectory(prefix=".remote-runtime-", dir=runtime.parent) as temporary:
        stage = Path(temporary)
        archive = stage / "chrome.zip"
        cached = runtime.parent / "build" / "chrome-official.zip"
        if cached.is_file() and cached.stat().st_size <= MAX_DOWNLOAD:
            shutil.copy2(cached, archive)
        if archive.exists() and archive_md5(archive) == expected_md5:
            print(f"Reusing local ZIP verified against Google storage: {cached}", flush=True)
        else:
            size = 0
            print(f"Downloading experimental Chrome for Testing {version} from Google...", flush=True)
            with opener.open(url, timeout=60) as response, archive.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD:
                        raise ValueError("Chrome download exceeds the size limit.")
                    output.write(chunk)
            if archive_md5(archive) != expected_md5:
                raise ValueError("Chrome archive does not match Google storage MD5; runtime was not changed.")
        prepared = stage / "prepared"
        prepared.mkdir()
        executable = extract_runtime(archive, prepared)
        authenticode = verify_signature(executable)
        manifest = {
            "version": version, "source_url": url, "metadata_url": METADATA_URL,
            "archive_sha256": sha256(archive), "archive_md5": expected_md5,
            "executable_sha256": sha256(executable), "authenticode": authenticode,
            "downloaded_at": datetime.fromtimestamp(archive.stat().st_mtime, timezone.utc).isoformat(),
            "purpose": "Experimental local personal testing; manual updates; redistribution not established",
        }
        (prepared / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        ensure_not_running(runtime)
        previous = stage / "previous"
        if runtime.exists():
            runtime.rename(previous)
        try:
            prepared.rename(runtime)
        except OSError:
            if previous.exists():
                previous.rename(runtime)
            raise
    print(f"Prepared Chrome for Testing {version}; Authenticode: {authenticode['status']}: {runtime}")
    return runtime


if __name__ == "__main__":
    try:
        prepare_runtime()
    except (OSError, ValueError, KeyError, StopIteration, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Portable runtime preparation failed: {error}")
