"""Exercise repeated local launches on ephemeral ports without touching a user's session."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

import pytest
import uvicorn

import run


def test_server_reuses_its_reserved_port_and_recognizes_repeat_launch(monkeypatch, capsys):
    original = uvicorn.Server.startup
    listening = threading.Event()
    active = {}
    builds = []
    monkeypatch.setattr(run, "build", lambda: builds.append("native"))
    monkeypatch.setattr(run, "build_frontend", lambda: builds.append("frontend"))

    async def start(server, sockets):
        active.update(server=server, port=sockets[0].getsockname()[1])
        await original(server, sockets=sockets)
        listening.set()

    monkeypatch.setattr(uvicorn.Server, "startup", start)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(run.serve, 0, True)
        try:
            assert listening.wait(10)
            port = active["port"]
            monkeypatch.setattr(run, "build", lambda: pytest.fail("Duplicate launch attempted a rebuild"))
            assert run.existing_service(port, False)
            run.serve(port, False)
            messages = capsys.readouterr().out
            assert "already running" in messages and f"http://127.0.0.1:{port}/docs" in messages
            assert builds == ["native", "frontend"]
        finally:
            if "server" in active:
                active["server"].should_exit = True
            task.result(timeout=10)


@pytest.mark.parametrize("page, is_dashboard", [
    (b"<title>Orderbook</title>", True),
    (b"<title>Different service</title>", False),
])
def test_busy_port_skips_build_and_only_links_to_orderbook(monkeypatch, capsys, page, is_dashboard):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            health = b'{"mode":"simulation","engine":"online","running":false}'
            body = health if self.path == "/api/health" else page
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    monkeypatch.setattr(run, "build", lambda: pytest.fail("Busy port must not trigger a build"))
    with HTTPServer((run.HOST, 0), Handler) as server:
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            if is_dashboard:
                run.serve(port, True)
                assert f"Open http://127.0.0.1:{port}/" in capsys.readouterr().out
            else:
                with pytest.raises(SystemExit, match="dashboard --port 8001"):
                    run.serve(port, True)
        finally:
            server.shutdown()
            thread.join()
