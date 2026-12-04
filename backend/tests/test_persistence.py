"""Layer 1/2 — database paths and the API read surface.

Ported from the original `smoke_db.py` script, now with a disposable database
and isolation between tests. No model calls; the embedder is stubbed.
"""

import asyncpg
import httpx

from .conftest import TEST_TOKEN
import pytest

from app import db
from app.llm.extraction import ExtractedObligation
from app.workflows import ingest


@pytest.fixture
def patched_embed(monkeypatch, stub_embed):
    monkeypatch.setattr(ingest, "embed", stub_embed)


@pytest.fixture
async def stored(wcag_document, patched_embed):
    document_id, clause_ids = await ingest._store_document(wcag_document)
    return document_id, clause_ids


def sample_obligation(**overrides) -> ExtractedObligation:
    defaults = dict(
        actor="web content author",
        modality="must",
        statement="Provide a text alternative for every non-text content element.",
        trigger_conditions=["the content is not purely decorative"],
        trigger_logic="all",
        evidence_required=["alt attribute present on img elements"],
        trigger_detectable=True,
        evidence_in_code=True,
        machine_decidable=True,
        decidable_with="source",
        confidence=0.93,
        quote="All non-text content that is presented to the user has a text alternative",
    )
    return ExtractedObligation(**{**defaults, **overrides})


# ── clause storage ───────────────────────────────────────────────────────────


async def test_stores_every_clause(stored, wcag_document):
    _, clause_ids = stored
    assert len(clause_ids) == len(wcag_document.clauses)
    row = await db.fetchrow("SELECT count(*) AS n FROM clause")
    assert row["n"] == len(wcag_document.clauses)


async def test_reingest_is_idempotent(stored, wcag_document, patched_embed):
    """Re-ingest must update in place. Duplicated clauses would double every
    count the product reports."""
    before = await db.fetchrow("SELECT count(*) AS n FROM clause")
    await ingest._store_document(wcag_document)
    after = await db.fetchrow("SELECT count(*) AS n FROM clause")
    assert after["n"] == before["n"]

    docs = await db.fetchrow("SELECT count(*) AS n FROM source_document")
    assert docs["n"] == 1


async def test_clause_citation_survives_the_round_trip(stored):
    row = await db.fetchrow("SELECT url, anchor, level FROM clause WHERE ref = '1.1.1'")
    assert row["url"] == "https://www.w3.org/TR/WCAG22/#non-text-content"
    assert row["anchor"] == "non-text-content"
    assert row["level"] == "A"


# ── obligations ──────────────────────────────────────────────────────────────


async def test_stores_obligation_with_enum_and_jsonb(stored, patched_embed):
    """`modality` is a Postgres enum and the two list fields are jsonb — both
    need explicit handling that a plain string/list insert would get wrong."""
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")

    result = await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", "ok"
    )

    row = await db.fetchrow(
        "SELECT modality::text AS modality, trigger_conditions, evidence_required,"
        " evidence_in_code, machine_decidable,"
        " decidable_with::text AS decidable_with,"
        " undecidable_because::text AS undecidable_because"
        " FROM obligation WHERE id = $1",
        result["id"],
    )
    assert row["modality"] == "must"
    assert row["trigger_conditions"] == ["the content is not purely decorative"]
    assert row["evidence_required"] == ["alt attribute present on img elements"]
    assert row["evidence_in_code"] is True
    assert row["machine_decidable"] is True
    assert row["decidable_with"] == "source"
    assert row["undecidable_because"] is None


# ── decision memory ──────────────────────────────────────────────────────────


async def test_decision_memory_is_append_only(stored, patched_embed):
    """An auditor needs the whole history, including a waiver later revoked."""
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    obligation = await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", "ok"
    )

    await db.execute(
        "INSERT INTO decision (subject_type, subject_id, verdict, rationale, decided_by)"
        " VALUES ('obligation', $1, 'waived', 'legacy page, GOV-412', 'tester')",
        obligation["id"],
    )

    await db.execute("UPDATE decision SET verdict = 'accepted' WHERE subject_id = $1", obligation["id"])
    await db.execute("DELETE FROM decision WHERE subject_id = $1", obligation["id"])

    rows = await db.fetch("SELECT verdict FROM decision WHERE subject_id = $1", obligation["id"])
    assert len(rows) == 1
    assert rows[0]["verdict"] == "waived"


