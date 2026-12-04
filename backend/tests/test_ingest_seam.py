"""Layer 2 — workflow A's logic, with the model stubbed.

Everything asserted here is deterministic. None of it needs an API key, and
none of it is about whether the model is any good — that is an eval
(docs/spec/08-testing.md).
"""

import pytest

from app import db
from app.config import settings
from app.llm.extraction import CriticResult, ExtractedObligation, ExtractionResult
from app.runs.tracker import RunTracker
from app.workflows import ingest
from tests.stubs import STUB_COST, ScriptedModel

# Verbatim from WCAG 2.2 SC 1.1.1 — grounds the quote check.
GROUNDED_QUOTE = "All non-text content that is presented to the user has a text alternative"

NEVER_SAMPLE = lambda: 1.0  # noqa: E731 — 1.0 is never < CRITIC_AUDIT_SAMPLE
ALWAYS_SAMPLE = lambda: 0.0  # noqa: E731


def obligation(**overrides) -> ExtractedObligation:
    return ExtractedObligation(**{
        "actor": "web content author",
        "modality": "must",
        "statement": "Provide a text alternative for non-text content.",
        "trigger_conditions": ["content is not decorative"],
        "trigger_logic": "all",
        "evidence_required": ["alt attribute present"],
        "trigger_detectable": True,
        "evidence_in_code": True,
        "machine_decidable": True,
        "decidable_with": "source",
        "confidence": 0.95,
        "quote": GROUNDED_QUOTE,
        **overrides,
    })


def extraction(*obligations) -> ExtractionResult:
    return ExtractionResult(obligations=list(obligations), notes="")


def critique(verdict="valid", revised=None, missing=()) -> CriticResult:
    """A CriticResult whose answers reduce to `verdict` for a GROUNDED quote.

    `not_an_obligation` is deliberately not reachable from here: it is decided
    by the deterministic grounding check, not by the critic. A test that wants
    it gives the obligation a quote that is not in the clause.
    """
    return CriticResult(
        quote_supports_statement=verdict != "weak_citation",
        single_obligation=verdict != "should_be_split",
        conditions_complete=verdict != "incomplete",
        modality_correct=True,
        reasoning="because",
        missing_conditions=list(missing),
        revised_statement=revised,
    )


@pytest.fixture
async def run_ingest(monkeypatch, stub_embed, wcag_html):
    """Run workflow A against the vendored fixture with a scripted model."""
    monkeypatch.setattr(ingest, "embed", stub_embed)

    async def _run(script: dict, *, limit=1, sample=NEVER_SAMPLE, latency=0.0):
        model = ScriptedModel(script, latency=latency)
        monkeypatch.setattr(ingest, "call_json", model)
        tracker = await RunTracker.create("test_ingest", {})

        async def fetcher() -> str:
            return wcag_html

        summary = await ingest.ingest_wcag(
            tracker, limit=limit, sample=sample, fetcher=fetcher
        )
        return model, tracker, summary

    return _run


# ── critic routing ───────────────────────────────────────────────────────────


async def test_critic_skipped_when_grounded_and_confident(run_ingest):
    model, _, _ = await run_ingest({"extract": extraction(obligation(confidence=0.95))})
    assert model.calls_matching("extract")
    assert model.calls_matching("critique") == []


async def test_critic_runs_when_confidence_below_threshold(run_ingest):
    assert ingest.CRITIC_CONFIDENCE_THRESHOLD == 0.85
    model, _, _ = await run_ingest({
        "extract": extraction(obligation(confidence=0.50)),
        "critique": critique(),
    })
    assert len(model.calls_matching("critique")) == 1


async def test_critic_runs_when_quote_is_ungrounded(run_ingest):
    """An ungrounded quote must escalate even at maximum confidence — this is
    the failure mode that matters most."""
    model, _, _ = await run_ingest({
        "extract": extraction(obligation(confidence=1.0, quote="not in the clause at all")),
        "critique": critique(),
    })
    assert len(model.calls_matching("critique")) == 1


async def test_audit_sample_forces_a_critique(run_ingest):
    """The sample exists to calibrate the extractor, not to catch errors."""
    model, _, _ = await run_ingest(
        {"extract": extraction(obligation(confidence=1.0)), "critique": critique()},
        sample=ALWAYS_SAMPLE,
    )
    assert len(model.calls_matching("critique")) == 1


async def test_critic_runs_at_high_effort_extract_at_low(run_ingest):
    model, _, _ = await run_ingest({
        "extract": extraction(obligation(confidence=0.1)),
        "critique": critique(),
    })
    assert dict(model.calls)["extract 1.1.1"] == "low"
    assert dict(model.calls)["critique 1.1.1"] == "high"


# ── critic effects ───────────────────────────────────────────────────────────


