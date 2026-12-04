# Cases include "nginx protects pages assets and backends".
"""Exercise the actual Nginx authentication boundary without Docker or model calls."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler

import pytest


def test_initial_login_is_generated_once(tmp_path):
    script = Path(__file__).resolve().parents[1] / "deployment/setup-web-auth.py"
    command = [sys.executable, str(script), "--initialize", str(tmp_path)]
    first = subprocess.run(command, capture_output=True, text=True, check=True)
    saved = (tmp_path / "client.json").read_bytes()
    login = json.loads(saved)
    assert login["username"] == "memstara"
    assert len(login["password"]) >= 32
    assert login["password"] not in first.stdout + first.stderr
    assert (tmp_path / "htpasswd").read_text().startswith("memstara:")
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert (tmp_path / "client.json").read_bytes() == saved


def test_nginx_protects_pages_assets_and_backends(tmp_path):
    nginx = shutil.which("nginx")
    if not nginx:
        pytest.skip("Local nginx is needed for this integration test")
    root = Path(__file__).resolve().parents[1]
    setup = runpy.run_path(str(root / "deployment/setup-web-auth.py"))
    credentials = tmp_path / "auth"
    setup["configure"]("fixture", "fixture-password", credentials)
    assert "fixture-password" not in (credentials / "htpasswd").read_text()
    assert (credentials / "client.json").stat().st_mode & 0o777 == 0o600
    assert json.loads((credentials / "client.json").read_text())["username"] == "fixture"

    release_progress = threading.Event()
    progress_finished = threading.Event()
    class Backend(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.headers.get("Authorization") is None
            if self.path == '/api/experiments/prepare-download?probe=1':
                self.send_response(200)
                self.send_header('Content-Type', 'application/x-ndjson')
                self.end_headers()
                self.wfile.write(b'{"type":"progress"}\n')
                self.wfile.flush()
                release_progress.wait(3)
                progress_finished.set()
                self.wfile.write(b'{"type":"ready"}\n')
                return
            if self.path == '/api/experiments/linked-download?run_tags=fixture&format=complete':
                self.send_response(503)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"detail":"Export could not read execution registry."}')
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"pipelines": []}')

        def log_message(self, *args):
            pass

    backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
    worker = threading.Thread(target=backend.serve_forever, daemon=True)
    worker.start()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    (tmp_path / "index.html").write_text("fixture UI")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/app.js").write_text("fixture asset")
    config = (root / "deployment/nginx.conf").read_text()
    config = config.replace("listen 80;", f"listen 127.0.0.1:{port};")
    config = config.replace("/usr/share/nginx/html", str(tmp_path))
    config = config.replace("/etc/nginx/memstara.htpasswd", str(credentials / "htpasswd"))
    for upstream in ("api:8000", "control:8072"):
        config = config.replace(upstream, f"127.0.0.1:{backend.server_port}")
    path = tmp_path / "nginx.conf"
    path.write_text(f"daemon off; master_process off; pid {tmp_path}/nginx.pid; "
                    f"error_log {tmp_path}/error.log; events {{}} http {{ access_log off; {config} }}")
    process = subprocess.Popen([nginx, "-p", str(tmp_path), "-c", str(path)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    opener = build_opener(ProxyHandler({}))

    def get(route, password=None):
        headers = {}
        if password is not None:
            headers["Authorization"] = "Basic " + base64.b64encode(f"fixture:{password}".encode()).decode()
        return opener.open(Request(f"http://127.0.0.1:{port}" + route, headers=headers), timeout=3)

    try:
        for _ in range(50):
            if process.poll() is not None:
                pytest.fail(process.stderr.read().decode())
            try:
                get("/")
            except HTTPError:
                break
            except URLError:
                time.sleep(0.05)
        for route in ("/", "/results", "/assets/app.js", "/control/health", "/control/pipelines",
                      "/api/discovery/questions", "/api/experiments/linked-download?run_tags=fixture&format=zip",
                      "/api/experiments/prepare-download?run_tags=fixture&format=zip",
                      "/api/experiments/prepared-file/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"):
            for password in (None, "incorrect"):
                with pytest.raises(HTTPError) as caught:
                    get(route, password)
                assert caught.value.code == 401
                assert 'Basic realm="Memstara"' in caught.value.headers["WWW-Authenticate"]
            with get(route, "fixture-password") as response:
                assert response.status == 200
        with pytest.raises(HTTPError) as failure:
            get('/api/experiments/linked-download?run_tags=fixture&format=complete', 'fixture-password')
        assert failure.value.code == 503
        assert json.loads(failure.value.read()) == {'detail': 'Export could not read execution registry.'}
        with get('/api/experiments/prepare-download?probe=1', 'fixture-password') as response:
            assert json.loads(response.readline()) == {'type': 'progress'}
            assert not progress_finished.is_set(), 'Nginx must forward progress before preparation finishes'
            release_progress.set()
            assert json.loads(response.readline()) == {'type': 'ready'}
    finally:
        release_progress.set()
        process.terminate()
        process.wait(timeout=5)
        backend.shutdown()
        backend.server_close()
        worker.join(timeout=5)
