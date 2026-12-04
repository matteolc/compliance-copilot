# 0003 — Parse document structure deterministically; the model starts after

**Status:** Accepted · 2026-11-24

## Context

Turning a standard into clauses is the first step of ingest. The reflex is to
hand the whole document to a model and ask for structured chunks — it is less
code and it generalises to any format.

But structure determines **citations**, and citations are what make a finding
verifiable. A hallucinated clause boundary produces a citation that does not
resolve, and a tool whose citations do not resolve is worthless no matter how
good its reasoning.

## Decision

**Structure parsing is deterministic code. No model involvement.**

`corpus/wcag.py` parses the W3C HTML with BeautifulSoup, matching on the
spec's own markup:

```html
<section id="non-text-content" class="guideline">
  <div class="header-wrapper">
    <h4 id="x1-1-1-non-text-content">
      <bdi class="secno">Success Criterion 1.1.1 </bdi>Non-text Content
```

The model's job begins **after** structure is known: given this clause, extract
obligations.

## Consequences

**Good**

- Clause boundaries, refs, levels and anchors are exact. `clause.url` deep-links
  to the precise fragment a human can open.
- Zero hallucination risk and zero cost on the step that everything downstream
  cites.
- The parser is **testable with assertions**: 87 criteria, 86 current, A 31 /
  AA 24 / AAA 31. A W3C republish that breaks the parser fails loudly instead of
  silently halving the corpus.
- It is fast and repeatable, so re-ingest is cheap.

**Costs**

- The parser is coupled to W3C's markup and will break if they restructure the
  page. Accepted: a loud break is better than a quiet one, and the assertions
  make it loud.
- It does not generalise. Every new instrument needs its own parser — see the
  `add-instrument` skill.
- PDF-only instruments will need a different approach, and that is where native
  document `citations` become relevant — at which point the incompatibility with
  `output_config.format` starts to matter
  ([05 — Model strategy](../spec/05-model-strategy.md)).

## Validation

Writing this parser produced two real bugs that only testing caught, both of
which a model-based approach would have hidden rather than surfaced:

1. `class="guideline"` is used for **both** guideline and success-criterion
   sections, and criteria nest inside guidelines. `section.find("h4")` matched a
   *descendant*, so every guideline also matched its first criterion — 100
   clauses instead of 87, with guideline text as criterion bodies. Fixed by
   matching only the section's own `div.header-wrapper > h4`.
2. `<p class="change">New</p>` editorial badges were being absorbed into
   normative bodies.

Both were caught by asserting counts against the real document. Neither would
have raised an error in a model-based parser — they would have produced
confident, wrong clauses.

## Alternatives considered

- **Model-based chunking.** Rejected: unverifiable citations, recurring cost,
  and failures that look like success.
- **Fixed-size or recursive text splitting.** Rejected: ignores the document's
  own hierarchy, which is exactly the signal that makes legal text tractable.
- **An off-the-shelf document loader.** Rejected: hides the markup, and the
  markup is the thing we need to be precise about.
