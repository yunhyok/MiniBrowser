"""Offline fixtures for the Codex app-server transport and CLI discovery."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agy_transport
import codex_transport as transport
from test_agy_transport import QtPipeCase

APP_SERVER = r"""
import json, sys
from pathlib import Path
assert Path(sys.argv[0]).name == "app-server"
assert sys.argv[1:] == ["--listen", "stdio://"]
request = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
print(json.dumps({"id": request["id"], "result": request}))
print('{"method":"turn/started","params":{"turn":1}}')
print('{"id":"r1","method":"item/fileChange/requestApproval","params":{}}')
print('{"id":8,"error":{"code":-32601,"message":"unknown method"}}')
print('{"jsonrpc":"2.0","id":9,"result":null}', flush=True)
assert not sys.stdin.buffer.read()
Path("eof").touch()
"""


class CodexTransportTests(QtPipeCase):
    client_type = transport.CodexTransport
    module = transport
    finder = "find_codex"
    fixture_name = "app-server"

    def test_stdio_requests_notifications_and_rpc_errors(self):
        request = {"id": 7, "method": "initialize", "params": {"name": "한글 🔍\n두 줄"}}
        self.launch(APP_SERVER)
        self.wait_for(self.client.is_running)
        self.assertTrue(self.client.send(request))
        self.wait_for(lambda: len(self.replies) == 5)
        self.assertEqual(self.replies[0], {"id": 7, "result": request})
        self.assertEqual(self.replies[1]["method"], "turn/started")
        self.assertEqual(self.replies[2]["id"], "r1")
        self.assertEqual(self.replies[3]["error"]["code"], -32601)
        self.assertIsNone(self.replies[4]["result"])
        self.assertTrue(self.client.is_running())
        self.client.stop()
        self.wait_for(lambda: "stop" in self.events)
        self.assertEqual(self.events, ["start", "stop"])
        self.assertTrue((self.project / "eof").exists())

    def test_invalid_frames_are_terminal_and_redacted(self):
        for frame in (b'{"jsonrpc":"1.0","id":0,"result":null}', b'{"id":true,"result":"private"}',
                      b'{"id":2,"error":{"message":"private"}}', b'\xff', b'{"id":3'):
            with self.subTest(frame=frame):
                self.events.clear()
                self.launch(f"import sys\nsys.stdout.buffer.write({frame!r}+b'\\n')\nsys.stdout.flush()\nsys.stdin.read()")
                self.wait_for(lambda: "stop" in self.events)
                self.assertEqual(self.events, ["start", self.client.bad_frame, "stop"])
                self.assertFalse(self.replies)

    def test_disconnect_and_shutdown_after_restart(self):
        self.launch("import sys\nprint('private',file=sys.stderr)\nsys.exit(4)")
        self.wait_for(lambda: "stop" in self.events)
        self.assertEqual(len(self.events), 3)
        self.assertIn("Codex", self.events[1])
        self.assertNotIn("private", self.events[1])
        self.events.clear()
        self.launch("import sys\nsys.stdin.read()")
        self.wait_for(self.client.is_running)
        self.client.shutdown()
        self.assertFalse(self.client.is_running())
        self.assertEqual(self.events, ["start", "stop"])

    def test_oversize_send_and_receive(self):
        with patch.object(agy_transport, "MAX_LINE", 2048):
            self.launch("import sys\nsys.stdin.readline()\nprint('x'*2500,end='',flush=True)\nsys.stdin.read()")
            self.wait_for(self.client.is_running)
            self.assertFalse(self.client.send({"id": 1, "method": "x" * 2500}))
            self.assertTrue(self.client.send({"id": 2, "method": "test"}))
            self.wait_for(lambda: "stop" in self.events)
            self.assertEqual(len(self.events), 3)
            self.assertIn("크기", self.events[1])
            self.assertFalse(self.replies)

    def test_parent_thread_and_ipc_handles_do_not_reach_child(self):
        keys = ("CODEX_THREAD_ID", "CODEX_TURN_ID", "CODEX_SESSION_ID", "CODEX_CONVERSATION_ID",
                "VSCODE_IPC_HOOK", "VSCODE_IPC_HOOK_CLI")
        with patch.dict(os.environ, {**dict.fromkeys(keys, "test"), "CODEX_HOME": str(self.project)}):
            self.launch(f"""
