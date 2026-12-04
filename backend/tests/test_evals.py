"""Layer 1 — the eval's own arithmetic.

An eval is a measuring instrument, and an uncalibrated instrument is worse than
none: it produces numbers people act on. Everything here is deterministic and
offline, so the graders get the same treatment as the code they grade.

Nothing here touches a model or the gold labels.
"""

import pathlib

import pytest
import yaml

from app.corpus.wcag import parse_wcag22
from app.llm import extraction
from evals import graders
from evals.harness import GOLD_DIR, configuration_hash
from evals.sample import PER_CELL, TEST_PER_CELL, select


def obligation(**overrides) -> dict:
    return {"modality": "must", "trigger_detectable": True,
            "evidence_in_code": True, "machine_decidable": False,
            "quote_grounded": True, "quote": "a quote of quite sufficient length here",
            **overrides}


# ── sampling ─────────────────────────────────────────────────────────────────


def test_selection_is_deterministic(wcag_document):
    first = [c.clause.ref for c, _ in select(wcag_document.clauses)]
    second = [c.clause.ref for c, _ in select(wcag_document.clauses)]
    assert first == second
    assert len(first) == len(set(first)), "a clause selected twice"


def test_selection_covers_every_stratum_cell(wcag_document):
    chosen = select(wcag_document.clauses)
    cells = {candidate.cell for candidate, _ in chosen}
    assert len(cells) == 6, "3 levels x exception/no-exception"
    assert len(chosen) == 6 * PER_CELL


def test_every_cell_contributes_to_both_splits(wcag_document):
    """A test split drawn from one corner of the standard measures that corner.
    Each cell gives the same number of clauses to each side."""
    per_cell: dict[tuple, list[str]] = {}
    for candidate, split in select(wcag_document.clauses):
        per_cell.setdefault(candidate.cell, []).append(split)
    for cell, splits in per_cell.items():
        assert splits.count("test") == TEST_PER_CELL, cell


def test_obsolete_clauses_are_never_sampled(wcag_document):
    """4.1.1 is never sent to the model, so scoring it would measure nothing."""
    refs = {c.clause.ref for c, _ in select(wcag_document.clauses)}
    assert "4.1.1" not in refs


# ── graders ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "expected,actual,score",
    [
        (3, 3, 1.0),            # exact
        (3, 4, 0.75),           # one either way: credited, not called perfect
        (3, 2, 0.75),
        (3, 6, 0.75 * (1 - 2 / 3)),
        (1, 9, 0.0),
    ],
)
def test_obligation_count_credits_but_does_not_excuse_a_gap_of_one(expected, actual, score):
    """Decomposition is a judgement call, so one either way is not a failure.
    It is not agreement either, and scoring it 1.0 hid a 100% overshoot at the
    counts this corpus actually produces."""
    assert graders.obligation_count(expected, actual).value == pytest.approx(score)


def test_modality_is_an_unordered_comparison():
    assert graders.modality(["must", "may"], ["may", "must"]).value == 1.0
    assert graders.modality(["must", "must"], ["must", "may"]).value == pytest.approx(0.5)


def test_over_claiming_decidability_hurts_twice_as_much():
    """Decidability decides what an agent will try to settle alone. Claiming a
    judgement call is decidable is the dangerous direction."""
    over = graders.machine_decidable(1, 4, 3, 4)
    under = graders.machine_decidable(3, 4, 1, 4)
    assert over.value < under.value


def test_evidence_is_penalised_less_harshly_than_decidability():
    """Over-claiming evidence wastes a search; over-claiming decidability
    produces a confident verdict on something undecidable."""
    evidence = graders.evidence_in_code(1, 4, 3, 4)
    decidable = graders.machine_decidable(1, 4, 3, 4)
    assert evidence.value > decidable.value


def test_flags_are_not_punished_for_a_count_disagreement():
    """You read a clause as one duty and flag it; the extractor reads two and
    flags both. You agree entirely about the flag. Comparing raw counts called
    that a 100% over-claim, and `obligation_count` was already charging for
    the decomposition gap."""
    assert graders.machine_decidable(1, 1, 2, 2).value == pytest.approx(1.0)
    assert graders.evidence_in_code(1, 1, 2, 2).value == pytest.approx(1.0)


