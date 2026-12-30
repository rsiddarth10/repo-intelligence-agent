import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from repointel import cli, ui
from repointel.ui import TOKEN_HEADER, BadRequest, Server, command_line

run = CliRunner().invoke


@pytest.fixture
def server():
    with Server(0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def send(server, method="POST", path="/api/run", body=None, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=30)
    sent = {TOKEN_HEADER: server.token, "Host": f"127.0.0.1:{server.server_port}"} | {
        name.replace("_", "-"): value for name, value in headers.items()
    }
    data = body if isinstance(body, bytes | None) else json.dumps(body)
    connection.request(method, path, data, {k: v for k, v in sent.items() if v is not None})
    return connection.getresponse()


def outcome(response):
    assert response.status == 200
    return [json.loads(line) for line in response.read().splitlines() if line]


def next_step(response):
    while not (line := response.readline().strip()):
        pass  # nothing happened for a moment
    return json.loads(line)["step"]


def script(server, tmp_path, code):
    """Let the server run this instead of the real commands."""
    path = tmp_path / "program.py"
    path.write_text(code)
    server.runs.program = (sys.executable, str(path))


ASK = {"command": "ask", "repo": ".", "question": "x"}


def test_F008_AC1_command_prints_the_address_and_opens_the_browser(monkeypatch):
    opened = []

    def serve(self):
        assert self.server_address[0] == "127.0.0.1"
        raise KeyboardInterrupt

    monkeypatch.setattr(Server, "serve_forever", serve)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    result = run(cli.app, ["ui", "--port", "0"])
    assert result.exit_code == 0, result.output
    assert opened[0].startswith("http://127.0.0.1:")
    assert opened[0] in result.stdout
    result = run(cli.app, ["ui", "--port", "0", "--no-browser"])
    assert "http://127.0.0.1:" in result.stdout
    assert len(opened) == 1


def test_F008_AC1_port_in_use(server):
    result = run(cli.app, ["ui", "--port", str(server.server_port), "--no-browser"])
    assert result.exit_code == 1
    assert f"Port {server.server_port} can't be used" in result.stderr


@pytest.mark.parametrize(
    ("request_", "expected"),
    [
        (
            {"command": "search", "repo": "shop", "query": "a b", "limit": 5, "no_vectors": True},
            ["search", "--json", "--limit=5", "--no-vectors", "--", "shop", "a b"],
        ),
        (
            {"command": "deps", "repo": "github.com/o/n", "file": "a.py", "ref": "v1"},
            ["deps", "--json", "--ref=v1", "--", "github.com/o/n", "a.py"],
        ),
        ({"command": "refs", "repo": "s", "symbol": "f"}, ["refs", "--json", "--", "s", "f"]),
        (
            {"command": "ask", "repo": "s", "question": "q", "effort": "low", "no_vectors": False},
            ["ask", "--json", "--effort=low", "--", "s", "q"],
        ),
        (
            {"command": "investigate", "repo": "s", "issue": 7},
            ["investigate", "--json", "--issue=7", "--", "s"],
        ),
        (
            {
                "command": "fix", "repo": "s", "bug": "b", "test_command": "pytest {tests}",
                "setup_command": "npm ci",
            },
            [
                "fix", "--json", "--test-command=pytest {tests}", "--setup-command=npm ci", "--",
                "s", "b",
            ],
        ),
    ],
)  # fmt: skip
def test_F008_AC2_requests_become_commands(request_, expected):
    assert command_line(request_) == expected


def test_F008_AC2_real_commands_run(server, write):
    root = str(write({"cart.py": "def total():\n    return 1\n", "a.py": "import cart\n"}))
    base = {"repo": root}
    search = {"command": "search", "query": "total", "no_vectors": True}
    found = outcome(send(server, body=base | search))[-1]
    assert found["error"] is None
    assert found["result"]["hits"][0]["path"] == "cart.py"
    deps = outcome(send(server, body=base | {"command": "deps", "file": "cart.py"}))[-1]
    assert deps["result"]["dependents"] == [{"path": "a.py", "steps": 1}]
    refs = outcome(send(server, body=base | {"command": "refs", "symbol": "total"}))[-1]
    assert refs["result"]["definitions"][0]["qualname"] == "total"


def test_F008_AC3_progress_arrives_while_the_command_runs(server, tmp_path):
    go = tmp_path / "go"
    script(
        server,
        tmp_path,
        "import os, sys, time\n"
        "print('  reading', file=sys.stderr, flush=True)\n"
        "print('\\rEmbedding 1/2\\rEmbedding 2/2', file=sys.stderr, flush=True)\n"
        f"while not os.path.exists({str(go)!r}): time.sleep(0.05)\n"
        "print('{\"answer\": 1}')\n",
    )
    response = send(server, body=ASK)
    steps = []
    while len(steps) < 3:
        if line := response.readline().strip():
            steps.append(json.loads(line)["step"])
    assert steps == ["reading", "Embedding 1/2", "Embedding 2/2"]
    go.touch()
    assert outcome(response) == [{"result": {"answer": 1}, "error": None}]


SLOW = """
import pathlib, subprocess, sys, tempfile, time
folder = pathlib.Path(tempfile.mkdtemp())
(folder / "copy.env").write_text("SECRET=1")
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(folder, file=sys.stderr, flush=True)
print(child.pid, file=sys.stderr, flush=True)
time.sleep(60)
"""


def is_running(pid):
    if sys.platform == "win32":
        listed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True
        )
        return str(pid) in listed.stdout
    stat = Path(f"/proc/{pid}/stat")
    return stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"