import os, sys
assert not any(key in os.environ for key in {keys!r})
assert os.environ["CODEX_HOME"] == {str(self.project)!r}
print('{{"method":"isolated"}}', flush=True)
sys.stdin.read()
""")
            self.wait_for(lambda: self.replies or "stop" in self.events)
            self.assertEqual(self.replies, [{"method": "isolated"}])
            self.assertTrue(all(os.environ[k] == "test" for k in keys))
            self.client.shutdown()
            self.assertEqual(self.events, ["start", "stop"])


@unittest.skipUnless(os.name == "nt", "Windows Codex installation paths")
class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="설치 경로 ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.local = self.home / "Local"
        self.extensions = self.home / ".vscode/extensions"
        self.npm = self.home / "Roaming/npm/node_modules/@openai"
        env = patch.dict(os.environ, {
            "LOCALAPPDATA": str(self.local),
            "ProgramFiles": str(self.home / "Program Files"),
            "USERPROFILE": str(self.home),
            "APPDATA": str(self.home / "Roaming"),
            "PATH": str(self.home),
        })
        env.start()
        self.addCleanup(env.stop)
        machine = patch.object(transport.platform, "machine", return_value="AMD64")
        machine.start()
        self.addCleanup(machine.stop)

    @staticmethod
    def touch(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return str(path)

    def test_ignore_path_wrappers_and_unknown_subfolders(self):
        self.touch(self.home / "codex.exe")
        self.touch(self.local / "OpenAI/Codex/bin/codex.cmd")
        self.touch(self.local / "OpenAI/Codex/bin/project/codex.exe")
        self.touch(self.extensions / "openai.chatgpt-1.2.3-win32-x64.fake/bin/windows-x86_64/codex.exe")
        self.touch(self.home / "Roaming/npm/codex.cmd")
        self.assertEqual(transport.find_codex(), "")
        with patch.dict(os.environ, {"LOCALAPPDATA": "."}):
            self.assertEqual(transport.find_codex(), "")

    def test_reject_junction_from_installation_to_project(self):
        import _winapi

        project = self.home / "project"
        self.touch(project / "codex.exe")
        install = self.local / "OpenAI/Codex/bin"
        install.parent.mkdir(parents=True)
        _winapi.CreateJunction(str(project), str(install))
        self.assertTrue((install / "codex.exe").is_file())
        self.assertEqual(transport.find_codex(), "")

    def test_newest_desktop_binary_and_standalone_priority(self):
        folder = self.local / "OpenAI/Codex/bin"
        loose = self.touch(folder / "codex.exe")
        self.assertEqual(transport.find_codex(), loose)
        build = self.touch(folder / "abcd0123456789ef/codex.exe")
        os.utime(loose, (100, 100))
        self.assertEqual(transport.find_codex(), build)
        os.utime(build, (50, 50))
        self.assertEqual(transport.find_codex(), loose)
        install = self.touch(self.local / "Programs/OpenAI/Codex/bin/codex.exe")
        self.assertEqual(transport.find_codex(), install)

    def test_global_npm_and_numeric_vscode_precedence(self):
        vendor = "vendor/x86_64-pc-windows-msvc/codex/codex.exe"
        for root in ("codex", "codex-win32-x64", "codex/node_modules/@openai/codex-win32-x64"):
            npm = self.touch(self.npm / root / vendor)
            self.assertEqual(transport.find_codex(), npm)
        target = "bin/windows-x86_64/codex.exe"
        self.touch(self.extensions / "openai.chatgpt-26.9.75-win32-x64" / target)
        latest = self.touch(self.extensions / "openai.chatgpt-26.10.1-win32-x64" / target)
        self.touch(self.extensions / "openai.chatgpt-27.1.0-win32-arm64" / target)
        self.assertEqual(transport.find_codex(), latest)
        desktop = self.touch(self.local / "OpenAI/Codex/bin/codex.exe")
        self.assertEqual(transport.find_codex(), desktop)


if __name__ == "__main__":
    unittest.main()
