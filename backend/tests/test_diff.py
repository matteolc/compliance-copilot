"""Layer 1 — comparing two audit runs. No model anywhere, so none is stubbed.

The arithmetic of a diff is not what is worth testing. What is worth testing
is the thing that makes an audit diff different from any other diff: a verdict
can move because the code changed, because the tool changed, or because the
model answered the same question twice and disagreed with itself. Reporting
the second or third as the first would be the tool lying about a codebase.

Runs 40 and 54 of this project are the second case, which is why these tests
exist in this shape.
"""

import httpx

from .conftest import TEST_TOKEN
import pytest

from app import db
from app.api import diff
from tests.rows import audit_run, decide, finding, seed


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


async def diff_of(client, before: int, after: int) -> dict:
    response = await client.get(f"/api/findings/diff?before={before}&after={after}")
    assert response.status_code == 200, response.text
    return response.json()


# ── what counts as worse ─────────────────────────────────────────────────────


def test_a_change_of_scope_is_neither_a_regression_nor_a_fix():
    """`not_applicable` and `satisfied` share a severity rank on purpose.

    Both say there is nothing to do. Ranking them against each other would
    make "this clause stopped governing us" read as a fix, which is a
    different claim entirely and one the tool has no basis for.
    """
    assert diff.moved({"verdict": "satisfied"}, {"verdict": "not_applicable"}) == "sideways"
    assert diff.moved({"verdict": "not_applicable"}, {"verdict": "satisfied"}) == "sideways"


def test_losing_a_verdict_is_its_own_move_in_either_direction():
    """`needs_human` used to sit at severity 1, between the settled verdicts
    and `violated`. Becoming unsettled was therefore a regression from one
    side and an improvement from the other, for the same event.

    Run 114 is where that bit. the reference app's 2.4.2 went from a
    hand-confirmed `violated` to a referral — the judge saw MORE of the
    repository, named four times as many untitled routes and then declined
    to call the breach — and the diff reported "2 better" on a pair where a
    real breach had stopped being called.
    """
    assert diff.moved({"verdict": "satisfied"}, {"verdict": "needs_human"}) \
        == "unsettled"
    assert diff.moved({"verdict": "violated"}, {"verdict": "needs_human"}) \
        == "unsettled"
    assert diff.moved({"verdict": "needs_human"}, {"verdict": "violated"}) \
        == "settled"
    assert diff.moved({"verdict": "needs_human"}, {"verdict": "satisfied"}) \
        == "settled"
    assert diff.moved({"verdict": "violated"}, {"verdict": "violated"}) == "same"


def test_severity_is_ranked_only_between_verdicts_that_exist():
    """With the referral off the ladder, `worse` and `better` mean what they
    say: the finding moved toward or away from a breach."""
    assert diff.moved({"verdict": "satisfied"}, {"verdict": "violated"}) == "worse"
    assert diff.moved({"verdict": "violated"}, {"verdict": "satisfied"}) == "better"
    assert diff.moved({"verdict": "not_applicable"}, {"verdict": "violated"}) == "worse"
    # Equally settled: a change in what the clause governs, not in health.
    assert diff.moved({"verdict": "satisfied"}, {"verdict": "not_applicable"}) \
        == "sideways"


def test_an_obligation_on_one_side_only_is_reported_not_hidden():
    assert diff.moved(None, {"verdict": "violated"}) == "added"
    assert diff.moved({"verdict": "violated"}, None) == "dropped"


# ── what a movement can be blamed on ─────────────────────────────────────────


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({}, "nothing"),
        ({"revision": "def456"}, "code"),
        ({"configuration": "cfg2"}, "configuration"),
        ({"revision": "def456", "configuration": "cfg2"}, "code_and_configuration"),
        ({"repo": "/other"}, "different_repository"),
    ],
)
def test_attribution_reads_what_else_moved(overrides, expected):
    before = {"repo": "/r", "revision": "abc123", "configuration": "cfg1"}
    assert diff.attribution(before, before | overrides)["attributable_to"] == expected


