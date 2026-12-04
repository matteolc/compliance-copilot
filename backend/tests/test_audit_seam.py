"""Layer 2 — workflow C's logic, with the model stubbed.

The same bargain as `test_ingest_seam.py`: the model's *text* is the only
part that is not deterministic, so stub it and everything around it — step
recording, failure isolation, the grounding check, what reaches the database —
becomes an ordinary test.

What is NOT asserted here is whether any verdict is correct. That is an eval
(docs/spec/08-testing.md), and it costs money.
"""

import pathlib

import asyncpg
import pytest

from app import db
from app.config import settings
from app.llm.audit import AuditResult, SearchPlan, union_plans
from app.repo.scan import Citation, Pattern
from app.runs.tracker import RunTracker
from app.workflows import audit
from tests.stubs import ScriptedModel

REAL_LINE = '<img src="/logo.png" />'


@pytest.fixture
def repo(tmp_path: pathlib.Path, monkeypatch) -> pathlib.Path:
    target = tmp_path / "app"
    target.mkdir()
    (target / "Page.tsx").write_text(
        'import { Icon } from "@acme/design-system-react";\n'
        "export function Page() {\n"
        f"  return <div>{REAL_LINE}<Icon icon='close' /></div>;\n"
        "}\n"
    )
    # The audit root bounds every path the endpoint will open.
    monkeypatch.setattr(settings(), "audit_root", str(tmp_path))
    return target


@pytest.fixture
async def obligations() -> list[int]:
    """Two source-tier obligations, inserted directly.

    Direct SQL rather than a real ingest: this workflow's input is rows, and
    running extraction to produce them would make a failure here ambiguous
    between the two workflows.
    """
    document = await db.fetchrow(
        """INSERT INTO source_document (instrument, version, title, url, content_hash)
           VALUES ('WCAG2.2','2.2','Test','https://example.test','h') RETURNING id"""
    )
    ids = []
    for ref, title in (("1.1.1", "Non-text Content"), ("3.1.1", "Language of Page")):
        clause = await db.fetchrow(
            """INSERT INTO clause (document_id, ref, anchor, title, path, level,
                                   body, url, obsolete, content_hash)
               VALUES ($1,$2,$3,$4,'p','A','body','https://example.test/#x',false,'h')
               RETURNING id""",
            document["id"], ref, ref, title,
        )
        row = await db.fetchrow(
            """INSERT INTO obligation (clause_id, run_id, actor, modality, statement,
                                       trigger_conditions, trigger_logic,
                                       evidence_required, trigger_detectable,
                                       evidence_in_code, machine_decidable,
                                       decidable_with, confidence)
               VALUES ($1, 1, 'author', 'must', $2, $3, 'all', $4,
                       true, true, true, 'source', 0.9)
               RETURNING id""",
            clause["id"], f"Duty for {ref}", ["always"], ["evidence"],
        )
        ids.append(row["id"])
    return ids


def plan(*patterns: Pattern, absence: str = "inconclusive") -> SearchPlan:
    return SearchPlan(
        patterns=list(patterns) or [Pattern(regex="<img", what="images", finds="scope")],
        globs=[],
        absence_means=absence,
        what_would_breach="an image carries no text alternative",
    )


def judgement(**overrides) -> AuditResult:
    return AuditResult(**{
        "applies": True,
        "verdict": "violated",
        "agrees_with_prediction": True,
        "citations": [Citation(file="Page.tsx", snippet=REAL_LINE)],
        "reasoning": "the image has no alt attribute",
        **overrides,
    })


def script(**overrides) -> dict:
    return {"plan ": plan(), "judge ": judgement(), **overrides}


async def run_audit(monkeypatch, repo, model: ScriptedModel, **kwargs):
    monkeypatch.setattr(audit, "call_json", model)
    tracker = await RunTracker.create("audit_repo", {})
    summary = await audit.audit_repo(
        tracker, source_run=1, repo=str(repo), plan_samples=1, **kwargs
    )
    await tracker.finish(summary)
    return tracker, summary


# ── a finding is a row ───────────────────────────────────────────────────────


