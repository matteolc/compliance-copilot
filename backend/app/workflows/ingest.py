"""Workflow A — Obligation Extraction.

Agentic *ingest*. Most designs only put a model at query time; putting a
critic-reviewed extraction pass at ingest is what turns a pile of chunks into
an obligation graph you can count, filter and audit.

Pipeline:

    fetch (deterministic)
      -> parse (deterministic, zero hallucination risk)
        -> store clauses + embeddings
          -> extract obligations      [effort=low,  one call per clause]
            -> ground-check quotes    [deterministic string check]
              -> critique flagged     [effort=high, low volume]
                -> embed + store

Only `critique` sees a second model pass, and only for obligations that are
either low-confidence, ungrounded, or in the audit sample. That is the whole
cost-control story — no cascade needed.
"""

import asyncio
import logging
import random
from typing import Awaitable, Callable

from .. import db
from ..config import settings
from ..corpus.wcag import Clause, ParsedDocument, fetch_wcag22, parse_wcag22
from ..embeddings import embed
from ..llm import extraction
from ..llm.client import call_json
from ..runs.tracker import RunTracker

log = logging.getLogger(__name__)

# Obligations below this confidence always go to the critic.
CRITIC_CONFIDENCE_THRESHOLD = 0.85
# Plus this fraction of everything else, to calibrate the extractor.
CRITIC_AUDIT_SAMPLE = 0.10


async def ingest_wcag(
    tracker: RunTracker,
    *,
    limit: int | None = None,
    sample: Callable[[], float] = random.random,
    fetcher: Callable[[], Awaitable[str]] = fetch_wcag22,
) -> dict:
    """Run the full ingest. `limit` caps clauses — use it to smoke-test for cents.

    `sample` and `fetcher` are injected rather than called directly so the
    workflow is deterministically testable: a constant sampler pins the critic
    audit path, and a fixture fetcher keeps tests offline.
    """
    async with tracker.step("fetch WCAG 2.2", "deterministic") as step:
        html = await fetcher()
        step.output = {"bytes": len(html)}

    async with tracker.step("parse clauses", "deterministic") as step:
        document = parse_wcag22(html)
        step.output = {
            "clauses": len(document.clauses),
            "current": sum(1 for c in document.clauses if not c.obsolete),
        }

    async with tracker.step("store clauses + embeddings", "deterministic") as step:
        document_id, clause_ids = await _store_document(document)
        step.output = {"document_id": document_id, "stored": len(clause_ids)}

    targets = [c for c in document.clauses if not c.obsolete]
    if limit is not None:
        targets = targets[:limit]
    await tracker.progress(
        f"reading {len(targets)} section{'' if len(targets) == 1 else 's'} "
        f"of the standard"
    )

    semaphore = asyncio.Semaphore(settings().llm_concurrency)

    async def run_one(clause: Clause) -> list[dict]:
        async with semaphore:
            return await _extract_for_clause(
                tracker, clause, clause_ids[clause.ref], sample
            )

    # Warm the cache before fanning out. A cache write is not visible to
    # requests already in flight, so releasing N calls at once makes all N miss
    # and each pay the write premium (1.25x input) to store the same prefix —
    # the exact opposite of the intent. Letting the first clause finish alone
    # turns every call after it into a cache read at 0.05x.
    #
    # It matters most at small `limit`, where the whole fan-out fits inside the
    # concurrency bound: without this, the trial run the docs tell you to do
    # before a full ingest is the one run that can never demonstrate caching.
    results: list = []
    if targets:
        results.extend(
            await asyncio.gather(run_one(targets[0]), return_exceptions=True)
        )
    if len(targets) > 1:
        results.extend(
            await asyncio.gather(
                *(run_one(c) for c in targets[1:]), return_exceptions=True
            )
        )

    stored: list[dict] = []
    failures = 0
    first_error: str | None = None
    for clause, result in zip(targets, results):
        if isinstance(result, BaseException):
            failures += 1
            if first_error is None:
                first_error = f"{type(result).__name__}: {result}"
            log.warning("clause %s failed: %s", clause.ref, result)
            continue
        stored.extend(result)

    # Failure isolation needs a floor. Counting failures instead of raising is
    # right for one bad clause among many — but a run where EVERY clause failed
    # is not a successful run that happened to find nothing, and reporting
    # "0 obligations, succeeded" is exactly how a compliance tool produces a
    # clean-looking result from a total outage (a bad API key does this).
    if targets and failures == len(targets):
        raise RuntimeError(
            f"all {failures} clauses failed; first error: {first_error}"
        )

    summary = {
        "clauses_processed": len(targets),
        "clauses_failed": failures,
        "obligations": len(stored),
        # Two numbers, because they answer different questions: how much of
        # the instrument a repository can speak to at all, and how much of it
        # an agent can settle without a person.
        "trigger_detectable": sum(1 for o in stored if o["trigger_detectable"]),
        "evidence_in_code": sum(1 for o in stored if o["evidence_in_code"]),
        "machine_decidable": sum(1 for o in stored if o["machine_decidable"]),
        # Broken out by what settles it, because the aggregate above hides the
        # thing workflow C needs: an agent with only a checkout can run the
        # `source` rules and none of the others.
        "decidable_with": {
            tier: sum(1 for o in stored if o["decidable_with"] == tier)
            for tier in extraction.EVIDENCE_TIERS
        },
        # Why the other 73 are not decidable. The mirror of the gold set's
        # decision_rules: it makes the extractor's refusals arguable, and the
        # reasons point at different work rather than one backlog.
        "undecidable_because": {
            reason: sum(1 for o in stored if o["undecidable_because"] == reason)
            for reason in extraction.UNDECIDABLE_REASONS
            if any(o["undecidable_because"] == reason for o in stored)
        },
        # Three numbers, not one. "Rejected: 0" on its own cannot tell you
        # whether the critic is agreeing or simply never being asked, and that
        # is the question the audit sample exists to answer.
        "critiqued": sum(1 for o in stored if o["critic_verdict"] is not None),
        "rejected_by_critic": sum(
            1 for o in stored if o["critic_verdict"] == "not_an_obligation"
        ),
        "corrected_by_critic": sum(
            1 for o in stored
            if o["critic_verdict"] in ("incomplete", "should_be_split")
        ),
        # Counted apart from rejections: the duty stands, its evidence does
        # not. Lumping the two together is what hid three correct obligations
        # on clause 1.4.1 behind "not an obligation".
        "weak_citations": sum(
            1 for o in stored if o["critic_verdict"] == "weak_citation"
        ),
        "spliced_citations": sum(
            1 for o in stored if o["critic_verdict"] == "spliced_citation"
        ),
        "ungrounded_quotes": sum(1 for o in stored if not o["quote_grounded"]),
        "cost_usd": round(tracker.cost_usd, 4),
        # Stamped on the run so a later eval can tell whether two runs are
        # comparable, instead of silently averaging across a prompt change.
        "configuration": extraction.configuration_hash(),
    }
    return summary