async def test_decision_survives_its_obligation(stored, patched_embed):
    """No FK on subject_id, deliberately: re-ingest supersedes obligations and
    the audit trail must not be cascaded away."""
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    obligation = await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", "ok"
    )
    await db.execute(
        "INSERT INTO decision (subject_type, subject_id, verdict, rationale, decided_by)"
        " VALUES ('obligation', $1, 'waived', 'r', 'tester')",
        obligation["id"],
    )

    await db.execute("DELETE FROM obligation WHERE id = $1", obligation["id"])

    row = await db.fetchrow("SELECT count(*) AS n FROM decision WHERE subject_id = $1", obligation["id"])
    assert row["n"] == 1


# ── API read surface ─────────────────────────────────────────────────────────


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


async def test_stats_counts_current_clauses_only(client, stored):
    body = (await client.get("/api/stats")).json()
    assert body["clauses"] == 86  # excludes obsolete 4.1.1
    assert body["obligations"] == 0


async def test_obligations_filter_by_level_and_checkability(client, stored, patched_embed):
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    # 1.1.1 is Level A and decidable; 1.2.6 is Level AAA and not.
    await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", None
    )
    await ingest._store_obligation(
        run["id"], clause_ids["1.2.6"],
        sample_obligation(
            trigger_detectable=True, evidence_in_code=True,
            machine_decidable=False,
            statement="Provide sign language.",
        ),
        True, "valid", None,
    )

    assert len((await client.get("/api/obligations")).json()) == 2
    assert len((await client.get("/api/obligations?level=A")).json()) == 1
    assert len((await client.get("/api/obligations?level=AAA")).json()) == 1
    assert len((await client.get("/api/obligations?decidable=true")).json()) == 1
    # Both have findable evidence; only one can be settled without a person.
    assert len((await client.get("/api/obligations?evidence=true")).json()) == 2


async def test_obligations_surface_the_human_verdict(client, stored, patched_embed):
    """Precedence, implemented in SQL: a waived obligation reads as waived
    regardless of what the model concluded."""
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    obligation = await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", None
    )

    rows = (await client.get("/api/obligations")).json()
    assert rows[0]["human_verdict"] is None

    await client.post("/api/decisions", json={
        "subject_type": "obligation", "subject_id": obligation["id"],
        "verdict": "waived", "rationale": "legacy page", "decided_by": "tester",
    })

    rows = (await client.get("/api/obligations")).json()
    assert rows[0]["human_verdict"] == "waived"
    assert rows[0]["human_rationale"] == "legacy page"


async def test_latest_decision_wins(client, stored, patched_embed):
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    obligation = await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"], sample_obligation(), True, "valid", None
    )
    for verdict in ("waived", "rejected", "accepted"):
        await client.post("/api/decisions", json={
            "subject_type": "obligation", "subject_id": obligation["id"],
            "verdict": verdict, "rationale": verdict, "decided_by": "tester",
        })

    rows = (await client.get("/api/obligations")).json()
    assert rows[0]["human_verdict"] == "accepted"
    history = await db.fetch("SELECT verdict FROM decision WHERE subject_id = $1", obligation["id"])
    assert len(history) == 3  # all three retained


async def test_decision_rejects_empty_rationale(client):
    response = await client.post("/api/decisions", json={
        "subject_type": "obligation", "subject_id": 1,
        "verdict": "waived", "rationale": "", "decided_by": "tester",
    })
    assert response.status_code == 422  # a waiver with no reason is not a record


async def test_unknown_run_is_404(client):
    assert (await client.get("/api/runs/99999")).status_code == 404
    assert (await client.get("/api/runs/99999/events")).status_code == 404


# ── trigger logic ────────────────────────────────────────────────────────────


async def test_trigger_logic_round_trips_as_an_enum(stored):
    """A flat condition list means nothing without its connective, so the
    connective has to survive the database, not just the prompt."""
    _, clause_ids = stored
    obligation = sample_obligation(
        trigger_conditions=["is pure decoration", "is used only for formatting"],
        trigger_logic="any",
    )
    await ingest._store_obligation(
        None, clause_ids["1.1.1"], obligation, True, None, None
    )
    row = await db.fetchrow(
        "SELECT trigger_logic::text AS logic, trigger_conditions FROM obligation"
    )
    assert row["logic"] == "any"
    assert len(row["trigger_conditions"]) == 2


async def test_trigger_logic_rejects_anything_but_all_or_any(stored):
    """The column is an enum, not free text: a third value is a write error
    here rather than a query that silently returns the wrong obligations."""
    _, clause_ids = stored
    with pytest.raises(asyncpg.exceptions.InvalidTextRepresentationError):
        await db.execute(
            "INSERT INTO obligation (clause_id, actor, modality, statement,"
            " confidence, trigger_logic)"
            " VALUES ($1,'web content author','must'::modality,'s',0.5,"
            " 'sometimes'::trigger_logic)",
            clause_ids["1.1.1"],
        )


