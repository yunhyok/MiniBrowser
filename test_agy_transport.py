"""Exercise Qt's real stdio pipes via a fake local ACP command, offline."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import agy_transport as transport

ECHO = r"""
import json, sys, time
from pathlib import Path
sys.stderr.buffer.write(b"private-credential" * 65536)
sys.stderr.flush()
for line in sys.stdin.buffer:
    message = json.loads(line.decode("utf-8"))
    chunk = json.dumps(message, ensure_ascii=False).encode("utf-8")
    offset = chunk.index("한".encode("utf-8")) + 1
    sys.stdout.buffer.write(chunk[:offset])
    sys.stdout.buffer.flush()
    time.sleep(.04)
    sys.stdout.buffer.write(chunk[offset:] + b"\r\n" + chunk + b"\n")
    sys.stdout.buffer.flush()
Path("eof").touch()
"""


class QtPipeCase(unittest.TestCase):
    """Substitute Python for the executable and its first argument for a script."""

    client_type = transport.AcpTransport
    module = transport
    finder = "find_agy"
    fixture_name = "acp"

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["transport test"])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="테스트 CLI ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.client = self.client_type()
        self.addCleanup(self.client.deleteLater)
        self.addCleanup(self.client.shutdown)
        self.events = []
        self.replies = []
        self.client.started.connect(lambda: self.events.append("start"))
        self.client.received.connect(self.replies.append)
        self.client.failed.connect(self.events.append)
        self.client.stopped.connect(lambda: self.events.append("stop"))

    def launch(self, script):
        (self.project / self.fixture_name).write_text(script, encoding="utf-8")
        with patch.object(self.module, self.finder, return_value=sys.executable):
            self.client.start(str(self.project))

    def wait_for(self, predicate):
        end = time.monotonic() + 6
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(10)
        self.fail(f"Qt child timed out. Events {self.events!r}")


class TransportTests(QtPipeCase):
    def test_unicode_fragmented_multiple_frames_and_clean_eof(self):
        payload = {"jsonrpc": "2.0", "id": 9, "method": "session/prompt", "params": {"text": "한글 🔍\n다음 줄"}}
        self.assertFalse(self.client.send(payload))
        self.launch(ECHO)
        self.wait_for(self.client.is_running)
        self.assertFalse(self.client.send({"value": float("nan")}))
        self.assertFalse(self.client.send({"bad": object()}))
        with patch.object(transport, "MAX_LINE", 12):
            self.assertFalse(self.client.send(payload))
        self.assertTrue(self.client.send(payload))
        self.wait_for(lambda: len(self.replies) == 2)
        self.client.stop()
        self.client.stop()
        self.assertFalse(self.client.send(payload))
        self.wait_for(lambda: "stop" in self.events)
        self.assertTrue((self.project / "eof").exists())
        self.assertEqual(self.events, ["start", "stop"])
        self.assertEqual(self.replies, [payload, payload])

    def test_missing_cli_bad_directory_and_unlaunchable_program(self):
        for path, cwd in (("", str(self.project)), (sys.executable, ""), (sys.executable, "."),
                          (str(self.project / "no-such-application.exe"), str(self.project))):
            with self.subTest(path=path, cwd=cwd), patch.object(transport, "find_agy", return_value=path):
                self.events.clear()
                self.client.start(cwd)
                self.wait_for(lambda: "stop" in self.events)
                self.assertEqual(len(self.events), 2)
                self.assertNotIn("start", self.events)
                self.assertFalse(self.client.is_running())

    def test_reject_bad_frames_without_including_the_diagnostic(self):
        for frame in (b'{broken', b'\xff', b'{}', b'[]', b'{"id":2,"result":true}', b'{"jsonrpc":"2.0","method":5}',
                      b'{"jsonrpc":"2.0","id":2,"result":NaN}', b'{"jsonrpc":"2.0","id":2,"error":5}'):
            with self.subTest(frame=frame):
                self.events.clear()
                self.launch(f"import sys\nsys.stdout.buffer.write({frame!r}+b'\\n')\nsys.stdout.flush()\nsys.stdin.read()")
                self.wait_for(lambda: "stop" in self.events)
                self.assertEqual(self.events, ["start", transport.BAD_FRAME, "stop"])
                self.assertFalse(self.replies)

    def test_oversize_unterminated_record_stops_child(self):
        with patch.object(transport, "MAX_LINE", 2048):
            self.launch("import sys\nprint('x'*2500,end='',flush=True)\nsys.stdin.read()")
            self.wait_for(lambda: "stop" in self.events)
            self.assertEqual(len(self.events), 3)
            self.assertIn("크기", self.events[1])
            self.assertFalse(self.replies)

    def test_redacted_disconnect_and_restart_with_final_shutdown(self):
        self.launch('import sys\nprint("secret-token", file=sys.stderr)\nsys.exit(3)')
        self.wait_for(lambda: "stop" in self.events)
        self.assertEqual(len(self.events), 3)
        self.assertNotIn("secret-token", self.events[1])
        self.events.clear()
        self.launch("import sys\nsys.stdin.read()")
        self.wait_for(self.client.is_running)
        self.client.shutdown()
        self.client.shutdown()
        self.assertEqual(self.events, ["start", "stop"])

    def test_close_even_when_child_ignores_eof(self):
        self.launch('import time\nprint(\'{"jsonrpc":"2.0","method":"ready"}\', flush=True)\ntime.sleep(30)')
        self.wait_for(lambda: bool(self.replies))
        with patch.object(transport, "SHUTDOWN_MS", 150):
            self.client.stop()
            self.wait_for(lambda: "stop" in self.events)
        self.assertEqual(self.events, ["start", "stop"])

    def test_order_across_large_record_and_partial_final_frame(self):
        self.launch(r'''
import json
print(json.dumps({"jsonrpc":"2.0","id":"first","result":"x"*150000}))
print('{"jsonrpc":"2.0","id":42,"result":true}')
print('{"jsonrpc":"2.0","id":',end='',flush=True)
''')
        self.wait_for(lambda: "stop" in self.events)
        self.assertEqual([r["id"] for r in self.replies], ["first", 42])
        self.assertEqual(len(self.replies[0]["result"]), 150000)
        self.assertEqual(self.events, ["start", transport.BAD_FRAME, "stop"])

    def test_handlers_can_close_on_failure_and_reconnect_on_stopped(self):
        def reconnect():
            if self.events.count("stop") == 1:
                self.launch("import sys\nsys.stdin.read()")

        self.client.failed.connect(self.client.stop)
        self.client.stopped.connect(reconnect)
        self.launch('import sys\nsys.exit(1)')
        self.wait_for(lambda: self.events.count("start") == 2)
        self.client.shutdown()
        self.assertEqual(self.events[2:], ["stop", "start", "stop"])
        self.assertFalse(self.client.is_running())

    @unittest.skipUnless(os.name == "nt", "Windows CLI installation path")
    def test_path_cannot_shadow_official_cli(self):
        shadow = self.project / "agy.exe"
        shadow.touch()
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.project), "ProgramFiles": "",
                                     "PATH": str(self.project)}):
            self.assertEqual(transport.find_agy(), "")
            executable = self.project / "agy/bin/agy.exe"
            executable.parent.mkdir(parents=True)
            executable.touch()
            self.assertEqual(transport.find_agy(), str(executable))

    def test_child_environment_does_not_leak_bundled_dll_paths(self):
        values = {"_PYI_ARCHIVE_FILE": "bundle", "QT_PLUGIN_PATH": "qpa",
                  "PATH": os.pathsep.join([str(self.project / "Qt6/bin"), str(self.project) + "-tools"])}
        with patch.dict(os.environ, values), patch.object(sys, "_MEIPASS", str(self.project), create=True):
            env = transport._child_environment()
            self.assertFalse(env.contains("_PYI_ARCHIVE_FILE"))
            self.assertFalse(env.contains("QT_PLUGIN_PATH"))
            self.assertEqual(env.value("PATH"), str(self.project) + "-tools")
            self.assertEqual(os.environ["PATH"], values["PATH"])


if __name__ == "__main__":
    unittest.main()
