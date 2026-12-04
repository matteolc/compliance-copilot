"""Local embeddings — no API key, no vendor.

Retrieval quality is near-parity with hosted embeddings for this corpus, and
keeping it local means Claude is the only external dependency in the stack.
The model loads lazily so importing this module stays cheap.
"""

import asyncio
from functools import lru_cache
from typing import TYPE_CHECKING

from .config import settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer


@lru_cache
def _model() -> "SentenceTransformer":
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings().embedding_model)


def _encode_sync(texts: list[str]) -> list[list[float]]:
    vectors = _model().encode(
        texts, normalize_embeddings=True, show_progress_bar=False
    )
    return [v.tolist() for v in vectors]


async def embed(texts: list[str]) -> list[list[float]]:
    """Encode off the event loop — sentence-transformers is sync and CPU-bound."""
    if not texts:
        return []
    return await asyncio.to_thread(_encode_sync, texts)