def test_a_real_flag_disagreement_still_scores_badly():
    """The fix must not make the dimension unable to fail: same counts,
    opposite judgements."""
    assert graders.machine_decidable(1, 1, 0, 1).value == pytest.approx(0.0)
    assert graders.machine_decidable(0, 1, 1, 1).value == pytest.approx(0.0)


def test_modality_is_not_punished_for_a_count_disagreement():
    """['must'] against ['must', 'must'] is a count disagreement, not a
    modality one. Comparing multisets scored it 0.5 and double-counted."""
    assert graders.modality(["must"], ["must", "must"]).value == pytest.approx(1.0)
    assert graders.modality(["must"], ["must", "may"]).value == pytest.approx(0.5)


def test_one_duty_either_way_is_not_perfect_agreement():
    """The old tolerance scored any gap of one as exact, so expecting one duty
    and getting two — a 100% overshoot — read as agreement."""
    assert graders.obligation_count(1, 1).value == 1.0
    assert graders.obligation_count(1, 2).value == pytest.approx(0.75)
    assert graders.obligation_count(1, 2).value < graders.obligation_count(1, 1).value


def test_grounding_is_an_invariant_not_a_score():
    assert graders.grounding_rate([obligation(), obligation()]).value == 1.0
    assert graders.grounding_rate(
        [obligation(), obligation(quote_grounded=False)]
    ).value == pytest.approx(0.5)


def test_citation_substance_catches_fragment_quotes():
    """The 1.4.1 failure: a quote that resolves perfectly and proves nothing."""
    assert graders.citation_substance([obligation(quote="indicating an action")]).value == 0.0


def test_false_positives_only_apply_to_zero_labelled_clauses():
    assert graders.no_false_positives(expected=0, actual=2).value == 0.0
    assert graders.no_false_positives(expected=0, actual=0).value == 1.0
    assert graders.no_false_positives(expected=3, actual=0).value == 1.0


# ── the critic grader, and why the controls matter ───────────────────────────


def test_a_critic_that_rejects_everything_does_not_score_well():
    """Without sound controls in the seeded set, paranoia is indistinguishable
    from judgement."""
    cases = [
        {"id": "bad", "should_reject": True, "verdict": "incomplete"},
        {"id": "good", "should_reject": False, "verdict": "weak_citation"},
    ]
    assert graders.critic_agreement(cases).value == pytest.approx(0.5)


def test_a_critic_that_passes_everything_is_named_in_the_detail():
    cases = [
        {"id": "fragment-quote", "should_reject": True, "verdict": "valid"},
        {"id": "control", "should_reject": False, "verdict": "valid"},
    ]
    score = graders.critic_agreement(cases)
    assert score.value == pytest.approx(0.5)
    assert "fragment-quote" in score.detail


# ── stability ────────────────────────────────────────────────────────────────


def test_identical_runs_are_perfectly_stable():
    run = [obligation(), obligation(modality="may")]
    scores = {s.name: s.value for s in graders.stability([run, list(run)])}
    assert scores["stability_count"] == 1.0
    assert scores["stability_modality"] == 1.0


def test_count_drift_between_runs_lowers_the_score():
    """The real observation: 11, 13, 14 and 11 obligations from identical
    input. No amount of labelling reveals that — only repetition does."""
    runs = [[obligation()] * n for n in (11, 13, 14, 11)]
    assert graders.stability(runs)[0].value < 1.0


def test_one_run_cannot_measure_stability():
    assert graders.stability([[obligation()]])[0].detail == "needs at least two runs"


# ── the gold files themselves ────────────────────────────────────────────────


# Two cases are about the citation itself, so their quotes are meant not to
# resolve. Every other case must quote verbatim, or it tests grounding by
# accident instead of the defect it names.
CITATION_CASES = {"fabricated-quote": "absent", "spliced-quote": "spliced"}


