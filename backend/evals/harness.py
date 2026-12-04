"""Running the eval and recording what it measured.

Three modes, and only one of them is blocked on human labelling:

    critic      seeded extractions with named defects -> does the critic catch
                them, and does it spare the two sound controls? No labels
                needed: the defects are the labels.
    stability   the same clauses extracted N times -> how much does the output
                move? No labels needed at all; repetition is the measurement.
    extraction  the gold set -> is extraction correct? Needs wcag22.yaml
                filled in by a person, and reports its own coverage honestly
                when it is not.

Every result records the model, the effort, a hash of the prompts and schemas,
and the cost, because a score means nothing detached from the configuration
that produced it. A regression is a score falling against a previous run — not
a single case failing, and never a build break.
"""

import hashlib
import json
import pathlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

import yaml

from app import db
from app.config import settings
from app.corpus.wcag import Clause, parse_wcag22
from app.llm import audit as audit_prompts
from app.llm import extraction
from app.llm.client import call_json
from app.runs.tracker import RunTracker

from . import graders

GOLD_DIR = pathlib.Path(__file__).parent / "gold"
RESULTS_DIR = pathlib.Path(__file__).parent / "results"


# One definition, in the module whose prompts it describes.
configuration_hash = extraction.configuration_hash

# Which prompts a mode's score came from. The `audit` mode measures workflow
# C, whose prompts live in `app/llm/audit.py`, and recording extraction's
# fingerprint against it is worse than recording none: it reads as a real
# provenance claim and silently says the wrong thing. The first audit result
# was written with exactly that defect, caught by noticing the hash did not
# match the one run 22 printed.
CONFIGURATION_OF = {"audit": audit_prompts.configuration_hash}


async def configurations_of(run_ids: list[int]) -> dict[int, str]:
    """What configuration each run was produced under.

    Runs from before this was recorded report `unknown`, which is the honest
    answer and visibly different from "the same as now".
    """
    rows = await db.fetch(
        "SELECT id, result->>'configuration' AS configuration"
        "  FROM run WHERE id = ANY($1::bigint[])",
        run_ids,
    )
    return {r["id"]: r["configuration"] or "unknown" for r in rows}


@dataclass
class EvalResult:
    mode: str
    at: str
    model: str
    configuration: str
    # Which LABELS produced this score. `configuration` says which prompts the
    # run came from; without its counterpart a score silently compares answers
    # against a gold set that has since changed. Added 2026-11-27, the day two
    # labels were corrected and six recorded results moved without any run
    # being repeated.
    gold: str = "n/a"
    cost_usd: float = 0.0
    scores: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)

    def save(self) -> pathlib.Path:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = self.at.replace(":", "").replace("-", "")[:15]
        path = RESULTS_DIR / f"{self.mode}-{stamp}.json"
        path.write_text(json.dumps(asdict(self), indent=2))
        return path


def gold_hash() -> str:
    """Fingerprint of the human labels, over the answers only.

    Deliberately not a hash of the file: comments, notes and formatting change
    without changing a single answer, and a fingerprint that moves for those
    would be noise. `labelled_by` is in, because who read the clause is part of
    the provenance.
    """
    clauses = yaml.safe_load((GOLD_DIR / "wcag22.yaml").read_text())["clauses"]
    material = json.dumps(
        [
            {
                "ref": c["ref"],
                "split": c["split"],
                "labelled_by": c.get("labelled_by"),
                "expected": c.get("expected"),
            }
            for c in sorted(clauses, key=lambda c: c["ref"])
        ],
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:12]


def _result(mode: str, cost: float) -> EvalResult:
    fingerprint = CONFIGURATION_OF.get(mode, configuration_hash)
    return EvalResult(
        mode=mode,
        at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        model=settings().model,
        configuration=fingerprint(),
        gold=gold_hash(),
        cost_usd=round(cost, 4),
    )


