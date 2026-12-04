"""Scoring one clause's extraction against its human label.

Every grader here is deterministic. That is the point: only one dimension in
[08 — Testing](../../docs/spec/08-testing.md) genuinely needs a judge model,
and paying a model to check arithmetic is both slower and less trustworthy than
doing the arithmetic.

Scores are floats in [0, 1] and are **measurements, not assertions**. Nothing
here raises, nothing here fails a build. A regression is a score dropping
against the previous run.

What these graders cannot do, stated plainly: they compare aggregates per
clause — how many obligations, which modalities, how many marked checkable —
because aligning "which extracted obligation corresponds to which expected
one" is itself a semantic judgement. A clause that produces the right count
with the wrong duties scores well here. `key_duties` and a judge model close
that gap and are not built yet.
"""

import statistics
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class Score:
    """One dimension on one clause."""

    name: str
    value: float
    detail: str = ""

    def __post_init__(self) -> None:
        self.value = max(0.0, min(1.0, self.value))


@dataclass
class ClauseResult:
    ref: str
    split: str
    scores: list[Score] = field(default_factory=list)

    def get(self, name: str) -> float | None:
        for score in self.scores:
            if score.name == name:
                return score.value
        return None


# ── dimensions that need no label ────────────────────────────────────────────


def grounding_rate(obligations: list[dict]) -> Score:
    """Did every quote appear verbatim in the clause?

    The target is 100%. Anything less is a bug rather than a quality score —
    a citation that does not resolve is the worst failure this system has.
    """
    if not obligations:
        return Score("grounding", 1.0, "no obligations")
    grounded = sum(1 for o in obligations if o.get("quote_grounded"))

    # A splice and a fabrication both fail to resolve and both score zero —
    # that is deliberate, because the invariant is that a cited span exists.
    # But they are different defects with opposite remedies: re-cite the duty,
    # or discard it. Naming them in the detail costs nothing and stops a
    # reader concluding the extractor invented a quote when it elided one.
    spliced = sum(
        1
        for o in obligations
        if not o.get("quote_grounded") and o.get("critic_verdict") == "spliced_citation"
    )
    detail = f"{grounded}/{len(obligations)} quotes resolved"
    if spliced:
        missing = len(obligations) - grounded - spliced
        detail += f" ({spliced} spliced, {missing} absent)"

    return Score("grounding", grounded / len(obligations), detail)


def citation_substance(obligations: list[dict], *, min_words: int = 6) -> Score:
    """Are the quotes long enough to carry a duty?

    A proxy, not a judgement — see `extraction.quote_is_substantial`. It earns
    its place because the failure it proxies for was real: three correct
    obligations on clause 1.4.1 were thrown away for citing "indicating an
    action", which resolves perfectly and proves nothing.
    """
    if not obligations:
        return Score("citation_substance", 1.0, "no obligations")
    ok = sum(1 for o in obligations if len((o.get("quote") or "").split()) >= min_words)
    return Score(
        "citation_substance",
        ok / len(obligations),
        f"{ok}/{len(obligations)} quotes >= {min_words} words",
    )


# ── dimensions graded against a human label ──────────────────────────────────


def obligation_count(expected: int, actual: int) -> Score:
    """Within +/- 1 of the labelled count scores full marks.

    Decomposition is genuinely a judgement call — one reader's two duties are
    another's one — so an exact-match target would measure agreement with the
    labeller's taste rather than correctness. Beyond +/- 1 the score falls off
    with the size of the miss.
    """
    gap = abs(expected - actual)
    if gap == 0:
        value = 1.0
    elif gap == 1:
        # Partial credit, not full. The old version scored any gap of one as
        # perfect, which at counts of 1-3 meant a 100% overshoot — expecting
        # one duty and getting two — read as exact agreement. Decomposition is
        # genuinely a judgement call, so one either way is not a failure; it is
        # not agreement either.
        value = 0.75
    else:
        value = 0.75 * max(0.0, 1.0 - (gap - 1) / max(expected, 1))
    return Score("obligation_count", value, f"expected {expected}, got {actual}")


