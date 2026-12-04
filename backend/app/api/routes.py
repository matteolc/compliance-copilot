import asyncio
import json
import logging
import pathlib
from typing import Any, AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import db, retrieval
from ..config import settings
from ..repo import render
from ..repo.scan import resolve_repo
from ..runs.tracker import RunTracker, broker
from ..workflows import interview
from ..workflows.audit import audit_repo
from ..workflows.ingest import ingest_wcag
from . import auth, diff, limits, links, precedence

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


# ─────────────────────────────────── runs ────────────────────────────────────


class StartIngest(BaseModel):
    limit: int | None = Field(
        default=None,
        ge=1,
        description="Cap the number of clauses. Use ~5 to smoke-test for cents.",
    )


@router.post("/ingest/wcag", dependencies=[Depends(auth.require_token), Depends(limits.spend_limit)])
async def start_ingest(body: StartIngest, background: BackgroundTasks) -> dict[str, Any]:
    tracker = await RunTracker.create("ingest_wcag", {"limit": body.limit})
    background.add_task(_run_ingest, tracker, body.limit)
    return {"run_id": tracker.run_id, "status": "running"}


async def _run_ingest(tracker: RunTracker, limit: int | None) -> None:
    try:
        summary = await ingest_wcag(tracker, limit=limit)
        await tracker.finish(summary)
    except Exception as exc:  # noqa: BLE001 — the run row is the error channel
        log.exception("ingest run %s failed", tracker.run_id)
        await tracker.fail(f"{type(exc).__name__}: {exc}")


class StartAudit(BaseModel):
    source_run: int = Field(
        description="The ingest run supplying obligations. An audit is always "
                    "against a named extraction: obligations are themselves "
                    "model output, and two ingests do not agree."
    )
    repo: str = Field(
        description="What to audit. At tier=source a path resolved under "
                    "AUDIT_ROOT; at tier=dom a base URL allowed by "
                    "AUDIT_ORIGINS."
    )
    # `runtime` is deliberately NOT accepted. There is no evidence source for
    # a driven page, and a tier this endpoint takes but the workflow cannot
    # collect for is a request that spends money to audit the wrong thing.
    tier: str = Field(default="source", pattern="^(source|dom)$")
    routes: list[str] | None = Field(
        default=None,
        description="tier=dom only: the paths to render. Defaults to ['/']. "
                    "Nothing outside this list is looked at, and a duty "
                    "about a set of pages needs more than one of them.",
    )
    limit: int | None = Field(default=None, ge=1)
    plan_samples: int = Field(default=3, ge=1, le=5)
    include_tests: bool = False