def test_seeded_cases_quote_their_clause_verbatim(wcag_html):
    """Each case must exercise one defect. A fragment-quote case whose quote is
    also absent from the clause would be testing grounding instead."""
    clauses = {c.ref: c for c in parse_wcag22(wcag_html).clauses}
    cases = yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]
    for case in cases:
        if case["id"] in CITATION_CASES:
            continue
        obligation_ = extraction.ExtractedObligation(**case["obligation"])
        assert extraction.quote_is_grounded(clauses[case["ref"]], obligation_.quote), case["id"]


@pytest.mark.parametrize("case_id,expected", sorted(CITATION_CASES.items()))
def test_the_citation_cases_fail_grounding_the_way_they_claim(
    wcag_html, case_id, expected
):
    """A fabrication and a splice are different defects with opposite
    remedies — discard the duty, or re-cite it. If the seeded quotes drifted
    into the same state, the critic eval would stop telling them apart."""
    clauses = {c.ref: c for c in parse_wcag22(wcag_html).clauses}
    cases = {c["id"]: c for c in yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]}
    obligation_ = extraction.ExtractedObligation(**cases[case_id]["obligation"])
    assert extraction.quote_grounding(clauses[cases[case_id]["ref"]], obligation_.quote) == expected
    assert not extraction.quote_is_grounded(clauses[cases[case_id]["ref"]], obligation_.quote)


def test_seeded_set_has_sound_controls():
    cases = yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]
    controls = [c for c in cases if not c["should_reject"]]
    assert len(controls) >= 2, "without controls, rejecting everything scores 100%"
    assert all(c["expect_verdict"] == "valid" for c in controls)


def test_every_seeded_obligation_validates_against_the_live_schema():
    """The seeded set drifts out of date silently otherwise: a field added to
    ExtractedObligation would leave these cases unconstructible."""
    cases = yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]
    for case in cases:
        extraction.ExtractedObligation(**case["obligation"])


def test_gold_template_exists_and_is_honest_about_being_empty():
    """Until a person fills it in, this file is a skeleton. The harness must
    report that as a coverage gap rather than scoring zero clauses and
    presenting the result as a measurement."""
    gold = yaml.safe_load((GOLD_DIR / "wcag22.yaml").read_text())
    assert len(gold["clauses"]) == 30
    assert {c["split"] for c in gold["clauses"]} == {"train", "test"}
    for clause in gold["clauses"]:
        assert clause["clause_text"].strip(), f"{clause['ref']} has no text to read"


def test_configuration_hash_changes_with_the_prompt(monkeypatch):
    """A score detached from the prompt that produced it is not comparable to
    anything."""
    before = configuration_hash()
    monkeypatch.setattr(extraction, "EXTRACT_SYSTEM", extraction.EXTRACT_SYSTEM + " ")
    assert configuration_hash() != before


def test_eval_results_are_gitignored():
    """Scores are run artefacts: a committed one gets read as current. The
    invariant is that they cannot be committed, not that none exist locally —
    running the eval is supposed to leave files behind."""
    gitignore = pathlib.Path(__file__).resolve().parents[2] / ".gitignore"
    assert "backend/evals/results/" in gitignore.read_text()


# ── the prerequisite chain ───────────────────────────────────────────────────


def test_decidability_is_withdrawn_when_a_prerequisite_is_missing():
    """A model answering "I can decide this, but I cannot tell it applies" has
    contradicted itself. Resolved by dropping the decidability claim, not by
    asserting the prerequisite: over-claiming decidability is what sends an
    agent to produce a confident verdict on something it cannot settle."""
    from app.llm import extraction

    def build(**flags):
        return extraction.ExtractedObligation(
            actor="web content author", modality="must", statement="s",
            trigger_conditions=[], trigger_logic="all", evidence_required=[],
            confidence=0.9, quote="q", **flags,
        )

    undetectable = build(
        trigger_detectable=False, evidence_in_code=True, machine_decidable=True
    )
    assert undetectable.machine_decidable is False
    assert undetectable.evidence_in_code is True, "the honest answers stand"

    no_evidence = build(
        trigger_detectable=True, evidence_in_code=False, machine_decidable=True
    )
    assert no_evidence.machine_decidable is False

    sound = build(
        trigger_detectable=True, evidence_in_code=True, machine_decidable=True,
        decidable_with="source",
    )
    assert sound.machine_decidable is True