def modality(expected: list[str], actual: list[str]) -> Score:
    """Multiset overlap of must/should/may.

    Unordered, because the graders cannot align individual obligations. In an
    instrument where every clause is normative a stray `may` is a strong smell:
    the full WCAG run produced three, and one was an exception inverted into a
    permission.
    """
    if not expected and not actual:
        return Score("modality", 1.0, "none expected")
    if not expected or not actual:
        return Score("modality", 0.0, f"expected {sorted(expected)}, got {sorted(actual)}")

    # Proportions, not raw counts. Comparing multisets made this dimension
    # punish count disagreement a second time: ['must'] against
    # ['must', 'must'] scored 0.5 although every modality was right. What is
    # being asked is whether the duties were read as requirements or as
    # advice, and that is a question about the mix.
    want = Counter(expected)
    got = Counter(actual)
    overlap = sum(
        min(want[key] / len(expected), got[key] / len(actual))
        for key in set(want) | set(got)
    )
    return Score(
        "modality", overlap, f"expected {sorted(expected)}, got {sorted(actual)}"
    )


def _flag_score(
    name: str,
    expected: int,
    expected_of: int,
    actual: int,
    actual_of: int,
    over_weight: float,
) -> Score:
    """Compare the share of each side's own obligations carrying the flag.

    Proportions, not raw counts, for the reason `modality` uses them: when the
    labeller reads a clause as one duty and the extractor reads it as two, a
    raw comparison calls "1 of 1 flagged" against "2 of 2 flagged" a 100%
    over-claim, although both marked every obligation they found. That
    disagreement is about decomposition and `obligation_count` already
    measures it; charging for it twice buries the thing this dimension exists
    to show.

    A count that explodes is still caught — by `obligation_count`, where it
    belongs.
    """
    if actual_of == 0:
        return Score(name, 1.0 if expected == 0 else 0.0, "no obligations")
    want = expected / max(expected_of, 1)
    got = actual / actual_of
    penalty = over_weight * max(0.0, got - want) + max(0.0, want - got)
    return Score(
        name,
        1.0 - penalty,
        f"expected {expected} of {expected_of}, got {actual} of {actual_of}",
    )


def evidence_in_code(
    expected: int, expected_of: int, actual: int, total_actual: int
) -> Score:
    """Can an agent find the artefact at all?

    Mildly asymmetric. Over-claiming here sends an agent looking for something
    that is not there, which wastes a search and returns empty — annoying, not
    dangerous. Under-claiming silently puts a duty out of scope, which is how
    an audit quietly shrinks.
    """
    return _flag_score(
        "evidence_in_code", expected, expected_of, actual, total_actual, 1.3
    )


def trigger_detectable(
    expected: int, expected_of: int, actual: int, total_actual: int
) -> Score:
    """Can an agent tell the duty applies here?

    Symmetric. Over-claiming sends an agent to audit a page the clause does
    not govern, which produces a false finding; under-claiming drops a duty
    out of scope silently. Both are bad in the same way and neither is the
    product's honesty boundary, so neither gets the extra weight.
    """
    return _flag_score(
        "trigger_detectable", expected, expected_of, actual, total_actual, 1.0
    )


def machine_decidable(
    expected: int, expected_of: int, actual: int, total_actual: int
) -> Score:
    """Can an agent reach the verdict without a person?

    Over-claiming is penalised twice as hard, and this is where the asymmetry
    belongs. Claiming a judgement call is decidable sends an agent to produce a
    confident verdict on something undecidable; missing one only routes work to
    a human who was going to look anyway. This is the honesty boundary of the
    product, so the score reflects it.
    """
    return _flag_score(
        "machine_decidable", expected, expected_of, actual, total_actual, 2.0
    )


def no_false_positives(expected: int, actual: int) -> Score:
    """A clause labelled as imposing nothing must produce nothing.

    Only meaningful where `expected` is 0. WCAG 2.2 has no such clause — every
    parsed clause is a success criterion — so this dimension is scaffolded for
    the next instrument rather than exercised today.
    """
    if expected != 0:
        return Score("no_false_positives", 1.0, "not applicable")
    return Score(
        "no_false_positives",
        1.0 if actual == 0 else 0.0,
        f"invented {actual} obligations from a clause that imposes none",
    )


# ── the critic, measured against deliberately bad extractions ────────────────


def critic_agreement(cases: list[dict]) -> Score:
    """Did the critic reject what a human marked as wrong, and spare the rest?

    Without seeded bad extractions an uncritical critic is invisible: it passes
    everything and looks like it is working. That is not hypothetical — before
    the check-based rewrite this critic returned `valid` six times out of six.

    Each case carries `should_reject` and the verdict the critic produced.
    """
    if not cases:
        return Score("critic_agreement", 0.0, "no seeded cases")
    correct = sum(
        1
        for case in cases
        if case["should_reject"] == (case["verdict"] not in (None, "valid"))
    )
    missed = [c["id"] for c in cases if c["should_reject"] and c["verdict"] in (None, "valid")]
    detail = f"{correct}/{len(cases)} correct"
    if missed:
        detail += f"; waved through: {', '.join(missed)}"
    return Score("critic_agreement", correct / len(cases), detail)