async def test_an_audit_leaves_findings_behind(monkeypatch, repo, obligations):
    """The whole point of workflow C over the spike that preceded it: the
    verdict survives the process that produced it."""
    model = ScriptedModel(script())
    tracker, summary = await run_audit(monkeypatch, repo, model)

    rows = await db.fetch(
        "SELECT * FROM finding WHERE run_id = $1 ORDER BY id", tracker.run_id
    )
    assert len(rows) == 2
    assert summary["findings"] == 2
    assert summary["violated"] == 2


async def test_the_finding_carries_the_search_that_produced_it(
    monkeypatch, repo, obligations
):
    """A verdict a reader cannot re-derive is an assertion, so the row keeps
    the patterns, the file count and the pre-registered prediction."""
    model = ScriptedModel(script())
    tracker, _ = await run_audit(monkeypatch, repo, model, limit=1)

    row = await db.fetchrow("SELECT * FROM finding WHERE run_id = $1", tracker.run_id)
    assert row["patterns"][0]["regex"] == "<img"
    assert row["files_searched"] == 1
    assert row["scope_hits"] == 1
    assert row["absence_means"] == "inconclusive"
    assert row["what_would_breach"]
    assert row["evidence"][0]["file"] == "Page.tsx"
    assert row["evidence"][0]["line"] == 3


async def test_the_commit_is_recorded_when_there_is_one(monkeypatch, repo, obligations):
    """Without it the cited lines cannot be re-checked later, because they
    move. A plain directory has none, and that is not an error."""
    model = ScriptedModel(script())
    tracker, _ = await run_audit(monkeypatch, repo, model, limit=1)
    row = await db.fetchrow("SELECT revision FROM finding WHERE run_id=$1", tracker.run_id)
    assert row["revision"] is None


# ── grounding ────────────────────────────────────────────────────────────────


async def test_a_fabricated_citation_is_stored_and_flagged(
    monkeypatch, repo, obligations
):
    """Not dropped. A citation that is not in the file it names is the only
    evidence of how the auditor failed, and deleting it defeats the check."""
    invented = judgement(
        citations=[Citation(file="Page.tsx", snippet='<img alt="a logo" />')]
    )
    model = ScriptedModel(script(**{"judge ": invented}))
    tracker, summary = await run_audit(monkeypatch, repo, model, limit=1)

    row = await db.fetchrow("SELECT * FROM finding WHERE run_id=$1", tracker.run_id)
    assert row["citations_grounded"] is False
    assert row["citations"][0]["grounded"] is False
    assert summary["fabricated_citations"] == 1
    assert summary["findings"] == 1, "the finding is kept, not discarded"


async def test_a_verdict_resting_on_absence_needs_no_citation(
    monkeypatch, repo, obligations
):
    """There is nothing to quote. The pre-registered prediction and the
    re-runnable search are the evidence instead, and demanding a citation
    here is what produced one invented out of the nearest present thing."""
    model = ScriptedModel(script(**{"judge ": judgement(citations=[])}))
    tracker, summary = await run_audit(monkeypatch, repo, model, limit=1)

    row = await db.fetchrow("SELECT * FROM finding WHERE run_id=$1", tracker.run_id)
    assert row["citations"] == []
    assert row["citations_grounded"] is True
    assert summary["fabricated_citations"] == 0


# ── the invariant the prompt only asks for ───────────────────────────────────


async def test_an_incoherent_verdict_fails_that_obligation(
    monkeypatch, repo, obligations
):
    """"If applies is false, verdict is not_applicable" lives in the prompt,
    where it is a request. A model that ignores it must not produce a row
    that reads as a pass."""
    incoherent = judgement(applies=False, verdict="violated")
    model = ScriptedModel(script(**{"judge 1.1.1": incoherent}))
    tracker, summary = await run_audit(monkeypatch, repo, model)

    assert summary["obligations_failed"] == 1
    assert summary["findings"] == 1, "the coherent one still landed"
    rows = await db.fetch("SELECT * FROM finding WHERE run_id=$1", tracker.run_id)
    assert len(rows) == 1


