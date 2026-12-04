# 0005 — Own the orchestration and persistence layer; no LangChain or LangGraph

**Status:** Accepted · 2026-11-24

## Context

The architecture needs persisted runs, resumability, fan-out to parallel
sub-agents, streaming progress, and human-in-the-loop approval gates.

That is close to LangGraph's feature list — checkpointers with a Postgres saver,
`interrupt()`, the `Send` API, node-level streaming, subgraphs, time-travel
replay. The question was genuinely open, and LangGraph is the least magical of
the graph frameworks.

## Decision

**Own the orchestration and persistence.** `Run → Step` tables in Postgres,
`asyncio` for fan-out, SSE for the trace stream, the Anthropic SDK called
directly.

Taken separately for the two halves of the library:

- **LangGraph (orchestration):** a defensible choice, declined.
- **LangChain (retrieval and model calls):** declined with more conviction.

## Rationale

### The persistence layer is a product feature, not plumbing

The audit trail — findings, evidence spans, clause citations, `file:line`
anchors, waivers, who overrode what and when — **is the deliverable** of a
compliance tool. Framework checkpoints are serialized state blobs: good for
resuming a graph, poor as a queryable audit record.

We would have written these tables anyway, next to the checkpointer, and then
had two sources of truth about what happened. Roughly 200 lines of SQL and a
context manager replaced the whole dependency, on a schema we actually want to
query.

### Retrieval quality *is* the product

The dials that matter — chunk boundaries, hybrid weighting, rerank thresholds —
are exactly what a `Retriever` abstraction hides.

### Wrappers lag the model API

Every lever this design depends on is on the fast-moving surface: prompt-caching
breakpoints, `output_config.format`, `strict: true`, effort levels, the Batch
API, task budgets, document citations. Wrappers expose these last or awkwardly,
and reaching through to the raw client to get them means paying the abstraction
cost without the benefit.

### Provider-swappability is not a goal

The usual argument for LangChain. It is the thing that forfeits the
Anthropic-specific features above, and we explicitly decided against a
keyless/local generation mode for now
([ADR 0006](0006-local-embeddings.md)).

## Consequences

**Good**

- The trace schema is designed for the UI and the auditor, not inherited.
- Zero abstraction between intent and request. `llm/client.py` is ~120 lines and
  shows the entire request shape, which is also what makes
  [05 — Model strategy](../spec/05-model-strategy.md) checkable.
- `workflows/ingest.py` reads as a pipeline description.

**Costs**

- We implement resumability, interrupts and retries ourselves. None are built
  yet — `awaiting_input` exists as a status with no code behind it.
- No time-travel replay, which is genuinely useful for debugging agents.
- A contributor who knows LangGraph has to learn our conventions instead. The
  `add-workflow` skill exists to reduce that cost.

## When this should be revisited

If workflow C's fan-out and interrupt handling grows past a few hundred lines
of bespoke orchestration, the trade shifts. The failure mode to watch for is
reimplementing a scheduler badly.

Note that a durable task queue (arq, Dramatiq) is a **separate** decision and
probably a yes — `BackgroundTasks` ties a run to the process that started it.
Needing a queue is not a reason to adopt a graph framework.