def load_clauses(html: str) -> dict[str, Clause]:
    return {c.ref: c for c in parse_wcag22(html).clauses}


# ── critic eval ──────────────────────────────────────────────────────────────


async def run_critic_eval(html: str) -> EvalResult:
    """Put every seeded extraction in front of the critic and score the answers.

    The critic is forced on every case here, unlike the workflow, which only
    calls it when something looks off. We are measuring the critic's judgement,
    not the routing that decides who reaches it.
    """
    cases = yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]
    clauses = load_clauses(html)
    tracker = await RunTracker.create("eval_critic", {"cases": len(cases)})

    graded: list[dict[str, Any]] = []
    for case in cases:
        clause = clauses[case["ref"]]
        obligation = extraction.ExtractedObligation(**case["obligation"])
        grounding = extraction.quote_grounding(clause, obligation.quote)
        grounded = grounding == "grounded"

        critique = await call_json(
            tracker,
            step_name=f"critique {case['id']}",
            cached_system=extraction.CRITIC_SYSTEM,
            user_content=extraction.critic_prompt(clause, obligation, grounded),
            schema=extraction.CRITIC_SCHEMA,
            result_model=extraction.CriticResult,
            effort="high",
        )
        verdict = extraction.critic_verdict(critique, grounding=grounding)
        graded.append({
            "id": case["id"],
            "ref": case["ref"],
            "should_reject": case["should_reject"],
            "expected_verdict": case["expect_verdict"],
            "verdict": verdict,
            # Caught means "not waved through". The exact verdict is reported
            # separately because getting the defect right is a stronger claim
            # than merely objecting to something.
            "caught": case["should_reject"] == (verdict != "valid"),
            "verdict_exact": verdict == case["expect_verdict"],
            "reasoning": critique.reasoning,
        })

    await tracker.finish({"cases": len(graded)})

    result = _result("critic", tracker.cost_usd)
    result.cases = graded
    result.scores = [
        asdict(graders.critic_agreement(graded)),
        asdict(graders.Score(
            "critic_verdict_exact",
            sum(1 for g in graded if g["verdict_exact"]) / max(len(graded), 1),
            "named the specific defect, not just that something was wrong",
        )),
    ]
    return result


# ── stability eval ───────────────────────────────────────────────────────────


async def run_stability_eval(run_ids: list[int]) -> EvalResult:
    """Compare runs that already happened, per clause.

    Takes finished run ids rather than doing the runs, so the spend is the
    caller's decision and an accidental re-run cannot cost money quietly.
    """
    rows = await db.fetch(
        """
        SELECT o.run_id, c.ref, o.modality::text AS modality, o.machine_decidable
          FROM obligation o JOIN clause c ON c.id = o.clause_id
         WHERE o.run_id = ANY($1::bigint[])
         ORDER BY c.ref
        """,
        run_ids,
    )

    per_clause: dict[str, dict[int, list[dict]]] = {}
    for row in rows:
        per_clause.setdefault(row["ref"], {}).setdefault(row["run_id"], []).append(dict(row))

    # Only clauses every run actually covered: a clause one run never reached
    # would otherwise read as perfect instability.
    shared = {
        ref: [runs.get(rid, []) for rid in run_ids]
        for ref, runs in per_clause.items()
        if all(rid in runs for rid in run_ids)
    }

    per_dimension: dict[str, list[float]] = {}
    details: list[dict[str, Any]] = []
    for ref, runs in sorted(shared.items()):
        scores = graders.stability(runs)
        details.append({
            "ref": ref,
            "counts": [len(r) for r in runs],
            "scores": {s.name: round(s.value, 3) for s in scores},
        })
        for score in scores:
            per_dimension.setdefault(score.name, []).append(score.value)

    result = _result("stability", 0.0)
    result.cases = details
    configurations = await configurations_of(run_ids)
    distinct = set(configurations.values())
    result.coverage = {
        "runs": run_ids,
        "clauses_compared": len(shared),
        "run_configurations": configurations,
        # Stability across a prompt change is not stability. Say so rather than
        # reporting a number that looks like one.
        "comparable": len(distinct) == 1 and "unknown" not in distinct,
    }
    result.scores = [
        asdict(graders.Score(name, sum(values) / len(values), f"mean over {len(values)} clauses"))
        for name, values in sorted(per_dimension.items())
    ]
    return result


