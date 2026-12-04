-- 011 — who is running this run, and when did they last say so.
--
-- `run.status` has defaulted to 'running' since 001 and nothing has ever moved
-- it back except the process that set it. So a run whose process was killed,
-- redeployed or crashed stays 'running' for ever: the run table — which IS the
-- product's audit trail, not debug output — asserts that work is in progress
-- that stopped days ago. A compliance tool whose own record of what it did is
-- wrong is the one kind of bug it cannot afford.
--
-- Two columns, one index, and a reaper (`app/runs/liveness.py`).
--
-- WHY A HEARTBEAT RATHER THAN A PID CHECK. The process that owns a run may be
-- on another host, so this process cannot ask the operating system whether it
-- is alive. A timestamp the owner refreshes is the only liveness signal that
-- works across machines, and its failure mode is right: a GC pause or a slow
-- query makes a run look stale for a few seconds, and the reaper's threshold
-- is many heartbeats wide so that never turns into a false interruption.

ALTER TABLE run ADD COLUMN owner        TEXT;
ALTER TABLE run ADD COLUMN heartbeat_at TIMESTAMPTZ;

-- `owner` identifies a process INCARNATION, not a host or a pid: a restarted
-- server must not be mistaken for the one that died, or it would adopt the
-- orphans it is supposed to be reaping. `liveness.OWNER` is a fresh uuid per
-- start for exactly that reason.
COMMENT ON COLUMN run.owner IS
    'Process incarnation that is executing this run; null once it is over.';
COMMENT ON COLUMN run.heartbeat_at IS
    'Last time the owner said it was still working. Stale means interrupted.';

-- Only the rows a reaper has to scan. A run AWAITING INPUT is deliberately
-- excluded: it has no process by design, because it is parked waiting for a
-- person, and reaping it would turn the human-in-the-loop gate into a
-- guaranteed failure. That distinction is the whole point of the column —
-- "no process because it died" and "no process because it is your turn" look
-- identical without it.
CREATE INDEX run_live_idx ON run (heartbeat_at) WHERE status = 'running';
