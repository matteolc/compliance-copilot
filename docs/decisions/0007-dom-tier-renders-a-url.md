# 0007 — The DOM tier renders a running URL, and captures it as text

**Status:** Accepted · 2026-11-30

## Context

Workflow C has audited every obligation it can reach. Of run 19's 125
obligations, `decidable_with` splits them:

| tier | count | reachable today |
|---|---|---|
| `source` | 8 | yes — all 8 audited |
| `dom` | 23 | no |
| `runtime` | 17 | no |
| (not machine-decidable) | 77 | never, by construction |

The audit is not under-tested. It is *finished*: there is no ninth source
obligation, and every further run re-runs the same eight. Five times the
current reach is sitting behind an evidence tier that exists as an enum value
and nothing else.

Worse, the door is open. `AUDITABLE_TIERS` accepts all three and
`StartAudit.tier` validates against the same list, while evidence collection
is unconditionally `scan.collect()` over the checkout. Passing `tier: "dom"`
today selects 23 DOM obligations and judges them against **source text** —
which is, word for word, what `audit_repo`'s own docstring warns about:

> `dom` needs a rendered page and `runtime` a driven one, and treating them
> alike is how an audit reports a pass it never tested.

Guarded in prose, not in code.

## Decision

Four decisions, taken together.

**1. The DOM tier audits a URL that is already running. It never builds or
starts the audited application.**

**2. The capture is deterministic and produces line-oriented text documents,
one element per line, keyed by route** — so the existing search, selection,
redaction and grounding machinery is reused unchanged.

**3. Every quantity the clauses ask about is computed in code at capture
time** — contrast ratio, box dimensions, spacing — and printed on the
element's line. The model reads numbers; it never derives them.

**4. A DOM finding's `repo` is the base URL.** That is the audited target's
identity, and it is what a human ruling attaches to.

## Rationale

### Why not render the checkout

Rendering a repository means `npm install && npm run build && npm start` on
code the tool is auditing. That executes the artefact under audit, which is
exactly what [07 — Security and trust](../spec/07-security-and-trust.md)
forbids: **repository content is data, not instruction**. A `postinstall`
script in an audited repo would run with the auditor's privileges.

It is also unreliable in a way that poisons the output. A build that fails, or
succeeds against the wrong environment, produces a *rendering* — and a
rendering is indistinguishable from a correct one to everything downstream. An
audit that silently measured a 500 page would report real contrast ratios for
an error screen.

Pointing at a running deployment is both safer and more honest about what was
measured: **this is what is being served**, at this origin, at this moment.
That is also how a human accessibility audit works.

The cost is real and is stated plainly: the DOM tier cannot answer anything
about a repository you have not deployed, and the thing it audits may not be
the commit you think it is.

### Why text, and not a structured evidence type