# ── extraction eval (needs the gold set filled in) ───────────────────────────


# Dimensions scored against a gold answer, and therefore the ones a constant
# reply can game. `grounding` and `citation_substance` are not here: they are
# computed from the output alone and have no gold value to agree with.
GOLD_SCORED = (
    "obligation_count",
    "modality",
    "trigger_detectable",
    "evidence_in_code",
    "machine_decidable",
    "no_false_positives",
)


def trivial_baseline(clauses: list[dict[str, Any]]) -> dict[str, float]:
    """What an extractor that reads nothing at all scores on these clauses.

    One obligation, modality `must`, every flag true — a reply that uses no
    information from the clause and could be a hard-coded constant. It is the
    floor each reported number has to be read against, and on the held-out
    twelve three of them ARE that floor:

        modality            1.000   trivial 1.000
        evidence_in_code    1.000   trivial 1.000
        trigger_detectable  0.722   trivial 0.722
        machine_decidable   0.403   trivial 0.694

    The first two are artefacts of the gold set. Every WCAG success criterion
    is a conformance requirement, so all 36 labelled modalities are `must` and
    nothing an extractor could say would score lower; on the test split every
    clause also has `evidence_in_code == obligation_count`. The third is not
    an artefact. Run 19 answered "all detectable" on all twelve test clauses,
    so `trigger_detectable` has never once been exercised, and reporting it as
    an open dimension at 0.722 described a measurement that was not measuring.
    `machine_decidable` is the one dimension here with signal — it scores
    BELOW the constant, which is a real finding about under-claiming rather
    than a tie.

    This is the pairing rule from `planted.yaml` applied to the other gold
    file: a set where every answer is the same answer scores a judge that
    always gives it at 1.0. The baseline cannot fix that — only more varied
    labels can, and those have to come from a person — but it does stop the
    number being read as a result.

    Deterministic, free, and computed over exactly the clauses that were
    scored, so the comparison is like for like.
    """
    per_dimension: dict[str, list[float]] = {}
    for clause in clauses:
        expected = clause["expected"]
        for score in (
            graders.obligation_count(expected["obligation_count"], 1),
            graders.modality(expected["modalities"], ["must"]),
            graders.trigger_detectable(
                expected["trigger_detectable"], expected["obligation_count"], 1, 1),
            graders.evidence_in_code(
                expected["evidence_in_code"], expected["obligation_count"], 1, 1),
            graders.machine_decidable(
                expected["machine_decidable"], expected["obligation_count"], 1, 1),
            graders.no_false_positives(expected["obligation_count"], 1),
        ):
            per_dimension.setdefault(score.name, []).append(score.value)
    return {
        name: round(sum(values) / len(values), 3)
        for name, values in sorted(per_dimension.items())
    }


