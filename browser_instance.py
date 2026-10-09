"""Forward launches to the process that owns this user's browser profile."""
import hashlib
import json
import os
import time

from PyQt6.QtCore import QLockFile, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket


MAX_REQUEST_BYTES = 256 * 1024


def valid_launch_url(value):
    if not isinstance(value, str) or len(value) > 32768:
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    url = QUrl(value, QUrl.ParsingMode.StrictMode)
    if not url.isValid():
        return False
    if url.scheme() in {"http", "https"}:
        return bool(url.host())
    return value == "about:blank" or (url.isLocalFile() and bool(url.path()))


class BrowserInstance(QObject):
    url_received = pyqtSignal(str)

    def __init__(self, data_dir, parent=None):
        super().__init__(parent)
        os.makedirs(data_dir, exist_ok=True)
        identity = os.path.normcase(os.path.realpath(data_dir)).encode("utf-8")
        self.name = "MiniBrowser-" + hashlib.sha256(identity).hexdigest()
        self.lock = QLockFile(os.path.join(data_dir, "instance.lock"))
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.connections = set()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept_connections)

    def start_or_forward(self, url):
        if url is not None and not valid_launch_url(url):
            raise ValueError("Unsupported launch address.")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.lock.tryLock(0):
                # Only the lock owner may remove a stale local socket.
                QLocalServer.removeServer(self.name)
                if not self.server.listen(self.name):
                    self.lock.unlock()
                    raise OSError("Could not listen for browser links.")
                return True
            if self.lock.error() != QLockFile.LockError.LockFailedError:
                raise OSError("Could not lock the browser profile folder.")
            socket = QLocalSocket()
            socket.connectToServer(self.name)
            if not socket.waitForConnected(100):
                socket.abort()
                time.sleep(0.05)
                continue
            try:
                message = json.dumps(url or "", ensure_ascii=False).encode("utf-8") + b"\n"
                if socket.write(message) != len(message):
                    raise OSError("Could not send the address to MiniBrowser.")
                socket.flush()
                reply = bytearray()
                ack_deadline = time.monotonic() + 10
                while b"\n" not in reply and time.monotonic() < ack_deadline:
                    if not socket.bytesAvailable() and not socket.waitForReadyRead(100):
                        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                            break
                        continue
                    reply.extend(bytes(socket.readAll()))
                    if len(reply) > 16:
                        break
                if reply != b"OK\n":
                    raise OSError("The running MiniBrowser did not confirm the address. Try again after it responds.")
                return False
            finally:
                socket.abort()
        raise OSError("MiniBrowser is already starting or is not responding. Try again shortly.")

    def accept_connections(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            # Keep Python wrappers and their signal callbacks alive until disconnect.
            self.connections.add(socket)
            socket.disconnected.connect(lambda s=socket: self.connections.discard(s))
            socket.setReadBufferSize(MAX_REQUEST_BYTES + 1)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(socket.abort)
            timer.start(5000)
            socket.disconnected.connect(socket.deleteLater)
            buffer = bytearray()
            socket.readyRead.connect(lambda s=socket, b=buffer: self.read_request(s, b))
            self.read_request(socket, buffer)

    def read_request(self, socket, buffer):
        if socket.property("handled"):
            return
        buffer.extend(bytes(socket.readAll()))
        if len(buffer) > MAX_REQUEST_BYTES:
            socket.abort()
            return
        if b"\n" not in buffer:
            return
        socket.setProperty("handled", True)
        try:
            value = json.loads(buffer.decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            socket.abort()
            return
        if value != "" and not valid_launch_url(value):
            socket.abort()
            return
        self.url_received.emit(value)
        socket.write(b"OK\n")
        socket.flush()
        # Windows can discard unread pipe data; the client closes after reading the ACK.

    def close(self):
        self.server.close()
        self.lock.unlock()
