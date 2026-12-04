# 0001 — Fuse the compliance and codebase-archaeology ideas into one product

**Status:** Accepted · 2026-11-24

## Context

Two candidate products were on the table:

- **Compliance Copilot** — RAG over regulation (EU AI Act, GDPR, WCAG 2.2,
  EN 301 549), answering "what obligations apply to us?"
- **Codebase Archaeologist** — RAG over code plus git history, answering "why is
  this code like this?"

Both are useful. Both are also single-corpus retrieve-and-answer problems, and
neither needs an agent to work: one retrieval call plus one generation call
covers most of their value. Building an agentic system on top of either would
have meant adding machinery the problem did not demand.

## Decision

Build one product: **a compliance agent that audits a codebase against
regulation.** Two corpora — the law, and the repo — with agents bridging them.

The archaeology half stops being a separate tool and becomes the
evidence-gathering and drift-explanation engine for the compliance half.

## Consequences

**Good**

- The agentic layer now has real work: translating a clause into checkable
  sub-questions, planning a repo search, verifying returned evidence. That is
  genuinely not a single call.
- Findings cite both sides — the clause and the `file:line` plus commit — which
  is what makes a finding verifiable in under a minute.
- Deliberate violations become explicable. "This was removed in `abc123` for
  ticket GOV-412" turns a bug report into a waiver.

**Costs**

- Two corpora, two parsers, two retrieval strategies. More to build than either
  idea alone.
- The product is only as good as its weakest half. Excellent obligation
  extraction with poor repo evidence produces confident nonsense.
- Scope discipline is now essential: it is easy to drift into being a linter or
  into being a legal research tool, and it is neither.

## Alternatives considered

- **Build both separately.** Rejected — two half-products, and neither justifies
  an agentic architecture.
- **Compliance Copilot alone.** Rejected — it ends at a checklist, which is the
  cheap half of the problem. Everyone already knows roughly what the rules are;
  the expensive question is whether the code complies.
- **Archaeologist alone.** Rejected — a good onboarding tool in a crowded space,
  with no compelling reason to exist alongside `git log` and a code search.