def test_only_a_code_change_is_reported_without_a_caveat():
    """Every other attribution carries a warning, because every other
    attribution means a movement is not news about the codebase."""
    before = {"repo": "/r", "revision": "abc123", "configuration": "cfg1"}
    assert diff.attribution(before, before | {"revision": "x"})["caveat"] is None
    for overrides in ({}, {"configuration": "y"}, {"repo": "/z"}):
        assert diff.attribution(before, before | overrides)["caveat"]


# ── the three reasons a verdict moves ────────────────────────────────────────


async def test_a_verdict_that_moves_with_nothing_else_moving_is_instability(client):
    """Same repository, same commit, same configuration, different answer.

    This is the one case no other part of the product measures, and the only
    reading of it that is honest is that the auditor is unstable. It must not
    be presented as a regression in the code.
    """
    duty, = await seed([("1.1.1", "Duty A")])
    before, after = await audit_run(), await audit_run()
    await finding(before, duty, "satisfied")
    await finding(after, duty, "violated")

    body = await diff_of(client, before, after)

    assert body["comparable"]["attributable_to"] == "nothing"
    assert body["summary"]["worse"] == 1
    assert body["summary"]["unstable"] == 1
    assert "moved on its own" in body["comparable"]["caveat"]


async def test_losing_a_verdict_on_its_own_counts_as_instability(client):
    """`unstable` summed worse + better + sideways, which was every move that
    existed. Taking the referral off the severity ladder made two new ones,
    and leaving them out would have made the quietest kind of drift — a run
    that simply stops deciding — the one kind this never reports.
    """
    duty, = await seed([("1.1.1", "Duty A")])
    before, after = await audit_run(), await audit_run()
    await finding(before, duty, "satisfied")
    await finding(after, duty, "needs_human")

    body = await diff_of(client, before, after)

    assert body["comparable"]["attributable_to"] == "nothing"
    assert body["summary"]["unsettled"] == 1
    assert body["summary"]["unstable"] == 1


async def test_a_configuration_change_is_not_reported_as_drift(client):
    """Runs 40 and 54 of this project, in miniature: the repository did not
    change, the tool did. Calling that an improvement in the reference app
    would be stating something false about a codebase nobody touched."""
    duty, = await seed([("1.1.1", "Duty A")])
    before = await audit_run()
    after = await audit_run(configuration="cfg2")
    await finding(before, duty, "violated")
    await finding(after, duty, "needs_human")

    body = await diff_of(client, before, after)

    assert body["comparable"]["attributable_to"] == "configuration"
    assert body["summary"]["unsettled"] == 1
    assert body["summary"]["better"] == 0
    # It moved, but not on its own and not because of the code.
    assert body["summary"]["unstable"] == 0
    assert "not about the code" in body["comparable"]["caveat"]


async def test_a_code_change_is_the_one_reading_that_needs_no_warning(client):
    duty, = await seed([("1.1.1", "Duty A")])
    before = await audit_run()
    after = await audit_run(revision="def456")
    await finding(before, duty, "satisfied")
    await finding(after, duty, "violated")

    body = await diff_of(client, before, after)

    assert body["comparable"] == {
        "same_repo": True, "same_revision": False, "same_configuration": True,
        "same_routes": True, "attributable_to": "code", "caveat": None,
    }
    assert body["summary"]["worse"] == 1


# ── pairing ──────────────────────────────────────────────────────────────────


async def test_two_duties_on_one_clause_are_paired_separately(client):
    """Pairing is by obligation, never by clause reference.

    Run 19 extracted two duties from WCAG 1.1.1 and the real diff of runs 40
    and 54 shows both. Matching on the reference would collapse them into one
    row and report whichever won as the clause's verdict.
    """
    first, second = await seed([("1.1.1", "Duty A"), ("1.1.1", "Duty B")])
    before = await audit_run()
    after = await audit_run(revision="def456")
    await finding(before, first, "violated")
    await finding(before, second, "not_applicable")
    await finding(after, first, "violated")
    await finding(after, second, "violated")

    body = await diff_of(client, before, after)

    assert [row["clause_ref"] for row in body["rows"]] == ["1.1.1", "1.1.1"]
    assert {row["moved"] for row in body["rows"]} == {"same", "worse"}
    # Movement first: what an operator opened the page for.
    assert body["rows"][0]["moved"] == "worse"
    assert body["rows"][0]["statement"] == "Duty B"