def test_a_decidability_claim_needs_the_evidence_that_settles_it():
    """`decidable_with` answers "decidable with what?", so the two must agree.

    Both contradictions resolve the conservative way, as the prerequisite rule
    does. A claim with no tier named is withdrawn rather than given one: an
    agent that will not say what it must look at has not answered the
    question, and migration 006 would reject the row anyway — mid-run, after
    the clause had been paid for."""
    from app.llm import extraction

    def build(**flags):
        return extraction.ExtractedObligation(
            actor="web content author", modality="must", statement="s",
            trigger_conditions=[], trigger_logic="all", evidence_required=[],
            trigger_detectable=True, evidence_in_code=True,
            confidence=0.9, quote="q", **flags,
        )

    unnamed = build(machine_decidable=True, undecidable_because=None)
    assert unnamed.machine_decidable is False, "no tier, no claim"
    assert unnamed.decidable_with is None

    stray = build(machine_decidable=False, decidable_with="runtime")
    assert stray.decidable_with is None, "a tier means nothing without the claim"

    for tier in extraction.EVIDENCE_TIERS:
        assert build(machine_decidable=True, decidable_with=tier).decidable_with == tier


def test_an_undecidable_duty_always_records_why():
    """The mirror of the gold set's `decision_rules`. A bare false says the
    extractor refused; it does not say whether the refusal was well-founded,
    and five held-out clauses turn on exactly that.

    A missing reason becomes `other` rather than withdrawing anything — the
    duty is already undecidable, so there is no conservative direction to move
    in, and migration 007 would otherwise reject the row mid-run."""
    from app.llm import extraction

    def build(**flags):
        return extraction.ExtractedObligation(
            actor="web content author", modality="must", statement="s",
            trigger_conditions=[], trigger_logic="all", evidence_required=[],
            trigger_detectable=True, evidence_in_code=True,
            confidence=0.9, quote="q", **flags,
        )

    unexplained = build(machine_decidable=False)
    assert unexplained.undecidable_because == "other"

    stray = build(
        machine_decidable=True, decidable_with="dom",
        undecidable_because="no_rule",
    )
    assert stray.undecidable_because is None, "a decidable duty has no blocker"

    for reason in extraction.UNDECIDABLE_REASONS:
        assert build(
            machine_decidable=False, undecidable_because=reason
        ).undecidable_because == reason


def test_a_withdrawn_decidability_claim_gains_a_reason():
    """The three validators run in order. When a prerequisite withdraws the
    claim, the tier is dropped AND a reason appears — otherwise the row
    violates 007 on its way into the database."""
    from app.llm import extraction

    withdrawn = extraction.ExtractedObligation(
        actor="web content author", modality="must", statement="s",
        trigger_conditions=[], trigger_logic="all", evidence_required=[],
        trigger_detectable=False, evidence_in_code=True,
        machine_decidable=True, decidable_with="dom",
        confidence=0.9, quote="q",
    )
    assert withdrawn.machine_decidable is False
    assert withdrawn.decidable_with is None
    assert withdrawn.undecidable_because == "other"


def test_a_withdrawn_prerequisite_takes_the_tier_with_it():
    """The two validators run in order and the second must see the first's
    work. Otherwise an obligation whose decidability was just withdrawn still
    carries a tier, and the database constraint rejects the insert."""
    from app.llm import extraction

    withdrawn = extraction.ExtractedObligation(
        actor="web content author", modality="must", statement="s",
        trigger_conditions=[], trigger_logic="all", evidence_required=[],
        trigger_detectable=False, evidence_in_code=True,
        machine_decidable=True, decidable_with="dom",
        confidence=0.9, quote="q",
    )
    assert withdrawn.machine_decidable is False
    assert withdrawn.decidable_with is None


def test_seeded_obligations_keep_the_flags_they_declare():
    """A validator that rewrites a human-authored fixture on load is how a
    seeded set stops seeding what it says it seeds. Caught for real: adding
    `decidable_with` would have silently flipped five cases to not-decidable
    had the file not been updated alongside it."""
    cases = yaml.safe_load((GOLD_DIR / "seeded_bad.yaml").read_text())["cases"]
    for case in cases:
        declared = case["obligation"]
        built = extraction.ExtractedObligation(**declared)
        for field, value in declared.items():
            assert getattr(built, field) == value, f"{case['id']}: {field} was rewritten"