@pytest.mark.parametrize("how", ["page", "server"])
def test_F008_AC3_stopping_ends_everything_and_removes_temporary_files(server, tmp_path, how):
    script(server, tmp_path, SLOW)
    response = send(server, body=ASK)
    folder, child = (next_step(response) for _ in range(2))
    assert (Path(folder) / "copy.env").exists()
    assert is_running(int(child))
    if how == "page":
        response.close()
    else:
        server.runs.close()
    wait_until_gone(int(child), Path(folder))
    assert Path(folder).parent != Path(tempfile.gettempdir())


def wait_until_gone(pid, folder):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and (is_running(pid) or folder.exists()):
        time.sleep(0.2)
    assert not is_running(pid)
    assert not folder.exists()


ORPHAN = """
import pathlib, subprocess, sys, tempfile, time
folder = tempfile.mkdtemp()
long = "import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid)"
helper = subprocess.run([sys.executable, "-c", long], cwd=folder, stdout=open(folder + "/pid", "w"))
print(folder, file=sys.stderr, flush=True)
print(pathlib.Path(folder, "pid").read_text(), file=sys.stderr, flush=True)
time.sleep(60)
"""


def test_F008_AC3_stopping_ends_processes_whose_parent_is_gone(server, tmp_path):
    script(server, tmp_path, ORPHAN)
    response = send(server, body=ASK)
    folder, pid = (next_step(response) for _ in range(2))
    assert is_running(int(pid))
    response.close()
    wait_until_gone(int(pid), Path(folder))


def test_F008_AC3_stopping_ends_the_test_command(server, tmp_path, write):
    """It has a session of its own on Linux and macOS, so only the command can end it."""
    command = f'"{sys.executable}" -c "import os, sys, time; open(sys.argv[1], \'w\').write(str(os.getpid())); time.sleep(60)"'
    code = f"""
import signal, sys
from pathlib import Path
from repointel.__main__ import stop
from repointel.workspace import Workspace
signal.signal(signal.SIGTERM, stop)
with Workspace(Path({str(write({"a.py": "x = 1"}))!r})) as workspace:
    print(workspace.folder, file=sys.stderr, flush=True)
    workspace.run({command!r} + ' "' + {str(tmp_path / "pid")!r} + '"')
"""
    script(server, tmp_path, code)
    response = send(server, body=ASK)
    folder = Path(next_step(response))
    pid = tmp_path / "pid"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not (pid.exists() and pid.read_text()):
        time.sleep(0.1)
    assert is_running(int(pid.read_text()))
    response.close()
    wait_until_gone(int(pid.read_text()), folder)


