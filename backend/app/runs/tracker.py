"""Runs are first-class objects, not request/response.

Every workflow writes a Run -> Step tree to Postgres as it goes, and publishes
the same events to any SSE subscriber. Two reasons this is our schema rather
than a framework's checkpointer:

  1. It must survive a page refresh and be resumable by run id.
  2. In a compliance tool the trace IS the deliverable. An auditor needs
     queryable rows — which model, which effort, which evidence, what it cost —
     not an opaque serialized graph state.
"""

import asyncio
import itertools
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from .. import db
from . import liveness

log = logging.getLogger(__name__)


class EventBroker:
    """Fan-out of run events to live SSE subscribers. In-process, still.

    For multi-worker deployments swap this for Postgres LISTEN/NOTIFY — the
    event shape stays identical, which is why the API layer never touches
    this class directly.

    `liveness` does NOT depend on this being fixed. A watcher attached to the
    process that owns a run sees its events live; a watcher anywhere else
    falls back to what the SSE endpoint already does for a page refresh,
    which is replay from the step table. The durability of the RECORD does
    not go through here — every event this publishes has already been written
    to Postgres by the time it is published — so a subscriber that misses one
    loses liveness, never history.
    """

    def __init__(self) -> None:
        self._subscribers: dict[int, set[asyncio.Queue]] = {}

    def subscribe(self, run_id: int) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=512)
        self._subscribers.setdefault(run_id, set()).add(queue)
        return queue

    def unsubscribe(self, run_id: int, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(run_id)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(run_id, None)

    async def publish(self, run_id: int, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(run_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                log.warning("dropping event for run %s: subscriber too slow", run_id)


broker = EventBroker()


@dataclass
class StepHandle:
    id: int
    seq: int
    output: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    cost_usd: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


class RunTracker:
    def __init__(self, run_id: int, workflow: str) -> None:
        self.run_id = run_id
        self.workflow = workflow
        self.cost_usd = 0.0
        self._seq = itertools.count(1)
        self._lock = asyncio.Lock()

    @classmethod
    async def create(cls, workflow: str, run_input: dict[str, Any]) -> "RunTracker":
        # Claimed by this process incarnation at birth. A run that is never
        # claimed, or whose claim goes unrefreshed, is what `liveness.reap`
        # turns into `interrupted` instead of leaving 'running' for ever.
        row = await db.fetchrow(
            """INSERT INTO run (workflow, input, owner, heartbeat_at)
               VALUES ($1, $2, $3, now()) RETURNING id""",
            workflow,
            run_input,
            liveness.OWNER,
        )
        tracker = cls(row["id"], workflow)
        await broker.publish(
            tracker.run_id,
            {"type": "run.started", "run_id": tracker.run_id, "workflow": workflow},
        )
        return tracker

    @classmethod
    async def resume(cls, run_id: int) -> "RunTracker":
        """Pick a run back up for another turn, continuing its step numbers.

        Workflow B is the first workflow that is not one long coroutine: an
        interview runs a turn, parks at `awaiting_input` while a person
        thinks, and continues in a later request — possibly in a different
        process. Constructing a fresh `RunTracker` would restart `seq` at 1
        and interleave the new turn's steps with the first turn's in the
        trace, which is the one view this product sells.

        `cost_usd` is carried forward for the same reason: a run's cost is
        the whole run's, and an interview that reported only its last turn
        would understate what it spent.
        """
        row = await db.fetchrow(
            """SELECT r.workflow, r.cost_usd::float8 AS cost_usd,
                      COALESCE(MAX(s.seq), 0) AS last_seq
                 FROM run r LEFT JOIN step s ON s.run_id = r.id
                WHERE r.id = $1
                GROUP BY r.workflow, r.cost_usd""",
            run_id,
        )
        if row is None:
            raise ValueError(f"run {run_id} does not exist")

        tracker = cls(run_id, row["workflow"])
        tracker._seq = itertools.count(row["last_seq"] + 1)
        tracker.cost_usd = row["cost_usd"] or 0.0
        # Re-claimed by whoever is executing it now. The previous owner may
        # have been another process, or this one before a restart.
        await db.execute(
            """UPDATE run SET status='running', owner=$2, heartbeat_at=now()
                WHERE id=$1""",
            run_id, liveness.OWNER,
        )
        return tracker

    async def park(self, waiting_for: dict[str, Any]) -> None:
        """Stop working and wait for a person, without dying.

        `awaiting_input` is the one status `runs/liveness.py` never reaps,
        because a run parked here has no owner BY DESIGN. The claim is
        released on the way in so that nothing is pretending to work on it.
        """
        await db.execute(
            """UPDATE run SET status='awaiting_input', owner=NULL,
                   heartbeat_at=NULL, result=$2
                 WHERE id=$1""",
            self.run_id, waiting_for,
        )
        await broker.publish(
            self.run_id,
            {
                "type": "run.awaiting_input",
                "run_id": self.run_id,
                **waiting_for,
            },
        )

    @asynccontextmanager
    async def step(
        self,
        name: str,
        kind: str,
        *,
        model: str | None = None,
        effort: str | None = None,
        step_input: dict[str, Any] | None = None,
        parent_id: int | None = None,
    ) -> AsyncIterator[StepHandle]:
        seq = next(self._seq)
        row = await db.fetchrow(
            """
            INSERT INTO step (run_id, parent_id, seq, name, kind, model, effort, input)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
            """,
            self.run_id,
            parent_id,
            seq,
            name,
            kind,
            model,
            effort,
            step_input or {},
        )
        handle = StepHandle(id=row["id"], seq=seq)
        await broker.publish(
            self.run_id,
            {
                "type": "step.started",
                "run_id": self.run_id,
                "step_id": handle.id,
                "parent_id": parent_id,
                "seq": seq,
                "name": name,
                "kind": kind,
                "model": model,
                "effort": effort,
            },
        )

        try:
            yield handle
        except Exception as exc:
            await db.execute(
                "UPDATE step SET status='error', error=$2, ended_at=now() WHERE id=$1",
                handle.id,
                f"{type(exc).__name__}: {exc}",
            )
            await broker.publish(
                self.run_id,
                {
                    "type": "step.finished",
                    "run_id": self.run_id,
                    "step_id": handle.id,
                    "status": "error",
                    "error": str(exc),
                },
            )
            raise

        await db.execute(
            """
            UPDATE step
               SET status='ok', output=$2, usage=$3, cost_usd=$4, ended_at=now()
             WHERE id=$1
            """,
            handle.id,
            handle.output or {},
            handle.usage or {},
            handle.cost_usd,
        )
        if handle.cost_usd:
            async with self._lock:
                self.cost_usd += handle.cost_usd
                await db.execute(
                    "UPDATE run SET cost_usd = cost_usd + $2 WHERE id = $1",
                    self.run_id,
                    handle.cost_usd,
                )
        await broker.publish(
            self.run_id,
            {
                "type": "step.finished",
                "run_id": self.run_id,
                "step_id": handle.id,
                "status": "ok",
                "output": handle.output,
                "usage": handle.usage,
                "cost_usd": handle.cost_usd,
                "run_cost_usd": round(self.cost_usd, 6),
            },
        )

    async def progress(self, message: str, **extra: Any) -> None:
        await broker.publish(
            self.run_id,
            {"type": "run.progress", "run_id": self.run_id, "message": message, **extra},
        )

    async def finish(self, result: dict[str, Any]) -> None:
        # The claim is released with the status. A finished run with a live
        # owner would be swept by nothing, but it would still be a false
        # statement about who is working on what.
        await db.execute(
            """UPDATE run SET status='succeeded', result=$2, ended_at=now(),
                   owner=NULL, heartbeat_at=NULL
                 WHERE id=$1""",
            self.run_id,
            result,
        )
        await broker.publish(
            self.run_id,
            {
                "type": "run.finished",
                "run_id": self.run_id,
                "status": "succeeded",
                "result": result,
                "cost_usd": round(self.cost_usd, 6),
            },
        )

    async def fail(self, error: str) -> None:
        await db.execute(
            """UPDATE run SET status='failed', error=$2, ended_at=now(),
                   owner=NULL, heartbeat_at=NULL
                 WHERE id=$1""",
            self.run_id,
            error,
        )
        await broker.publish(
            self.run_id,
            {
                "type": "run.finished",
                "run_id": self.run_id,
                "status": "failed",
                "error": error,
                "cost_usd": round(self.cost_usd, 6),
            },
        )