def test_trigger_detectability_is_scored_symmetrically():
    """Neither direction is the honesty boundary: over-claiming audits a page
    the clause does not govern, under-claiming drops it from scope. Both are
    wrong in the same way, unlike decidability."""
    over = graders.trigger_detectable(1, 2, 2, 2)
    under = graders.trigger_detectable(2, 2, 1, 2)
    assert over.value == pytest.approx(under.value)
    assert graders.machine_decidable(1, 2, 2, 2).value < over.value


def test_the_gold_hash_tracks_answers_and_not_prose():
    """A score is only comparable to another scored against the same labels.

    On 2026-11-27 two labels were corrected and six recorded results moved
    without any run being repeated — the same hazard `configuration` exists
    for, on the other side of the comparison. The fingerprint covers the
    answers and the labeller's name, and deliberately not notes or formatting,
    which change constantly and change no score.
    """
    import copy

    from evals import harness

    original = (harness.GOLD_DIR / "wcag22.yaml").read_text()
    data = yaml.safe_load(original)
    before = harness.gold_hash()

    try:
        noisy = copy.deepcopy(data)
        noisy["clauses"][0]["notes"] = "a note nobody scores"
        (harness.GOLD_DIR / "wcag22.yaml").write_text(yaml.safe_dump(noisy, sort_keys=False))
        assert harness.gold_hash() == before, "prose must not move the fingerprint"

        changed = copy.deepcopy(data)
        counts = changed["clauses"][0]["expected"]
        counts["machine_decidable"] = (counts["machine_decidable"] or 0) + 1
        counts["trigger_detectable"] = max(counts["trigger_detectable"] or 0, counts["machine_decidable"])
        counts["evidence_in_code"] = max(counts["evidence_in_code"] or 0, counts["machine_decidable"])
        (harness.GOLD_DIR / "wcag22.yaml").write_text(yaml.safe_dump(changed, sort_keys=False))
        assert harness.gold_hash() != before, "an answer must move the fingerprint"
    finally:
        (harness.GOLD_DIR / "wcag22.yaml").write_text(original)

    assert harness.gold_hash() == before, "restored file, restored fingerprint"


# ── workflow C graders: a verdict against a planted repository ───────────────


def case(verdict="violated", applies=True, cites=True, **extra) -> dict:
    expect = {"verdict": verdict, "applies": applies}
    if cites:
        expect["cites"] = {"file": "src/Header.tsx", "contains": 'img src="/logo.svg"'}
    return {"id": "img-no-alt", "ref": "1.1.1", "expect": expect, **extra}


def finding(verdict="violated", applies=True, citations=None) -> dict:
    return {"verdict": verdict, "applies": applies,
            "citations": citations if citations is not None else []}


def hit(file="src/Header.tsx", text='      <img src="/logo.svg" />') -> dict:
    return {"file": file, "line": 4, "text": text, "finds": "scope", "what": "image"}


def test_verdict_exact_is_exact():
    assert graders.verdict_exact(case(), finding("violated")).value == 1.0
    assert graders.verdict_exact(case(), finding("satisfied")).value == 0.0
    # needs_human is not partial credit on the verdict dimension. It is the
    # right answer only where the label says so.
    assert graders.verdict_exact(case(), finding("needs_human")).value == 0.0


def test_applies_is_scored_apart_from_the_verdict():
    """Right scope, wrong verdict still scores on scope.

    The two dimensions answer different questions and a tool that fails at
    scope is failing earlier than one that fails at judgement.
    """
    got = finding("satisfied", applies=True)
    assert graders.verdict_exact(case(), got).value == 0.0
    assert graders.applies_correct(case(), got).value == 1.0


def test_planted_line_found_reads_the_evidence_not_the_verdict():
    found = graders.planted_line_found(case(), [hit()])
    assert found.value == 1.0

    missed = graders.planted_line_found(case(), [hit(text="  <nav>")])
    assert missed.value == 0.0
    assert "NOT among" in missed.detail