async def test_the_database_refuses_an_incoherent_finding(obligations):
    """The constraint is the backstop for any writer, not just this workflow."""
    run = await db.fetchrow(
        "INSERT INTO run (workflow) VALUES ('audit_repo') RETURNING id"
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await db.execute(
            """INSERT INTO finding (run_id, obligation_id, repo, applies, verdict,
                                    reasoning, absence_means, what_would_breach,
                                    agrees_with_prediction, files_searched,
                                    hit_count, scope_hits, citations_grounded)
               VALUES ($1,$2,'/x',false,'violated','r','inconclusive','w',
                       true,1,1,1,true)""",
            run["id"], obligations[0],
        )


async def test_one_run_audits_an_obligation_once(obligations):
    """A second row for the same pair is a double-write, not a second
    opinion. Re-auditing starts a new run."""
    run = await db.fetchrow(
        "INSERT INTO run (workflow) VALUES ('audit_repo') RETURNING id"
    )
    insert = """
        INSERT INTO finding (run_id, obligation_id, repo, applies, verdict,
                             reasoning, absence_means, what_would_breach,
                             agrees_with_prediction, files_searched,
                             hit_count, scope_hits, citations_grounded)
        VALUES ($1,$2,'/x',true,'violated','r','inconclusive','w',true,1,1,1,true)
    """
    await db.execute(insert, run["id"], obligations[0])
    with pytest.raises(asyncpg.UniqueViolationError):
        await db.execute(insert, run["id"], obligations[0])


# ── failure isolation, and its floor ─────────────────────────────────────────


async def test_one_failing_obligation_does_not_sink_the_run(
    monkeypatch, repo, obligations
):
    model = ScriptedModel(script(**{"judge 3.1.1": RuntimeError("boom")}))
    _, summary = await run_audit(monkeypatch, repo, model)

    assert summary["findings"] == 1
    assert summary["obligations_failed"] == 1


async def test_a_run_where_everything_failed_is_not_a_clean_audit(
    monkeypatch, repo, obligations
):
    """"0 violations, succeeded" is exactly how a compliance tool produces a
    clean-looking result from a total outage."""
    model = ScriptedModel(script(**{"judge ": RuntimeError("no key")}))
    monkeypatch.setattr(audit, "call_json", model)
    tracker = await RunTracker.create("audit_repo", {})

    with pytest.raises(RuntimeError, match="all 2 obligations failed"):
        await audit.audit_repo(
            tracker, source_run=1, repo=str(repo), plan_samples=1
        )


async def test_an_empty_repository_is_an_error_not_an_empty_audit(
    monkeypatch, tmp_path, obligations
):
    monkeypatch.setattr(settings(), "audit_root", str(tmp_path))
    (tmp_path / "empty").mkdir()
    tracker = await RunTracker.create("audit_repo", {})
    with pytest.raises(RuntimeError, match="no source files"):
        await audit.audit_repo(
            tracker, source_run=1, repo=str(tmp_path / "empty"), plan_samples=1
        )


async def test_a_tier_with_no_obligations_is_an_error(monkeypatch, repo, obligations):
    """Auditing a tier this run has none of would otherwise report a
    successful audit of nothing."""
    tracker = await RunTracker.create("audit_repo", {})
    monkeypatch.setattr(audit, "call_json", ScriptedModel(script()))
    with pytest.raises(RuntimeError, match="no dom-tier obligations"):
        await audit.audit_repo(
            tracker, source_run=1, repo="http://localhost", tier="dom",
            plan_samples=1,
        )


async def test_a_tier_with_no_evidence_source_is_refused(repo):
    """`runtime` needs a DRIVEN page and nothing here drives one.

    It was accepted for a week while every capture was source text, which is
    the failure `audit_repo`'s own docstring warns about: treating the tiers
    alike is how an audit reports a pass it never tested.
    """
    tracker = await RunTracker.create("audit_repo", {})
    with pytest.raises(ValueError, match="unknown evidence tier 'runtime'"):
        await audit.audit_repo(
            tracker, source_run=1, repo=str(repo), tier="runtime", plan_samples=1
        )


async def test_nothing_is_rendered_for_a_run_with_nothing_to_audit(
    monkeypatch, repo, obligations
):
    """The selection runs before the capture, and must stay that way.

    A browser launch and one network request per route is a high price for
    discovering that this ingest run has no DOM duties — and at the DOM tier
    the target is somebody else's server.
    """
    called = False

    async def _never(*args, **kwargs):
        nonlocal called
        called = True
        return {}, 0

    monkeypatch.setattr(audit.render, "capture", _never)
    tracker = await RunTracker.create("audit_repo", {})
    with pytest.raises(RuntimeError, match="no dom-tier obligations"):
        await audit.audit_repo(
            tracker, source_run=1, repo="http://localhost", tier="dom",
            plan_samples=1,
        )
    assert not called


# ── the trace ────────────────────────────────────────────────────────────────


async def test_every_obligation_leaves_a_step_trail(monkeypatch, repo, obligations):
    """The trace is the audit trail, not debug output — and a deterministic
    step is as much a part of it as a model call."""
    model = ScriptedModel(script())
    tracker, _ = await run_audit(monkeypatch, repo, model, limit=1)

    names = [r["name"] for r in await db.fetch(
        "SELECT name FROM step WHERE run_id=$1 ORDER BY seq", tracker.run_id
    )]
    assert names[:2] == ["select obligations", "scan repository"]
    assert "plan 1.1.1" in names
    assert "search 1.1.1" in names
    assert "judge 1.1.1" in names
    assert "ground 1.1.1" in names


async def test_the_planner_is_cheaper_than_the_judge(monkeypatch, repo, obligations):
    """Effort per step, stated in code rather than defaulted. Opus 5.5
    defaults to medium, so 'high' on the judge has to be explicit."""
    model = ScriptedModel(script())
    await run_audit(monkeypatch, repo, model, limit=1)

    efforts = dict(model.calls)
    assert efforts["plan 1.1.1"] == "medium"
    assert efforts["judge 1.1.1"] == "high"


async def test_the_search_step_records_what_it_could_not_compile(
    monkeypatch, repo, obligations
):
    """An invalid regex costs one pattern, not the obligation — but a plan
    that keeps producing them is a prompt problem, and this is the only
    place it would show."""
    broken = plan(
        Pattern(regex="<img", what="images", finds="scope"),
        Pattern(regex="(unclosed", what="broken", finds="breach"),
    )
    model = ScriptedModel(script(**{"plan ": broken}))
    tracker, _ = await run_audit(monkeypatch, repo, model, limit=1)

    step = await db.fetchrow(
        "SELECT output FROM step WHERE run_id=$1 AND name='search 1.1.1'",
        tracker.run_id,
    )
    assert len(step["output"]["unusable_patterns"]) == 1
    assert step["output"]["hits"] == 1, "the valid pattern still ran"


# ── combining sampled plans ──────────────────────────────────────────────────


def test_patterns_union_across_samples():
    """A regex only ever adds candidates, and the search that runs them is
    deterministic and free. A pattern one sample missed is coverage."""
    merged = union_plans([
        plan(Pattern(regex="a", what="a", finds="scope")),
        plan(Pattern(regex="b", what="b", finds="breach")),
    ])
    assert {p.regex for p in merged.patterns} == {"a", "b"}


def test_the_same_pattern_twice_is_kept_once():
    merged = union_plans([
        plan(Pattern(regex="a", what="a", finds="scope")),
        plan(Pattern(regex="a", what="a again", finds="scope")),
    ])
    assert len(merged.patterns) == 1


def test_disagreement_about_absence_collapses_to_inconclusive():
    """An interpretation, not a search. Samples that disagree about what
    finding nothing would mean have told you nobody knows — and a majority
    vote would present a coin-flip as a prediction."""
    merged = union_plans([plan(absence="satisfied"), plan(absence="violated")])
    assert merged.absence_means == "inconclusive"


def test_agreement_about_absence_is_kept():
    merged = union_plans([plan(absence="satisfied"), plan(absence="satisfied")])
    assert merged.absence_means == "satisfied"


# ── narrowing to named obligations ───────────────────────────────────────────


async def test_obligation_ids_audits_only_what_was_named(monkeypatch, repo, obligations):
    """The eval needs one planted repository against one duty.

    `limit` cannot express that — it takes a prefix of an ordered list — so a
    fixture for 3.1.1 would have to audit 1.1.1 first and pay for it.
    """
    model = ScriptedModel(script())
    _, summary = await run_audit(
        monkeypatch, repo, model, obligation_ids=[obligations[1]]
    )

    assert summary["obligations"] == 1
    assert summary["findings"] == 1
    rows = await db.fetch("SELECT obligation_id FROM finding")
    assert [r["obligation_id"] for r in rows] == [obligations[1]]


async def test_an_obligation_id_that_matched_nothing_is_an_error(
    monkeypatch, repo, obligations
):
    """Not an empty result, and not a quiet subset.

    Auditing four of the five duties someone named, and reporting a score over
    the four, is how a measurement ends up describing a set nobody chose.
    """
    model = ScriptedModel(script())
    with pytest.raises(ValueError, match="no source-tier obligation"):
        await run_audit(
            monkeypatch, repo, model, obligation_ids=[obligations[0], 10_000_001]
        )


async def test_obligation_ids_cannot_reach_past_the_tier(monkeypatch, repo, obligations):
    """A filter, not an override.

    `dom` and `runtime` duties need a rendered or driven page. Naming one by
    id must not get it audited against a checkout, because the tier split
    exists precisely to stop an audit reporting a pass it never tested.
    """
    await db.execute(
        "UPDATE obligation SET decidable_with = 'runtime' WHERE id = $1",
        obligations[0],
    )
    model = ScriptedModel(script())
    with pytest.raises(ValueError, match="no source-tier obligation"):
        await run_audit(monkeypatch, repo, model, obligation_ids=[obligations[0]])


# ── redaction, end to end ────────────────────────────────────────────────────


@pytest.fixture
def repo_with_a_secret(tmp_path: pathlib.Path, monkeypatch) -> pathlib.Path:
    target = tmp_path / "app"
    target.mkdir()
    (target / "config.ts").write_text(
        'export const config = {\n'
        '  apiKey: "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",\n'
        '};\n'
    )
    # An <img> so the audit has something real to find, next to the secret.
    (target / "Page.tsx").write_text(
        'import { config } from "./config";\n'
        "export function Page() {\n"
        f'  return <div>{REAL_LINE}<span>{{config.apiKey}}</span></div>;\n'
        "}\n"
    )
    monkeypatch.setattr(settings(), "audit_root", str(tmp_path))
    return target


SECRET = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


async def test_a_secret_never_reaches_the_prompt_the_trace_or_the_finding(
    monkeypatch, repo_with_a_secret, obligations
):
    """The gap docs/spec/07 called the biggest one in the workflow as built.

    A matched line goes to four places and all four are checked here: the
    prompt, the step output, the stored evidence and the citations.
    """
    model = ScriptedModel({
        "plan ": plan(Pattern(regex=r"apiKey|<img", what="keys and images",
                              finds="scope")),
        "judge ": judgement(),
    })
    tracker, summary = await run_audit(monkeypatch, repo_with_a_secret, model)

    assert SECRET not in model.everything_sent(), "the secret reached a prompt"

    steps = await db.fetch(
        "SELECT name, output::text AS output FROM step WHERE run_id = $1",
        tracker.run_id,
    )
    for step in steps:
        assert SECRET not in (step["output"] or ""), f"leaked via step {step['name']}"

    rows = await db.fetch(
        "SELECT evidence::text AS evidence, citations::text AS citations,"
        "       reasoning FROM finding WHERE run_id = $1",
        tracker.run_id,
    )
    assert rows
    for row in rows:
        assert SECRET not in row["evidence"]
        assert SECRET not in row["citations"]


async def test_the_trace_says_a_secret_was_removed(
    monkeypatch, repo_with_a_secret, obligations
):
    """Silent redaction is its own failure: a redacted line reads to an
    auditor as a line that was never there."""
    model = ScriptedModel(script())
    tracker, _ = await run_audit(monkeypatch, repo_with_a_secret, model)

    row = await db.fetchrow(
        "SELECT output FROM step WHERE run_id = $1 AND name = 'scan repository'",
        tracker.run_id,
    )
    assert row["output"]["secrets_redacted"] == 1


async def test_redaction_does_not_cost_the_audit_its_evidence(
    monkeypatch, repo_with_a_secret, obligations
):
    """The image beside the secret is still found, quoted and grounded."""
    model = ScriptedModel(script())
    tracker, summary = await run_audit(monkeypatch, repo_with_a_secret, model)

    assert summary["fabricated_citations"] == 0
    row = await db.fetchrow(
        "SELECT evidence, citations_grounded FROM finding WHERE run_id = $1",
        tracker.run_id,
    )
    lines = [hit["text"] for hit in row["evidence"]]
    assert any(REAL_LINE in line for line in lines)
    assert row["citations_grounded"]


# ── the DOM tier ─────────────────────────────────────────────────────────────
#
# The browser is stubbed; everything between the capture and the row is not.
# What these assert is that the tier reaches its OWN prompts, its own
# evidence and its own provenance — none of which is visible in a verdict,
# which is why a passing source-tier suite said nothing about any of it.


DOM_LINE = '[  12] role=img name="" tag=img box=24x24 at=10,20 fg=#000000 bg=#ffffff font=16px/400'


@pytest.fixture
async def dom_obligation(obligations) -> int:
    await db.execute(
        "UPDATE obligation SET decidable_with = 'dom' WHERE id = $1",
        obligations[0],
    )
    return obligations[0]


@pytest.fixture
def captured(monkeypatch) -> dict[str, str]:
    """One route, one unnamed image. A capture, without a browser."""
    pages = {
        "/": (
            "# route /\n"
            "# captured 2026-11-30T12:00:00Z at 1280x900\n"
            "# 1 rendered elements\n"
            "\n"
            f"{DOM_LINE}\n"
        )
    }

    async def fake_capture(origin, routes, *, captured_at):
        return dict(pages), 0

    monkeypatch.setattr(audit.render, "capture", fake_capture)
    return pages


def dom_script(**overrides) -> dict:
    return {
        "plan ": SearchPlan(
            patterns=[Pattern(regex="role=img", what="images", finds="scope")],
            absence_means="not_applicable",
            what_would_breach="an image with no accessible name",
        ),
        "judge ": AuditResult(
            applies=True, verdict="violated", agrees_with_prediction=True,
            citations=[Citation(file="/", snippet=DOM_LINE)],
            reasoning="an image with no accessible name",
        ),
        **overrides,
    }


async def run_dom_audit(monkeypatch, model, **kwargs):
    monkeypatch.setattr(audit, "call_json", model)
    tracker = await RunTracker.create("audit_repo", {})
    summary = await audit.audit_repo(
        tracker, source_run=1, repo="http://localhost", tier="dom",
        plan_samples=1, **kwargs,
    )
    await tracker.finish(summary)
    return tracker, summary


async def test_a_dom_audit_leaves_a_finding_behind(
    monkeypatch, captured, dom_obligation
):
    model = ScriptedModel(dom_script())
    tracker, summary = await run_dom_audit(monkeypatch, model)

    row = await db.fetchrow(
        "SELECT * FROM finding WHERE run_id = $1", tracker.run_id
    )
    assert row["verdict"] == "violated"
    assert summary["tier"] == "dom"
    assert summary["repo"] == "http://localhost"


async def test_a_dom_audit_uses_the_dom_prompts(monkeypatch, captured, dom_obligation):
    """The source prompts open with "You audit a source repository", and a
    planner follows the first paragraph. Reaching them here would produce
    regexes for TypeScript against lines of rendered elements.
    """
    model = ScriptedModel(dom_script())
    await run_dom_audit(monkeypatch, model)

    systems = dict(model.systems)
    assert systems["plan 1.1.1"] == audit.prompts.DOM_PLAN_SYSTEM
    assert systems["judge 1.1.1"] == audit.prompts.DOM_AUDIT_SYSTEM


async def test_a_source_audit_still_uses_the_source_prompts(
    monkeypatch, repo, obligations
):
    """The other half of the previous test, and the one that would catch a
    branch wired the wrong way round."""
    model = ScriptedModel(script())
    await run_audit(monkeypatch, repo, model, limit=1)

    systems = dict(model.systems)
    assert systems["plan 1.1.1"] == audit.prompts.PLAN_SYSTEM
    assert systems["judge 1.1.1"] == audit.prompts.AUDIT_SYSTEM


async def test_a_dom_finding_records_when_the_page_was_captured(
    monkeypatch, captured, dom_obligation
):
    """A DOM finding has no commit. Without the capture time there is nothing
    to say which state of the deployment the verdict was reached against —
    and both the diff's attribution and a carried ruling's `same_revision`
    would then compare NULL to NULL and answer "unchanged"."""
    model = ScriptedModel(dom_script())
    tracker, summary = await run_dom_audit(monkeypatch, model)

    row = await db.fetchrow(
        "SELECT revision, captured_at FROM finding WHERE run_id = $1",
        tracker.run_id,
    )
    assert row["revision"] is None
    assert row["captured_at"] is not None
    assert summary["captured_at"] is not None


async def test_the_capture_is_the_evidence_the_judge_sees(
    monkeypatch, captured, dom_obligation
):
    """Including its provenance. A verdict about a page is a verdict about a
    page as rendered, so the judge is told the routes and the moment."""
    model = ScriptedModel(dom_script())
    await run_dom_audit(monkeypatch, model)

    judge = dict(model.prompts)["judge 1.1.1"]
    assert DOM_LINE in judge
    assert "Routes rendered (1): /" in judge
    assert "1280x900" in judge


async def test_a_dom_audit_resolves_no_symbols_and_no_translations(
    monkeypatch, captured, dom_obligation
):
    """The browser already did both jobs: a name computed from `t("close")`
    arrives as the string a screen reader speaks, and a component's rendered
    output IS the inventory. Running the source-tier resolvers over element
    lines would find nothing and say so at length in the prompt."""
    model = ScriptedModel(dom_script())
    tracker, _ = await run_dom_audit(monkeypatch, model)

    judge = dict(model.prompts)["judge 1.1.1"]
    assert "COMPONENT DEFINITIONS" not in judge
    assert "TRANSLATED STRINGS" not in judge

    search = await db.fetchrow(
        "SELECT output FROM step WHERE run_id=$1 AND name LIKE 'search%'",
        tracker.run_id,
    )
    assert search["output"]["symbols_resolved"] == 0


async def test_a_dom_citation_is_grounded_against_the_capture(
    monkeypatch, captured, dom_obligation
):
    """The rule that cannot be compromised, on new evidence: a citation is
    checked by code, against the same text the model was shown."""
    model = ScriptedModel(dom_script(**{
        "judge ": AuditResult(
            applies=True, verdict="violated", agrees_with_prediction=True,
            citations=[
                Citation(file="/", snippet=DOM_LINE),
                Citation(file="/", snippet='[  99] role=img name="invented"'),
            ],
            reasoning="one real line and one that was never rendered",
        ),
    }))
    tracker, summary = await run_dom_audit(monkeypatch, model)

    row = await db.fetchrow(
        "SELECT citations, citations_grounded FROM finding WHERE run_id=$1",
        tracker.run_id,
    )
    assert [c["grounded"] for c in row["citations"]] == [True, False]
    assert row["citations_grounded"] is False
    assert summary["fabricated_citations"] == 1


async def test_a_route_that_did_not_render_is_not_silence(
    monkeypatch, dom_obligation
):
    """An audit that says `not_applicable` because the page 500'd is worse
    than one that says it could not look."""
    async def fake_capture(origin, routes, *, captured_at):
        return {
            r: f"# route {r}\n# THIS ROUTE DID NOT RENDER: TimeoutError\n"
            for r in routes
        }, 0

    monkeypatch.setattr(audit.render, "capture", fake_capture)
    model = ScriptedModel(dom_script())
    with pytest.raises(RuntimeError, match="no route of .* rendered"):
        await run_dom_audit(monkeypatch, model)