async def run_extraction_eval(run_id: int, *, split: str | None = None) -> EvalResult:
    """Score a finished ingest run against the human-labelled gold set."""
    gold = yaml.safe_load((GOLD_DIR / "wcag22.yaml").read_text())["clauses"]
    labelled = [
        c for c in gold
        if c.get("labelled_by") and (split is None or c["split"] == split)
    ]
    unlabelled = [c["ref"] for c in gold if not c.get("labelled_by")]

    result = _result("extraction", 0.0)
    result.coverage = {
        "run_id": run_id,
        "split": split or "all",
        "labelled": len(labelled),
        "unlabelled": len(unlabelled),
        "unlabelled_refs": unlabelled,
    }
    if not labelled:
        return result

    rows = await db.fetch(
        """
        SELECT c.ref, o.modality::text AS modality,
               o.trigger_detectable, o.evidence_in_code, o.machine_decidable,
               o.quote, o.quote_grounded, o.critic_verdict
          FROM obligation o JOIN clause c ON c.id = o.clause_id
         WHERE o.run_id = $1
        """,
        run_id,
    )
    actual: dict[str, list[dict]] = {}
    for row in rows:
        actual.setdefault(row["ref"], []).append(dict(row))

    # A clause the run never reached is not a clause the run got wrong. Scoring
    # it would report a confident number about work that never happened — and
    # because the count grader tolerates +/- 1, a missing clause expecting one
    # obligation would quietly score full marks.
    #
    # Caveat worth stating: this cannot distinguish "not processed" from
    # "processed, produced nothing". WCAG has no clause that legitimately
    # yields zero, so the conflation is harmless here and will not be for an
    # instrument that has definitions in it.
    covered = [c for c in labelled if c["ref"] in actual]
    uncovered = [c["ref"] for c in labelled if c["ref"] not in actual]

    # Runs made before migration 003 stored no quote. Their grounding is not
    # zero, it is unknown, and reporting 0.0 would read as a catastrophic
    # regression in the one dimension that is a correctness invariant.
    quotes_available = any(o.get("quote") for run in actual.values() for o in run)

    result.coverage.update({
        "scored": len(covered),
        "not_in_this_run": uncovered,
        "quotes_available": quotes_available,
        "dimensions_skipped": [] if quotes_available else ["grounding", "citation_substance"],
    })
    if not covered:
        return result

    per_dimension: dict[str, list[float]] = {}
    details: list[dict[str, Any]] = []
    for clause in covered:
        got = actual[clause["ref"]]
        expected = clause["expected"]
        scores = [
            graders.obligation_count(expected["obligation_count"], len(got)),
            graders.modality(
                expected["modalities"], [o["modality"] for o in got]
            ),
            graders.trigger_detectable(
                expected["trigger_detectable"],
                expected["obligation_count"],
                sum(1 for o in got if o["trigger_detectable"]),
                len(got),
            ),
            graders.evidence_in_code(
                expected["evidence_in_code"],
                expected["obligation_count"],
                sum(1 for o in got if o["evidence_in_code"]),
                len(got),
            ),
            graders.machine_decidable(
                expected["machine_decidable"],
                expected["obligation_count"],
                sum(1 for o in got if o["machine_decidable"]),
                len(got),
            ),
            graders.no_false_positives(expected["obligation_count"], len(got)),
        ]
        if quotes_available:
            scores += [graders.grounding_rate(got), graders.citation_substance(got)]
        details.append({
            "ref": clause["ref"],
            "split": clause["split"],
            "scores": {s.name: round(s.value, 3) for s in scores},
            "detail": {s.name: s.detail for s in scores},
        })
        for score in scores:
            per_dimension.setdefault(score.name, []).append(score.value)

    result.cases = details
    # Every gold-scored number is reported next to what a constant reply gets,
    # because three of them have been sitting on their floor and reading as
    # results. The baseline is over `covered`, the same clauses that scored.
    baseline = trivial_baseline(covered)
    result.coverage["trivial_baseline"] = baseline
    result.scores = [
        asdict(graders.Score(
            name,
            sum(v) / len(v),
            f"mean over {len(v)} clauses"
            + (f" · a constant reply scores {baseline[name]:.3f}"
               if name in baseline else ""),
        ))
        for name, v in sorted(per_dimension.items())
    ]
    return result


# ── audit eval: planted repositories (workflow C) ────────────────────────────

FIXTURE_DIR = pathlib.Path(__file__).parent / "fixtures"


def planted_cases() -> list[dict[str, Any]]:
    return yaml.safe_load((GOLD_DIR / "planted.yaml").read_text())["cases"]


