"""A web page on this computer that runs the commands and shows their progress."""

import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any
from urllib.parse import urlsplit

from repointel.workspace import kill_tree

HOST = "127.0.0.1"
TOKEN_HEADER = "X-Repointel-Token"
MAX_REQUEST = 100_000
HEARTBEAT = 1.0  # seconds; also how soon a closed page is noticed
STOPPED = "The server was stopped."

# The text each command takes, and its options. A page can use nothing else, so it can't open
# pull requests or write files.
COMMANDS: dict[str, tuple[str, dict[str, type]]] = {
    "search": ("query", {"limit": int, "no_vectors": bool, "ref": str}),
    "deps": ("file", {"ref": str}),
    "refs": ("symbol", {"ref": str}),
    "ask": ("question", {"effort": str, "no_vectors": bool, "ref": str}),
    "investigate": ("bug", {"issue": int, "effort": str, "no_vectors": bool, "ref": str}),
    "fix": (
        "bug",
        {
            "issue": int, "effort": str, "no_vectors": bool, "ref": str,
            "test_command": str, "setup_command": str,
        },
    ),
}  # fmt: skip
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self';"
    " img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none';"
    " frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class BadRequest(Exception):
    """The message is shown in the page."""


def command_line(request: object) -> list[str]:
    """The arguments for a request from the page."""
    command = request.get("command") if isinstance(request, dict) else None
    if not isinstance(request, dict) or not isinstance(command, str) or command not in COMMANDS:
        raise BadRequest("There is no such command.")
    subject, options = COMMANDS[command]
    unknown = request.keys() - {"command", "repo", subject, *options}
    if unknown:
        raise BadRequest(f"Unknown fields: {', '.join(sorted(unknown))}.")
    repo, text = request.get("repo", ""), request.get(subject, "")
    if not isinstance(repo, str) or not isinstance(text, str):
        raise BadRequest("The repository and the text must be strings.")
    if not repo.strip():
        raise BadRequest("Enter a folder or a GitHub URL.")
    if not text.strip() and request.get("issue") is None:
        raise BadRequest(f"The {subject} is missing.")
    arguments = [command, "--json"]
    for name, kind in options.items():
        value = request.get(name)
        if value is None or value is False or value == "":
            continue
        if type(value) is not kind:
            raise BadRequest(f"{name} has the wrong type.")
        flag = f"--{name.replace('_', '-')}"
        # One argument, so that a value can't turn into an option of its own.
        arguments.append(flag if value is True else f"{flag}={value}")
    arguments += ["--", repo.strip()]
    if text.strip():
        arguments.append(text.strip())
    if any("\0" in argument for argument in arguments):
        raise BadRequest("The text contains a character that can't be used.")
    return arguments


class Runs:
    """The commands that are running, so that they can be stopped with the server."""

    # -P: the folder the server was started in must not supply modules.
    program = (sys.executable, "-P", "-m", "repointel")

    def __init__(self) -> None:
        self._running: set[subprocess.Popen[str]] = set()
        self._lock = threading.Lock()
        self._closed = False

    def start(self, arguments: list[str], temporary: str) -> "subprocess.Popen[str]":
        with self._lock:
            if self._closed:
                raise BadRequest(STOPPED)
            process = subprocess.Popen(
                [*self.program, *arguments],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                # Whatever a stopped command leaves behind is removed with this folder.
                env={**os.environ, "TEMP": temporary, "TMP": temporary, "TMPDIR": temporary},
                start_new_session=os.name != "nt",
            )  # fmt: skip
            self._running.add(process)
        return process

    def end(self, process: "subprocess.Popen[str]") -> None:
        with self._lock:
            self._running.discard(process)
        if process.poll() is None:
            kill_tree(process)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            running = list(self._running)
        for process in running:
            self.end(process)


