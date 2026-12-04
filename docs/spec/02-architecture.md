# 02 — Architecture

## Shape

```
┌─────────────────────────────┐
│  React / Vite  (TypeScript) │
│   • run trace (SSE)         │
│   • obligation graph view   │
└──────────────┬──────────────┘
               │ HTTP + text/event-stream
┌──────────────┴──────────────┐
│  FastAPI                    │
│   api/routes.py             │
│   runs/tracker.py  ─────────┼──► EventBroker (in-process fan-out)
│   workflows/*.py            │
│   llm/client.py ────────────┼──► Claude  (the ONLY external service)
│   corpus/*.py  repo/*.py    │
│   embeddings.py  ───────────┼──► local sentence-transformers
└──────────────┬──────────────┘
               │ asyncpg
┌──────────────┴──────────────┐
│  Postgres 17 + pgvector     │
│   corpus · graph · runs ·   │
│   decisions                 │
└─────────────────────────────┘
```

One external dependency (Claude) and one datastore. Deliberately. See
[ADR 0005](../decisions/0005-own-orchestration-and-persistence.md) and
[ADR 0006](../decisions/0006-local-embeddings.md).

## Run lifecycle

Runs are **first-class objects, not request/response**. A workflow may run for
minutes, must survive a page refresh, and leaves an audit trail that is itself
part of the product.

```
POST /api/ingest/wcag
  └─ RunTracker.create()        INSERT run        → run_id returned immediately
     └─ BackgroundTasks         workflow executes out of band
        └─ tracker.step(...)    INSERT step       → publish step.started
           │                                        (async ctx manager)
           └─ on exit           UPDATE step       → publish step.finished
        └─ tracker.finish()     UPDATE run        → publish run.finished

GET /api/runs/{id}/events
  └─ replay persisted steps  (step.replay × N, then replay.done)
  └─ then stream live events from EventBroker
```

**Replay-then-stream** is what makes a refresh harmless: a client that connects
late still receives the whole run, never just the tail. Any client-side state
can be rebuilt from the stream alone.

### Step tree

`step.parent_id` is nullable and self-referencing, so a workflow that fans out
records a tree, not a list. Workflow A is currently flat; Workflow C will nest
sub-agent steps under their planner.

## Concurrency and backpressure

- Clause extraction fans out under `asyncio.Semaphore(LLM_CONCURRENCY)`.
- `asyncio.gather(..., return_exceptions=True)` — one failing clause must not
  abort the run. Failures are counted into the summary, not raised.
- `EventBroker` queues are bounded (512). A subscriber too slow to keep up has
  events dropped with a warning rather than stalling the workflow. The database
  remains the source of truth, so a dropped event costs a refresh, not data.

## Component responsibilities

| Module | Owns | Must not |
|---|---|---|
| `corpus/*.py` | Fetching and **deterministically** parsing an instrument into clauses | Call a model |
| `repo/*.py` | **Deterministically** reading a repository: files, vocabulary, regex search, symbol resolution, grounding | Call a model; run a shell |
| `llm/extraction.py` | Prompts and JSON schemas | Touch the database or make calls |
| `llm/client.py` | One recorded model call: request shape, cost, validation | Contain workflow logic |
| `runs/tracker.py` | Run/step persistence and event publication | Know about any specific workflow |
| `workflows/*.py` | Orchestration: what runs, in what order, at what effort | Build raw API requests |
| `api/routes.py` | HTTP surface, SQL for reads | Contain business logic |

This separation is what keeps workflows readable: `ingest.py` reads as a
pipeline description because every other concern lives elsewhere.

## Directory map

```
backend/
  app/
    main.py              FastAPI app, lifespan, CORS
    config.py            pydantic-settings
    db.py                asyncpg pool, jsonb codec, vector helper
    embeddings.py        local encoder, lazy-loaded
    corpus/wcag.py       WCAG 2.2 fetch + parse (deterministic)
    repo/scan.py         reading a repository (deterministic)
    repo/render.py       reading a rendered page (deterministic;
                         Playwright lazy-imported, stubbed in tests)
    llm/client.py        recorded Claude call
    llm/extraction.py    prompts + schemas for workflow A
    llm/audit.py         prompts + schemas for workflow C
    runs/tracker.py      Run/Step + EventBroker
    workflows/ingest.py  workflow A
    workflows/audit.py   workflow C
    api/routes.py        HTTP + SSE
  migrations/            001_init.sql, 002_trigger_logic.sql,
                         003_obligation_quote.sql, 004_split_checkability.sql,
                         005_trigger_detectable.sql, 006_decidable_with.sql,
                         007_undecidable_because.sql, 008_finding.sql,
                         009_finding_subject.sql, 010_finding_captured_at.sql
  evals/                 gold set, graders, harness — see its README
  tests/                 pytest suite — layers 1 and 2, no API key needed
frontend/
  src/api.ts             typed client + EventSource subscription
  src/App.tsx            shell, stats, ingest controls
  src/urlState.ts        the view, in the query string — see below
  src/vocabulary.ts      what the UI says, and what it means underneath
  src/guideState.ts      which step of the guided flow you are on
  src/components/Guide.tsx           the guided flow — see below
  src/components/RunTrace.tsx        live trace ("glass box")
  src/components/ObligationList.tsx  obligation graph view
docs/                    this specification
.claude/skills/          project-scoped skills
```