async def test_incomplete_verdict_rewrites_statement_and_adds_conditions(run_ingest):
    _, _, summary = await run_ingest({
        "extract": extraction(obligation(confidence=0.1)),
        "critique": critique(
            "incomplete", revised="Provide a text alternative, except for decoration.",
            missing=["decorative content is exempt"],
        ),
    })
    row = await db.fetchrow("SELECT statement, trigger_conditions FROM obligation LIMIT 1")
    assert row["statement"] == "Provide a text alternative, except for decoration."
    assert "decorative content is exempt" in row["trigger_conditions"]
    assert summary["obligations"] == 1


async def test_rejected_obligation_is_recorded_not_dropped(run_ingest):
    """A rejection is evidence about extractor quality. Deleting it discards
    the only signal that the critic is doing anything."""
    _, _, summary = await run_ingest({
        "extract": extraction(obligation(quote="a quote that is nowhere in the clause")),
        "critique": critique(),
    })
    row = await db.fetchrow("SELECT critic_verdict, critic_notes FROM obligation LIMIT 1")
    assert row["critic_verdict"] == "not_an_obligation"
    assert row["critic_notes"] == "because"
    assert summary["rejected_by_critic"] == 1


async def test_ungrounded_quotes_are_counted_in_the_summary(run_ingest):
    _, _, summary = await run_ingest({
        "extract": extraction(obligation(quote="fabricated"), obligation()),
        "critique": critique(),
    })
    assert summary["ungrounded_quotes"] == 1
    assert summary["obligations"] == 2


async def test_clause_yielding_no_obligations_is_not_an_error(run_ingest):
    """Definitions and notes should produce nothing, without failing the run."""
    _, _, summary = await run_ingest({"extract": extraction()})
    assert summary["obligations"] == 0
    assert summary["clauses_failed"] == 0


# ── failure isolation ────────────────────────────────────────────────────────


async def test_one_failing_clause_does_not_abort_the_run(run_ingest):
    # GROUNDED_QUOTE only grounds against 1.1.1, so the other clauses route to
    # the critic. The script must cover it.
    model, tracker, summary = await run_ingest(
        {
            "extract": extraction(obligation()),
            "extract 1.2.1": RuntimeError("model exploded"),
            "critique": critique(),
        },
        limit=3,
    )
    assert summary["clauses_failed"] == 1
    assert summary["clauses_processed"] == 3
    assert summary["obligations"] == 2  # the other two still stored

    run = await db.fetchrow("SELECT status FROM run WHERE id = $1", tracker.run_id)
    assert run["status"] == "running"  # the route, not the workflow, finishes it


async def test_total_failure_is_not_a_successful_run(run_ingest):
    """Regression: with a bad API key every clause failed, yet the run was
    recorded `succeeded` with "0 obligations" — a total outage that looked
    like a clean result. Failure isolation needs a floor."""
    with pytest.raises(RuntimeError, match="all 3 clauses failed"):
        await run_ingest({"extract": RuntimeError("auth failed")}, limit=3)


async def test_total_failure_reports_the_underlying_cause(run_ingest):
    with pytest.raises(RuntimeError, match="auth failed"):
        await run_ingest({"extract": RuntimeError("auth failed")}, limit=3)


async def test_route_marks_a_totally_failed_run_as_failed(run_ingest, monkeypatch):
    """End to end: the exception must reach the run row, not be swallowed."""
    from app.api.routes import _run_ingest

    model = ScriptedModel({"extract": RuntimeError("auth failed")})
    monkeypatch.setattr(ingest, "call_json", model)
    tracker = await RunTracker.create("ingest_wcag", {"limit": 2})
    await _run_ingest(tracker, 2)

    row = await db.fetchrow(
        "SELECT status, error FROM run WHERE id = $1", tracker.run_id
    )
    assert row["status"] == "failed"
    assert "all 2 clauses failed" in row["error"]


async def test_failed_step_is_recorded_as_error(run_ingest):
    _, tracker, _ = await run_ingest(
        {
            "extract": extraction(obligation()),
            "extract 1.2.1": RuntimeError("boom"),
            "critique": critique(),
        },
        limit=3,
    )
    row = await db.fetchrow(
        "SELECT status, error FROM step WHERE run_id = $1 AND name = 'extract 1.2.1'",
        tracker.run_id,
    )
    assert row["status"] == "error"
    assert "boom" in row["error"]


# ── trace, cost, concurrency ─────────────────────────────────────────────────


async def test_deterministic_steps_are_recorded_before_any_model_call(run_ingest):
    _, tracker, _ = await run_ingest({"extract": extraction(obligation())})
    rows = await db.fetch(
        "SELECT name, kind FROM step WHERE run_id = $1 ORDER BY seq", tracker.run_id
    )
    assert [r["name"] for r in rows[:3]] == [
        "fetch WCAG 2.2", "parse clauses", "store clauses + embeddings"
    ]
    assert all(r["kind"] == "deterministic" for r in rows[:3])


async def test_step_names_identify_their_subject(run_ingest):
    """In a fan-out of 86 steps a generic name is useless."""
    model, _, _ = await run_ingest(
        {"extract": extraction(obligation()), "critique": critique()}, limit=3
    )
    assert [n for n, _ in model.calls_matching("extract")] == [
        "extract 1.1.1", "extract 1.2.1", "extract 1.2.2"
    ]


