from __future__ import annotations

import hashlib
import os
import re

import numpy as np

DIM = 384


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class HashEmbedder:
    """Local stand-in used when the CPU embedding model is not installed."""

    dim = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float32)
            for token in _tokens(text):
                digest = hashlib.sha256(token.encode()).digest()
                index = int.from_bytes(digest[:2], "little") % self.dim
                sign = 1.0 if digest[2] % 2 == 0 else -1.0
                vec[index] += sign
            norm = float(np.linalg.norm(vec))
            if norm:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors


class FastEmbedder:
    dim = DIM

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding("BAAI/bge-small-en-v1.5")

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for vec in self._model.embed(texts):
            array = np.asarray(vec, dtype=np.float32)
            if array.shape[0] != self.dim:
                raise RuntimeError(f"Expected {self.dim} dimensions, got {array.shape[0]}")
            vectors.append(array.tolist())
        return vectors


def make_embedder():
    if os.environ.get("VERA_EMBEDDER", "").lower() == "hash":
        return HashEmbedder()
    try:
        return FastEmbedder()
    except Exception:
        return HashEmbedder()