def test_F008_AC3_closing_waits_for_a_command_that_is_being_stopped(server, tmp_path, monkeypatch):
    removing, removed = threading.Event(), []

    def slow(folder, remove=ui.remove_folder):
        removing.set()
        time.sleep(1)
        remove(folder)
        removed.append(folder)

    monkeypatch.setattr(ui, "remove_folder", slow)
    script(server, tmp_path, SLOW)
    response = send(server, body=ASK)
    next_step(response)
    response.close()
    assert removing.wait(20)
    server.runs.close()
    assert removed


def test_F008_AC8_long_text_reaches_the_command(server, write):
    symbol = "x" * 99_000
    request_ = {"command": "refs", "repo": str(write({"a.py": "y = 1"})), "symbol": symbol}
    assert symbol in outcome(send(server, body=request_))[-1]["error"]


def test_F008_AC8_a_command_that_cant_start_is_reported(server, tmp_path):
    server.runs.program = (str(tmp_path / "missing"),)
    (event,) = outcome(send(server, body=ASK))
    assert event["error"].startswith("The command could not be started: ")


def test_F008_AC3_nothing_starts_after_the_server_stopped(server):
    server.runs.close()
    assert outcome(send(server, body=ASK)) == [{"result": None, "error": ui.STOPPED}]


@pytest.mark.parametrize("token", [None, "", "wrong", "\xe9"])
def test_F008_AC4_requests_need_the_secret(server, monkeypatch, token):
    monkeypatch.setattr(ui, "run_command", lambda *_: pytest.fail("ran"))
    response = send(server, body=ASK, **{TOKEN_HEADER: token})
    assert response.status == 403
    assert server.token not in response.read().decode()


def test_F008_AC4_secret_is_new_each_time_and_not_in_the_page(server):
    with Server(0) as other:
        assert other.token != server.token
    page = send(server, "GET", "/", **{TOKEN_HEADER: None})
    assert page.status == 200
    assert server.token not in page.read().decode()


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_F008_AC4_foreign_host_names_are_refused(server, method):
    port = server.server_port
    for host in (f"evil.example:{port}", "127.0.0.1", "127.0.0.1:1", ""):
        assert send(server, method, "/", Host=host).status == 403
    assert send(server, "GET", "/", Host=f"localhost:{port}").status == 200


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"command": "index"}, "no such command"),
        ({"command": ["ask"]}, "no such command"),
        ({"pr": True}, "Unknown fields: pr"),
        ({"output": "x"}, "Unknown fields: output"),
        ({"test_command": "x"}, "Unknown fields: test_command"),
        ({"repo": " "}, "Enter a folder"),
        ({"repo": 5}, "must be strings"),
        ({"question": ""}, "question is missing"),
        ({"question": "a\0b"}, "can't be used"),
        ({"effort": 5}, "effort has the wrong type"),
        ({"no_vectors": "yes"}, "no_vectors has the wrong type"),
    ],
)
def test_F008_AC4_only_known_input_is_accepted(change, message):
    with pytest.raises(BadRequest, match=message):
        command_line(ASK | change)


def test_F008_AC4_input_cant_become_an_option():
    arguments = command_line(ASK | {"repo": "--pr", "question": "--help", "effort": "low --pr"})
    assert arguments == ["ask", "--json", "--effort=low --pr", "--", "--pr", "--help"]


@pytest.mark.parametrize(
    ("body", "status"), [(b"{", 400), (b"[" * 90_000, 400), (b"[]", 400), (b"x" * 100_001, 413)]
)
def test_F008_AC4_broken_requests_are_refused(server, body, status):
    assert send(server, body=body).status == status


