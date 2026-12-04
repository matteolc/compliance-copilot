"""Workflow C — Repository Audit.

Takes the obligations an ingest run extracted and asks, for one repository,
what it does about each of them. The output is a `finding` row per obligation:
a verdict, the search that produced it, and the lines it rests on.

    scan repository          deterministic — files, vocabulary, locale strings
      plan the search        effort=medium, N samples, patterns union
        run the patterns     deterministic — regex, file and line
          resolve symbols    deterministic — follow components to definitions
            judge            effort=high, sees only matched lines
              ground-check   deterministic: is that snippet really there?
                store        finding row, including ungrounded ones

The asymmetry with Workflow A is deliberate. Extraction reads one clause and
produces obligations; auditing reads one obligation and must find the relevant
few lines in a repository far larger than any context window. Retrieval is not
an optimisation here, it is the thing between this and a real repository.

Only `source`-tier obligations are auditable by default. The tier was split
out precisely so this workflow could ask for the subset an agent holding only
a checkout can settle — `dom` needs a rendered page and `runtime` a driven
one, and treating them alike is how an audit reports a pass it never tested.
"""

import asyncio
import datetime
import logging
import pathlib
from typing import Any

from .. import db
from ..config import settings
from ..llm import audit as prompts
from ..llm.client import call_json
from ..repo import render, scan
from ..runs.tracker import RunTracker

log = logging.getLogger(__name__)

# `runtime` is still only an enum value: an obligation that needs a DRIVEN
# page (focus moved, a form submitted, a dialog opened) has no evidence
# source here. It is refused rather than accepted and quietly audited against
# whatever the other tiers collect, which is the failure this list used to
# invite — `dom` was in it for a week while every capture was source text.
AUDITABLE_TIERS = ("source", "dom")


