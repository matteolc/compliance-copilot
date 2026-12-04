# 0002 — Start with WCAG 2.2 / EN 301 549, not GDPR or the AI Act

**Status:** Accepted · 2026-11-24

## Context

The product must prove it works on one instrument before supporting several.
Candidates: GDPR, the EU AI Act, WCAG 2.2 / EN 301 549.

The choice determines how quickly we learn whether the core claim — that
findings can be verified against code — is true at all.

## Decision

Start with **WCAG 2.2**, which EN 301 549 incorporates by reference, making it
the operative accessibility standard for EU public-sector digital services.

## Rationale

| Criterion | WCAG 2.2 | GDPR / AI Act |
|---|---|---|
| Maps to code | Directly — `alt`, focus order, target size, contrast | Indirectly — process, documentation, governance |
| Verifiable by a human | Seconds. Open the clause, open the code | Requires legal judgement |
| Machine-readable source | Well-formed HTML, stable anchors, 86 criteria | PDF or dense XML, hundreds of recitals |
| Failure visibility | A wrong finding is obviously wrong | A wrong finding is arguable, so errors hide |
| Relevance to our work | Exactly what public-sector services get audited on | Also relevant, but later |

The decisive factor is **failure visibility**. On WCAG, a bad extraction is
obvious to anyone who reads it, so the extractor can be calibrated quickly. On
GDPR, a plausible-sounding wrong obligation can survive review, which means
errors accumulate silently — exactly what must not happen early.

## Consequences

**Good**

- Workflow C has tractable first targets: `checkable_in_code` is meaningful for
  a large share of WCAG criteria.
- 86 criteria is small enough that a full ingest is cheap and a full manual
  review is feasible — so an eval set can be hand-built.
- The parser is deterministic and the citation anchors are stable.

**Costs**

- WCAG is unusually well-structured. The parsing approach that works here will
  **not** transfer to instruments published only as PDF; that cost is deferred,
  not avoided. `corpus/` is a package, not a module, for this reason.
- Roughly a third of WCAG criteria are not mechanically checkable at all. The
  tool must be honest about that boundary — hence `checkable_in_code` as a
  first-class field — or it will imply coverage it does not have.
- Accessibility findings are lower-stakes than GDPR findings, so the product's
  value proposition is less dramatic in the first demo.

## Alternatives considered

- **EU AI Act first.** Most topical, and the obligation graph would be more
  impressive. Rejected: obligations are organisational, not code-visible, so
  workflow C would have nothing to hunt for.
- **GDPR first.** Rejected for the same reason plus failure visibility.
- **Several instruments at once.** Rejected: breadth before accuracy makes the
  tool untrustworthy, and `obligation_link` can wait until there is a second
  instrument worth linking to.