## Deployment notes

**Status: open.** Nothing here is deployed yet. Two constraints already known:

- `EventBroker` is in-process. Multiple API workers would each see only their own
  runs' events. Swap for Postgres `LISTEN`/`NOTIFY` before running more than one
  worker — the event shape is designed to survive that change, which is why
  `api/routes.py` never touches the broker's internals.
- `BackgroundTasks` ties a run's lifetime to the process that started it. A
  restart mid-run leaves a row stuck in `running`. A durable queue (arq,
  Dramatiq) and a reaper for stale runs are needed before this is more than a
  development tool.


## The glass box

![The run trace: every step, its effort, its tokens, its cost](../images/run-trace.png)

Most RAG applications hide retrieval and model calls behind a chat bubble.
Showing the trace is both the most engaging screen in the product and the
only practical way to debug an agent — which step was slow, which effort
level ran, whether the prompt cache is hitting. In a compliance tool it is
also the deliverable: an auditor needs queryable rows, not an opaque graph
state.

## Two front doors

The dense view puts three peer actions and a run picker on one screen and
assumes you know which to touch first. That is right once you know the
product and wrong the first time: a reader could not tell what needed doing,
where results would appear, or what was happening.

So `Guide.tsx` renders the same three actions numbered, each saying in plain
words what it produced — "125 requirements read out of WCAG 2.2", "106 of 125
apply to your product". It is not a wizard: every step stays reachable, and
narrowing is explicitly optional because skipping it checks everything, which
is the safe default rather than an error. `guideState.ts` decides what to do
next and is pure, because "what should I do next?" is the question the guided
view exists to answer and getting it wrong makes it worse than nothing.

Which view you get follows the same rule as everything else in `urlState.ts`:
**an explicit choice is addressable, a remembered preference is not**.
`?view=expert` and `?view=guided` are links you can send; the absence of the
parameter means the reader's own stored preference decides; and the default
for someone with neither is guided.

`vocabulary.ts` holds the words. Every label in it was a domain term first —
obligation, clause, ingest, decidable, verdict — and those terms are precise
and are what the schema, the API and these documents are built on. The rule
is not that they are wrong. It is that **the first reading should not require
them and the second reading should still be able to find them**, so the UI
says "requirement" and keeps "obligation" one hover away.

## Technology choices

| Choice | Why |
|---|---|
| asyncpg + raw SQL, no ORM | Retrieval and graph queries are the product; an ORM hides the dials |
| pgvector in the same Postgres | One datastore; the corpus is ~90 clauses, not 90 million |
| SSE, not WebSocket | Traffic is one-directional; SSE reconnects for free and proxies cleanly |
| `BackgroundTasks`, not Celery | Honest about the current stage; see deployment notes |
| Vite + React, no state library | Run state arrives as an event stream and reduces into `useState` |
| The query string, not a router | The states are orthogonal filters and disclosures on one page, not a hierarchy. `readView`/`writeView` are pure and tested; the hook around them is four lines |

### Why the view is addressable

Ordinarily this would be a convenience: a reader who filtered down to the
three AA duties nobody can decide can send that page to somebody.

Here it is also a condition for the product auditing itself. The DOM tier
renders a **URL**, so it reaches exactly as many states as the audited app
gives addresses to — and until `urlState.ts` this app gave it one, whatever
the default happened to be. Run 76 could not confirm a fix to a control that
only renders when an ingest run is selected, and the judge said so unprompted
rather than passing it.

Two rules keep the vocabulary from becoming a liability:

- **The URL carries what is being read, never what is about to be run.** A
  disclosure's open/closed state is view state and is addressable, because it
  decides what is on the page. The audit form's base URL, routes and tier are
  not: `?repo=http://169.254.169.254/` would be a link that makes this server
  fetch a host of the sender's choosing, and `AUDIT_ORIGINS` is a guard rail
  rather than a reason to build the primitive
  ([07 — Security and trust](07-security-and-trust.md)).
- **A choice is addressable; a fallback is not.** The run picker defaults to
  the newest finished run, which is a different run tomorrow. That default
  stays in React state, so a link never silently retargets.