async def test_an_obligation_only_one_run_audited_is_counted_as_dropped(client):
    """Usually the `limit` on one of the runs. Reporting it keeps the diff
    from overstating the coverage of the newer run."""
    first, second = await seed([("1.1.1", "Duty A"), ("3.1.1", "Duty B")])
    before = await audit_run()
    after = await audit_run(revision="def456", obligations=1, findings=1)
    await finding(before, first, "violated")
    await finding(before, second, "satisfied")
    await finding(after, first, "violated")

    body = await diff_of(client, before, after)

    assert body["summary"]["dropped"] == 1
    assert body["summary"]["same"] == 1
    dropped = next(r for r in body["rows"] if r["moved"] == "dropped")
    assert dropped["after"] is None
    assert dropped["before"]["verdict"] == "satisfied"
    # The run's own scope is what explains it, so it travels with the header.
    assert body["after"]["obligations"] == 1


# ── what the diff refuses to answer ──────────────────────────────────────────


async def test_two_extractions_cannot_be_diffed(client):
    """Obligations are model output and two ingests do not agree. Pairing
    across them would compare two different duties and report the difference
    as a change in the code."""
    before = await audit_run(source_run=1)
    after = await audit_run(source_run=2)

    response = await client.get(f"/api/findings/diff?before={before}&after={after}")

    assert response.status_code == 409
    assert "different obligations" in response.json()["detail"]


async def test_an_ingest_run_has_no_findings_to_compare(client):
    before = await audit_run()
    row = await db.fetchrow(
        "INSERT INTO run (workflow, status) VALUES ('ingest_wcag','succeeded') RETURNING id"
    )

    response = await client.get(
        f"/api/findings/diff?before={before}&after={row['id']}"
    )

    assert response.status_code == 400
    assert "ingest_wcag" in response.json()["detail"]


async def test_a_run_that_recorded_no_result_cannot_be_attributed(client):
    """Without a result there is no revision and no configuration, so every
    movement would be unattributable — and the diff would silently call it
    instability."""
    before = await audit_run()
    row = await db.fetchrow(
        "INSERT INTO run (workflow, status) VALUES ('audit_repo','failed') RETURNING id"
    )

    response = await client.get(
        f"/api/findings/diff?before={before}&after={row['id']}"
    )

    assert response.status_code == 409
    assert "no result" in response.json()["detail"]


async def test_a_missing_run_names_which_side_was_missing(client):
    before = await audit_run()
    response = await client.get(f"/api/findings/diff?before={before}&after=999999")
    assert response.status_code == 404
    assert "after run 999999" in response.json()["detail"]


# ── the human ruling that stands over a row ──────────────────────────────────


async def test_a_ruling_carries_into_the_later_run(client):
    """A decision points at a finding id and a re-run makes a new finding, so
    a waiver used to expire on the next audit. It now follows the subject —
    this repository, this duty — and the row says where the signature is."""
    duty, = await seed([("1.1.1", "Duty A")])
    before = await audit_run()
    after = await audit_run(revision="def456")
    waived = await finding(before, duty, "violated")
    await finding(after, duty, "violated", revision="def456")
    await decide(waived)

    body = await diff_of(client, before, after)
    row, = body["rows"]

    assert row["moved"] == "same"
    assert row["decision"]["verdict"] == "waived"
    assert row["decision"]["decided_by"] == "matteo"
    # Qualified against the LATER finding: that is the one being read now.
    assert row["decision"]["carried"] is True
    assert row["decision"]["finding_id"] == waived
    assert row["decision"]["run_id"] == before
    assert row["decision"]["same_revision"] is False


# ── two captures of the same URL ─────────────────────────────────────────────