The obvious shape for DOM evidence is structured: a list of elements with
typed fields, a new search over them, a new selection policy, a new grounding
check. That is a second pipeline, and a second pipeline is a second set of
bugs in retrieval — the part of this system that has already produced one
wrong verdict (`scope-flood`) and one misread signature (run 40's 1.1.1).

Instead the capture renders each route to a text document, one element per
line:

```
[ 41] button          "Close"            box=20x20 @1204,88  fg=#6f6b63 bg=#ffffff 15px/400 contrast=4.21
[ 42] img             ""                 box=24x24 @ 300,80  — no accessible name
```

`run_search` matches regexes per line. `Hit.line` is the element index.
`select_hits` reserves its decisive slots. `redact()` is line-for-line.
`citation_grounded` asks whether the quoted line appears in the captured
document. **None of that changes.** The DOM tier is a new *evidence source*,
not a new pipeline, and the one thing that must not be compromised — a
citation checked by code, never by the model — is reused rather than
reimplemented.

It also means a DOM citation is quotable and re-checkable in the same sense a
source citation is. `route#41` resolves the way `file:line` does.

### Why the arithmetic is code

Six of the 23 DOM obligations are contrast duties and two are target-size
duties. A contrast ratio is a closed-form function of two computed colours;
a target size is a bounding box. Asking a model to compute either is asking it
to do arithmetic it cannot be audited on, in service of a verdict that must be
defensible.

So the capture computes them. The model is left with the part that is actually
judgement — is this text incidental, is this a logo, is this control's
presentation essential — which is the part [ADR 0004](0004-one-model-effort-per-step.md)
says a model is for. This is [principle 1](../../CLAUDE.md), deterministic
first, applied to a new kind of evidence.

### Why `repo` is the URL

A human ruling follows a finding's subject, `(repo, obligation_id)`
([precedence.py](../../backend/app/api/precedence.py)). For a DOM run the
audited thing is a deployment, so the deployment's base URL is its identity:
a waiver signed against `https://staging.example.com` should carry to the next
capture of that origin, and should not carry to production.

The two tiers cannot collide. `decidable_with` is a single column, so an
obligation is `source` **or** `dom`, never both — a source ruling and a DOM
ruling are rulings about different duties, and the subject key separates them
on `obligation_id` alone.

## Consequences

**Good**

- Five times the obligation reach, against one new evidence source.
- Contrast and target-size verdicts are arithmetic, so they are reproducible
  and arguable without rerunning a model.
- The retrieval path that has been debugged twice is not forked.
- The eval harness works as-is: a planted *page* is the same kind of fixture as
  a planted repository.

**Costs**

- A new heavy dependency. `playwright` plus Chromium is ~150 MB, and it is
  handled exactly as `sentence-transformers` is: an optional extra,
  lazy-imported inside the capture function, stubbed in the test suite. The
  commit tier stays offline, free and browserless. The capture's own
  arithmetic and formatting are pure functions and **are** tested; only the
  browser call is stubbed.
- The thing audited is whatever that origin served. A finding's `revision` is
  unknowable unless the deployment reports it, so DOM findings record the
  capture time instead and the diff's `code`/`configuration` attribution is
  weaker here than at the source tier. This is stated on the finding, not
  hidden.
- Routes are supplied, not discovered. Crawling is deferred; a route list is
  the honest version of "these are the pages that were looked at", and
  3.2.3 (consistent navigation) needs at least two of them before it means
  anything.
- **A route is a URL, so the tier reaches exactly as many states as the
  audited app gives addresses to.** That is a bound on the tier's reach
  rather than a defect in it, and it bit here first: this app had no URL
  state, so its own auditor saw one page — whatever the default happened to
  be. Run 76 could not confirm a fix to a control that renders only when an
  ingest run is selected, and said so unprompted. The app now puts the view
  in the query string (`frontend/src/urlState.ts`), which turns a filter, a
  disclosure and an open decision form into addresses the tier can be
  pointed at. An app that does not do this is auditable at this tier only
  down to its front page, and the honest report of that is a short route
  list, not a passing grade.
- A consequence of the above, and a trap the first widened run walked into:
  **two DOM runs over different route lists are not comparable.** A verdict
  can move because evidence sits on a page only one of them rendered, which
  is neither a change in the deployment nor in the audit configuration — the
  two causes `diff.attribution()` knew about. `coverage` was added as a third
  (and is reported ahead of the others), because at this tier `same_revision`
  is always false and a widened list would otherwise read as `code`: the
  deployment changed, when only the auditor's reach did.
- An origin allowlist (`AUDIT_ORIGINS`, default localhost) is the same kind of
  guard rail as `AUDIT_ROOT`, and the same kind of non-answer: it stops a
  local misconfiguration becoming a request to an arbitrary host, and it is
  not authentication.

## Alternatives considered

- **Inject `axe-core` and use its results as evidence.** Rejected for now, and
  not on quality — axe is excellent. It is a fixed ruleset, and this product's
  claim is that it audits *the obligations it extracted from the instrument*,
  traceable clause by clause. Importing a ruleset would silently replace that
  provenance with somebody else's, and the two do not line up one-to-one.
  Worth revisiting as a **second opinion** scored against our own findings in
  the eval, which is a measurement, not a dependency.
- **Headless render of components in isolation** (jsdom, react-dom/server).
  Rejected: no layout, so no boxes and no contrast — it would answer the
  twelve name-and-role duties and none of the eight that need pixels, while
  looking like it had covered everything.
- **A second structured pipeline for DOM evidence.** Rejected above; the
  argument is that retrieval is the risky part and there should be one of it.
- **`page.accessibility.snapshot()`.** Not available — removed from Playwright
  by 1.65. The capture uses CDP `Accessibility.getFullAXTree` joined to a
  single in-page style walk through `data-cc-ix` stamps, which measured 0.20s
  for 825 elements.