def test_F008_AC4_scripts_from_elsewhere_are_forbidden(server):
    policy = send(server, "GET", "/").headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy
    assert "script-src 'self';" in policy
    assert "unsafe" not in policy
    assert "frame-ancestors 'none'" in policy


def test_F008_AC4_only_the_page_is_served(server):
    for path in ("/../cli.py", "/%2e%2e/cli.py", "/cli.py", "/api/run", "/..\\cli.py"):
        assert send(server, "GET", path).status == 404


def test_F008_AC4_modules_in_the_current_folder_are_not_loaded(server, tmp_path, monkeypatch):
    (tmp_path / "repointel.py").write_text("open('ran', 'w').close()\n")
    (tmp_path / "json.py").write_text("open('ran', 'w').close()\n")
    monkeypatch.chdir(tmp_path)
    outcome(send(server, body={"command": "refs", "repo": ".", "symbol": "x"}))
    assert not (tmp_path / "ran").exists()


def test_F008_AC6_page_cant_open_pull_requests_or_write_files():
    fix = {"command": "fix", "repo": "s", "bug": "b"}
    assert command_line(fix) == ["fix", "--json", "--", "s", "b"]
    for option in ("pr", "output"):
        with pytest.raises(BadRequest, match="Unknown fields"):
            command_line(fix | {option: "x"})


def test_F008_AC7_json_output(write):
    root = str(write({"cart.py": "import os\nimport tax\n\n\ndef total():\n    return tax.add()\n",
                      "tax.py": "def add():\n    return 1\n"}))  # fmt: skip
    result = run(cli.app, ["search", root, "total", "--no-vectors", "--json"])
    hit = json.loads(result.stdout)["hits"][0]
    assert (hit["path"], hit["start"], hit["name"]) == ("cart.py", 5, "total")
    assert hit["shares_words"] is True
    assert "return tax.add()" in hit["text"]
    result = run(cli.app, ["deps", root, "cart.py", "--json"])
    assert json.loads(result.stdout) == {
        "file": "cart.py",
        "imports": [{"path": "tax.py", "line": 2}],
        "external": ["os"],
        "dependents": [],
    }
    result = run(cli.app, ["refs", root, "add", "--json"])
    found = json.loads(result.stdout)
    definition = {"path": "tax.py", "start": 1, "end": 2, "kind": "function", "qualname": "add"}
    assert found["definitions"] == [definition]
    use = {"path": "cart.py", "line": 6, "scope": "total", "is_call": True, "targets": [definition]}
    assert found["references"] == [use]


def test_F008_AC8_the_commands_own_message_is_returned(server, tmp_path):
    missing = str(tmp_path / "missing")
    events = outcome(send(server, body={"command": "refs", "repo": missing, "symbol": "x"}))
    assert events[-1]["result"] is None
    assert "is not a folder or a GitHub URL" in events[-1]["error"]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (
            "import sys; print('{\"patch\": 1}'); print('Error: cut off\\nmore', file=sys.stderr); sys.exit(1)",
            {"result": {"patch": 1}, "error": "cut off\nmore"},
        ),
        ("print('{}'); raise SystemExit(1)", {"result": {}, "error": None}),
        ("raise SystemExit(3)", "exit code 3"),
    ],
)
def test_F008_AC8_result_and_error(server, tmp_path, code, expected):
    script(server, tmp_path, code)
    last = outcome(send(server, body=ASK))[-1]
    if isinstance(expected, str):
        assert expected in last["error"]
    else:
        assert last == expected


def test_F008_AC9_built_page_is_part_of_the_package(server):
    page = send(server, "GET", "/")
    assert page.headers["Content-Type"].startswith("text/html")
    html = page.read().decode()
    for name, kind in (("app.js", "text/javascript"), ("app.css", "text/css")):
        assert f'"/{name}"' in html
        asset = send(server, "GET", f"/{name}")
        assert asset.headers["Content-Type"].startswith(kind)
        assert len(asset.read()) > 1000
    assert os.path.dirname(ui.__file__) == os.path.dirname(cli.__file__)