async def _extract_for_clause(
    tracker: RunTracker,
    clause: Clause,
    clause_id: int,
    sample: Callable[[], float] = random.random,
) -> list[dict]:
    result = await call_json(
        tracker,
        step_name=f"extract {clause.ref}",
        cached_system=extraction.EXTRACT_SYSTEM,
        user_content=extraction.extraction_prompt(clause),
        schema=extraction.EXTRACT_SCHEMA,
        result_model=extraction.ExtractionResult,
        effort="low",
    )

    stored: list[dict] = []
    for obligation in result.obligations:
        grounding = extraction.quote_grounding(clause, obligation.quote)
        grounded = grounding == "grounded"

        needs_critic = (
            not grounded
            # A span can be present and still cite nothing. Length is the only
            # deterministic signal we have for that, and it only routes.
            or not extraction.quote_is_substantial(obligation.quote)
            or obligation.confidence < CRITIC_CONFIDENCE_THRESHOLD
            or sample() < CRITIC_AUDIT_SAMPLE
        )

        verdict = None
        notes = None
        if needs_critic:
            critique = await call_json(
                tracker,
                step_name=f"critique {clause.ref}",
                cached_system=extraction.CRITIC_SYSTEM,
                user_content=extraction.critic_prompt(clause, obligation, grounded),
                schema=extraction.CRITIC_SCHEMA,
                result_model=extraction.CriticResult,
                effort="high",
            )
            # The critic answers four narrow questions; the verdict is derived
            # here, in code. See extraction.critic_verdict.
            verdict = extraction.critic_verdict(critique, grounding=grounding)
            notes = critique.reasoning

            # A rejected obligation is stored exactly as the extractor produced
            # it. It is evidence about extractor quality, and correcting it
            # would destroy the only record of what went wrong. `weak_citation`
            # is not a rejection — the duty stands, the evidence does not — so
            # its statement may still be improved.
            # `spliced_citation` is not a rejection either: the duty is in the
            # clause, only the span cited for it is not.
            if verdict != "not_an_obligation":
                if critique.revised_statement:
                    obligation.statement = critique.revised_statement
                if not critique.conditions_complete:
                    obligation.trigger_conditions.extend(critique.missing_conditions)

        row = await _store_obligation(
            tracker.run_id, clause_id, obligation, grounded, verdict, notes
        )
        stored.append(row)

    return stored