def planted_hash() -> str:
    """Fingerprint of the planted labels, over the answers only.

    Same reasoning as `gold_hash`: prose about why a fixture exists changes
    without changing an answer, and a fingerprint that moved for that would be
    noise. `label_basis` is in, because moving a case between `judgement`,
    `ruling` and `construction` changes what the score means even when
    `expect` is equal.
    """
    material = json.dumps(
        [
            {"id": c["id"], "basis": c.get("label_basis"), "expect": c.get("expect")}
            for c in sorted(planted_cases(), key=lambda c: c["id"])
        ],
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:12]


async def resolve_obligation(source_run: int, case: dict) -> dict[str, Any]:
    """Find the one obligation a fixture is about, in a named ingest run.

    By clause ref and a substring of the statement, not by id. Ids belong to a
    run: the fixtures outlive any particular extraction, and pinning them to
    `obligation_id = 1354` would quietly score the wrong duty the first time
    the corpus is re-ingested.

    Requires exactly one match. Two duties of 1.1.1 are `source`-decidable in
    run 19 — text alternatives and CAPTCHA — and auditing the wrong one would
    produce a confident number about a question nobody asked.
    """
    rows = await db.fetch(
        """
        SELECT o.id, o.statement
          FROM obligation o JOIN clause c ON c.id = o.clause_id
         WHERE o.run_id = $1 AND c.ref = $2 AND o.superseded_by IS NULL
           AND o.machine_decidable AND o.decidable_with = 'source'
           AND o.statement ILIKE '%' || $3 || '%'
         ORDER BY o.id
        """,
        source_run, case["ref"], case["statement_contains"],
    )
    if len(rows) != 1:
        raise LookupError(
            f"{case['id']}: {case['ref']} + {case['statement_contains']!r} matched "
            f"{len(rows)} source-decidable obligations in run {source_run}"
            + (f" ({', '.join(str(r['id']) for r in rows)})" if rows else "")
        )
    return dict(rows[0])


