# 0004 — One model with effort varied per step, not a multi-model cascade

**Status:** Accepted · 2026-11-24
**Revisit when:** an eval set exists and can measure the alternative

## Context

The pipeline has steps with very different shapes: high-volume schema-bound
extraction (~86 calls), low-volume judgement (~15 critic calls), and later a
fan-out of many cheap searches with two expensive judgements.

The standard reflex is a model cascade — Haiku for grunt work, Opus for
judgement. The pricing gap looks like it should dominate everything.

## Context that changes the answer

1. **The gap is 2×, not 20×.** Opus 5.5 is $4/$20 per MTok, Sonnet 5.5 is
   $2/$10. This is not the order-of-magnitude difference that justifies
   architectural complexity.
2. **Prompt caches are model-scoped.** The extraction system prompt is reused
   across all 86 clause calls, and cache reads are $0.20/MTok against $4.00. A
   cascade maintains a separate cache namespace per model and forfeits reuse on
   whichever model handles fewer items — which is precisely the expensive one.
3. **Effort is a per-step dial on the same model**, and lower effort on a newer
   model often matches or beats high effort on an older, cheaper one.

## Decision

**One model (`claude-opus-5-5`), with `effort` chosen per step.**

| Step | Effort |
|---|---|
| extract | `low` |
| critique | `high` |
| planner / verifier / synthesizer (workflow C) | `high` |
| sub-agent search (workflow C) | `low` |

Effort is named explicitly at every call site, never defaulted — Opus 5.5
defaults to `medium`, which is a silent and wrong choice for both ends of this
range.

## Consequences

**Good**

- One cache namespace; the cached prefix is reused across every extraction call.
- One set of failure modes, one set of prompts to tune, one pricing row that has
  to stay correct.
- Changing a step's cost is a one-word edit, which makes measurement cheap.

**Costs**

- Probably leaves money on the table for the extraction step specifically. A
  measured `claude-sonnet-5-5` extractor may well match quality at half price.
  We accept that until there is an eval to prove it.
- "Use the cheap model" is a reasonable reviewer instinct, so this decision will
  be questioned repeatedly. Hence this ADR.

## How to revisit

In order, and only with a measurement:

1. Lower effort on `claude-opus-5-5` — one cache namespace, no new failure
   modes. Try this before anything else.
2. If insufficient, measure `claude-sonnet-5-5` on `extract` **only**, accepting
   a second cache namespace.
3. **Never** move the workflow C verifier down for cost. It is the step the
   product's credibility rests on.

Prerequisite for all three: an eval set of ~30 clauses with hand-written
expected obligations. Without it, any model change is a vibe.

## Alternatives considered

- **Haiku for extraction.** Tempting on price. Rejected for now: extraction has
  to decompose compound requirements and self-report calibrated confidence, and
  the critic routing depends on that confidence being meaningful. Measure before
  assuming it survives.
- **A model per step, chosen by config.** Rejected as premature: it adds a
  configuration surface and several cache namespaces to optimise a bill that is
  currently cents per run.