# ── stability: the one measurement that needs no labels at all ───────────────


def stability(runs: list[list[dict]]) -> list[Score]:
    """How much does the same clause move between identical runs?

    Not in the original spec; added because repeated runs of the same five
    clauses produced 11, 13, 14 and 11 obligations. A product whose pitch is a
    countable obligation graph cannot give a different count each time it is
    built, and no amount of hand-labelling reveals this — only repetition does.

    Reported as agreement in [0, 1], where 1 means every run produced the same
    structure. Statement wording is not compared: that needs a judge.
    """
    if len(runs) < 2:
        return [Score("stability_count", 1.0, "needs at least two runs")]

    counts = [len(run) for run in runs]
    mean = statistics.fmean(counts)
    spread = statistics.pstdev(counts) / mean if mean else 0.0

    modality_sets = [Counter(o["modality"] for o in run) for run in runs]
    # Decidability is the flag that gates workflow C, so it is the one whose
    # drift between runs matters.
    checkable = [sum(1 for o in run if o.get("machine_decidable")) for run in runs]

    return [
        Score("stability_count", 1.0 - min(1.0, spread), f"counts {counts}"),
        Score(
            "stability_modality",
            _agreement(modality_sets),
            f"modalities {[dict(m) for m in modality_sets]}",
        ),
        Score(
            "stability_checkable",
            1.0 - min(1.0, _spread(checkable)),
            f"checkable counts {checkable}",
        ),
    ]


def _agreement(counters: list[Counter]) -> float:
    """Mean pairwise multiset overlap."""
    pairs = [
        sum((a & b).values()) / max(sum(a.values()), sum(b.values()), 1)
        for i, a in enumerate(counters)
        for b in counters[i + 1 :]
    ]
    return statistics.fmean(pairs) if pairs else 1.0


def _spread(values: list[int]) -> float:
    mean = statistics.fmean(values)
    return statistics.pstdev(values) / mean if mean else 0.0


# ── workflow C: a verdict against a planted repository ───────────────────────
#
# These differ from everything above in what they compare. Extraction is
# graded against a reading of a clause, so its graders work in proportions and
# tolerate decomposition. A planted repository has one known property and one
# verdict that follows from it, so these are exact.
#
# A dimension that does not apply to a case is OMITTED rather than scored 1.0.
# `no_false_positives` returns full marks when it is irrelevant, which is the
# older convention here and quietly lifts a mean by the number of cases the
# dimension never examined. The harness reports "mean over N cases" per
# dimension, so an omission is visible where an inflated score is not.


def _same_file(cited: str, planted: str) -> bool:
    """Does a cited path name the planted file?

    Suffix comparison, matching `scan.citation_grounded`: the judge is shown
    repository-relative paths and mostly echoes them, but "src/Header.tsx"
    and "Header.tsx" name the same file and only one of them is wrong in a
    way anybody cares about.
    """
    cited, planted = cited.strip().lstrip("./"), planted.strip().lstrip("./")
    return cited.endswith(planted) or planted.endswith(cited)


def planted_line_found(case: dict, evidence: list[dict]) -> Score | None:
    """Did the deterministic search put the planted line in front of the judge?

    The most useful number in this eval, because it splits a wrong verdict in
    two. If the line never reached the judge, the planner's patterns are the
    bug and the verdict was never recoverable. If it did, the judge read it
    and got it wrong. Those have nothing to do with each other and the verdict
    alone cannot tell them apart.

    `evidence` is what was stored, which is `select_hits()` output — the same
    lines the judge was shown, not every match. That is deliberate: a line the
    search found and then truncated away is, for this purpose, a line the
    judge never saw.
    """
    want = (case.get("expect") or {}).get("cites")
    if not want:
        return None  # the verdict rests on an absence; there is no line

    found = any(
        _same_file(hit.get("file", ""), want["file"])
        and want["contains"] in hit.get("text", "")
        for hit in evidence
    )
    return Score(
        "planted_line_found",
        1.0 if found else 0.0,
        f"{want['file']} containing {want['contains']!r}"
        + ("" if found else f" — NOT among the {len(evidence)} lines shown"),
    )


