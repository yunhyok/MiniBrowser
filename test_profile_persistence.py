import http.server
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest


PROBE_MODE_ENV = "MINIBROWSER_COOKIE_PROBE_MODE"
PROBE_DIR_ENV = "MINIBROWSER_COOKIE_PROBE_DIR"
PROBE_URL_ENV = "MINIBROWSER_COOKIE_PROBE_URL"
PROBE_COOKIE_NAME = "minibrowser_login_persistence_probe"
PROBE_COOKIE_VALUE = "persisted"
PROBE_STORAGE_KEY = "minibrowser_login_storage_probe"


def run_cookie_probe():
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    mode = os.environ[PROBE_MODE_ENV]
    probe_dir = os.environ[PROBE_DIR_ENV]
    probe_url = os.environ[PROBE_URL_ENV]
    os.environ["MINIBROWSER_APP_DATA_DIR"] = probe_dir
    import mini_browser

    # Qt WebEngine 6.11 requires a non-empty argv so Chromium can initialize
    # its base::CommandLine state.
    app = QApplication.instance() or QApplication([sys.executable])
    profile = mini_browser.create_persistent_profile(
        parent=app,
        storage_dir=os.path.join(probe_dir, "profile"),
        cache_dir=os.path.join(probe_dir, "cache"),
        storage_name="MiniBrowserPersistenceProbe",
    )
    window = mini_browser.MiniBrowser(probe_url + "/" + mode, profile=profile)
    page = window.current_browser().page()
    seen_session_state = []
    write_completed = []

    if mode not in {"write", "read"}:
        raise ValueError(f"Unknown probe mode: {mode}")

    def page_loaded(ok):
        if not ok:
            window.close()
            return
        if mode == "write":
            def storage_written(_value):
                write_completed.append(True)
                QTimer.singleShot(1500, window.close)

            page.runJavaScript(
                f"localStorage.setItem('{PROBE_STORAGE_KEY}', '{PROBE_COOKIE_VALUE}')",
                storage_written,
            )
            return

        def session_state_read(value):
            seen_session_state.append(str(value))
            window.close()

        page.runJavaScript(
            f"document.cookie + '\\n' + localStorage.getItem('{PROBE_STORAGE_KEY}')",
            session_state_read,
        )

    page.loadFinished.connect(page_loaded)
    QTimer.singleShot(10000, window.close)
    window.show()

    app.exec()
    matched = any(
        f"{PROBE_COOKIE_NAME}={PROBE_COOKIE_VALUE}" in value
        and value.endswith("\n" + PROBE_COOKIE_VALUE)
        for value in seen_session_state
    )
    mini_browser.finalize_browser_session(app, window, profile)
    if mode == "write":
        completed = bool(write_completed)
        print(f"COOKIE_WRITE_REQUESTED={int(completed)}", flush=True)
        return 0 if completed else 3
    print("COOKIE_PERSISTED=1" if matched else "COOKIE_PERSISTED=0", flush=True)
    return 0 if matched else 2


class BrowserProfilePersistenceTests(unittest.TestCase):
    class CookieHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path == "/write":
                self.send_header(
                    "Set-Cookie",
                    f"{PROBE_COOKIE_NAME}={PROBE_COOKIE_VALUE}; "
                    "Max-Age=604800; Path=/; SameSite=Lax",
                )
            body = b"<!doctype html><title>cookie probe</title>cookie probe"
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            pass

    def run_phase(self, mode, probe_dir, probe_url):
        environment = os.environ.copy()
        environment[PROBE_MODE_ENV] = mode
        environment[PROBE_DIR_ENV] = probe_dir
        environment[PROBE_URL_ENV] = probe_url
        environment.setdefault("QT_QPA_PLATFORM", "offscreen")
        environment.setdefault("QT_OPENGL", "software")
        environment.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        return subprocess.run(
            [sys.executable, os.path.abspath(__file__)],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            env=environment,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

    def test_cookie_and_local_storage_survive_clean_process_restart(self):
        server = socketserver.ThreadingTCPServer(
            ("127.0.0.1", 0), self.CookieHandler
        )
        server.daemon_threads = True
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        probe_url = f"http://127.0.0.1:{server.server_address[1]}"

        try:
            with tempfile.TemporaryDirectory() as probe_dir:
                write_result = self.run_phase("write", probe_dir, probe_url)
                self.assertEqual(
                    write_result.returncode,
                    0,
                    msg=(
                        f"write stdout={write_result.stdout!r} "
                        f"stderr={write_result.stderr!r}"
                    ),
                )

                read_result = self.run_phase("read", probe_dir, probe_url)
                self.assertEqual(
                    read_result.returncode,
                    0,
                    msg=(
                        f"read stdout={read_result.stdout!r} "
                        f"stderr={read_result.stderr!r}"
                    ),
                )
                self.assertIn("COOKIE_PERSISTED=1", read_result.stdout)
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=5)


if __name__ == "__main__":
    if os.environ.get(PROBE_MODE_ENV):
        raise SystemExit(run_cookie_probe())
    unittest.main()
