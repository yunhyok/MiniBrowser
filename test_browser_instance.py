"""Cross-process launch routing, including concurrent and malformed requests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from browser_instance import valid_launch_url


PROBE = r'''
import gc, json, sys, time
from pathlib import Path
from PyQt6.QtCore import QCoreApplication, QTimer
from PyQt6.QtNetwork import QLocalSocket
from browser_instance import BrowserInstance
role, folder, value = sys.argv[1:]
app = QCoreApplication(['launch probe'])
instance = BrowserInstance(folder, app)
if role == 'gc_server':
    instance.server.newConnection.connect(gc.collect)
if role in {'raw', 'delayed'}:
    socket = QLocalSocket()
    socket.connectToServer(instance.name)
    assert socket.waitForConnected(2000)
    payload = bytes.fromhex(value)
    middle = len(payload) // 2
    socket.write(payload[:middle]); socket.flush()
    time.sleep(0.05)
    socket.write(payload[middle:]); socket.flush()
    if role == 'delayed':
        socket.waitForDisconnected(250)
        assert socket.state() == QLocalSocket.LocalSocketState.ConnectedState, 'Server closed before client consumed ACK'
    reply = bytearray()
    deadline = time.monotonic() + 2
    while b'\n' not in reply and time.monotonic() < deadline:
        if not socket.bytesAvailable():
            socket.waitForReadyRead(100)
        if socket.bytesAvailable():
            reply.extend(bytes(socket.readAll()))
        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            break
    print(reply.decode(), flush=True)
else:
    primary = instance.start_or_forward(value or None)
    print('PRIMARY' if primary else 'FORWARDED', flush=True)
    if primary and role in {'server', 'race', 'gc_server'}:
        def received(url):
            with open(Path(folder)/'received.jsonl', 'a', encoding='utf-8') as handle:
                handle.write(json.dumps(url) + '\n')
        instance.url_received.connect(received)
        if value:
            received(value)
        (Path(folder)/'ready').write_text('ready')
        QTimer.singleShot(2000 if role == 'race' else 20000, app.quit)
        app.exec()
instance.close()
'''


class BrowserInstanceTests(unittest.TestCase):
    def start(self, role, folder, value=""):
        process = subprocess.Popen(
            [sys.executable, "-c", PROBE, role, folder, value],
            cwd=Path(__file__).parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        def cleanup():
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=5)
        self.addCleanup(cleanup)
        process.probe_folder = folder
        return process

    def finish(self, process):
        stdout, stderr = process.communicate(timeout=15)
        if process.returncode:
            for name in ('received.jsonl',):
                path = Path(process.probe_folder) / name
                if path.exists():
                    stderr += '\n' + name + ':\n' + path.read_text(encoding='utf-8')
        self.assertEqual(process.returncode, 0, stderr)
        return stdout

    def wait_ready(self, process, folder):
        deadline = time.monotonic() + 10
        while not (Path(folder) / "ready").exists():
            if process.poll() is not None:
                self.fail(str(process.communicate()))
            if time.monotonic() > deadline:
                self.fail("Primary process never started")
            time.sleep(0.02)

    def test_concurrent_links_focus_and_untrusted_messages(self):
        with tempfile.TemporaryDirectory() as folder:
            owner = self.start("server", folder)
            try:
                self.wait_ready(owner, folder)
                urls = [f"https://example.org/auth?state={i}%2Bvalue&code=test" for i in range(4)]
                clients = [self.start("client", folder, url) for url in urls + [""]]
                for client in clients:
                    self.assertEqual(self.finish(client).strip(), "FORWARDED")
                fragmented = "http://localhost:54321/callback?state=sample"
                payload = (json.dumps(fragmented) + "\n").encode()
                self.assertEqual(self.finish(self.start("raw", folder, payload.hex())).strip(), "OK")
                for payload in (b'"javascript:alert(1)"\n', b'{"url":"https://example.org"}\n', b'123\n', b'\xff\n', b'"https://example.org"\n"https://other.example"\n'):
                    self.assertEqual(self.finish(self.start("raw", folder, payload.hex())).strip(), "")
                self.assertIsNone(owner.poll())
                received = [json.loads(line) for line in (Path(folder)/"received.jsonl").read_text().splitlines()]
                self.assertCountEqual(received, urls + ["", fragmented])
            finally:
                owner.terminate()
                owner.communicate(timeout=5)
            self.assertEqual(self.finish(self.start("client", folder)).strip(), "PRIMARY")

    def test_simultaneous_first_launch_has_only_one_profile_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            urls = ["https://example.org/first", "https://example.org/second"]
            clients = [self.start("race", folder, url) for url in urls]
            results = [self.finish(client).strip() for client in clients]
            self.assertCountEqual(results, ["PRIMARY", "FORWARDED"])
            received = [json.loads(line) for line in (Path(folder)/"received.jsonl").read_text().splitlines()]
            self.assertCountEqual(received, urls)

    def test_ack_survives_delayed_client_read(self):
        with tempfile.TemporaryDirectory() as folder:
            owner = self.start("server", folder)
            try:
                self.wait_ready(owner, folder)
                url = "https://example.org/callback?state=delayed"
                payload = (json.dumps(url) + "\n").encode()
                self.assertEqual(self.finish(self.start("delayed", folder, payload.hex())).strip(), "OK")
            finally:
                owner.terminate()
                owner.communicate(timeout=5)

    def test_pending_connection_survives_garbage_collection(self):
        with tempfile.TemporaryDirectory() as folder:
            owner = self.start("gc_server", folder)
            try:
                self.wait_ready(owner, folder)
                payload = (json.dumps("https://example.org/fragmented") + "\n").encode()
                self.assertEqual(self.finish(self.start("raw", folder, payload.hex())).strip(), "OK")
            finally:
                owner.terminate()
                owner.communicate(timeout=5)

    def test_launch_validation(self):
        for value in (None, [], {}, 1, "javascript:alert(1)", "data:text/html,hi", "https://", "https://example.org/\x00", "x" * 32769):
            self.assertFalse(valid_launch_url(value))
        for value in ("https://example.org/", "http://localhost:1234/callback", "file:///C:/test.html", "about:blank"):
            self.assertTrue(valid_launch_url(value))


if __name__ == "__main__":
    unittest.main()