def test_two_dom_captures_are_never_the_same_state():
    """A DOM run has no commit, so both sides carry `revision: None`.

    Comparing that alone answers "unchanged" for every pair of DOM runs — and
    since `nothing` is reported as INSTABILITY, a deployment that changed
    under the tool would be reported as the tool being unstable. Nobody can
    prove a server returned the same bytes twice, so the capture time is part
    of the state.
    """
    before = {"repo": "http://localhost", "revision": None,
              "captured_at": "2026-11-30T16:00:00Z", "configuration": "cfg1"}
    after = {"repo": "http://localhost", "revision": None,
             "captured_at": "2026-11-30T17:00:00Z", "configuration": "cfg1"}

    verdict = diff.attribution(before, after)
    assert verdict["same_revision"] is False
    assert verdict["attributable_to"] == "code"


def test_one_capture_compared_with_itself_is_still_nothing():
    """The instability check must survive the change above: same URL, same
    moment, same configuration, a different answer, is still drift-free."""
    side = {"repo": "http://localhost", "revision": None,
            "captured_at": "2026-11-30T16:00:00Z", "configuration": "cfg1"}
    assert diff.attribution(dict(side), dict(side))["attributable_to"] == "nothing"


def test_a_source_run_is_unaffected_by_the_capture_time():
    """Both sides null, so the commit still decides it on its own."""
    before = {"repo": "/r", "revision": "abc", "configuration": "cfg1"}
    after = {"repo": "/r", "revision": "abc", "configuration": "cfg1"}
    assert diff.attribution(before, after)["attributable_to"] == "nothing"
    after["revision"] = "def"
    assert diff.attribution(before, after)["attributable_to"] == "code"


# ── what a widened route list means ──────────────────────────────────────────
#
# Deep links made this question real. While the DOM tier had one state to
# look at, every capture was `["/"]` and the route list could not move.


def test_two_captures_of_different_pages_are_attributed_to_coverage():
    """More pages is neither a deployment that changed nor a tool that did.

    Without this, the widened run reads as `code` — two captures never share
    a capture time — which says the deployment moved when only the auditor's
    reach did. It is the same mistake `configuration` was added to prevent,
    one axis over.
    """
    before = {"repo": "http://localhost:5199", "revision": None,
              "captured_at": "2026-11-30T16:00:00Z", "configuration": "cfg1",
              "routes": ["/"]}
    after = before | {"captured_at": "2026-11-30T18:00:00Z",
                      "routes": ["/", "/?run=19&audit=1"]}

    verdict = diff.attribution(before, after)
    assert verdict["same_routes"] is False
    assert verdict["attributable_to"] == "coverage"
    assert "only one of them looked at" in verdict["caveat"]


def test_the_same_routes_in_another_order_are_the_same_coverage():
    """The list says what was captured, not an order anything is read in."""
    before = {"repo": "http://localhost", "revision": None,
              "captured_at": "2026-11-30T16:00:00Z", "configuration": "cfg1",
              "routes": ["/", "/?audit=1"]}
    after = before | {"captured_at": "2026-11-30T18:00:00Z",
                      "routes": ["/?audit=1", "/"]}
    assert diff.attribution(before, after)["same_routes"] is True
    # Still `code`: the capture time moved, which is all a DOM diff can say.
    assert diff.attribution(before, after)["attributable_to"] == "code"


def test_coverage_is_reported_ahead_of_a_configuration_change():
    """Both moved, so nothing is attributable — and the one worth naming
    first is the one that changes what the judge was shown at all."""
    before = {"repo": "http://localhost", "revision": None,
              "captured_at": "2026-11-30T16:00:00Z", "configuration": "cfg1",
              "routes": ["/"]}
    after = before | {"configuration": "cfg2", "routes": ["/", "/x"]}
    verdict = diff.attribution(before, after)
    assert verdict["attributable_to"] == "coverage"
    # The detail is not lost, it is just not the headline.
    assert verdict["same_configuration"] is False


def test_a_source_run_has_no_routes_to_differ_over():
    """Both sides null at the source tier, so the question does not arise."""
    before = {"repo": "/r", "revision": "abc", "configuration": "cfg1",
              "routes": None}
    assert diff.attribution(before, dict(before))["same_routes"] is True
    assert diff.attribution(before, dict(before))["attributable_to"] == "nothing"
