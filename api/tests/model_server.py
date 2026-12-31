"""A small web server that answers like a chat-completions service, and keeps what it was sent."""

import contextlib
import json
import socket
import ssl
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


@dataclass
class Sent:
    path: str
    headers: dict[str, str]
    body: Any


@dataclass
class Server:
    port: int = 0
    sent: list[Sent] = field(default_factory=list[Sent])
    # What it was asked to connect to, when it is used as a proxy.
    tunnels: list[str] = field(default_factory=list[str])
    passes_on: bool = False
    closed: threading.Event = field(default_factory=threading.Event)
    # The status, more headers and the body, for each request.
    answer: Callable[[Sent], tuple[int, dict[str, str], bytes]] = lambda _: reply("{}")


def reply(text: str, **choice: Any) -> tuple[int, dict[str, str], bytes]:
    one = {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"} | choice
    return 200, {}, json.dumps({"choices": [one]}).encode()


def _pass_on(one: socket.socket, other: socket.socket) -> None:
    with contextlib.suppress(OSError):
        while data := one.recv(65_536):
            other.sendall(data)
        other.shutdown(socket.SHUT_WR)


@contextmanager
def serve(certificate: Path | None = None) -> Generator[Server]:
    server = Server()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            headers = {name.lower(): value for name, value in self.headers.items()}
            server.sent.append(Sent(self.path, headers, json.loads(body)))
            status, more, content = server.answer(server.sent[-1])
            self.send_response(status)
            for name, value in more.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_CONNECT(self) -> None:
            """As a company proxy does: it passes on what it cannot read."""
            server.tunnels.append(self.path)
            host, port = self.path.split(":")
            if not server.passes_on:
                self.send_error(403)
                return
            with socket.create_connection((host, int(port))) as far:
                self.send_response(200)
                self.end_headers()
                for one, other in ((far, self.connection), (self.connection, far)):
                    threading.Thread(target=_pass_on, args=(one, other), daemon=True).start()
                server.closed.wait(10)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    class Quiet(ThreadingHTTPServer):
        def handle_error(self, request: Any, client_address: Any) -> None:
            """The caller hung up, which is what some tests are about."""

    http = Quiet(("127.0.0.1", 0), Handler)
    if certificate:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate)
        http.socket = context.wrap_socket(http.socket, server_side=True)
    server.port = http.server_address[1]
    thread = threading.Thread(target=http.serve_forever, args=(0.02,))
    thread.start()
    try:
        yield server
    finally:
        server.closed.set()
        http.shutdown()
        thread.join()
        http.server_close()
