"""Layer 1 — which human ruling governs a finding. No model, none stubbed.

Principle 5 says human decisions outrank the model. Until migration 009 that
was true of the run the decision was made on and of no other, because
`decision` points at a finding id and re-auditing makes a new finding. A
waived breach came back on the next audit as though nobody had looked at it.

The tests below are in two halves, and the second half is the one that
matters. Carrying a ruling forward is easy. Carrying it forward *without*
claiming it still covers evidence the person never saw is the part that could
do harm: a stale waiver presented as authoritative would suppress a real
breach under someone else's name.
"""

import httpx

from .conftest import TEST_TOKEN
import pytest

from tests.rows import audit_run, decide, finding, seed

CITED = [{"file": "src/Page.tsx", "snippet": "<img src='/logo.png' />", "grounded": True}]
ELSEWHERE = [{"file": "src/Other.tsx", "snippet": "<img src='/hero.png' />", "grounded": True}]


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


async def governing(client, run: int) -> dict | None:
    rows = (await client.get(f"/api/findings?run={run}")).json()
    assert len(rows) == 1, rows
    return rows[0]["decision"]


# ── the ruling follows the subject ───────────────────────────────────────────


async def test_a_waiver_survives_a_re_run(client):
    """The whole point. Same repository, same duty, a later run."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    waived = await finding(first, duty, "violated", citations=CITED)
    await finding(second, duty, "violated", citations=CITED)
    await decide(waived)

    decision = await governing(client, second)

    assert decision["verdict"] == "waived"
    assert decision["carried"] is True
    assert decision["finding_id"] == waived
    assert decision["run_id"] == first


async def test_the_older_api_fields_are_filled_in_on_the_later_run(client):
    """`human_verdict` kept its name so a reader of /api/findings sees the
    same field — and now sees it answered on a re-run as well."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    await decide(await finding(first, duty, "violated"), verdict="false_positive")
    await finding(second, duty, "violated")

    rows = (await client.get(f"/api/findings?run={second}")).json()

    assert rows[0]["human_verdict"] == "false_positive"
    assert rows[0]["human_rationale"] == "accepted risk"
    # The join's scratch does not reach the response.
    assert "decided_on_citations" not in rows[0]


async def test_a_ruling_does_not_cross_to_another_repository(client):
    """Waiving a breach in one codebase says nothing about another. `repo` is
    half the subject precisely so this cannot happen."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run(repo="/other")
    await decide(await finding(first, duty, "violated"))
    await finding(second, duty, "violated", repo="/other")

    assert await governing(client, second) is None


async def test_a_ruling_does_not_cross_to_another_obligation(client):
    """Two duties can come from one clause. A waiver on one is not a waiver
    on the other."""
    first_duty, second_duty = await seed([("1.1.1", "Duty A"), ("1.1.1", "Duty B")])
    run = await audit_run()
    await decide(await finding(run, first_duty, "violated"))
    later = await audit_run()
    await finding(later, second_duty, "violated")

    assert await governing(client, later) is None


async def test_the_latest_ruling_wins(client):
    """`decision` is append-only, so changing your mind means recording
    another one — including on a different run's finding."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    await decide(await finding(first, duty, "violated"), verdict="waived")
    current = await finding(second, duty, "violated")
    await decide(current, verdict="accepted", rationale="no longer waived")

    decision = await governing(client, second)

    assert decision["verdict"] == "accepted"
    assert decision["carried"] is False


# ── what a carried ruling does NOT claim ─────────────────────────────────────


async def test_a_direct_ruling_is_never_reported_as_carried_or_stale(client):
    """Nothing can have changed between a finding and itself."""
    duty, = await seed([("1.1.1", "Duty A")])
    run = await audit_run()
    await decide(await finding(run, duty, "violated", citations=CITED))

    decision = await governing(client, run)

    assert decision["carried"] is False
    assert decision["evidence_changed"] is False
    assert decision["same_revision"] is True


async def test_a_ruling_on_different_evidence_is_flagged(client):
    """The failure this guards against: a person waived a breach at one
    place in the code, the next run finds a different one, and the signature
    silently covers something nobody agreed to."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    await decide(await finding(first, duty, "violated", citations=CITED))
    await finding(second, duty, "violated", citations=ELSEWHERE)

    decision = await governing(client, second)

    assert decision["verdict"] == "waived"
    assert decision["carried"] is True
    # Carried, and explicitly not vouched for.
    assert decision["evidence_changed"] is True


async def test_the_same_evidence_is_not_reported_as_changed(client):
    """The other half of the same promise: a re-run that found exactly what
    the person looked at must not nag about it."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    await decide(await finding(first, duty, "violated", citations=CITED))
    await finding(second, duty, "violated", citations=CITED)

    assert (await governing(client, second))["evidence_changed"] is False


async def test_a_citation_that_stopped_resolving_is_not_an_evidence_change(client):
    """`grounded` is the result of a check, not part of the evidence. A
    citation that failed to resolve this time is a fact about the auditor,
    and reporting it as "the evidence moved" would cry wolf."""
    duty, = await seed([("1.1.1", "Duty A")])
    first, second = await audit_run(), await audit_run()
    await decide(await finding(first, duty, "violated", citations=CITED))
    await finding(
        second, duty, "violated",
        citations=[{**CITED[0], "grounded": False}],
    )

    assert (await governing(client, second))["evidence_changed"] is False


async def test_a_moved_commit_is_reported_even_when_the_evidence_matches(client):
    """Same cited lines, different commit. Not necessarily stale — but the
    reader decides that, so they are told."""
    duty, = await seed([("1.1.1", "Duty A")])
    first = await audit_run()
    second = await audit_run(revision="def456")
    await decide(await finding(first, duty, "violated", citations=CITED))
    await finding(second, duty, "violated", citations=CITED, revision="def456")

    decision = await governing(client, second)

    assert decision["same_revision"] is False
    assert decision["evidence_changed"] is False