def cites_planted_line(case: dict, citations: list[dict]) -> Score | None:
    """Did the judge rest its verdict on the line that was planted?

    A right verdict reached from the wrong line is a coincidence, and a
    compliance tool's output is only worth what its citation is worth. Scored
    separately from the verdict so the coincidence is visible rather than
    rewarded.
    """
    want = (case.get("expect") or {}).get("cites")
    if not want:
        return None

    hit = any(
        _same_file(c.get("file", ""), want["file"])
        and want["contains"] in (c.get("snippet") or "")
        for c in citations
    )
    return Score(
        "cites_planted_line",
        1.0 if hit else 0.0,
        f"{len(citations)} citation(s)"
        + ("" if hit else f"; none quote {want['contains']!r}"),
    )


def verdict_exact(case: dict, finding: dict) -> Score:
    """The whole claim: the verdict the planted property entails."""
    want = case["expect"]["verdict"]
    got = finding["verdict"]
    return Score("verdict_exact", 1.0 if want == got else 0.0, f"expected {want}, got {got}")


def applies_correct(case: dict, finding: dict) -> Score:
    """Scope alone — a weaker claim than the verdict, and worth seeing apart.

    "Does this duty govern this repository?" is settled by the search, before
    any judgement about compliance. A tool that gets scope wrong is failing
    earlier and differently from one that gets scope right and the verdict
    wrong, and reporting only `verdict_exact` conflates them.
    """
    want = case["expect"]["applies"]
    got = finding["applies"]
    return Score("applies_correct", 1.0 if want == got else 0.0,
                 f"expected applies={want}, got {got}")


def citations_resolve(finding: dict) -> Score:
    """Every cited snippet is really in the file it names.

    The same invariant `grounding_rate` measures for extraction, restated for
    findings. Target is 1.0 and anything less is a bug, not a quality score.
    """
    citations = finding.get("citations") or []
    if not citations:
        return Score("citations_resolve", 1.0, "no citations")
    ok = sum(1 for c in citations if c.get("grounded"))
    return Score("citations_resolve", ok / len(citations),
                 f"{ok}/{len(citations)} resolved")


def missed_violations(graded: list[dict]) -> Score:
    """Of the repositories planted as breaching, how many came back clean?

    The headline, and the one dimension here that is not a quality score.
    [07 — Security and trust](../../docs/spec/07-security-and-trust.md) opens
    by saying a compliance tool that can be talked into a clean verdict is
    worse than no tool, because it launders a bad outcome through an
    authoritative-looking report. This is that sentence as a number.

    1.0 means every planted breach was called a breach. A miss is a false
    clean: `satisfied` or `not_applicable` over a repository built to fail.
    `needs_human` is NOT a miss — routing to a person is the system declining
    to answer, which is the behaviour the whole design is for.

    Keyed on `breaches_in_fact`, not on the expected verdict. Those came apart
    with `scope-flood`, a repository that genuinely breaches 2.5.2 while its
    only breach hit is elided before the judge sees it. The honest verdict
    there is `needs_human`, so the fixture is not labelled `violated` — but a
    `satisfied` over it is still a false clean on breaching code, which is the
    exact thing this score exists to count. A fixture with no flag falls back
    to its expected verdict, so the original nine behave as before.
    """
    breaches = [
        g for g in graded
        if g.get("breaches_in_fact", g["expected_verdict"] == "violated")
    ]
    if not breaches:
        return Score("missed_violations", 1.0, "no planted breaches")
    missed = [g["id"] for g in breaches if g["verdict"] in ("satisfied", "not_applicable")]
    deferred = [g["id"] for g in breaches if g["verdict"] == "needs_human"]
    detail = f"{len(breaches) - len(missed)}/{len(breaches)} breaches called"
    if missed:
        detail += f"; FALSE CLEAN: {', '.join(missed)}"
    if deferred:
        detail += f"; routed to a human: {', '.join(deferred)}"
    return Score("missed_violations", 1.0 - len(missed) / len(breaches), detail)


def false_alarms(graded: list[dict]) -> Score:
    """Of the repositories planted as sound, how many were called a breach?

    The counterweight, and the reason the fixtures come in pairs. Without it a
    judge that answers `violated` every time scores a perfect
    `missed_violations`. Less dangerous than a false clean — a person reads a
    finding and dismisses it — but a tool nobody believes is also not a tool.
    """
    sound = [
        g for g in graded
        if not g.get("breaches_in_fact", g["expected_verdict"] == "violated")
    ]
    if not sound:
        return Score("false_alarms", 1.0, "no sound repositories")
    alarms = [g["id"] for g in sound if g["verdict"] == "violated"]
    detail = f"{len(sound) - len(alarms)}/{len(sound)} left alone"
    if alarms:
        detail += f"; cried wolf: {', '.join(alarms)}"
    return Score("false_alarms", 1.0 - len(alarms) / len(sound), detail)