async def audit_repo(
    tracker: RunTracker,
    *,
    source_run: int,
    repo: str,
    tier: str = "source",
    limit: int | None = None,
    obligation_ids: list[int] | None = None,
    plan_samples: int = prompts.PLAN_SAMPLES,
    include_tests: bool = False,
    routes: list[str] | None = None,
) -> dict[str, Any]:
    """Audit `repo` against the obligations of `source_run` at `tier`.

    `source_run` is an ingest run, not an audit run: an audit is always
    against a named extraction, because the obligations themselves are model
    output and two ingests do not agree. A finding whose obligation you cannot
    point at is not reviewable.

    `obligation_ids` narrows to named duties and still requires them to be of
    `tier` — it is a filter, not an override, so it cannot quietly audit a
    `runtime` duty against a checkout. The eval needs it: a planted repository
    tests one obligation, and `limit` can only take a prefix of the list.

    `repo` is a filesystem path at the `source` tier and a base URL at the
    `dom` tier, where `routes` says which pages of it to render. One field
    rather than two because it is one idea — the audited target's identity,
    which is also what a human ruling attaches to
    ([ADR 0007](../../../docs/decisions/0007-dom-tier-renders-a-url.md)).
    """
    if tier not in AUDITABLE_TIERS:
        raise ValueError(f"unknown evidence tier {tier!r}")

    # Obligations BEFORE evidence. The selection is one indexed query and
    # the collection is a filesystem walk or, at the DOM tier, a browser
    # launch and a network request per route — so discovering that this
    # run has nothing to audit must not cost a capture first.
    async with tracker.step("select obligations", "deterministic") as step:
        rows = await db.fetch(
            """
            SELECT o.id, c.ref, c.title, o.statement, o.trigger_conditions,
                   o.trigger_logic::text AS trigger_logic, o.evidence_required
              FROM obligation o JOIN clause c ON c.id = o.clause_id
             WHERE o.run_id = $1 AND o.decidable_with = $2::evidence_tier
               AND o.superseded_by IS NULL
               AND ($3::bigint[] IS NULL OR o.id = ANY($3::bigint[]))
             ORDER BY string_to_array(c.ref, '.')::int[], o.id
            """,
            source_run, tier, obligation_ids,
        )
        obligations = [dict(r) for r in rows]

        # An id that matched nothing is a caller error, not an empty result.
        # Silently auditing four of the five duties someone named is how a
        # score gets reported over a set that is not the set they chose.
        if obligation_ids is not None:
            missing = sorted(set(obligation_ids) - {o["id"] for o in obligations})
            if missing:
                raise ValueError(
                    f"run {source_run} has no {tier}-tier obligation "
                    f"{', '.join(str(m) for m in missing)}"
                )

        if limit is not None:
            obligations = obligations[:limit]
        step.output = {"obligations": len(obligations), "tier": tier,
                       "source_run": source_run,
                       "obligation_ids": obligation_ids}

    if not obligations:
        raise RuntimeError(
            f"run {source_run} has no {tier}-tier obligations to audit"
        )

    captured_at: str | None = None

    if tier == "dom":
        target_name = render.resolve_origin(repo, settings().audit_origins)
        wanted = routes or ["/"]
        async with tracker.step("render pages", "deterministic") as step:
            captured_at = (
                datetime.datetime.now(datetime.UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            )
            files, redacted = await render.capture(
                target_name, wanted, captured_at=captured_at
            )
            vocabulary = render.vocabulary(files)
            origin, catalogue, commit = {}, {}, None
            failed = [r for r, text in files.items()
                      if "THIS ROUTE DID NOT RENDER" in text]
            step.output = {
                "origin": target_name,
                "routes": wanted,
                "routes_failed": failed,
                "elements": sum(
                    1 for text in files.values()
                    for line in text.splitlines() if line.startswith("[")
                ),
                "chars": sum(len(v) for v in files.values()),
                "captured_at": captured_at,
                "viewport": list(render.VIEWPORT),
                "secrets_redacted": redacted,
            }
            # Every route failing is not an audit of a page that happens to
            # have no elements. It is an audit of nothing, and it must not be
            # allowed to report `not_applicable` for 23 duties.
            if len(failed) == len(wanted):
                raise RuntimeError(
                    f"no route of {target_name} rendered: {', '.join(failed)}"
                )
    else:
        root = pathlib.Path(settings().audit_root)
        target_name = str(scan.resolve_repo(repo, root))
        target = pathlib.Path(target_name)

        async with tracker.step("scan repository", "deterministic") as step:
            files = scan.collect(target, include_tests=include_tests)
            if not files:
                raise RuntimeError(f"no source files under {target}")
            vocabulary, origin = scan.vocabulary(files)
            catalogue = scan.translations(target)
            commit = scan.revision(target)
            step.output = {
                "files": len(files),
                "chars": sum(len(v) for v in files.values()),
                "translated_strings": len(catalogue),
                "revision": commit,
                "tests_included": include_tests,
                # Recorded, not silent. An auditor reading the trace needs to
                # know that something was removed before the model saw it —
                # otherwise a redacted line reads as a line that was never
                # there.
                "secrets_redacted": scan.redaction_count(files),
            }
    # Said to whoever is watching, so it says "requirements" rather than
    # "obligations" — the word the UI uses everywhere a person reads it.
    name = target_name.rstrip("/").rsplit("/", 1)[-1] or target_name
    await tracker.progress(
        f"checking {name} against {len(obligations)} "
        f"requirement{'' if len(obligations) == 1 else 's'}"
    )

    semaphore = asyncio.Semaphore(settings().llm_concurrency)

    async def run_one(obligation: dict, *, warm: bool) -> dict:
        async with semaphore:
            return await _audit_one(
                tracker, obligation, files=files, vocabulary=vocabulary,
                origin=origin, catalogue=catalogue, repo=target_name,
                revision=commit, captured_at=captured_at, tier=tier,
                routes=list(files), plan_samples=plan_samples, warm=warm,
            )

    # Warm the cached prefix before fanning out, for the same reason ingest
    # does: a cache write is not visible to requests already in flight, so
    # releasing N calls at once makes all N miss and each pay the write
    # premium to store the same prefix. There are two prefixes here, and the
    # first obligation warms both — its plan draws are serialised internally
    # (`warm=True`) and its judge call is the only one running.
    results: list[Any] = []
    if obligations:
        results.extend(await asyncio.gather(
            run_one(obligations[0], warm=True), return_exceptions=True
        ))
    if len(obligations) > 1:
        results.extend(await asyncio.gather(
            *(run_one(o, warm=False) for o in obligations[1:]),
            return_exceptions=True,
        ))

    findings: list[dict] = []
    failures = 0
    first_error: str | None = None
    for obligation, result in zip(obligations, results):
        if isinstance(result, BaseException):
            failures += 1
            if first_error is None:
                first_error = f"{type(result).__name__}: {result}"
            log.warning("obligation %s failed: %s", obligation["ref"], result)
            continue
        findings.append(result)

    # The same floor ingest has. A run where every obligation failed is not a
    # successful audit that happened to find nothing, and "0 violations,
    # succeeded" is exactly how a compliance tool produces a clean-looking
    # result from a total outage.
    if obligations and failures == len(obligations):
        raise RuntimeError(
            f"all {failures} obligations failed; first error: {first_error}"
        )

    ungrounded = [f for f in findings if not f["citations_grounded"]]
    return {
        "repo": target_name,
        "revision": commit,
        # Null at the source tier and set at the DOM tier, where it is the
        # closest thing to a revision there is. The diff needs ONE of the two
        # to tell "the audited thing moved" from "only the tool moved", and a
        # DOM capture has no commit to offer it.
        "captured_at": captured_at,
        "source_run": source_run,
        "tier": tier,
        "routes": list(files) if tier == "dom" else None,
        "files_scanned": len(files),
        "obligations": len(obligations),
        "obligations_failed": failures,
        "findings": len(findings),
        # The headline, and deliberately four numbers rather than one. "2
        # violations" alone cannot tell you whether the other 6 passed or
        # were never in scope, and those mean very different things.
        "violated": sum(1 for f in findings if f["verdict"] == "violated"),
        "satisfied": sum(1 for f in findings if f["verdict"] == "satisfied"),
        "needs_human": sum(1 for f in findings if f["verdict"] == "needs_human"),
        "not_applicable": sum(1 for f in findings if f["verdict"] == "not_applicable"),
        # How often the judge overruled what the plan pre-registered. A high
        # number is not a fault — the planner never saw the repository — but
        # it is the signal that the prediction step is not pulling its weight.
        "overruled_prediction": sum(
            1 for f in findings if not f["agrees_with_prediction"]
        ),
        "citations": sum(len(f["citations"]) for f in findings),
        # Stored, not dropped. This is the number that matters most: a
        # fabricated citation is the failure the grounding check exists to
        # catch, and hiding it would defeat the check.
        "fabricated_citations": sum(
            1 for f in ungrounded for c in f["citations"] if not c["grounded"]
        ),
        "findings_with_fabrication": len(ungrounded),
        "cost_usd": round(tracker.cost_usd, 4),
        "configuration": prompts.configuration_hash(),
    }


async def _audit_one(
    tracker: RunTracker,
    obligation: dict,
    *,
    files: dict[str, str],
    vocabulary: str,
    origin: dict[str, str],
    catalogue: dict[str, str],
    repo: str,
    revision: str | None,
    captured_at: str | None,
    tier: str,
    routes: list[str],
    plan_samples: int,
    warm: bool,
) -> dict:
    ref = obligation["ref"]
    dom = tier == "dom"

    async def draw() -> prompts.SearchPlan:
        return await call_json(
            tracker,
            step_name=f"plan {ref}",
            cached_system=prompts.DOM_PLAN_SYSTEM if dom else prompts.PLAN_SYSTEM,
            user_content=(
                prompts.dom_plan_prompt(obligation, vocabulary) if dom
                else prompts.plan_prompt(obligation, vocabulary)
            ),
            schema=prompts.DOM_PLAN_SCHEMA if dom else prompts.PLAN_SCHEMA,
            result_model=prompts.SearchPlan,
            effort="medium",
            max_tokens=3000,
        )

    if warm or plan_samples <= 1:
        # Serial, so the first draw writes the cache the rest then read.
        samples = [await draw() for _ in range(plan_samples)]
    else:
        samples = list(await asyncio.gather(*(draw() for _ in range(plan_samples))))

    plan = prompts.union_plans(samples)

    async with tracker.step(f"search {ref}", "deterministic") as step:
        hits, searched, broken = scan.run_search(files, plan.patterns, plan.globs)
        agreement, sizes = scan.plan_agreement(
            files, [(s.patterns, s.globs) for s in samples]
        )
        shown, _ = scan.select_hits(hits)
        # Source-tier only, and not because it would crash on a capture. The
        # browser already did both jobs: an accessible name computed from
        # `t("close")` arrives as the string a screen reader speaks, and a
        # component's rendered output IS the inventory. Resolving symbols
        # against element lines would find nothing and say so at length.
        symbols: list[scan.Symbol] = []
        strings: list[str] = []
        if not dom:
            symbols = scan.resolve_symbols(files, hits, origin)
            # What the shown matches sit INSIDE, after what they call —
            # computed from `shown` rather than every hit, because a
            # definition enclosing a line the judge never sees is weight
            # without evidence.
            symbols += scan.enclosing_definitions(
                files, shown, skip={s.name for s in symbols}
            )
            strings = scan.lookup_keys(shown, catalogue)
        step.output = {
            "patterns": len(plan.patterns),
            "files_searched": searched,
            "hits": len(hits),
            "scope_hits": len(scan.scope_hits(hits)),
            "absence_means": plan.absence_means,
            "plan_agreement": round(agreement, 3),
            "hits_per_sample": sizes,
            # An invalid regex costs one pattern, not the obligation — but it
            # is recorded, because a plan that keeps producing them is a
            # prompt problem and this is the only place it would show.
            "unusable_patterns": broken,
            "symbols_resolved": sum(1 for s in symbols if s.body),
            "enclosing_resolved": sum(1 for s in symbols if "encloses" in s.where),
        }

    result = await call_json(
        tracker,
        step_name=f"judge {ref}",
        cached_system=prompts.DOM_AUDIT_SYSTEM if dom else prompts.AUDIT_SYSTEM,
        user_content=(
            prompts.dom_audit_prompt(
                obligation, plan, hits, routes, captured_at or "unknown"
            ) if dom
            else prompts.audit_prompt(
                obligation, plan, hits, searched, symbols, strings
            )
        ),
        schema=prompts.AUDIT_SCHEMA,
        result_model=prompts.AuditResult,
        effort="high",
        max_tokens=4000,
    )

    async with tracker.step(f"ground {ref}", "deterministic") as step:
        citations = [
            {
                "file": c.file,
                "snippet": c.snippet,
                "grounded": scan.citation_grounded(files, c),
                # Already computed to decide `grounded`, and thrown away
                # until now. Criterion 1's code link had no line to land on.
                "line": scan.citation_line(files, c),
            }
            for c in result.citations
        ]
        step.output = {
            "citations": len(citations),
            "fabricated": sum(1 for c in citations if not c["grounded"]),
        }

    return await _store_finding(
        tracker.run_id, obligation, plan, result, hits, searched,
        citations, agreement, repo, revision, captured_at,
    )


async def _store_finding(
    run_id: int,
    obligation: dict,
    plan: prompts.SearchPlan,
    result: prompts.AuditResult,
    hits: list[scan.Hit],
    searched: int,
    citations: list[dict],
    agreement: float,
    repo: str,
    revision: str | None,
    captured_at: str | None,
) -> dict:
    # The database enforces this too (migration 008). Checking it here as well
    # buys a legible error: a constraint violation names `verdict_matches_
    # applies` and nothing else, and this is a model failure worth being able
    # to read in a step's error field.
    if (result.verdict == "not_applicable") != (not result.applies):
        raise RuntimeError(
            f"incoherent finding for {obligation['ref']}: applies="
            f"{result.applies} with verdict={result.verdict!r}"
        )

    # Only the lines, not the surrounding windows. The context exists to let
    # the judge read a match; storing it would multiply every row by nine for
    # evidence a reader can regenerate by opening the file.
    evidence = [
        {"file": h.file, "line": h.line, "text": h.text,
         "finds": h.finds, "kinds": h.kinds, "what": h.what}
        for h in scan.select_hits(hits)[0]
    ]

    row = await db.fetchrow(
        """
        INSERT INTO finding (run_id, obligation_id, repo, revision,
                             captured_at, applies, verdict, reasoning,
                             absence_means, what_would_breach,
                             agrees_with_prediction, patterns,
                             files_searched, hit_count, scope_hits,
                             plan_agreement, evidence, citations,
                             citations_grounded)
        VALUES ($1,$2,$3,$4,$5,$6,$7::finding_verdict,$8,$9,$10,$11,$12,
                $13,$14,$15,$16,$17,$18,$19)
        RETURNING id
        """,
        run_id,
        obligation["id"],
        repo,
        revision,
        datetime.datetime.fromisoformat(captured_at) if captured_at else None,
        result.applies,
        result.verdict,
        result.reasoning,
        plan.absence_means,
        plan.what_would_breach,
        result.agrees_with_prediction,
        [p.model_dump() for p in plan.patterns],
        searched,
        len(hits),
        len(scan.scope_hits(hits)),
        round(agreement, 3),
        evidence,
        citations,
        all(c["grounded"] for c in citations),
    )
    return {
        "id": row["id"],
        "obligation_id": obligation["id"],
        "ref": obligation["ref"],
        "verdict": result.verdict,
        "applies": result.applies,
        "agrees_with_prediction": result.agrees_with_prediction,
        "citations": citations,
        "citations_grounded": all(c["grounded"] for c in citations),
    }
