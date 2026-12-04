"""Hybrid search over the clause corpus.

`clause.tsv` and `clause.embedding` were written at every ingest since 001
and read by nothing. These assertions are what makes them load-bearing.

The embeddings here are written by hand rather than produced by the stub
encoder, which returns the same vector for every text — fine for keeping
torch out of CI, useless for asserting that one clause ranks above another.
"""

import httpx
import pytest

from app import db, retrieval
from app.config import settings

from .conftest import TEST_TOKEN


def vector(*leading: float) -> str:
    """A unit-ish vector whose first components are given, rest zero."""
    dim = settings().embedding_dim
    values = list(leading) + [0.0] * (dim - len(leading))
    return db.to_vector(values)


async def corpus() -> dict[str, int]:
    """Three clauses with known text AND known geometry.

    Lexically, on "contrast ratio": `near` first (the phrase twice),
    `both` second (once), `far` not at all.
    Semantically, with a query vector of [1, 0, ...]: `both` is nearest,
    `far` next, `near` last.

    So each engine has a different favourite, and the clause both engines
    place highly is `both`.
    """
    document = await db.fetchrow(
        """INSERT INTO source_document (instrument, version, title, url, content_hash)
           VALUES ('WCAG2.2','2.2','Test','https://example.test','h') RETURNING id"""
    )
    rows = {
        "near": ("1.4.3", "Contrast Minimum",
                 "Text has a contrast ratio of at least 4.5:1. Contrast ratio.",
                 vector(0.0, 1.0)),
        "both": ("1.4.11", "Non-text Contrast",
                 "User interface components have a contrast ratio of 3:1.",
                 vector(1.0, 0.0)),
        "far":  ("1.2.3", "Audio Description",
                 "An alternative for time-based media is provided.",
                 vector(0.92, 0.08)),
    }
    ids = {}
    for name, (ref, title, body, vec) in rows.items():
        row = await db.fetchrow(
            """INSERT INTO clause (document_id, ref, anchor, title, path, level,
                                   body, url, obsolete, content_hash, embedding)
               VALUES ($1,$2,$2,$3,'p','AA',$4,'https://example.test/#x',
                       false,'h',$5::vector)
               RETURNING id""",
            document["id"], ref, title, body, vec,
        )
        ids[name] = row["id"]
    return ids


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


@pytest.fixture
def asks(monkeypatch):
    """Pin the query vector so semantic ranking is a fact, not a model."""

    def with_vector(*leading: float):
        async def _embed(texts):
            dim = settings().embedding_dim
            return [list(leading) + [0.0] * (dim - len(leading)) for _ in texts]

        monkeypatch.setattr(retrieval, "embed", _embed)

    return with_vector


async def test_both_indexes_are_actually_queried(asks):
    """The point of the exercise: two columns maintained on every row and
    read by no code path."""
    await corpus()
    asks(1.0, 0.0)

    hits = await retrieval.search_clauses("contrast ratio")

    assert hits, "nothing came back"
    assert any(h["lexical_rank"] is not None for h in hits)
    assert any(h["semantic_rank"] is not None for h in hits)


async def test_fusion_prefers_what_both_engines_liked(asks):
    """`near` wins the text list and `both` wins the vector list, so either
    engine alone answers differently from the pair. RRF promotes the clause
    that placed well in both, which is the whole reason for fusing."""
    await corpus()
    asks(1.0, 0.0)

    hits = await retrieval.search_clauses("contrast ratio")

    assert hits[0]["ref"] == "1.4.11", [h["ref"] for h in hits]
    by_ref = {h["ref"]: h for h in hits}
    assert by_ref["1.4.3"]["lexical_rank"] == 1, "text engine's favourite"
    assert by_ref["1.4.11"]["semantic_rank"] == 1, "vector engine's favourite"


async def test_a_clause_only_one_engine_found_still_scores(asks):
    """`far` matches none of the query's words, so it has no lexical rank —
    and it is still returned, because the vector half found it."""
    await corpus()
    asks(1.0, 0.0)

    hits = await retrieval.search_clauses("contrast ratio")
    far = next(h for h in hits if h["ref"] == "1.2.3")

    assert far["lexical_rank"] is None
    assert far["semantic_rank"] is not None
    assert far["score"] > 0


async def test_an_obsolete_clause_is_never_a_result(asks):
    """A superseded clause is not law. The audit half already filters these;
    retrieval must not reintroduce them."""
    ids = await corpus()
    await db.execute("UPDATE clause SET obsolete = true WHERE id = $1", ids["both"])
    asks(1.0, 0.0)

    hits = await retrieval.search_clauses("contrast ratio")

    assert all(h["ref"] != "1.4.11" for h in hits)


async def test_an_empty_query_is_not_a_search_for_everything(asks):
    await corpus()
    asks(1.0, 0.0)
    assert await retrieval.search_clauses("   ") == []


async def test_the_search_is_reachable_without_a_token(client, asks):
    """Reading is open; it is the three endpoints that DO something that are
    gated. A search that required a token would make the corpus unreadable
    to the UI for no gain."""
    await corpus()
    asks(1.0, 0.0)

    response = await client.get("/api/clauses/search", params={"q": "contrast ratio"})

    assert response.status_code == 200
    body = response.json()
    assert body[0]["ref"] == "1.4.11"
    assert "lexical_rank" in body[0] and "semantic_rank" in body[0]
    # A number, not "0.0325". The RRF arithmetic yields `numeric`, asyncpg
    # maps that to Decimal, and JSON renders a Decimal as a string — so a
    # caller sorting on it would have been sorting lexicographically.
    assert isinstance(body[0]["score"], float)
    assert body[0]["score"] > body[-1]["score"]