@router.post("/audit", dependencies=[Depends(auth.require_token), Depends(limits.spend_limit)])
async def start_audit(body: StartAudit, background: BackgroundTasks) -> dict[str, Any]:
    # Resolved here as well as in the workflow, so a bad target is a 400 the
    # caller can read rather than a run that starts and fails a second later.
    try:
        if body.tier == "dom":
            target = render.resolve_origin(body.repo, settings().audit_origins)
        else:
            target = str(resolve_repo(body.repo, pathlib.Path(settings().audit_root)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if body.tier == "source" and body.routes:
        raise HTTPException(
            status_code=400,
            detail="routes is a tier=dom option; a source audit reads a "
                   "checkout and renders nothing.",
        )

    tracker = await RunTracker.create(
        "audit_repo",
        {
            "repo": target, "source_run": body.source_run,
            "tier": body.tier, "limit": body.limit,
            "routes": body.routes,
            "plan_samples": body.plan_samples,
            "include_tests": body.include_tests,
        },
    )
    background.add_task(_run_audit, tracker, body)
    return {"run_id": tracker.run_id, "status": "running"}


async def _run_audit(tracker: RunTracker, body: StartAudit) -> None:
    try:
        summary = await audit_repo(
            tracker,
            source_run=body.source_run,
            repo=body.repo,
            tier=body.tier,
            limit=body.limit,
            plan_samples=body.plan_samples,
            include_tests=body.include_tests,
            routes=body.routes,
        )
        await tracker.finish(summary)
    except Exception as exc:  # noqa: BLE001 — the run row is the error channel
        log.exception("audit run %s failed", tracker.run_id)
        await tracker.fail(f"{type(exc).__name__}: {exc}")


@router.get("/runs")
async def list_runs(limit: int = Query(20, ge=1, le=100)) -> list[dict[str, Any]]:
    """The most recent `limit` runs OF EACH WORKFLOW, newest first.

    Per workflow, not overall, and the difference is not cosmetic. One eval
    writes a run per fixture: seventeen `eval_audit` rows in a few minutes.
    A flat `LIMIT 50` therefore pushed every `ingest_wcag` run off the end,
    and the UI's obligations panel only renders when an ingest run is
    selected — so running the eval made the obligation graph unreachable
    from the product, while nothing about it had changed.

    That is the shape of the bug worth naming: an audit is always *against*
    an ingest, so the kind of run everything else points at is exactly the
    kind that must not be crowded out by the kind there are most of. A bigger
    `limit` would have postponed it, not fixed it.

    Sorting happens twice on purpose. The window ranks within each workflow,
    so each kind keeps its own newest; the outer sort interleaves them by
    time, so the caller still reads one history.
    """
    rows = await db.fetch(
        """
        SELECT id, workflow, status, input, result, error,
               cost_usd, started_at, ended_at, steps
          FROM (
            SELECT r.id, r.workflow, r.status, r.input, r.result, r.error,
                   r.cost_usd::float8 AS cost_usd, r.started_at, r.ended_at,
                   (SELECT count(*) FROM step s WHERE s.run_id = r.id) AS steps,
                   row_number() OVER (
                     PARTITION BY r.workflow ORDER BY r.started_at DESC, r.id DESC
                   ) AS rank
              FROM run r
          ) ranked
         WHERE rank <= $1
         ORDER BY started_at DESC, id DESC
        """,
        limit,
    )
    return [dict(row) for row in rows]


@router.get("/runs/{run_id}")
async def get_run(run_id: int) -> dict[str, Any]:
    run = await db.fetchrow(
        """
        SELECT id, workflow, status, input, result, error,
               cost_usd::float8 AS cost_usd, started_at, ended_at
          FROM run WHERE id = $1
        """,
        run_id,
    )
    if run is None:
        raise HTTPException(404, "run not found")
    steps = await db.fetch(
        """
        SELECT id, parent_id, seq, name, kind, status, model, effort,
               input, output, usage, cost_usd::float8 AS cost_usd, error,
               started_at, ended_at
          FROM step WHERE run_id = $1 ORDER BY seq
        """,
        run_id,
    )
    return {"run": dict(run), "steps": [dict(s) for s in steps]}


@router.get("/runs/{run_id}/events")
async def run_events(run_id: int) -> StreamingResponse:
    """Live trace. Replays persisted steps first, then streams.

    Replay-then-stream is what makes a page refresh harmless: the client always
    gets the whole run, never just whatever happened after it connected.
    """
    run = await db.fetchrow("SELECT status FROM run WHERE id = $1", run_id)
    if run is None:
        raise HTTPException(404, "run not found")

    queue = broker.subscribe(run_id)

    async def stream() -> AsyncIterator[bytes]:
        try:
            backlog = await db.fetch(
                """
                SELECT id, parent_id, seq, name, kind, status, model, effort,
                       output, usage, cost_usd::float8 AS cost_usd
                  FROM step WHERE run_id = $1 ORDER BY seq
                """,
                run_id,
            )
            for row in backlog:
                yield _sse({"type": "step.replay", "run_id": run_id, **dict(row)})
            yield _sse({"type": "replay.done", "run_id": run_id})

            # If the run already finished — before this client connected, or
            # during the replay above — no further event will ever be
            # published, so waiting for one would idle on keepalives forever.
            # Synthesize the terminal event from the row and close.
            final = await db.fetchrow(
                """
                SELECT status, result, error, cost_usd::float8 AS cost_usd
                  FROM run WHERE id = $1
                """,
                run_id,
            )
            if final and final["status"] in TERMINAL_STATUSES:
                yield _sse({
                    "type": "run.finished",
                    "run_id": run_id,
                    "status": final["status"],
                    "result": final["result"],
                    "error": final["error"],
                    "cost_usd": final["cost_usd"],
                })
                return

            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield b": keepalive\n\n"
                    continue
                yield _sse(event)
                if event.get("type") == "run.finished":
                    break
        finally:
            broker.unsubscribe(run_id, queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(payload: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(payload, default=str)}\n\n".encode()


# ──────────────────────────── obligation graph ───────────────────────────────


@router.get("/obligations")
async def list_obligations(
    level: str | None = Query(None, pattern="^(A|AA|AAA)$"),
    evidence: bool | None = None,
    decidable: bool | None = None,
    # The two columns added on 2026-11-26/27. Filtering on them is the point
    # of having recorded them: "what can an agent settle with only a checkout"
    # and "what is actually blocking the rest" are the two questions the
    # obligation graph can now answer and a vector store cannot.
    tier: str | None = Query(None, pattern="^(source|dom|runtime)$"),
    reason: str | None = None,
    # Nothing supersedes an obligation across runs, so without this every
    # clause comes back once per ingest. By run 19 that was 1478 obligations
    # for 86 clauses, and a reader could not tell which were current.
    run: int | None = None,
    search: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
) -> list[dict[str, Any]]:
    """Structured query over the graph — SQL, not retrieval.

    This is the thing embeddings cannot do: filter and count exactly.
    """
    rows = await db.fetch(
        """
        SELECT o.id, o.actor, o.modality::text AS modality, o.statement,
               o.trigger_conditions, o.trigger_logic::text AS trigger_logic,
               o.evidence_required, o.trigger_detectable,
               o.evidence_in_code, o.machine_decidable,
               o.decidable_with::text AS decidable_with,
               o.undecidable_because::text AS undecidable_because,
               o.quote, o.quote_grounded,
               o.confidence, o.critic_verdict, o.critic_notes,
               c.ref AS clause_ref, c.title AS clause_title, c.level, c.url,
               d.verdict AS human_verdict, d.rationale AS human_rationale
          FROM obligation o
          JOIN clause c ON c.id = o.clause_id
          LEFT JOIN LATERAL (
              SELECT verdict, rationale FROM decision
               WHERE subject_type = 'obligation' AND subject_id = o.id
               ORDER BY decided_at DESC LIMIT 1
          ) d ON true
         WHERE o.superseded_by IS NULL
           AND ($1::text IS NULL OR c.level = $1)
           AND ($2::bool IS NULL OR o.evidence_in_code = $2)
           AND ($5::bool IS NULL OR o.machine_decidable = $5)
           AND ($6::text IS NULL OR o.decidable_with::text = $6)
           AND ($7::text IS NULL OR o.undecidable_because::text = $7)
           AND ($8::int IS NULL OR o.run_id = $8)
           AND ($3::text IS NULL OR o.statement ILIKE '%' || $3 || '%')
         ORDER BY string_to_array(c.ref, '.')::int[], o.id
         LIMIT $4
        """,
        level,
        evidence,
        search,
        limit,
        decidable,
        tier,
        reason,
        run,
    )
    return [dict(row) for row in rows]


class StartAssessment(BaseModel):
    source_run: int = Field(description="the ingest whose obligations to narrow")
    scope: str = Field(min_length=3, description="what is being built, in your words")


class AnswerQuestion(BaseModel):
    question_id: int
    answer: str = Field(description="yes | no | unsure")


@router.post(
    "/assessments",
    dependencies=[Depends(auth.require_token), Depends(limits.spend_limit)],
)
async def start_assessment(body: StartAssessment) -> dict[str, Any]:
    """Open an applicability interview (workflow B).

    Runs to the first question and parks at `awaiting_input`. Unlike ingest
    and audit this is NOT a background task: a turn is short, and the caller
    wants the question, not a run id to go and poll.
    """
    tracker = await RunTracker.create(
        "assess_applicability",
        {"source_run": body.source_run, "scope": body.scope},
    )
    try:
        result = await interview.start_assessment(
            tracker, source_run=body.source_run, scope=body.scope
        )
    except Exception as exc:
        await tracker.fail(f"{type(exc).__name__}: {exc}")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"run_id": tracker.run_id, **result}


@router.get("/assessments/{assessment_id}")
async def read_assessment(assessment_id: int) -> dict[str, Any]:
    """The interview so far: every question, every answer, what is still live.

    Readable without a token, like every other read. The answers are the
    audit trail of how the obligation set was narrowed, which is the point of
    recording them.
    """
    try:
        return await interview.read(assessment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/assessments/{assessment_id}/answers",
    dependencies=[Depends(auth.require_token), Depends(limits.spend_limit)],
)
async def answer_assessment(
    assessment_id: int, body: AnswerQuestion
) -> dict[str, Any]:
    """Answer the open question, and get the next one or the result."""
    try:
        return await interview.answer_question(
            assessment_id, question_id=body.question_id, answer=body.answer
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/clauses/search")
async def search_clauses(
    q: str = Query(description="free text; matched by words and by meaning"),
    limit: int = Query(default=10, ge=1, le=50),
) -> list[dict[str, Any]]:
    """Hybrid search over the clause corpus.

    The first consumer of `clause.tsv` and `clause.embedding`, which have
    been written at every ingest since 001 and read by nothing. Workflow B
    needs this to retrieve candidate obligations before it can ask a
    question about them; it is exposed on its own because an index with no
    endpoint is how the two columns went unread for so long.

    Each row carries `lexical_rank` and `semantic_rank` alongside the fused
    `score`, so a caller can see WHICH engine found a result. A hit only the
    vector half found is a different kind of answer from one both agreed on,
    and collapsing them into a single number hides that.
    """
    return await retrieval.search_clauses(q, limit=limit)


@router.get("/findings")
async def list_findings(
    run: int | None = None,
    verdict: str | None = Query(
        None, pattern="^(satisfied|violated|needs_human|not_applicable)$"
    ),
    ref: str | None = None,
    # Ungrounded findings are IN the table by design — a fabricated citation
    # is the evidence of how the auditor failed, and deleting it would defeat
    # the check that caught it. This filter is how a reader separates "what
    # did it find" from "where did it make something up"; neither view hides
    # a row from the other.
    grounded: bool | None = None,
    limit: int = Query(200, ge=1, le=1000),
) -> list[dict[str, Any]]:
    """Findings, with the obligation each one judged and any human decision.

    Ordered by what an operator opens the page to see: breaches first, then
    what needs a person, then the passes, then what the clause never governed.
    """
    rows = await db.fetch(
        """
        SELECT f.id, f.run_id, f.obligation_id, f.repo, f.revision,
               f.captured_at,
               f.applies, f.verdict::text AS verdict, f.reasoning,
               f.absence_means, f.what_would_breach, f.agrees_with_prediction,
               f.patterns, f.files_searched, f.hit_count, f.scope_hits,
               f.plan_agreement::float8 AS plan_agreement,
               f.evidence, f.citations, f.citations_grounded, f.created_at,
               o.statement, o.decidable_with::text AS decidable_with,
               c.ref AS clause_ref, c.title AS clause_title,
               c.level, c.url AS clause_url,
"""
        + precedence.SELECTED
        + """
          FROM finding f
          JOIN obligation o ON o.id = f.obligation_id
          JOIN clause c     ON c.id = o.clause_id
"""
        + precedence.GOVERNING_DECISION
        + """
         WHERE ($1::int  IS NULL OR f.run_id = $1)
           AND ($2::text IS NULL OR f.verdict::text = $2)
           AND ($3::text IS NULL OR c.ref = $3)
           AND ($4::bool IS NULL OR f.citations_grounded = $4)
         ORDER BY CASE f.verdict
                    WHEN 'violated'       THEN 0
                    WHEN 'needs_human'    THEN 1
                    WHEN 'satisfied'      THEN 2
                    WHEN 'not_applicable' THEN 3
                  END,
                  string_to_array(c.ref, '.')::int[], f.id
         LIMIT $5
        """,
        run, verdict, ref, grounded, limit,
    )
    return [links.with_links(precedence.attach(row)) for row in rows]


@router.get("/findings/diff")
async def diff_runs(before: int, after: int) -> dict[str, Any]:
    """What changed between two audit runs, obligation by obligation.

    The product promises that a re-run tells you what regressed rather than
    repeating the whole list. This is that endpoint.

    It refuses two comparisons rather than answering them badly:

    * a run that is not an audit, or recorded no result — there is nothing to
      compare and nothing to attribute a movement to;
    * two audits built on different ingest runs. Obligations are model output
      and two extractions do not agree, so pairing them by clause reference
      would put two different duties side by side and report the difference
      as a change in the code. The caller is told to re-audit against one
      extraction instead.

    Everything else is answered, including a comparison across repositories,
    which is legitimate but is not a history — `attributable_to` says so.
    """
    rows = await db.fetch(
        "SELECT id, workflow, status, result FROM run WHERE id = ANY($1::bigint[])",
        [before, after],
    )
    runs = {row["id"]: row for row in rows}

    for side, run_id in (("before", before), ("after", after)):
        run = runs.get(run_id)
        if run is None:
            raise HTTPException(404, f"{side} run {run_id} not found")
        if run["workflow"] != "audit_repo":
            raise HTTPException(
                400,
                f"{side} run {run_id} is a {run['workflow']} run; "
                "only audits produce findings to compare",
            )
        if not run["result"]:
            raise HTTPException(
                409,
                f"{side} run {run_id} {run['status']} and recorded no result, "
                "so there is nothing to compare it on",
            )

    old, new = runs[before]["result"], runs[after]["result"]
    if old.get("source_run") != new.get("source_run"):
        raise HTTPException(
            409,
            f"run {before} audited the obligations of ingest "
            f"{old.get('source_run')} and run {after} those of ingest "
            f"{new.get('source_run')}. Those are different obligations, not "
            "the same ones at two points in time — re-audit both against one "
            "extraction to compare them.",
        )

    findings = await db.fetch(
        """
        SELECT f.run_id, f.id, f.obligation_id, f.applies, f.revision,
               f.captured_at,
               f.verdict::text AS verdict, f.reasoning,
               f.files_searched, f.hit_count, f.scope_hits,
               f.plan_agreement::float8 AS plan_agreement, f.citations,
               o.statement,
               c.ref AS clause_ref, c.title AS clause_title,
               c.level, c.url AS clause_url,
"""
        + precedence.SELECTED
        + """
          FROM finding f
          JOIN obligation o ON o.id = f.obligation_id
          JOIN clause c     ON c.id = o.clause_id
"""
        + precedence.GOVERNING_DECISION
        + """
         WHERE f.run_id = ANY($1::bigint[])
        """,
        [before, after],
    )

    attributed = diff.attribution(old, new)
    compared = diff.compare(
        [dict(r) for r in findings if r["run_id"] == before],
        [dict(r) for r in findings if r["run_id"] == after],
        attributed=attributed,
    )
    return {
        "before": _audited(before, runs[before]),
        "after": _audited(after, runs[after]),
        "comparable": attributed,
        **compared,
    }


def _audited(run_id: int, run: Any) -> dict[str, Any]:
    """The half of a run's result that says what it audited, not what it found."""
    result = run["result"]
    return {
        "run": run_id,
        "repo": result.get("repo"),
        "revision": result.get("revision"),
        # Shown as well as compared. `attribution()` already reads it, but
        # without it here two DOM runs print identical stamps — same URL,
        # both revisions null — under an `attributable_to: "code"` a reader
        # has no way to account for. The capture time IS what moved.
        "captured_at": result.get("captured_at"),
        "routes": result.get("routes"),
        "configuration": result.get("configuration"),
        "source_run": result.get("source_run"),
        "tier": result.get("tier"),
        "obligations": result.get("obligations"),
        "findings": result.get("findings"),
    }


@router.get("/stats")
async def stats(run: int | None = None) -> dict[str, Any]:
    row = await db.fetchrow(
        """
        SELECT
          (SELECT count(*) FROM clause WHERE NOT obsolete)              AS clauses,
          (SELECT count(*) FROM obligation
            WHERE superseded_by IS NULL AND ($1::int IS NULL OR run_id = $1))
                                                                        AS obligations,
          (SELECT count(*) FROM obligation
            WHERE superseded_by IS NULL AND evidence_in_code
              AND ($1::int IS NULL OR run_id = $1))                     AS evidence_in_code,
          (SELECT count(*) FROM obligation
            WHERE superseded_by IS NULL AND machine_decidable
              AND ($1::int IS NULL OR run_id = $1))                     AS machine_decidable,
          -- What an agent holding only a checkout can settle. The aggregate
          -- above counts duties it may still need a rendered page to decide.
          (SELECT count(*) FROM obligation
            WHERE superseded_by IS NULL AND decidable_with = 'source'
              AND ($1::int IS NULL OR run_id = $1))                     AS decidable_from_source,
          (SELECT count(*) FROM obligation
            WHERE critic_verdict = 'not_an_obligation'
              AND ($1::int IS NULL OR run_id = $1))                     AS critic_rejected,
          (SELECT count(*) FROM decision)                               AS decisions
        """,
        run,
    )
    stats = dict(row) if row else {}
    if stats:
        # Two breakdowns rather than two more totals. "77 undecidable" is a
        # number you can do nothing with; "23 of them need evidence this
        # product cannot reach" is a roadmap.
        stats["by_tier"] = {
            r["k"]: r["n"] for r in await db.fetch(
                """SELECT decidable_with::text AS k, count(*) AS n FROM obligation
                    WHERE superseded_by IS NULL AND decidable_with IS NOT NULL
                      AND ($1::int IS NULL OR run_id = $1)
                    GROUP BY 1 ORDER BY 2 DESC""", run
            )
        }
        stats["by_reason"] = {
            r["k"]: r["n"] for r in await db.fetch(
                """SELECT undecidable_because::text AS k, count(*) AS n FROM obligation
                    WHERE superseded_by IS NULL AND undecidable_because IS NOT NULL
                      AND ($1::int IS NULL OR run_id = $1)
                    GROUP BY 1 ORDER BY 2 DESC""", run
            )
        }
    return stats


# ──────────────────────── decision memory (tier 6) ───────────────────────────


class RecordDecision(BaseModel):
    subject_type: str = Field(pattern="^(obligation|finding)$")
    subject_id: int
    verdict: str = Field(pattern="^(accepted|rejected|waived|false_positive)$")
    rationale: str = Field(min_length=1)
    decided_by: str = Field(min_length=1)
    ticket_ref: str | None = None


@router.post("/decisions", dependencies=[Depends(auth.require_token)])
async def record_decision(body: RecordDecision) -> dict[str, Any]:
    """Human authority. Append-only, outranks anything the model produced."""
    row = await db.fetchrow(
        """
        INSERT INTO decision (subject_type, subject_id, verdict, rationale,
                              decided_by, ticket_ref)
        VALUES ($1, $2, $3, $4, $5, $6)
        RETURNING id, decided_at
        """,
        body.subject_type,
        body.subject_id,
        body.verdict,
        body.rationale,
        body.decided_by,
        body.ticket_ref,
    )
    return dict(row)
