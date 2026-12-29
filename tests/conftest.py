"""Shared fixtures. Nothing here touches the network."""

import numpy as np
import pytest

from repointel.embedding import unit_rows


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
