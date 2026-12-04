# Documentation

The specification for Compliance Copilot. The [root README](../README.md) is the
quickstart; this is the reference.

## Specification

| Doc | Covers |
|---|---|
| [01 — Product](spec/01-product.md) | What this is, who it is for, scope boundaries, non-goals |
| [02 — Architecture](spec/02-architecture.md) | Components, run lifecycle, stack, directory map |
| [03 — Data model](spec/03-data-model.md) | The six memory tiers, table reference, invariants |
| [04 — Workflows](spec/04-workflows.md) | A, B and C (built); D and E (specified) |
| [05 — Model strategy](spec/05-model-strategy.md) | Effort per step, caching, cost, API constraints |
| [06 — API](spec/06-api.md) | HTTP endpoints and the SSE event schema |
| [07 — Security and trust](spec/07-security-and-trust.md) | Trust boundary, injection, precedence |
| [08 — Testing](spec/08-testing.md) | Deterministic tests, stubbed-model tests, evals, CI tiers |

## Decisions

Architecture decision records. Each captures one decision, why it was made, and
what it costs — so a future reader can tell a deliberate choice from an accident.

| ADR | Decision |
|---|---|
| [0001](decisions/0001-fuse-compliance-and-archaeology.md) | Fuse the compliance and codebase-archaeology ideas into one product |
| [0002](decisions/0002-wcag-as-first-instrument.md) | Start with WCAG 2.2 / EN 301 549, not GDPR or the AI Act |
| [0003](decisions/0003-deterministic-structure-parsing.md) | Parse document structure deterministically; the model starts after |
| [0004](decisions/0004-one-model-effort-per-step.md) | One model with effort varied per step, not a multi-model cascade |
| [0005](decisions/0005-own-orchestration-and-persistence.md) | Own the orchestration and persistence layer; no LangChain/LangGraph |
| [0006](decisions/0006-local-embeddings.md) | Run embeddings locally; Claude is the only external dependency |
| [0007](decisions/0007-dom-tier-renders-a-url.md) | The DOM tier renders a running URL, never the checkout under audit |

## Status legend

Used throughout these docs:

- **Built** — implemented and covered by the test suite (`backend/tests/`)
- **Specified** — designed here, not implemented; the spec is the contract
- **Open** — a known question with no decision yet

## Skills

`.claude/skills/` holds project-scoped skills that encode the conventions in
these docs as executable guidance:

| Skill | Use when |
|---|---|
| `claude-conventions` | Writing or changing any Claude API call in this repo |
| `add-instrument` | Adding a new regulation corpus (EN 301 549, GDPR, AI Act) |
| `add-workflow` | Adding a new agentic workflow (B, C, D, E) |

Keep them in sync with the specs. A skill that contradicts a spec is worse than
no skill, because it will be followed.
