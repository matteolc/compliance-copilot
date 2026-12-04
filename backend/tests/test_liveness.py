"""A run that says it is running, and whether anyone is actually running it.

`run.status` defaulted to 'running' and only the process that set it ever
moved it. Kill the server mid-audit and the row claimed work was in progress
for ever — in the table principle 3 calls the product's audit trail.
"""

from app import db
from app.runs import liveness, tracker


async def a_run(*, status="running", owner="someone-else", age_seconds=0) -> int:
    """A run row with a claim of a chosen age."""
    row = await db.fetchrow(
        """INSERT INTO run (workflow, status, owner, heartbeat_at, started_at)
           VALUES ('audit_repo', $1, $2,
                   now() - ($3 || ' seconds')::interval,
                   now() - ($3 || ' seconds')::interval)
           RETURNING id""",
        status, owner, str(age_seconds),
    )
    return row["id"]


async def status_of(run_id: int) -> str:
    row = await db.fetchrow("SELECT status FROM run WHERE id = $1", run_id)
    return row["status"]


async def test_a_run_claims_an_owner_when_it_is_created():
    handle = await tracker.RunTracker.create("audit_repo", {})
    row = await db.fetchrow(
        "SELECT owner, heartbeat_at FROM run WHERE id = $1", handle.run_id
    )
    assert row["owner"] == liveness.OWNER
    assert row["heartbeat_at"] is not None


async def test_finishing_releases_the_claim():
    """A finished run with a live owner is swept by nothing, and is still a
    false statement about who is working on what."""
    handle = await tracker.RunTracker.create("audit_repo", {})
    await handle.finish({"ok": True})

    row = await db.fetchrow(
        "SELECT status, owner, heartbeat_at FROM run WHERE id = $1", handle.run_id
    )
    assert row["status"] == "succeeded"
    assert row["owner"] is None and row["heartbeat_at"] is None


async def test_failing_releases_the_claim_too():
    handle = await tracker.RunTracker.create("audit_repo", {})
    await handle.fail("boom")
    row = await db.fetchrow("SELECT owner FROM run WHERE id = $1", handle.run_id)
    assert row["owner"] is None


async def test_a_stale_run_becomes_interrupted_not_failed():
    """`failed` means the workflow raised. This did not: the machine went
    away. Conflating them would put a tool outage in the same bucket as a
    real error, and this project keeps those apart everywhere else."""
    run_id = await a_run(age_seconds=600)

    assert run_id in await liveness.reap(stale_after=90)

    row = await db.fetchrow("SELECT status, error, ended_at FROM run WHERE id=$1", run_id)
    assert row["status"] == "interrupted"
    assert "stopped without finishing" in row["error"]
    assert row["ended_at"] is not None


async def test_a_run_awaiting_input_is_never_reaped():
    """The one that makes workflow B buildable.

    An interview parks here while a person answers a question — it has no
    process BY DESIGN. Reaping it would turn the human-in-the-loop gate into
    a guaranteed failure after a minute of thinking, which is why only
    'running' is scanned.
    """
    parked = await a_run(status="awaiting_input", age_seconds=86_400)

    await liveness.reap(stale_after=90)

    assert await status_of(parked) == "awaiting_input"


async def test_a_run_that_has_just_started_is_left_alone():
    """Between the INSERT and the first heartbeat a run is briefly young and
    unrefreshed, which must not look like death."""
    fresh = await a_run(age_seconds=0)
    await liveness.reap(stale_after=90)
    assert await status_of(fresh) == "running"


async def test_a_process_does_not_reap_its_own_runs():
    """If our own heartbeat loop is wedged we are still alive, and killing
    our own work on that evidence would be the worst possible reading."""
    mine = await a_run(owner=liveness.OWNER, age_seconds=600)
    await liveness.reap(stale_after=90)
    assert await status_of(mine) == "running"


async def test_reaping_closes_the_steps_left_open():
    """A step left 'running' is the same lie one level down, and the trace
    renders it as still spinning."""
    run_id = await a_run(age_seconds=600)
    step = await db.fetchrow(
        """INSERT INTO step (run_id, seq, name, kind) VALUES ($1, 1, 'plan', 'llm')
           RETURNING id""",
        run_id,
    )

    await liveness.reap(stale_after=90)

    row = await db.fetchrow("SELECT status, error FROM step WHERE id=$1", step["id"])
    assert row["status"] == "error"
    assert "stopped without finishing" in row["error"]


async def test_a_heartbeat_only_refreshes_this_process_and_only_live_runs():
    mine = await a_run(owner=liveness.OWNER, age_seconds=600)
    theirs = await a_run(owner="someone-else", age_seconds=600)
    done = await a_run(owner=liveness.OWNER, status="succeeded", age_seconds=600)

    async def beats() -> dict[int, object]:
        return {r["id"]: r["heartbeat_at"] for r in await db.fetch(
            "SELECT id, heartbeat_at FROM run WHERE id = ANY($1::bigint[])",
            [mine, theirs, done],
        )}

    before = await beats()
    assert await liveness.beat() == 1
    after = await beats()

    assert after[mine] > before[mine], "ours, and running"
    assert after[theirs] == before[theirs], "another process's run is not ours to keep alive"
    assert after[done] == before[done], "a finished run is not kept alive"


async def test_an_unclaimed_run_is_reaped_on_age_not_on_its_null():
    """Rows written before this migration carry no owner, and a null claim is
    no claim — but it is still bounded by the same window, so a run created a
    moment ago by an older build is not swept up."""
    old = await db.fetchrow(
        """INSERT INTO run (workflow, status, started_at)
           VALUES ('audit_repo','running', now() - interval '600 seconds')
           RETURNING id"""
    )
    young = await db.fetchrow(
        """INSERT INTO run (workflow, status) VALUES ('audit_repo','running')
           RETURNING id"""
    )

    reaped = await liveness.reap(stale_after=90)

    assert old["id"] in reaped
    assert young["id"] not in reaped
