# 05 — Model strategy

Implementation: [`backend/app/llm/client.py`](../../backend/app/llm/client.py)

## One model, effort varied per step

Not a cascade. See [ADR 0004](../decisions/0004-one-model-effort-per-step.md).

| Step | Volume | Effort | Why |
|---|---|---|---|
| extract | ~86 calls | `low` | Schema-bound, cached prefix, little judgement |
| critique | ~15 calls | `high` | Genuine judgement, low volume |
| link *(not built)* | low | `high` | Reasoning over candidate pairs |
| planner (C) | 1/obligation | `high` | Strategy, consults procedural memory |
| sub-agent (C) | many | `low` | Mechanical search and extraction |
| verifier (C) | 1/claim | `high` | Adversarial; the credibility step |

**Model:** `claude-opus-5-5`, set once in `config.py`.

**Pricing** (USD per MTok) as encoded in `PRICING` in `llm/client.py`:

| Model | In | Out | Cache read |
|---|---|---|---|
| `claude-opus-5-5` | $4.00 | $20.00 | $0.20 |
| `claude-sonnet-5-5` | $2.00 | $10.00 | $0.10 |
| `claude-haiku-5-5` | $0.10 | $0.50 | ~$0.01 |

Cache writes bill at ~1.25× input. Keep this table current or the cost figures
in the trace quietly become fiction.

## Prompt caching

**The cached system prefix is where the money is.** One extraction system prompt
is reused across all 86 clause calls.

Caching is a **prefix match**: any byte change anywhere in the prefix
invalidates everything after it. The split is therefore structural, not
stylistic:

| Goes in `system` (cached) | Goes in `messages` (volatile) |
|---|---|
| What an obligation is | The clause text |
| Field semantics and rules | The clause ref, title, level |
| Output expectations | Anything per-call |

**Silent invalidators to never introduce into a cached prefix:** a timestamp, a
UUID, a run id, an unsorted `json.dumps()`, a varying tool list, or the clause
itself.

**Verify it is working.** `step.usage.cache_read_input_tokens` is persisted and
surfaced in the trace UI as a `cache` tag per step and a *cached tokens* meter
for the run. If that stays at zero across a run, something is invalidating the
prefix — that is a bug, not a cost curiosity.

## Structured outputs

Extraction and critique both use `output_config.format` with a **hand-written
JSON Schema** rather than a generated one.

Hand-written because the schemas are small, they are the contract between prompt
and database, and in a spec-driven project they should be readable by someone
who does not know Pydantic's `$defs` output. Responses are then validated with
Pydantic — schema enforcement at the API boundary, type safety in the code.

All schemas set `additionalProperties: false` and list every field in
`required`.

## Current-model constraints

These are encoded in `llm/client.py` and must not be "fixed" back:

| Constraint | Consequence |
|---|---|
| Forced `tool_choice` (`any` / `tool`) is a **400** on Opus 5.5 | Use structured outputs for "give me JSON". For a real tool, use `auto` + `strict: true` and name the tool in the prompt. |
| Effort default is `medium` on Opus 5.5 | Always set `effort` explicitly. Never rely on the default. |
| `thinking: {"type": "disabled"}` and `budget_tokens` are **400** | Omit `thinking` (= adaptive). Control depth with effort. |
| Native document `citations` are incompatible with `output_config.format` | Not a problem here — the parser owns citation anchors. It constrains any instrument that must be read from PDF. |
| Assistant prefill is **400** | Shape output with the schema or the system prompt. |

## Response handling

Every call checks, in order:

1. `stop_reason == "refusal"` → raise with the `stop_details.category`. A
   silently-empty response is far worse than a failed step.
2. `stop_reason == "max_tokens"` → raise. Truncated JSON is a validation error
   with a misleading message; catch it at the real cause.
3. Text block present → parse → validate against the Pydantic model.

Failures raise inside the `tracker.step(...)` context manager, which marks the
step `error` and publishes it, so a failure is visible in the trace rather than
swallowed.

## Cost accounting

Every LLM step records `usage` and `cost_usd`; the run accumulates. This exists
so that "what does a full ingest cost?" is a SQL query, not a guess:

```sql
SELECT workflow, count(*), round(avg(cost_usd), 4), round(sum(cost_usd), 2)
  FROM run GROUP BY workflow;
```

## Not yet applied

- **Batch API** for ingest — offline work, 50% cheaper. Deferred while prompts
  are still changing, because synchronous calls are far easier to debug.
- **Task budgets** (`output_config.task_budget`, min 20k tokens) — needed by
  workflow C so a hunt paces itself rather than being cut off.
- **Effort measurement.** The effort levels above are reasoned, not measured.
  The honest next step is an eval set of ~30 clauses with hand-written expected
  obligations, then a sweep: does `extract` at `low` actually match `medium`?

## When to reconsider a cheaper model

Only with a measurement. The order to try:

1. Lower effort on `claude-opus-5-5` — one cache namespace, no new failure modes.
2. If that is not enough, measure `claude-sonnet-5-5` on `extract` **only**, and
   accept that its cache namespace is separate from the critic's.
3. Never move the **verifier** (workflow C) down for cost. It is the step the
   product's credibility rests on.