async def test_run_cost_equals_the_sum_of_its_steps(run_ingest):
    model, tracker, _ = await run_ingest(
        {"extract": extraction(obligation(confidence=0.1)), "critique": critique()}
    )
    run = await db.fetchrow("SELECT cost_usd::float8 AS c FROM run WHERE id = $1", tracker.run_id)
    steps = await db.fetchrow(
        "SELECT coalesce(sum(cost_usd), 0)::float8 AS c FROM step WHERE run_id = $1",
        tracker.run_id,
    )
    assert run["c"] == pytest.approx(steps["c"])
    assert run["c"] == pytest.approx(len(model.calls) * STUB_COST)


async def test_cache_reads_are_recorded_for_every_model_step(run_ingest):
    """Zero cache reads across a fan-out means the prefix is being invalidated.
    Persisting them is what makes that visible."""
    _, tracker, _ = await run_ingest(
        {"extract": extraction(obligation()), "critique": critique()}, limit=3
    )
    rows = await db.fetch(
        "SELECT (usage->>'cache_read_input_tokens')::int AS cached"
        " FROM step WHERE run_id = $1 AND kind = 'llm' AND status = 'ok'",
        tracker.run_id,
    )
    assert rows and all(r["cached"] > 0 for r in rows)


async def test_fan_out_respects_the_concurrency_bound(run_ingest):
    limit = settings().llm_concurrency
    model, _, _ = await run_ingest(
        {"extract": extraction(obligation()), "critique": critique()},
        limit=limit * 2,
        latency=0.01,
    )
    assert model.max_in_flight > 1, "did not actually run concurrently"
    assert model.max_in_flight <= limit


async def test_obsolete_clauses_are_not_sent_to_the_model(run_ingest):
    """4.1.1 is stored but must never produce obligations."""
    model, _, summary = await run_ingest({"extract": extraction()}, limit=None)
    assert summary["clauses_processed"] == 86
    assert "extract 4.1.1" not in [name for name, _ in model.calls]
    stored = await db.fetchrow("SELECT count(*) AS n FROM clause")
    assert stored["n"] == 87


async def test_split_verdict_is_counted_as_a_correction(run_ingest):
    _, _, summary = await run_ingest({
        "extract": extraction(obligation(confidence=0.1)),
        "critique": critique("should_be_split"),
    })
    row = await db.fetchrow("SELECT critic_verdict FROM obligation LIMIT 1")
    assert row["critic_verdict"] == "should_be_split"
    assert summary["critiqued"] == 1
    assert summary["corrected_by_critic"] == 1
    assert summary["rejected_by_critic"] == 0


async def test_rejected_obligation_is_not_rewritten(run_ingest):
    """Keeping the extractor's own words is the entire point of storing a
    rejection; a revised statement must not overwrite the evidence."""
    await run_ingest({
        "extract": extraction(obligation(
            statement="Original.", quote="a quote that is nowhere in the clause"
        )),
        "critique": critique(revised="Rewritten."),
    })
    row = await db.fetchrow("SELECT statement FROM obligation LIMIT 1")
    assert row["statement"] == "Original."


# ── weak citations ───────────────────────────────────────────────────────────


async def test_weak_citation_keeps_the_obligation(run_ingest):
    """Regression for the full WCAG run: three correct obligations on clause
    1.4.1 were discarded because a quote that is real but too narrow shared a
    verdict with a quote that was invented. The duty survives; only the
    evidence is marked wrong."""
    _, _, summary = await run_ingest({
        "extract": extraction(obligation(confidence=0.1, statement="Keep me.")),
        "critique": critique("weak_citation"),
    })
    row = await db.fetchrow("SELECT critic_verdict, statement FROM obligation LIMIT 1")
    assert row["critic_verdict"] == "weak_citation"
    assert row["statement"] == "Keep me."
    assert summary["weak_citations"] == 1
    assert summary["rejected_by_critic"] == 0


async def test_a_short_quote_is_sent_to_the_critic(run_ingest):
    """A three-word span passes the substring check and cites nothing, so
    length routes it to the only thing that can judge it."""
    short = "text alternative"
    assert short in GROUNDED_QUOTE  # grounded, so only its length can route it
    model, _, _ = await run_ingest({
        "extract": extraction(obligation(confidence=1.0, quote=short)),
        "critique": critique(),
    })
    assert len(model.calls_matching("critique")) == 1


async def test_the_quote_is_persisted_with_its_grounding_result(run_ingest):
    """The citation is the one claim a reader would want to check, so it has to
    outlive the run that produced it."""
    await run_ingest({"extract": extraction(obligation())})
    row = await db.fetchrow("SELECT quote, quote_grounded FROM obligation LIMIT 1")
    assert row["quote"] == GROUNDED_QUOTE
    assert row["quote_grounded"] is True
