"""Turn text into vectors with a model that runs locally."""

import os
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

Vectors = npt.NDArray[np.float32]


class ModelUnavailable(Exception):
    """The embedding model can't be loaded, usually because it can't be downloaded."""


class Embedder(Protocol):
    """Vectors are rows of unit length."""

    @property
    def name(self) -> str: ...
    def embed_documents(self, texts: list[str]) -> Vectors: ...
    def embed_query(self, text: str) -> Vectors: ...


def cache_home() -> Path:
    """Where indexes and models are kept."""
    configured = os.environ.get("REPOINTEL_HOME")
    return Path(configured) if configured else Path.home() / ".cache" / "repointel"


def unit_rows(vectors: Vectors) -> Vectors:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.asarray(vectors / np.maximum(lengths, 1e-12), dtype=np.float32)


class LocalEmbedder:
    """A small ONNX model, downloaded on first use."""

    name = "BAAI/bge-small-en-v1.5"

    def __init__(self) -> None:
        from fastembed import TextEmbedding  # slow import, only needed here

        try:
            self._model = TextEmbedding(self.name, cache_dir=str(cache_home() / "models"))
        except Exception as error:  # the library raises many types for network and disk problems
            raise ModelUnavailable(str(error)) from error

    def embed_documents(self, texts: list[str]) -> Vectors:
        return unit_rows(np.array(list(self._model.embed(texts, batch_size=16)), dtype=np.float32))

    def embed_query(self, text: str) -> Vectors:
        vectors = np.array(list(self._model.query_embed(text)), dtype=np.float32)
        return np.asarray(unit_rows(vectors)[0], dtype=np.float32)