async def test_obligations_filter_by_tier_and_blocker(client, stored, patched_embed):
    """The two columns added 2026-11-26/27, queried the way the UI queries them.

    They are mutually exclusive by construction — a tier exists only when the
    duty is decidable, a reason only when it is not — so a filter on one can
    never return a row carrying the other. That is the property worth pinning:
    it is what lets the UI treat them as one control with two modes.
    """
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"],
        sample_obligation(machine_decidable=True, decidable_with="source"),
        True, "valid", None,
    )
    await ingest._store_obligation(
        run["id"], clause_ids["1.2.6"],
        sample_obligation(
            machine_decidable=True, decidable_with="runtime",
            statement="Provide sign language.",
        ),
        True, "valid", None,
    )
    await ingest._store_obligation(
        run["id"], clause_ids["1.4.1"],
        sample_obligation(
            machine_decidable=False, decidable_with=None,
            undecidable_because="judgement_required",
            statement="Do not use colour alone.",
        ),
        True, "valid", None,
    )

    by_tier = (await client.get("/api/obligations?tier=source")).json()
    assert [o["statement"][:7] for o in by_tier] == ["Provide"]
    assert by_tier[0]["decidable_with"] == "source"
    assert by_tier[0]["undecidable_because"] is None

    assert len((await client.get("/api/obligations?tier=runtime")).json()) == 1
    assert len((await client.get("/api/obligations?tier=dom")).json()) == 0

    blocked = (await client.get("/api/obligations?reason=judgement_required")).json()
    assert len(blocked) == 1
    assert blocked[0]["decidable_with"] is None, "a blocked duty has no tier"

    assert (await client.get("/api/obligations?tier=nonsense")).status_code == 422


async def test_stats_breaks_down_tiers_and_blockers(client, stored, patched_embed):
    """"77 undecidable" is a number nobody can act on; the breakdown is the
    thing that says which work would move it."""
    _, clause_ids = stored
    run = await db.fetchrow("INSERT INTO run (workflow) VALUES ('test') RETURNING id")
    await ingest._store_obligation(
        run["id"], clause_ids["1.1.1"],
        sample_obligation(machine_decidable=True, decidable_with="dom"),
        True, "valid", None,
    )
    await ingest._store_obligation(
        run["id"], clause_ids["1.2.6"],
        sample_obligation(
            machine_decidable=False, decidable_with=None,
            undecidable_because="evidence_outside_reach",
            statement="Provide sign language.",
        ),
        True, "valid", None,
    )

    body = (await client.get("/api/stats")).json()
    assert body["by_tier"] == {"dom": 1}
    assert body["by_reason"] == {"evidence_outside_reach": 1}
    assert body["decidable_from_source"] == 0, "a dom-tier duty is not source-tier"


# ── the run listing ──────────────────────────────────────────────────────────


async def _runs(workflow: str, count: int) -> list[int]:
    ids = []
    for _ in range(count):
        row = await db.fetchrow(
            "INSERT INTO run (workflow, status, input) "
            "VALUES ($1, 'succeeded', '{}'::jsonb) RETURNING id",
            workflow,
        )
        ids.append(row["id"])
    return ids


async def test_one_workflow_cannot_crowd_another_out_of_the_listing(client):
    """`limit` is per workflow, and that is the whole point of it.

    One eval writes a run per fixture — seventeen in a few minutes. Under a
    flat `LIMIT`, running the eval pushed every ingest run off the end of the
    list, and the UI's obligations panel only renders when an ingest run is
    selected. So the obligation graph became unreachable from the product
    because a test suite had been run. An audit is always *against* an
    ingest, so the kind everything points at is exactly the kind that must
    not be starved by the kind there are most of.
    """
    ingest = (await _runs("ingest_wcag", 1))[0]
    await _runs("eval_audit", 12)

    listed = (await client.get("/api/runs?limit=5")).json()
    by_workflow = [r["id"] for r in listed if r["workflow"] == "ingest_wcag"]

    assert ingest in by_workflow
    assert sum(1 for r in listed if r["workflow"] == "eval_audit") == 5


async def test_the_listing_is_still_one_history_in_time_order(client):
    """Ranked per workflow, sorted overall: the caller reads one list."""
    await _runs("ingest_wcag", 2)
    await _runs("audit_repo", 2)

    listed = (await client.get("/api/runs?limit=50")).json()
    ids = [r["id"] for r in listed]
    assert ids == sorted(ids, reverse=True)