async def _store_document(document: ParsedDocument) -> tuple[int, dict[str, int]]:
    vectors = await embed([f"{c.title}. {c.body}" for c in document.clauses])

    async with db.pool().acquire() as conn:
        async with conn.transaction():
            doc_row = await conn.fetchrow(
                """
                INSERT INTO source_document (instrument, version, title, url, content_hash)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (instrument, version) DO UPDATE
                    SET title = EXCLUDED.title,
                        url = EXCLUDED.url,
                        content_hash = EXCLUDED.content_hash,
                        fetched_at = now()
                RETURNING id
                """,
                document.instrument,
                document.version,
                document.title,
                document.url,
                document.content_hash,
            )
            document_id = doc_row["id"]

            clause_ids: dict[str, int] = {}
            for clause, vector in zip(document.clauses, vectors):
                row = await conn.fetchrow(
                    """
                    INSERT INTO clause (document_id, ref, anchor, title, path, level,
                                        body, url, obsolete, content_hash, embedding)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::vector)
                    ON CONFLICT (document_id, ref) DO UPDATE
                        SET anchor = EXCLUDED.anchor,
                            title = EXCLUDED.title,
                            path = EXCLUDED.path,
                            level = EXCLUDED.level,
                            body = EXCLUDED.body,
                            url = EXCLUDED.url,
                            obsolete = EXCLUDED.obsolete,
                            content_hash = EXCLUDED.content_hash,
                            embedding = EXCLUDED.embedding
                    RETURNING id
                    """,
                    document_id,
                    clause.ref,
                    clause.anchor,
                    clause.title,
                    clause.path,
                    clause.level,
                    clause.body,
                    clause.url,
                    clause.obsolete,
                    clause.content_hash,
                    db.to_vector(vector),
                )
                clause_ids[clause.ref] = row["id"]

    return document_id, clause_ids


async def _store_obligation(
    run_id: int,
    clause_id: int,
    obligation: extraction.ExtractedObligation,
    grounded: bool,
    verdict: str | None,
    notes: str | None,
) -> dict:
    vector = (await embed([obligation.statement]))[0]
    row = await db.fetchrow(
        """
        INSERT INTO obligation (clause_id, run_id, actor, modality, statement,
                                trigger_conditions, trigger_logic,
                                evidence_required,
                                trigger_detectable, evidence_in_code,
                                machine_decidable, decidable_with,
                                undecidable_because, confidence,
                                quote, quote_grounded,
                                critic_verdict, critic_notes, embedding)
        VALUES ($1,$2,$3,$4::modality,$5,$6,$7::trigger_logic,$8,$9,$10,$11,
                $12::evidence_tier,$13::undecidable_reason,
                $14,$15,$16,$17,$18,$19::vector)
        RETURNING id
        """,
        clause_id,
        run_id,
        obligation.actor,
        obligation.modality,
        obligation.statement,
        obligation.trigger_conditions,
        obligation.trigger_logic,
        obligation.evidence_required,
        obligation.trigger_detectable,
        obligation.evidence_in_code,
        obligation.machine_decidable,
        obligation.decidable_with,
        obligation.undecidable_because,
        obligation.confidence,
        obligation.quote,
        grounded,
        verdict,
        notes,
        db.to_vector(vector),
    )
    return {
        "id": row["id"],
        "clause_id": clause_id,
        "statement": obligation.statement,
        "trigger_detectable": obligation.trigger_detectable,
        "evidence_in_code": obligation.evidence_in_code,
        "machine_decidable": obligation.machine_decidable,
        "decidable_with": obligation.decidable_with,
        "undecidable_because": obligation.undecidable_because,
        "critic_verdict": verdict,
        "quote_grounded": grounded,
    }