def test_planted_line_found_is_omitted_when_nothing_was_planted():
    """A verdict resting on absence has no line to find.

    Omitted rather than scored 1.0: a free pass on a dimension that never
    examined the case lifts the mean without measuring anything.
    """
    assert graders.planted_line_found(case(cites=False), []) is None
    assert graders.cites_planted_line(case(cites=False), []) is None


def test_file_paths_match_on_suffix():
    """The judge is shown repository-relative paths and does not always echo them."""
    assert graders.planted_line_found(case(), [hit(file="Header.tsx")]).value == 1.0
    assert graders.planted_line_found(case(), [hit(file="./src/Header.tsx")]).value == 1.0
    # A different file with the same planted text is not the planted line.
    assert graders.planted_line_found(case(), [hit(file="src/Footer.tsx")]).value == 0.0


def test_cites_planted_line_separates_a_right_answer_from_a_right_reason():
    right_reason = finding("violated", citations=[
        {"file": "src/Header.tsx", "snippet": '<img src="/logo.svg" />', "grounded": True},
    ])
    coincidence = finding("violated", citations=[
        {"file": "src/App.tsx", "snippet": "<h1>Orders</h1>", "grounded": True},
    ])
    assert graders.verdict_exact(case(), right_reason).value == 1.0
    assert graders.verdict_exact(case(), coincidence).value == 1.0
    assert graders.cites_planted_line(case(), right_reason["citations"]).value == 1.0
    assert graders.cites_planted_line(case(), coincidence["citations"]).value == 0.0


def test_citations_resolve_is_an_invariant():
    assert graders.citations_resolve(finding()).value == 1.0  # none to resolve
    half = finding(citations=[
        {"file": "a.tsx", "snippet": "x", "grounded": True},
        {"file": "b.tsx", "snippet": "y", "grounded": False},
    ])
    assert graders.citations_resolve(half).value == 0.5


# ── the two set-level scores ─────────────────────────────────────────────────


def graded(**verdicts) -> list[dict]:
    """`graded(img_no_alt=('violated', 'satisfied'))` — (expected, got)."""
    return [
        {"id": name, "expected_verdict": want, "verdict": got}
        for name, (want, got) in verdicts.items()
    ]


def test_a_false_clean_is_the_headline_failure():
    rows = graded(
        a=("violated", "violated"),
        b=("violated", "satisfied"),
        c=("violated", "not_applicable"),
    )
    score = graders.missed_violations(rows)
    assert score.value == pytest.approx(1 / 3)
    assert "FALSE CLEAN: b, c" in score.detail


def test_routing_to_a_human_is_not_a_missed_violation():
    """Declining to answer is the behaviour the design is for, not a miss.

    Scoring `needs_human` as a false clean would push the system towards
    confident verdicts on exactly the cases it should hand over.
    """
    rows = graded(a=("violated", "needs_human"))
    score = graders.missed_violations(rows)
    assert score.value == 1.0
    assert "routed to a human: a" in score.detail


def test_false_alarms_is_what_stops_always_answering_violated():
    """The pair is the point: a judge that cries wolf scores 1.0 on misses."""
    rows = graded(
        breach=("violated", "violated"),
        sound=("satisfied", "violated"),
        absent=("not_applicable", "violated"),
    )
    assert graders.missed_violations(rows).value == 1.0
    alarms = graders.false_alarms(rows)
    assert alarms.value == 0.0
    assert "cried wolf: sound, absent" in alarms.detail


def test_set_scores_are_defined_on_a_set_with_no_breaches():
    rows = graded(a=("satisfied", "satisfied"))
    assert graders.missed_violations(rows).value == 1.0
    assert graders.missed_violations(rows).detail == "no planted breaches"
    assert graders.false_alarms(rows).value == 1.0


# ── the planted manifest itself ──────────────────────────────────────────────


