"""Shared fixtures. Nothing here touches the network."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import httpx2
import numpy as np
import pytest

from repointel.embedding import unit_rows


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """Run tests that import the Claude SDK on one worker, because importing it is slow."""
    for item in items:
        if "sdk_claude" in item.fixturenames:
            item.add_marker(pytest.mark.xdist_group("sdk"))


class FakeEmbedder:
    """Puts texts about the same topic close together, so tests control what 'meaning' is."""

    name = "fake"

    def __init__(self, topics: dict[str, int] | None = None, name: str = "fake") -> None:
        self.topics = topics or {}
        self.name = name
        self.embedded: list[str] = []
        self.fail_after: int | None = None

    def _vector(self, text: str) -> np.ndarray:
        vector = np.full(16, 0.01, dtype=np.float32)
        for word, axis in self.topics.items():
            if word in text:
                vector[axis] += 1
        return vector

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if self.fail_after is not None and len(self.embedded) >= self.fail_after:
            raise KeyboardInterrupt
        self.embedded.extend(texts)
        return unit_rows(np.stack([self._vector(t) for t in texts]))

    def embed_query(self, text: str) -> np.ndarray:
        return unit_rows(self._vector(text)[None, :])[0]


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("REPOINTEL_HOME", str(home))
    return home


@pytest.fixture
def write(tmp_path):
    """Create files in a repository folder: write({"a.py": "..."}) returns the folder."""
    root = tmp_path / "repo"
    root.mkdir()

    def _write(files: dict[str, str]):
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        return root

    return _write


def text(value: str) -> dict:
    return {"type": "text", "text": value}


def call(name: str, **arguments) -> dict:
    return {"type": "tool_use", "name": name, "input": arguments}


class ScriptedClaude:
    """Stands in for the SDK client: replays scripted turns and records the requests."""

    def __init__(self) -> None:
        self.script: list = []
        self.requests: list[dict] = []
        self.client = SimpleNamespace(
            beta=SimpleNamespace(messages=SimpleNamespace(stream=self._stream))
        )

    @contextmanager
    def _stream(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        blocks, stop = self._next()
        content = [
            SimpleNamespace(**block, id=f"call_{len(self.requests)}_{i}")
            for i, block in enumerate(blocks)
        ]
        usage = SimpleNamespace(
            input_tokens=10,
            output_tokens=5,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        message = SimpleNamespace(content=content, stop_reason=stop, usage=usage)
        yield SimpleNamespace(get_final_message=lambda: message)

    def _next(self):
        assert self.script, "Claude was called more often than the test expected"
        return self.script.pop(0)

    def then(self, *blocks: dict, stop: str | None = None) -> "ScriptedClaude":
        """Queue one reply made of these blocks."""
        uses_tools = any(b["type"] == "tool_use" for b in blocks)
        self.script.append((blocks, stop or ("tool_use" if uses_tools else "end_turn")))
        return self

    def results(self, request: int = -1) -> list[dict]:
        """The tool results in the last message of a request."""
        content = self.requests[request]["messages"][-1]["content"]
        return [block for block in content if block["type"] == "tool_result"]


class SdkClaude(ScriptedClaude):
    """The real SDK client talking to a scripted server, so requests are checked as sent."""

    def __init__(self) -> None:
        import anthropic

        super().__init__()
        transport = httpx2.MockTransport(self._respond)
        self.client = anthropic.Anthropic(
            api_key="test",
            max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=transport),
        )

    def then_fail(self, status: int) -> "ScriptedClaude":
        self.script.append(status)
        return self

    def _respond(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        reply = self._next()
        if isinstance(reply, int):
            error = {"type": "error", "error": {"type": "api_error", "message": "scripted"}}
            return httpx2.Response(reply, json=error)
        blocks, stop = reply
        usage = {"input_tokens": 10, "output_tokens": 5}
        message = {"id": "msg", "type": "message", "role": "assistant", "model": "claude-opus-5-6"}
        message |= {"content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
        events = [{"type": "message_start", "message": message}]
        for i, block in enumerate(blocks):
            if block["type"] == "tool_use":
                start = {**block, "id": f"call_{len(self.requests)}_{i}", "input": {}}
                delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
            elif block["type"] != "text":  # these arrive whole
                start, delta = block, None
            else:
                start = {**block, "text": ""}
                delta = {"type": "text_delta", "text": block["text"]}
            events.append({"type": "content_block_start", "index": i, "content_block": start})
            if delta:
                events.append({"type": "content_block_delta", "index": i, "delta": delta})
            events.append({"type": "content_block_stop", "index": i})
        end = {"stop_reason": stop, "stop_sequence": None}
        events.append({"type": "message_delta", "delta": end, "usage": {"output_tokens": 5}})
        events.append({"type": "message_stop"})
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


@pytest.fixture
def claude():
    return ScriptedClaude()


@pytest.fixture
def sdk_claude():
    return SdkClaude()
