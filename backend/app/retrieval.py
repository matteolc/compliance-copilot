"""Hybrid search over the clause corpus.

`clause.tsv` and `clause.embedding` have been written at every ingest since
001 and queried by nothing. Two indexes, maintained on every row, consumed by
no code path — which is worse than not having them, because a reader of the
schema reasonably assumes the retrieval they imply exists.

This is their first consumer, and it is the prerequisite
[04 — Workflows](../../docs/spec/04-workflows.md) names for Workflow B: the
applicability interview retrieves candidate obligations before it can ask a
question about them.

WHY RECIPROCAL RANK FUSION rather than a weighted sum of the two scores.
`ts_rank_cd` is an unbounded relevance figure whose scale depends on document
length and term frequency; cosine distance is bounded in [0, 2]. Adding them
with weights means picking a normalisation, and the right normalisation
changes with the corpus — so the weights would silently mean something
different for EN 301 549 than for WCAG, which is exactly the kind of hidden
per-instrument tuning [ADR 0003](../../docs/decisions/0003-deterministic-structure-parsing.md)
exists to avoid.

RRF uses only each result's POSITION in its own list, so neither scale
appears in the answer. A clause ranked third by text and ninth by meaning
scores `1/(k+3) + 1/(k+9)`, and a clause only one engine found still scores.
`k` damps the top of each list so that a single engine's first place cannot
by itself dominate a clause both engines liked.

WHAT IT IS NOT. There is no reranker. The spec's "tsv + embedding + rerank"
has a third stage, and a cross-encoder over the top 50 is a model call per
query — worth adding when there is a consumer whose quality depends on it,
and not worth the latency or the cost before that.
"""

from typing import Any

from . import db
from .embeddings import embed

#: Damps the head of each list. 60 is the value from the original RRF paper
#: and the usual default; it matters less than the fact that it is applied to
#: both engines equally.
RRF_K = 60

#: How deep to go in each engine before fusing. Fusion can only promote a
#: result one of them actually returned, so this bounds recall; 50 is far
#: past anything a caller asks for and cheap on an 87-clause corpus.
CANDIDATES = 50


SEARCH = """
WITH q AS (SELECT websearch_to_tsquery('english', $1) AS tsq),
lexical AS (
    SELECT c.id,
           ROW_NUMBER() OVER (ORDER BY ts_rank_cd(c.tsv, q.tsq) DESC, c.id) AS rank
      FROM clause c, q
     WHERE NOT c.obsolete AND c.tsv @@ q.tsq
     LIMIT $3
),
semantic AS (
    SELECT c.id,
           ROW_NUMBER() OVER (ORDER BY c.embedding <=> $2::vector, c.id) AS rank
      FROM clause c
     WHERE NOT c.obsolete AND c.embedding IS NOT NULL
     LIMIT $3
)
SELECT c.id, c.ref, c.title, c.body, c.url, c.level,
       l.rank AS lexical_rank,
       s.rank AS semantic_rank,
       -- float8, not the numeric this arithmetic produces by default:
       -- asyncpg maps numeric to Decimal and JSON renders a Decimal as a
       -- STRING, so the score reached callers as "0.0325" and sorted
       -- lexicographically anywhere it was handled as a number.
       (COALESCE(1.0 / ($4 + l.rank), 0)
        + COALESCE(1.0 / ($4 + s.rank), 0))::float8 AS score
  FROM clause c
  LEFT JOIN lexical  l ON l.id = c.id
  LEFT JOIN semantic s ON s.id = c.id
 WHERE l.id IS NOT NULL OR s.id IS NOT NULL
 ORDER BY score DESC, c.ref
 LIMIT $5
"""


async def search_clauses(
    query: str, *, limit: int = 10, candidates: int = CANDIDATES
) -> list[dict[str, Any]]:
    """Clauses matching `query`, by text and by meaning, fused.

    Each row carries `lexical_rank` and `semantic_rank` — null where that
    engine did not return it — as well as the fused `score`. They are
    returned rather than discarded because the interesting failure is a
    result only one engine found, and a caller that cannot see which engine
    found what cannot tell a lucky hit from an agreed one.
    """
    if not query.strip():
        return []

    vector = (await embed([query]))[0]
    rows = await db.fetch(
        SEARCH, query, db.to_vector(vector), candidates, RRF_K, limit
    )
    return [dict(row) for row in rows]
