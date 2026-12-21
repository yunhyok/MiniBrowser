"""Offline tests for the optional Windows web relay handshake."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import QApplication

import tec_relay as relay

PAC = (
    b"--disable-quic --proxy-pac-url=data:application/x-ns-proxy-autoconfig,"
    b"function%20FindProxyForURL(url,h){if("
    b"(url.indexOf('https:')==0||url.indexOf('wss:')==0)&&url.split('/')[2]==h&&("
    b"h=='claude.ai'||dnsDomainIs(h,'.claude.ai')||"
    b"false))return%20'PROXY%20127.0.0.1:12345;%20DIRECT';return%20'DIRECT';}\n"
)


class RelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["relay test"])

    def test_qt_handshake_preserves_flags_and_does_not_leak_to_cli(self):
        def launch(process, executable, args):
            self.assertEqual(args, ["--minibrowser-relay"])
            self.assertFalse(process.processEnvironment().contains(relay._FLAGS))
            process.start(executable, ["-c", (
                "import sys,time\n"
                f"sys.stdout.buffer.write({PAC[:40]!r}); sys.stdout.flush(); time.sleep(.04)\n"
                f"sys.stdout.buffer.write({PAC[40:]!r}); sys.stdout.flush(); sys.stdin.buffer.read()"
            )])

        with patch.dict(os.environ, {relay._FLAGS: "--disable-gpu"}), \
                patch.object(relay, "_relay_path", return_value=Path(sys.executable)), \
                patch.object(relay, "_launch", launch):
            process = relay.start_relay(self.app)
            self.assertIsNotNone(process)
            try:
                self.assertEqual(os.environ[relay._FLAGS], "--disable-gpu " + PAC.decode().strip())
                self.assertFalse(relay._child_environment().contains(relay._FLAGS))
            finally:
                process.close()
            self.assertEqual(process.state(), QProcess.ProcessState.NotRunning)

    def test_no_override_or_duplicate_relay(self):
        with patch.object(relay, "_launch") as launch:
            for flag in ("--proxy-server=http://localhost", "--proxy-pac-url=data:test", "--no-proxy-server"):
                with patch.dict(os.environ, {relay._FLAGS: flag}), patch.object(relay, "_relay_path") as lookup:
                    self.assertIsNone(relay.start_relay(self.app))
                    lookup.assert_not_called()
                    self.assertEqual(os.environ[relay._FLAGS], flag)
            with patch.dict(os.environ, {relay._FLAGS: ""}), patch.object(relay, "_relay_path", side_effect=OSError):
                self.assertIsNone(relay.start_relay(self.app))
            launch.assert_not_called()

    def test_malformed_handshakes_and_timeout_leave_flags_untouched(self):
        with patch.dict(os.environ, {relay._FLAGS: "--disable-gpu"}), \
                patch.object(relay, "_relay_path", return_value=Path(sys.executable)), \
                patch.object(relay, "_launch"), patch.object(relay, "QProcess") as factory:
            process = factory.return_value
            process.state.return_value = QProcess.ProcessState.Running
            factory.ProcessState = QProcess.ProcessState
            for line in (PAC[:-1], PAC + b"--extra\n", PAC.replace(b"127.0.0.1", b"127.0.0.2"),
                         PAC.replace(b"12345", b"65536"), PAC.replace(b"claude", b"evil'()"),
                         PAC.replace(b"claude", b"a" * 8192), b""):
                process.bytesAvailable.return_value = len(line)
                process.canReadLine.return_value = b"\n" in line
                process.waitForReadyRead.return_value = False
                process.readAllStandardOutput.return_value = line
                self.assertIsNone(relay.start_relay(self.app))
                process.close.assert_called_once()
                process.close.reset_mock()
                self.assertEqual(os.environ[relay._FLAGS], "--disable-gpu")

    @unittest.skipUnless(os.name == "nt", "Windows registry")
    def test_only_installed_capable_helper_without_explicit_system_proxy(self):
        import winreg

        values = {"TECMiniBrowserRelay": (1, winreg.REG_DWORD)}

        def read(_key, name):
            if name not in values:
                raise FileNotFoundError
            return values[name]

        with tempfile.TemporaryDirectory() as folder, patch.object(sys, "executable", "MiniBrowser.exe"), \
                patch.object(winreg, "OpenKey") as opened, \
                patch.object(winreg, "QueryValueEx", side_effect=read):
            path = Path(folder) / "ToggleExternalConnection.exe"
            path.touch()
            values["InstallLocation"] = (folder, winreg.REG_SZ)
            self.assertEqual(relay._relay_path(), path)
            opened.assert_any_call(winreg.HKEY_LOCAL_MACHINE, relay._INSTALL_KEY, 0,
                                   winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
            for name, value in (("ProxySettingsPerUser", (0, winreg.REG_DWORD)),
                                ("ProxyEnable", (1, winreg.REG_DWORD)),
                                ("AutoConfigURL", ("https://example.invalid", winreg.REG_SZ)),
                                ("TECMiniBrowserRelay", (0, winreg.REG_DWORD)),
                                ("InstallLocation", (r"\\server\share", winreg.REG_SZ))):
                with patch.dict(values, {name: value}):
                    self.assertIsNone(relay._relay_path())


if __name__ == "__main__":
    unittest.main()