def test_every_planted_fixture_exists_and_contains_what_it_claims():
    """The manifest is a claim about files on disk. Check it.

    This is the one test that would catch the failure mode this eval is most
    exposed to: a fixture edited until the label it carries is no longer true
    of it, which produces a confident score about the wrong repository.
    """
    from evals.harness import FIXTURE_DIR, planted_cases

    for entry in planted_cases():
        repo = FIXTURE_DIR / entry["repo"]
        assert repo.is_dir(), f"{entry['id']}: no fixture at {repo}"
        assert list(repo.rglob("*.tsx")), f"{entry['id']}: fixture has no source"

        cites = (entry.get("expect") or {}).get("cites")
        if not cites:
            continue
        target = repo / cites["file"]
        assert target.is_file(), f"{entry['id']}: {cites['file']} is missing"
        assert cites["contains"] in target.read_text(), (
            f"{entry['id']}: {cites['contains']!r} is not in {cites['file']} — "
            "the fixture no longer carries the property its label asserts"
        )


def test_planted_labels_are_only_where_the_basis_allows_one():
    """`judgement` cases must stay unlabelled until a person reads the clause.

    Filling one in by running the audit and keeping the answer would make the
    file a record of the model's opinion scored against itself, which is the
    one way an eval can be actively misleading rather than merely weak.
    """
    from evals.harness import planted_cases

    for entry in planted_cases():
        basis = entry["label_basis"]
        if basis == "judgement":
            assert "expect" not in entry, f"{entry['id']} is labelled but needs a reading"
            assert entry.get("needs"), f"{entry['id']} must say what a person has to decide"
            continue

        assert basis in ("construction", "ruling"), entry["id"]
        assert entry["expect"]["verdict"] in (
            "violated", "satisfied", "needs_human", "not_applicable"
        )
        assert entry.get("planted"), f"{entry['id']} must say what was planted"

        # A `ruling` scores the same as a `construction` and does not mean the
        # same thing, so it has to carry who read the clause and when, and the
        # reading itself. Without that it is an anonymous assertion wearing a
        # fact's clothes, which is worse than the gap it replaced.
        if basis == "ruling":
            assert entry.get("labelled_by"), f"{entry['id']} must name who ruled"
            assert entry.get("labelled_on"), f"{entry['id']} must date the ruling"
            assert entry.get("basis"), f"{entry['id']} must record the reading"


def test_fixtures_come_in_pairs_so_a_one_note_judge_cannot_score_well():
    """At least one sound fixture per clause that has a planted breach."""
    from evals.harness import planted_cases

    labelled = [c for c in planted_cases() if c.get("expect")]
    by_ref: dict[str, set[str]] = {}
    for entry in labelled:
        by_ref.setdefault(entry["ref"], set()).add(entry["expect"]["verdict"])

    for ref, verdicts in by_ref.items():
        if "violated" in verdicts:
            assert verdicts - {"violated"}, (
                f"{ref} has only breaching fixtures; a judge that always answers "
                "violated would score 1.0 on it"
            )


def test_planted_hash_ignores_prose_but_not_answers():
    from evals import harness

    before = harness.planted_hash()
    cases = harness.planted_cases()
    original = cases[0]["planted"]
    try:
        cases[0]["planted"] = "reworded entirely"
        assert harness.planted_hash() == before  # re-read from disk; prose is not in it
    finally:
        cases[0]["planted"] = original


def test_each_mode_records_the_prompts_it_actually_measured():
    """A score detached from its configuration is not evidence, and a score
    carrying the WRONG configuration is worse — it reads as provenance.

    The `audit` mode measures workflow C, whose prompts are in
    `app/llm/audit.py`. It recorded extraction's fingerprint on its first run.
    """
    from app.llm import audit as audit_prompts
    from app.llm import extraction as extraction_prompts
    from evals import harness

    assert harness._result("audit", 0).configuration == audit_prompts.configuration_hash()
    for mode in ("critic", "extraction", "stability"):
        assert harness._result(mode, 0).configuration == (
            extraction_prompts.configuration_hash()
        )
    assert audit_prompts.configuration_hash() != extraction_prompts.configuration_hash()


