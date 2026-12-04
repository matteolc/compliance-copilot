"""Whether a run is still being worked on, or only says it is.

`run.status` defaults to 'running' and nothing has ever moved it back except
the process that set it. Kill the server mid-audit and the row stays
'running' for ever — the trace, which principle 3 calls the product's audit
trail rather than debug output, asserts that work is under way that stopped
days ago. The diff, the run picker and the eval all read that table.

So a run says who is executing it and when they last said so, and a reaper
turns a stale claim into `interrupted`.

THE DISTINCTION THAT MATTERS. A run with no live owner is not necessarily a
dead run. `awaiting_input` — the status workflow B's interview parks in while
a person answers a question — has no process by design and must never be
reaped, or the human-in-the-loop gate becomes a guaranteed failure after a
minute of thinking. Only `running` is scanned. That is what makes
`awaiting_input` safe to build on: the state lives in Postgres, nothing is
holding a coroutine open, and the reaper knows the difference between "your
turn" and "it died".

WHAT THIS IS NOT. Interrupted is not resumed. The run is marked honestly and
stops; picking it up where it left off needs every workflow step to be
idempotent and checkpointed, which is a larger change and is not this one. An
audit that was half done is re-run, and now you can see that you need to.
"""

import asyncio
import logging
import os
import socket
import uuid
from typing import Any

from .. import db
from ..config import settings

log = logging.getLogger(__name__)

#: This process INCARNATION. Not a host and not a pid: a restarted server on
#: the same pid must not be mistaken for the one that died, or it would adopt
#: the orphans it exists to reap.
OWNER = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

INTERRUPTED = (
    "interrupted: the process executing this run stopped without finishing it. "
    "Nothing is working on it now. Re-run to get a complete answer."
)


async def beat() -> int:
    """Say this process is still working, for every run it owns."""
    rows = await db.fetch(
        """UPDATE run SET heartbeat_at = now()
            WHERE owner = $1 AND status = 'running'
        RETURNING id""",
        OWNER,
    )
    return len(rows)


async def reap(*, stale_after: int | None = None) -> list[int]:
    """Mark runs whose owner has gone quiet, and their open steps with them.

    A run with no owner at all is included: rows created before this migration
    carry null, and a null claim is no claim. It is bounded by the same
    staleness window so a run created a moment ago, between the INSERT and the
    first heartbeat, is never swept up.
    """
    window = stale_after if stale_after is not None else settings().run_stale_after
    runs = await db.fetch(
        """
        UPDATE run
           SET status = 'interrupted', error = $2, ended_at = now(),
               owner = NULL, heartbeat_at = NULL
         WHERE status = 'running'
           AND owner IS DISTINCT FROM $3
           AND COALESCE(heartbeat_at, started_at) < now() - ($1 || ' seconds')::interval
        RETURNING id
        """,
        str(window), INTERRUPTED, OWNER,
    )
    if not runs:
        return []

    ids = [row["id"] for row in runs]
    # A step left open is the same lie one level down, and the trace renders
    # it as still spinning.
    await db.execute(
        """UPDATE step SET status = 'error', error = $2, ended_at = now()
            WHERE run_id = ANY($1::bigint[]) AND status = 'running'""",
        ids, INTERRUPTED,
    )

    from .tracker import broker  # local: tracker imports this module's OWNER

    for run_id in ids:
        log.warning("run %s interrupted: owner went quiet", run_id)
        await broker.publish(
            run_id,
            {
                "type": "run.finished",
                "run_id": run_id,
                "status": "interrupted",
                "error": INTERRUPTED,
            },
        )
    return ids


async def keep_alive() -> None:
    """Heartbeat this process's runs and reap everyone else's, for ever.

    One loop for both because they share a cadence and because a process that
    cannot write its own heartbeat should not be reaping other people's runs —
    if the database is unreachable, this task simply stops doing both, which
    is the correct behaviour on a partition. Reaping on a schedule rather than
    only at startup matters once there is more than one worker: the survivor
    is the one that notices.
    """
    interval = settings().run_heartbeat_seconds
    while True:
        try:
            await beat()
            await reap()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Never let a transient database error kill the loop; the next
            # tick will try again, and a run is only interrupted after many.
            log.exception("liveness tick failed")
        await asyncio.sleep(interval)
