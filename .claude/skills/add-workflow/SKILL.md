---
name: add-workflow
description: Add a new agentic workflow (applicability interview, repo evidence hunt, drift watch, archaeologist) to the compliance copilot — run/step tracking, SSE events, fan-out, human-in-the-loop gates, and the frontend contract. Use when implementing or changing anything in backend/app/workflows/.
---

# Adding a workflow

Specifications for the planned workflows B–E are in
[docs/spec/04-workflows.md](../../../docs/spec/04-workflows.md). **Read the spec
for the workflow you are building before writing code** — it is the contract,
and it records design decisions that are not obvious from the code.

## Anatomy

A workflow is an async function taking a `RunTracker` and returning a summary
dict. It does not know about HTTP, and the route does not know about its logic.

```python
async def my_workflow(tracker: RunTracker, *, limit: int | None = None) -> dict:
    async with tracker.step("fetch something", "deterministic") as step:
        data = await fetch()
        step.output = {"bytes": len(data)}          # shows in the trace UI

    await tracker.progress("processing 42 items")   # human-readable note

    result = await call_json(tracker, step_name="...", effort="low", ...)

    return {"items": 42, "cost_usd": round(tracker.cost_usd, 4)}
```

Register it in `backend/app/api/routes.py`:

```python
@router.post("/my-workflow")
async def start(body: StartBody, background: BackgroundTasks) -> dict:
    tracker = await RunTracker.create("my_workflow", body.model_dump())
    background.add_task(_run, tracker, body)
    return {"run_id": tracker.run_id, "status": "running"}

async def _run(tracker: RunTracker, body: StartBody) -> None:
    try:
        await tracker.finish(await my_workflow(tracker, ...))
    except Exception as exc:
        log.exception("run %s failed", tracker.run_id)
        await tracker.fail(f"{type(exc).__name__}: {exc}")
```

The run row is the error channel — a failed workflow is a 200 at start and a
`status: "failed"` run, never an HTTP error.

## Rules

### 1. Every unit of work is a step

An unrecorded step is invisible in the audit trail and in the UI. Wrap it:

```python
async with tracker.step(name, kind, model=..., effort=..., parent_id=...) as step:
```

`kind` ∈ `deterministic | llm | tool | gate`. The UI colours by kind, which is
how you see at a glance how much of a run was model calls.

`step_name` must identify the **subject**, not just the operation — `extract
1.1.1`, not `extract`. In a fan-out of 86 steps, a generic name is useless.

### 2. Deterministic first

Anything a parser, a regex, or a string comparison can do, it does. The model
starts where determinism ends. This is cheaper, faster, and cannot hallucinate.

### 3. All model calls go through `call_json()`

See the `claude-conventions` skill. Never build a raw SDK request in a workflow.

### 4. Failures are counted, not raised — when one unit fails among many

```python
results = await asyncio.gather(*(run_one(x) for x in items), return_exceptions=True)
for item, result in zip(items, results):
    if isinstance(result, BaseException):
        failures += 1
        log.warning("%s failed: %s", item, result)
        continue
```

One malformed clause must never cost an entire run. Report `*_failed` in the
summary so the failure is visible rather than silent.

**But put a floor under it.** If every unit failed, raise:

```python
if targets and failures == len(targets):
    raise RuntimeError(f"all {failures} items failed; first error: {first_error}")
```

Without this, a total outage — an expired API key, a provider incident — is
recorded as a successful run that happened to find nothing. In a compliance
tool, "0 obligations, succeeded" reads as a clean result. This was a real bug,
found on the first attempt at a live run.

### 5. Bound the fan-out

```python
semaphore = asyncio.Semaphore(settings().llm_concurrency)
async def run_one(x):
    async with semaphore:
        return await ...
```

### 6. Nest steps when you fan out

`step.parent_id` exists for this and is currently unused. Workflow C should
nest sub-agent steps under their planner so the trace renders as a tree.

### 7. Consult decision memory before emitting a verdict

Human decisions outrank everything the model produced. Before reporting a
violation, check for a waiver:

```sql
SELECT verdict, rationale FROM decision
 WHERE subject_type = 'finding' AND subject_id = $1
 ORDER BY decided_at DESC LIMIT 1
```

Precedence order in [docs/spec/03-data-model.md](../../../docs/spec/03-data-model.md).

## Human-in-the-loop gates

**Not yet implemented** — `awaiting_input` exists as a `run.status` with no code
behind it. Workflow B needs it first. The intended shape:

1. Workflow sets `run.status = 'awaiting_input'`, records the question in a
   `gate` step, publishes an event.
2. Workflow suspends. **It cannot simply block** — `BackgroundTasks` ties the
   run to the process, so a long wait must survive a restart. Expect to need a
   durable queue (arq, Dramatiq) before this works properly.
3. A `POST /api/runs/{id}/answer` records the answer and resumes.

Design the resume path before writing the gate, not after.

## New tables

Workflow C needs `finding` and `evidence`; workflow B needs `assessment`. Add a
numbered migration (`003_findings.sql`) — never edit a migration already
there. `tests/conftest.py` applies every `migrations/*.sql` in order, so a new
file needs no wiring.

Follow the schema conventions: supersede rather than delete, append-only where a
human decided something, `content_hash` where drift detection will need it.

## Frontend contract

The trace UI needs nothing new for a standard workflow — it renders any
`step.started` / `step.finished` stream generically.

If you add an event type, update:
- `RunEvent` in `frontend/src/api.ts`
- the switch in `frontend/src/components/RunTrace.tsx`
- the event table in [docs/spec/06-api.md](../../../docs/spec/06-api.md)

Events must be **idempotent** — any event may arrive twice (replay plus live)
and is upserted by `step_id`.

## Verify

```bash
cd backend && ./.venv/bin/pytest
```

```bash
cd frontend && npx tsc -b --noEmit && npm run build
```

Then run the workflow with the smallest possible `limit` and **read the output**.
Confirm in the trace that cache reads are non-zero and that effort per step is
what you intended.

### Test the logic around the model, not the model

Strategy: [docs/spec/08-testing.md](../../../docs/spec/08-testing.md).

Critic routing, failure isolation, step recording, cost accumulation and the
concurrency bound are all **deterministic** — patch `ingest.call_json` with a
scripted stub and assert on them exactly. A workflow whose only test is "it runs
against the real API" is untested.

The stub must record a step via `tracker.step()` just as `call_json` does, or
every trace assertion is vacuous. Never assert on model prose.

## Checklist

- [ ] Spec in `docs/spec/04-workflows.md` read, and updated if the design changed
- [ ] Every unit of work wrapped in `tracker.step()` with a subject-specific name
- [ ] Deterministic work done deterministically
- [ ] Model calls via `call_json()` with explicit effort
- [ ] Fan-out bounded and failures counted, not raised
- [ ] Steps nested under their parent where work fans out
- [ ] Decision memory consulted before any verdict
- [ ] New tables in a new numbered migration
- [ ] Layer 2 tests added against `ScriptedModel`; `pytest` and `npm test` pass
- [ ] Run with a small limit and the output actually read