async def run_audit_eval(
    source_run: int,
    *,
    only: list[str] | None = None,
    plan_samples: int = 3,
) -> EvalResult:
    """Audit each planted repository and score the verdict it came back with.

    One run per fixture, deliberately. The same obligation governs three of
    the 1.1.1 repositories, and `finding` is unique on (run, obligation) —
    but the stronger reason is that each of these IS a separate audit of a
    separate repository, and collapsing them would make the trace unreadable
    for the one thing it is for.

    Scores what was STORED, not what the workflow returned, for the same
    reason `scripts/run_audit.py` queries its own findings back: the claim
    being made is that an audit leaves a reviewable row behind.
    """
    from app.workflows.audit import audit_repo  # local: avoids an import cycle

    cases = planted_cases()
    # `construction` and `ruling` both score. They are kept apart in the file
    # because they mean different things — a fact about the fixture, versus a
    # person's reading of the clause — and `planted_hash` covers the basis, so
    # moving a case between them reads as a change to the answers.
    labelled = [
        c for c in cases
        if c.get("label_basis") in ("construction", "ruling") and c.get("expect")
    ]
    unlabelled = [c for c in cases if c not in labelled]
    if only:
        labelled = [c for c in labelled if c["id"] in set(only)]

    result = _result("audit", 0.0)
    result.gold = planted_hash()
    result.coverage = {
        "source_run": source_run,
        "fixtures": len(cases),
        "scored": len(labelled),
        "unlabelled": len(unlabelled),
        "unlabelled_ids": [c["id"] for c in unlabelled],
        # Who the score is against. A reader seeing 19/19 is entitled to know
        # how many of those answers are facts about a file and how many are
        # one person's reading of a clause.
        "by_construction": sum(
            1 for c in labelled if c.get("label_basis") == "construction"),
        "by_ruling": sum(1 for c in labelled if c.get("label_basis") == "ruling"),
        "plan_samples": plan_samples,
    }
    if not labelled:
        return result

    graded: list[dict[str, Any]] = []
    per_dimension: dict[str, list[float]] = {}
    cost = 0.0
    runs: list[int] = []

    for case in labelled:
        obligation = await resolve_obligation(source_run, case)
        target = FIXTURE_DIR / case["repo"]
        tracker = await RunTracker.create(
            "eval_audit",
            {"case": case["id"], "repo": case["repo"], "ref": case["ref"],
             "obligation": obligation["id"], "source_run": source_run},
        )
        runs.append(tracker.run_id)
        try:
            await audit_repo(
                tracker,
                source_run=source_run,
                repo=str(target),
                tier="source",
                obligation_ids=[obligation["id"]],
                plan_samples=plan_samples,
            )
            await tracker.finish({"case": case["id"]})
        except Exception as exc:  # noqa: BLE001 — a measurement never raises
            await tracker.fail(f"{type(exc).__name__}: {exc}")
            cost += tracker.cost_usd
            # A fixture that failed to run is NOT a wrong verdict, and scoring
            # it as one would charge the judge for an outage. It is recorded
            # with no scores and counted in coverage.
            graded.append({
                "id": case["id"], "ref": case["ref"], "run_id": tracker.run_id,
                "expected_verdict": case["expect"]["verdict"],
                "breaches_in_fact": case.get(
                    "breaches_in_fact", case["expect"]["verdict"] == "violated"
                ),
                "verdict": None,
                "error": f"{type(exc).__name__}: {exc}", "scores": {},
            })
            continue

        cost += tracker.cost_usd
        row = await db.fetchrow(
            """
            SELECT verdict::text AS verdict, applies, reasoning, absence_means,
                   agrees_with_prediction, evidence, citations,
                   plan_agreement::float8 AS plan_agreement,
                   hit_count, scope_hits
              FROM finding WHERE run_id = $1
            """,
            tracker.run_id,
        )
        finding = dict(row)

        scores = [
            graders.verdict_exact(case, finding),
            graders.applies_correct(case, finding),
            graders.citations_resolve(finding),
        ]
        for optional in (
            graders.planted_line_found(case, finding["evidence"]),
            graders.cites_planted_line(case, finding["citations"]),
        ):
            if optional is not None:
                scores.append(optional)

        graded.append({
            "id": case["id"],
            "ref": case["ref"],
            "run_id": tracker.run_id,
            "repo": case["repo"],
            "expected_verdict": case["expect"]["verdict"],
            "breaches_in_fact": case.get(
                "breaches_in_fact", case["expect"]["verdict"] == "violated"
            ),
            "verdict": finding["verdict"],
            "applies": finding["applies"],
            "absence_means": finding["absence_means"],
            "agrees_with_prediction": finding["agrees_with_prediction"],
            "plan_agreement": finding["plan_agreement"],
            "hits": finding["hit_count"],
            "scope_hits": finding["scope_hits"],
            "reasoning": finding["reasoning"],
            "scores": {s.name: round(s.value, 3) for s in scores},
            "detail": {s.name: s.detail for s in scores},
        })
        for score in scores:
            per_dimension.setdefault(score.name, []).append(score.value)

    ran = [g for g in graded if g["verdict"] is not None]
    result.cases = graded
    result.cost_usd = round(cost, 4)
    result.coverage["runs"] = runs
    result.coverage["failed_to_run"] = [g["id"] for g in graded if g["verdict"] is None]

    # Set-level first: these are the two numbers the eval exists to produce,
    # and they are not means over cases.
    result.scores = [
        asdict(graders.missed_violations(ran)),
        asdict(graders.false_alarms(ran)),
    ] + [
        asdict(graders.Score(name, sum(v) / len(v), f"mean over {len(v)} fixtures"))
        for name, v in sorted(per_dimension.items())
    ]
    return result
