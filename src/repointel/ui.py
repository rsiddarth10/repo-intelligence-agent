"""A web page on this computer that runs the commands and shows their progress."""

import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from repointel.processes import Group
from repointel.workspace import remove_folder

HOST = "127.0.0.1"
TOKEN_HEADER = "X-Repointel-Token"
MAX_REQUEST = 100_000
HEARTBEAT = 1.0  # seconds; also how soon a closed page is noticed
CLOSE_LIMIT = 60.0  # seconds, in case a folder can't be removed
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
        self._running: dict[Group, str] = {}  # with the temporary folder of each
        self._changed = threading.Condition()
        self._busy = 0  # threads that are starting or ending a command
        self._closed = False

    @contextmanager
    def _at_work(self) -> Iterator[None]:
        """Keep close() from returning, because the program ends then and its threads with it."""
        with self._changed:
            self._busy += 1
        try:
            yield
        finally:
            with self._changed:
                self._busy -= 1
                self._changed.notify_all()

    def start(self, arguments: list[str]) -> Group:
        with self._at_work():
            if self._closed:
                raise BadRequest(STOPPED)
            # Whatever a stopped command leaves behind is removed with this folder.
            temporary = tempfile.mkdtemp(prefix="repointel-ui-")
            try:
                listed = Path(temporary, "arguments.json")
                listed.write_text(json.dumps(arguments), encoding="utf-8")
                with self._changed:
                    if self._closed:
                        raise BadRequest(STOPPED)
                    group = Group(
                        [*self.program, "--arguments", str(listed)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        text=True, encoding="utf-8", errors="replace",
                        env={**os.environ, "TEMP": temporary, "TMP": temporary, "TMPDIR": temporary},
                    )  # fmt: skip
                    self._running[group] = temporary
            except BaseException:
                _remove(temporary)
                raise
            return group

    def end(self, group: Group) -> None:
        with self._at_work():
            with self._changed:
                temporary = self._running.pop(group, None)
            if temporary is not None:  # otherwise another thread is ending it
                group.stop()
                _remove(temporary)

    def close(self) -> None:
        """Stop everything, and wait until it is cleaned up."""
        with self._changed:
            self._closed = True
            running = list(self._running)
        for group in running:
            self.end(group)
        with self._changed:
            self._changed.wait_for(lambda: self._busy == 0, CLOSE_LIMIT)


def _remove(folder: str) -> None:
    # Windows can keep files busy for a moment after their program has ended.
    for _ in range(20):
        try:
            remove_folder(folder)
        except OSError:
            if not os.path.exists(folder):
                return
            time.sleep(0.25)
        else:
            return


def run_command(runs: Runs, arguments: list[str]) -> Iterator[dict[str, Any] | None]:
    """Yield progress and then the outcome. None means that nothing happened for a moment.

    Closing the iterator stops the command and everything it started.
    """
    group = runs.start(arguments)
    process = group.process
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

    readers = [threading.Thread(target=read, daemon=True) for read in (read_progress, read_output)]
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
        runs.end(group)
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

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), ConnectionError):  # pages can close at any time
            super().handle_error(request, client_address)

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
            while True:
                try:
                    event = next(events)
                except StopIteration:
                    break
                except BadRequest as error:
                    event = {"result": None, "error": str(error)}
                except OSError as error:
                    event = {"result": None, "error": f"The command could not be started: {error}"}
                # An empty line shows whether the page is still there.
                line = json.dumps(event) if event else ""
                self.wfile.write(line.encode() + b"\n")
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