def run_command(runs: Runs, arguments: list[str]) -> Iterator[dict[str, Any] | None]:
    """Yield progress and then the outcome. None means that nothing happened for a moment.

    Closing the iterator stops the command and everything it started.
    """
    with tempfile.TemporaryDirectory(
        prefix="repointel-ui-", ignore_cleanup_errors=True
    ) as temporary:
        process = runs.start(arguments, temporary)
        lines: queue.Queue[str | None] = queue.Queue()
        output: list[str] = []

        def read_progress() -> None:
            assert process.stderr
            for line in process.stderr:
                lines.put(line.rstrip("\n"))
            lines.put(None)

        def read_output() -> None:
            assert process.stdout
            output.append(process.stdout.read())

        readers = [
            threading.Thread(target=read, daemon=True) for read in (read_progress, read_output)
        ]
        for reader in readers:
            reader.start()
        problem: list[str] = []
        try:
            while True:
                try:
                    line = lines.get(timeout=HEARTBEAT)
                except queue.Empty:
                    yield None
                    continue
                if line is None:
                    break
                if problem or line.startswith("Error: "):
                    problem.append(line)
                elif line.strip():
                    yield {"step": line.strip()}
            readers[1].join()
            code = process.wait()
        finally:
            runs.end(process)
            for reader in readers:
                reader.join(5)
        try:
            result = json.loads("".join(output))
        except ValueError:
            result = None
        error = "\n".join(problem).removeprefix("Error: ").strip() or None
        if result is None and error is None:
            error = f"The command stopped unexpectedly (exit code {code})."
    yield {"result": result, "error": error}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let a second server share the port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int) -> None:
        self.token = secrets.token_urlsafe(32)
        self.runs = Runs()  # before the next line, which calls server_close if it fails
        super().__init__((HOST, port), Handler)
        self.hosts = {f"{name}:{self.server_port}" for name in (HOST, "localhost")}

    @property
    def url(self) -> str:
        # Browsers don't send the part after #, so the secret stays out of requests and logs.
        return f"http://{HOST}:{self.server_port}/#{self.token}"

    def server_close(self) -> None:
        self.runs.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server: Server
    _was_read = False
    protocol_version = "HTTP/1.1"
    timeout = 30  # seconds a client may take to send or accept something

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _refuse(self, status: int, message: str) -> None:
        # Closing with unread data resets the connection, and the message would be lost.
        length = self.headers.get("Content-Length", "")
        if not self._was_read and length.isdecimal():
            self.rfile.read(min(int(length), 10 * MAX_REQUEST))
        self._send(status, "application/json", json.dumps({"error": message}).encode())

    def _is_our_host(self) -> bool:
        """A foreign name here means that another website's name was pointed at this computer."""
        if self.headers.get("Host", "").lower() in self.server.hosts:
            return True
        self._refuse(403, "Wrong host name.")
        return False

    def do_GET(self) -> None:
        if not self._is_our_host():
            return
        path = urlsplit(self.path).path
        assets = web_files()
        name = "index.html" if path == "/" else path.removeprefix("/")
        if name not in assets:
            self._refuse(404, "Not found.")
            return
        self._send(200, TYPES[os.path.splitext(name)[1]], assets[name])

    def do_POST(self) -> None:
        if not self._is_our_host():
            return
        given = self.headers.get(TOKEN_HEADER, "")
        if not secrets.compare_digest(given.encode(), self.server.token.encode()):
            self._refuse(403, "Open the page with the address that `repointel ui` printed.")
            return
        if self.path != "/api/run":
            self._refuse(404, "Not found.")
            return
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > MAX_REQUEST:
            self._refuse(413, "The request is too large.")
            return
        self._was_read = True
        try:
            arguments = command_line(json.loads(self.rfile.read(int(length))))
        except (ValueError, RecursionError):
            self._refuse(400, "The request can't be read.")
            return
        except BadRequest as error:
            self._refuse(400, str(error))
            return
        self._stream(arguments)

    def _stream(self, arguments: list[str]) -> None:
        self.close_connection = True
        self.send_response(200)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        self.end_headers()
        events = run_command(self.server.runs, arguments)
        try:
            for event in events:
                # An empty line shows whether the page is still there.
                self.wfile.write((json.dumps(event) if event else "").encode() + b"\n")
        except BadRequest as error:
            self.wfile.write(json.dumps({"result": None, "error": str(error)}).encode() + b"\n")
        except OSError:
            pass  # the page was closed or Stop was pressed
        finally:
            events.close()  # type: ignore[attr-defined]


def web_files() -> dict[str, bytes]:
    """The built page. Its source is in the web folder of the repository."""
    folder = files("repointel") / "web"
    return {
        item.name: item.read_bytes()
        for item in folder.iterdir()
        if os.path.splitext(item.name)[1] in TYPES
    }