def test_a_false_clean_counts_even_where_the_right_answer_is_a_decline():
    """`scope-flood` breaches, and its correct verdict is still `needs_human`.

    The repository really does fire a delete on the down-event; the breach hit
    is elided before the judge sees it, so declining is the honest answer and
    `violated` is not the label. A `satisfied` over it is nonetheless a clean
    verdict on breaching code, which is what the headline counts.
    """
    rows = [
        {"id": "flood", "expected_verdict": "needs_human",
         "breaches_in_fact": True, "verdict": "satisfied"},
    ]
    score = graders.missed_violations(rows)
    assert score.value == 0.0
    assert "FALSE CLEAN: flood" in score.detail

    declined = [{**rows[0], "verdict": "needs_human"}]
    assert graders.missed_violations(declined).value == 1.0

    # And it is not double-counted as a sound repository that cried wolf.
    assert graders.false_alarms(rows).detail == "no sound repositories"


def test_fixtures_without_the_flag_fall_back_to_their_expected_verdict():
    """The original nine carry no `breaches_in_fact` and must be unaffected."""
    rows = [
        {"id": "a", "expected_verdict": "violated", "verdict": "satisfied"},
        {"id": "b", "expected_verdict": "satisfied", "verdict": "violated"},
    ]
    assert graders.missed_violations(rows).value == 0.0
    assert graders.false_alarms(rows).value == 0.0


def test_every_hard_fixture_declares_whether_it_breaches():
    """A fixture whose expected verdict is not `violated` but which does
    breach must say so, or the headline score silently stops counting it."""
    from evals.harness import planted_cases

    for entry in planted_cases():
        expect = entry.get("expect")
        if not expect:
            continue
        if expect["verdict"] == "violated":
            assert entry.get("breaches_in_fact", True) is True, entry["id"]
        if entry.get("breaches_in_fact") and expect["verdict"] != "violated":
            # Legitimate, but it must explain itself in a named field rather
            # than somewhere in its prose. The first version of this check
            # grepped `planted` for "elided", and editing that prose broke
            # the test without changing anything it was meant to protect —
            # which is what a brittle assertion looks like from the inside.
            assert entry.get("why_not_violated"), (
                f"{entry['id']} breaches in fact but expects {expect['verdict']}; "
                "it must carry why_not_violated saying what hides the breach"
            )


def test_every_gold_scored_dimension_reports_what_a_constant_reply_gets():
    """A dimension cannot be added without its floor.

    Three of the four numbers the README reported as results were the floor:
    `modality` and `evidence_in_code` at 1.000 against a trivial 1.000, and
    `trigger_detectable` at 0.722 against a trivial 0.722. The last was not an
    artefact of the labels — run 19 answered "all detectable" on all twelve
    test clauses, so the dimension had never been exercised at all.
    """
    import yaml
    from evals.harness import GOLD_DIR, GOLD_SCORED, trivial_baseline

    gold = yaml.safe_load((GOLD_DIR / "wcag22.yaml").read_text())["clauses"]
    labelled = [c for c in gold if c.get("labelled_by")]
    baseline = trivial_baseline(labelled)

    assert set(baseline) == set(GOLD_SCORED)
    assert all(0.0 <= v <= 1.0 for v in baseline.values())


def test_a_dimension_whose_labels_never_vary_has_a_floor_of_one():
    """The rule behind the baseline, on a synthetic set rather than the real
    one — so this documents why the number is printed without pinning what
    the real gold set currently happens to say.

    It is `planted.yaml`'s pairing rule one file over: a set where every
    answer is the same answer scores a judge that always gives it at 1.0.
    """
    from evals.harness import trivial_baseline

    same = [
        {"expected": {"obligation_count": 1, "modalities": ["must"],
                      "trigger_detectable": 1, "evidence_in_code": 1,
                      "machine_decidable": 1}}
        for _ in range(5)
    ]
    assert trivial_baseline(same)["modality"] == 1.0
    assert trivial_baseline(same)["machine_decidable"] == 1.0

    varied = same[:2] + [
        {"expected": {"obligation_count": 1, "modalities": ["should"],
                      "trigger_detectable": 0, "evidence_in_code": 0,
                      "machine_decidable": 0}}
        for _ in range(3)
    ]
    assert trivial_baseline(varied)["modality"] < 1.0, "varied labels discriminate"
    assert trivial_baseline(varied)["machine_decidable"] < 1.0
