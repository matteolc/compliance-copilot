"""Layer 2 — the SSE event contract (docs/spec/06-api.md).

Replay-then-stream is what makes a page refresh harmless. None of this needs a
model; it is a pure protocol property.
"""

import asyncio
import json

import httpx

from .conftest import TEST_TOKEN
import pytest

from app import db
from app.runs.tracker import RunTracker, broker


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


async def collect(client, run_id: int, *, timeout: float = 5.0) -> list[dict]:
    """Read the stream to completion. Fails fast rather than hanging CI."""

    async def _read() -> list[dict]:
        events: list[dict] = []
        async with client.stream("GET", f"/api/runs/{run_id}/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
        return events

    return await asyncio.wait_for(_read(), timeout)


async def finished_run(workflow="test") -> RunTracker:
    tracker = await RunTracker.create(workflow, {})
    async with tracker.step("fetch", "deterministic") as step:
        step.output = {"bytes": 10}
    async with tracker.step("extract 1.1.1", "llm", model="stub", effort="low") as step:
        step.usage = {"input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 99}
        step.cost_usd = 0.002
    await tracker.finish({"obligations": 1})
    return tracker


# ── replay ───────────────────────────────────────────────────────────────────


async def test_late_subscriber_receives_the_whole_run(client):
    """Connect AFTER the run finished and still get everything. This is the
    property that makes a browser refresh harmless."""
    tracker = await finished_run()

    events = await collect(client, tracker.run_id)
    kinds = [e["type"] for e in events]

    assert kinds.count("step.replay") == 2
    assert "replay.done" in kinds
    assert kinds[-1] == "run.finished"
    assert kinds.index("replay.done") > max(
        i for i, k in enumerate(kinds) if k == "step.replay"
    )


async def test_stream_closes_on_a_finished_run(client):
    """Regression: a run that finished before the client connected publishes
    no further events, so waiting for one idled on keepalives forever."""
    tracker = await finished_run()
    events = await collect(client, tracker.run_id, timeout=3.0)
    assert events[-1]["type"] == "run.finished"
    assert events[-1]["status"] == "succeeded"
    assert events[-1]["result"] == {"obligations": 1}


async def test_replay_carries_the_fields_the_ui_renders(client):
    tracker = await finished_run()
    events = await collect(client, tracker.run_id)
    replays = [e for e in events if e["type"] == "step.replay"]

    llm_step = next(e for e in replays if e["name"] == "extract 1.1.1")
    assert llm_step["kind"] == "llm"
    assert llm_step["effort"] == "low"
    assert llm_step["model"] == "stub"
    assert llm_step["status"] == "ok"
    assert llm_step["usage"]["cache_read_input_tokens"] == 99
    assert llm_step["cost_usd"] == pytest.approx(0.002)


async def test_replayed_step_ids_are_unique(client):
    """The client upserts by step_id; duplicates in a replay would be a bug."""
    tracker = await finished_run()
    events = await collect(client, tracker.run_id)
    ids = [e["id"] for e in events if e["type"] == "step.replay"]
    assert len(ids) == len(set(ids))


async def test_failed_run_reports_its_error(client):
    tracker = await RunTracker.create("test", {})
    await tracker.fail("RuntimeError: exploded")

    events = await collect(client, tracker.run_id)
    assert events[-1]["type"] == "run.finished"
    assert events[-1]["status"] == "failed"
    assert "exploded" in events[-1]["error"]


# ── live streaming ───────────────────────────────────────────────────────────


async def test_live_events_reach_a_connected_subscriber(client):
    """Subscribe to a running run, then drive it, and see the events arrive."""
    tracker = await RunTracker.create("test", {})

    async def drive():
        await asyncio.sleep(0.05)  # let the subscriber attach
        async with tracker.step("extract 1.1.1", "llm", effort="low") as step:
            step.cost_usd = 0.003
        await tracker.finish({"ok": True})

    driver = asyncio.create_task(drive())
    events = await collect(client, tracker.run_id)
    await driver

    kinds = [e["type"] for e in events]
    assert "step.started" in kinds
    assert "step.finished" in kinds
    assert kinds[-1] == "run.finished"

    finished = next(e for e in events if e["type"] == "step.finished")
    assert finished["run_cost_usd"] == pytest.approx(0.003)


# ── broker behaviour ─────────────────────────────────────────────────────────


async def test_unsubscribe_removes_the_queue():
    queue = broker.subscribe(999)
    assert broker._subscribers.get(999)
    broker.unsubscribe(999, queue)
    assert 999 not in broker._subscribers


async def test_slow_subscriber_is_dropped_not_allowed_to_stall(caplog):
    """A subscriber that cannot keep up loses events rather than blocking the
    workflow. The database stays the source of truth, so the cost is a refresh."""
    queue = broker.subscribe(1234)
    try:
        for _ in range(queue.maxsize):
            queue.put_nowait({"type": "filler"})
        await broker.publish(1234, {"type": "step.started"})  # must not raise
        assert queue.qsize() == queue.maxsize
    finally:
        broker.unsubscribe(1234, queue)


async def test_publishing_to_nobody_is_harmless():
    await broker.publish(4242, {"type": "step.started"})
