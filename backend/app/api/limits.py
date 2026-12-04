"""A ceiling on how often this process will spend money.

The second deployment blocker in 07: `POST /api/audit` bills an Anthropic key
once per obligation, and until now anything that could reach the port could
call it in a loop. A real audit of eight duties is about a dollar; a thousand
calls is not a rounding error.

IN-PROCESS, AND THEREFORE PARTIAL. The counter lives in this process and
resets when it restarts, exactly like `runs.tracker.broker` — so two workers
get two allowances and a crash loop gets a fresh one every time. That is the
same architectural limitation 02 already records, not a new one, and the
honest framing is that this stops a runaway client rather than a determined
one. A deployment with more than one worker needs the counter in Postgres or
Redis, which is the same change the broker needs.

It is deliberately counted per TOKEN rather than per IP. The token is what
authorises the spend, so it is what should carry the budget; an IP is a proxy
for a person and a bad one.
"""

import time

from fastapi import Header, HTTPException

from ..config import settings

# token -> timestamps of the runs it started, newest last.
_started: dict[str, list[float]] = {}

WINDOW_SECONDS = 3600


def spend_limit(authorization: str | None = Header(default=None)) -> None:
    """Refuse a run that would exceed the hourly ceiling for this token."""
    ceiling = settings().max_runs_per_hour
    if ceiling <= 0:
        return

    token = (authorization or "").partition(" ")[2] or "anonymous"
    now = time.monotonic()
    recent = [t for t in _started.get(token, []) if now - t < WINDOW_SECONDS]

    if len(recent) >= ceiling:
        oldest = min(recent)
        wait = int(WINDOW_SECONDS - (now - oldest)) + 1
        _started[token] = recent
        raise HTTPException(
            status_code=429,
            detail=f"{ceiling} runs started in the last hour, which is "
                   f"MAX_RUNS_PER_HOUR. Try again in {wait}s, or raise the "
                   f"ceiling deliberately — each run bills an API key.",
            headers={"Retry-After": str(wait)},
        )

    recent.append(now)
    _started[token] = recent


def forget_everything() -> None:
    """Reset the counter. For tests, which must not leak into each other."""
    _started.clear()
