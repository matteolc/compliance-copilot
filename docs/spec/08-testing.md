# 08 — Testing

Testing an agentic system goes wrong in one of two ways: trying to unit-test
model output (flaky, expensive, meaningless), or declaring everything that
touches a model untestable and testing nothing (which is most of the system).

Both come from the same mistake — treating "code that involves an LLM" as one
category. It is three.

## Three categories

| | What | How | Assertion | Cost | Cadence |
|---|---|---|---|---|---|
| **1** | **Deterministic code** — parser, grounding check, cost math, SQL, API | pytest | Exact | Free | Every commit |
| **2** | **The seam** — logic *around* model calls: critic routing, failure isolation, step recording, concurrency, SSE | pytest + **stubbed model** | Exact | Free | Every commit |
| **3** | **Model behaviour** — is extraction any good? | Eval harness | **Graded, thresholded** | $ | Before prompt/model/effort changes |

**Category 2 is the one people skip**, and it is the largest. The critic
routing, the failure handling, the step tree, the cost accumulation — none of
that is nondeterministic. Only the model's *text* is. Stub the text and
everything else becomes an ordinary test.

**Category 3 is not a test.** It is a measurement. It does not belong in
per-commit CI, it does not produce pass/fail per case, and it must never gate a
merge on a single flaky case.

## Current state

**Categories 1 and 2 are built.** 417 backend tests plus 49 frontend tests, all
offline and free, in about 10 seconds.

```bash
cd backend && ./.venv/bin/pytest          # 78 passed, 3 deselected (network)
```

```bash
cd frontend && npm test && npx tsc -b --noEmit && npm run build
```

| File | Category | Covers |
|---|---|---|
| `tests/test_parser.py` | 1 | Counts, levels, hierarchy, citation anchors, named regressions |
| `tests/test_units.py` | 1 | Grounding, pricing, schema strictness, schema/model agreement |
| `tests/test_persistence.py` | 1 | Storage, idempotency, append-only decisions, API reads |
| `tests/test_ingest_seam.py` | 2 | Critic routing, failure isolation, trace, cost, concurrency |
| `tests/test_llm_client.py` | 2 | Refusal, truncation, validation, request shape |
| `tests/test_sse.py` | 2 | Replay-then-stream, live events, broker backpressure |
| `tests/test_source_contract.py` | — | Live W3C fetch. `@pytest.mark.network`, nightly |
| `tests/test_schemas.py` | 1 | Keywords the structured-output API rejects; actor enum vs Literal |
| `tests/test_evals.py` | 1 | The eval's own arithmetic: sampling, graders, the seeded and planted files |
| `tests/test_repo_scan.py` | 1 | Collection, path containment, search, symbols, grounding |
| `tests/test_audit_seam.py` | 2 | Workflow C: findings, isolation, constraints, tier filtering, the DOM tier with the capture stubbed |
| `tests/test_diff.py` | 1 | Comparing two audit runs: severity, attribution (code, configuration, coverage), pairing, refusals |
| `tests/test_precedence.py` | 1 | Which ruling governs a finding: carry, subject boundaries, staleness |
| `tests/test_render.py` | 1 | The DOM tier without a browser: contrast arithmetic, the element line, the origin allowlist, the AX join |
| `src/runReducer.test.ts` | 1 | Event folding: idempotency, ordering, missing status |
| `src/urlState.test.ts` | 1 | The view's address: round trip, defaults absent, one state one URL, junk normalised |

**Category 3 (evals) is built**, in [`backend/evals/`](../../backend/evals/README.md):
a `critic` mode against seeded defects, a `stability` mode comparing finished
runs, an `extraction` mode that is ready but **waiting on its gold set**, and
an `audit` mode that measures workflow C against planted repositories. 30
stratified clauses are selected and printed with their text; every
`extraction` label is empty until a person reads them. Three of the four modes
need no human labels and run today.

---

## Layer 1 — Deterministic tests

### Split the parser's two jobs

The parser has two distinct failure modes that deserve different treatment:

| Test | Source | Meaning of failure | Cadence |
|---|---|---|---|
| **Regression** | Vendored fixture `tests/fixtures/wcag22.html` | *We broke the parser* | Every commit |
| **Source contract** | Live fetch, `@pytest.mark.network` | *W3C changed the document* | Nightly |

This split matters operationally. A red build at 09:00 because someone edited
`wcag.py` is a different incident from a red build because W3C republished the
spec overnight. Conflating them trains people to ignore the signal.

The fixture also makes parser tests fast and offline, which is what lets them
run on every commit.

### Parser cases

```python
def test_criterion_counts(doc):
    assert len(doc.clauses) == 87
    assert sum(1 for c in doc.clauses if not c.obsolete) == 86
    assert Counter(c.level for c in doc.clauses if not c.obsolete) == {
        "A": 31, "AA": 24, "AAA": 31
    }
```

Plus, as **named regression tests for bugs that actually occurred**:

- `test_guideline_sections_are_not_criteria` — `class="guideline"` marks both
  guidelines and the criteria nested inside them. A descendant-matching `find()`
  produced 100 clauses with guideline text as criterion bodies.
- `test_editorial_badges_excluded` — `<p class="change">New</p>` must not appear
  in a normative body (check SC 2.5.8).
- `test_obsolete_criterion_kept_and_flagged` — 4.1.1 present, `obsolete=True`.
- `test_numeric_ref_ordering` — 1.10 sorts after 1.9.
- `test_no_empty_bodies` / `test_no_duplicate_refs`.
- `test_citation_urls_resolve` — every `clause.url` ends in a fragment that
  exists as an `id` in the fixture. A citation that does not resolve is the
  worst failure this system can have.

### Other deterministic units

- **`quote_grounding`** — whitespace normalisation, case-insensitivity, empty
  quote is absent, near-miss substring is absent. Cheap and total. The
  `spliced` state has its own cases: fragments out of order, a fragment that
  is missing, and a one-word fragment are all `absent`, not splices.
- **`price()`** — known usage object → known dollar figure, including cache
  reads and writes. Guards against the pricing table silently drifting.
- **Schema conformance (a meta-test):** every schema in `llm/` sets
  `additionalProperties: false` and lists every property in `required`. This
  enforces the convention mechanically instead of by review:

```python
@pytest.mark.parametrize("schema", [EXTRACT_SCHEMA, CRITIC_SCHEMA])
def test_schema_is_strict(schema):
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
```

---

## Layer 2 — The seam: stubbed model

`workflows/ingest.py` imports `call_json` and `embed` as module-level names, so
tests patch `ingest.call_json` / `ingest.embed`. The existing smoke test already
does this for the embedder.

### The stub must honour the tracker contract

A stub that just returns a value makes every trace assertion vacuous — steps
would never be recorded, and a test asserting "5 steps ran" would pass against a
workflow that recorded none. The stub records a step exactly as `call_json`
does:

```python
class ScriptedModel:
    """Returns canned results, keyed by step_name prefix, and records a step."""

    def __init__(self, script: dict[str, Any]):
        self.script = script
        self.calls: list[tuple[str, str]] = []      # (step_name, effort)

    async def __call__(self, tracker, *, step_name, effort, result_model, **kw):
        self.calls.append((step_name, effort))
        async with tracker.step(step_name, "llm", model="stub", effort=effort) as step:
            key = next(k for k in self.script if step_name.startswith(k))
            result = self.script[key]
            if isinstance(result, Exception):
                raise result
            step.usage = {"input_tokens": 10, "output_tokens": 20,
                          "cache_read_input_tokens": 100,
                          "cache_creation_input_tokens": 0}
            step.cost_usd = 0.001
            step.output = result.model_dump(mode="json")
            return result
```

### What this makes testable

| Behaviour | Test |
|---|---|
| **Critic routing** | Ungrounded quote → critic called. `confidence < 0.85` → critic called. Grounded + high confidence + no sample → **not** called. |
| **Critic rewriting** | `incomplete` + `revised_statement` → statement replaced, `missing_conditions` appended to triggers. |
| **Rejection is recorded** | `not_an_obligation` → row persisted with the verdict, not dropped. |
| **A splice is not a rejection** | `spliced_citation` → the duty is kept and the statement may still be corrected. |
| **A tier without a claim, or a claim without a tier** | Both contradictions resolve conservatively: `decidable_with` is cleared when the duty is not decidable, and an unnamed tier withdraws the decidability claim. Withdrawing a prerequisite drops the tier in the same pass. |
| **Fixtures survive validation** | Every seeded obligation keeps the flags it declares. A validator that quietly rewrites a human-authored fixture stops it seeding what it says it seeds. |
| **An undecidable duty always records why** | A missing reason becomes `other`, never nothing: the duty is already undecidable so there is no conservative direction, and migration 007 would reject the row mid-run. A withdrawn decidability claim gains a reason in the same pass that drops its tier. |
| **Failure isolation** | One clause raises → run still `succeeded`, `clauses_failed == 1`, other clauses stored. |
| **Step tree** | Names identify subjects (`extract 1.1.1`), kinds correct, effort is `low` for extract and `high` for critique. |
| **Cost accumulation** | `run.cost_usd` equals the sum of its steps'. |
| **Concurrency bound** | Never more than `LLM_CONCURRENCY` in flight — a counting stub asserts the high-water mark. |

That table is the actual logic of workflow A, and none of it needs a model.

### `call_json` itself

Test against fabricated SDK response objects, **not** by mocking HTTP — an HTTP
mock encodes the SDK's wire format and breaks on every SDK upgrade for no
benefit.

- `stop_reason == "refusal"` → raises, message includes
  `stop_details.category`.
- `stop_reason == "max_tokens"` → raises, mentions truncation.
- Malformed JSON / schema-violating JSON → raises a validation error.
- Failure inside the step context → step row marked `error` and a
  `step.finished` event with `status: "error"` is published.

### SSE

The event contract from [06 — API](06-api.md) is testable without a model:

- **Late subscriber** — connect *after* a run finishes and still receive the
  full `step.replay` sequence, then `replay.done`. This is the property that
  makes a page refresh harmless.
- **Idempotency** — the same `step_id` arriving twice (replay plus live) leaves
  one entry.
- **Terminal** — stream closes after `run.finished`.
- **Slow subscriber** — a full queue drops events without stalling the workflow.

### Database isolation

`tests/conftest.py` creates a **disposable `copilot_test` database** per
session from `001_init.sql` and drops it afterwards. The dev database is never
touched.

Every table is truncated **before** each test, not after, so a failing test
leaves its rows behind for inspection. `TRUNCATE` rather than `DELETE`,
because `decision` carries `ON DELETE DO INSTEAD NOTHING` rules that make
`DELETE` a no-op there by design.

One non-obvious constraint: both `asyncio_default_fixture_loop_scope` and
`asyncio_default_test_loop_scope` must be `session`. The asyncpg pool is
created once per session and a connection may only be used from the loop that
created it; leaving tests on the default per-test loop fails with *"another
operation is in progress"*.

---

## Layer 3 — Evals

The question *"is extraction any good?"* is not answerable by assertion.
Statements are prose; two correct extractions can be worded differently.

### Gold set

~30 clauses, hand-written by someone who read the clause, **stratified** so the
set covers the ways extraction fails rather than just the easy cases:

- levels A / AA / AAA
- single-duty vs **compound** clauses (must decompose into several obligations)
- clauses with **exceptions** (must become `trigger_conditions`, not be dropped)
- definition-like clauses (must yield **zero** obligations — the false-positive
  check)
- obviously-not-checkable criteria (must set `checkable_in_code=False`)

Hold out ~10 as a test split. Tuning the prompt against all 30 and reporting 30
is how a prompt gets overfitted to its own eval.

### Grade sub-properties deterministically where you can

Only one dimension genuinely needs a judge model. Everything else is exact:

| Dimension | Graded by | Target |
|---|---|---|
| Grounding rate (quote appears verbatim) | **Code** | ~100% — anything less is a bug, not a quality score |
| Obligation count per clause | **Code** | Within ±1 of expected |
| Modality correctness | **Code**, exact match | High |
| `checkable_in_code` | **Code**, vs human label | Precision matters more than recall — **over-claiming is the dangerous direction** |
| Zero-obligation clauses | **Code** | No obligations invented from definitions |
| Statement semantic match | **Judge model** | Does it mean the same duty? |
| Critic agreement | **Code**, vs seeded bad extractions | Does the critic reject what a human rejects? |

Seed the gold set with **deliberately bad extractions** so the critic is
measured too. An uncritical critic is invisible otherwise — it passes everything
and looks like it is working.

### Report a score, not a verdict

Record per run: the dimension scores, the model, the effort, the prompt hash,
and the cost. A regression is a **score drop against the previous run**, not one
failing case. Set a floor per dimension and alert on crossing it.

The first eval run also answers an open question from
[04 — Workflows](04-workflows.md): whether `CRITIC_CONFIDENCE_THRESHOLD = 0.85`
and a 10% audit sample are calibrated, or whether the extractor's self-reported
confidence is meaningless.

**Partially answered, 2026-11-25.** Over the full 86-clause run, obligations
below the threshold were acted on by the critic 48% of the time against 29%
for those pulled by the random audit — so self-reported confidence does carry
signal. But 97 obligations were never reviewed at all, and if that 29% holds
across them, roughly 28 carry defects nobody looked at. On seven sampled
obligations the error bars are enormous; the direction says review *more*.

### Grade the grader

Three of this harness's graders reported disagreements that were not there.
Each compared raw counts where the dimension was asking about a judgement, so
a decomposition gap — one reader's two duties against another's one — was
charged for in every dimension at once instead of only in `obligation_count`.

The lesson is not "write better graders". It is that **a measuring instrument
needs its own tests**, which is why `tests/test_evals.py` exists and is layer
1: an uncalibrated instrument is worse than none, because it produces numbers
people act on. The flaw that survived longest was the one in the dimension
nobody was looking at.

### Stability — added, not specified

Four runs of the same five clauses produced 11, 13, 14 and 11 obligations. No
amount of labelling reveals that; only repetition does, so `stability` compares
finished runs and needs no gold set. The first measurement located the problem
rather than restating it: four of five clauses were identical between runs and
all the movement was in 1.1.1, the clause with five exception categories.

### Workflow C — construct the ground truth instead of labelling it

Extraction's eval is blocked on a person reading 30 clauses. Workflow C's is
not, and the reason generalises: **where you can build the artefact, you do
not need a label for it.**

A repository with `<img src="/logo.svg">` and no `alt` has no text
alternative. That is a property of a file, not a reading of WCAG — anyone can
check it in ten seconds, and it entails the verdict. `gold/planted.yaml`
carries nine such fixtures and scores workflow C's verdict against them.

The boundary is declared per case, because the trick stops working the moment
a fixture needs an exception weighed:

| `label_basis` | Example | Labelled |
|---|---|---|
| `construction` | `<img>` with no `alt` → 1.1.1 violated | yes |
| `judgement` | `<title>Vite + React + TS</title>` → 2.4.2 ? | **no** — left for a person |

A `judgement` case filled in by running the audit and keeping the answer would
make the file a record of the model's opinion scored against itself. That is
worse than an empty label, because an empty label is visibly a gap.

**Fixtures come in pairs.** A judge that answers `violated` every time scores
perfectly on the breaches alone, so every clause with a planted breach has a
sound counterpart. This is enforced by a layer 1 test, which failed the first
time the set was written.

Two scores are not means over cases:

| Dimension | Floor | Why |
|---|---|---|
| `missed_violations` | **1.0** | A planted breach reported clean. [07 — Security and trust](07-security-and-trust.md) opens on this: a tool that can be talked into a clean verdict launders a bad outcome. `needs_human` is not a miss — declining to answer is the design |
| `false_alarms` | 0.9 | The counterweight the pairs exist for |

And one dimension exists purely to locate a failure rather than score it:
`planted_line_found` asks whether the deterministic search put the planted
line in front of the judge at all. A wrong verdict with it at 0 is a planner
bug; at 1, a judge bug. Nothing else in the harness can tell those apart, and
they have nothing to do with each other.

**What it does not measure.** Every fixture is four files with one property
and no confounds. Retrieval is the hard part of workflow C — the spike died on
816,046 characters — and four files do not exercise it. A clean score is the
floor, not the ceiling.

### When to run

Before changing a prompt, the model, or an effort level. Not per commit — it
costs real money and would make CI both slow and financially unbounded.

---

## Frontend

`upsert()` in `RunTrace.tsx` is a pure reducer and the only non-trivial logic:
event idempotency, out-of-order arrival, `step.started` carrying no `status`.
Worth unit tests (vitest).

Component tests are low value here — the components are thin. Typecheck plus
build is the current gate and is reasonable until behaviour moves into the UI.

---

## What not to test

- **Exact model prose.** `assert statement == "Provide a text alternative…"` is
  a test of today's phrasing, not of correctness.
- **LLM output snapshots.** They encode noise and get blessed on every diff.
- **HTTP-level mocks of the SDK.** Stub at `call_json`, the seam we own.
- **Evals in per-commit CI.** Slow, costly, and noisy enough to be ignored.
- **"Is the model smart."** Test *our* handling of what it returns.

---

## CI shape

| Tier | Runs | Contains | Must be |
|---|---|---|---|
| **Commit** | Every push | Layer 1 + Layer 2, `tsc`, `vite build` | Fast, offline, free |
| **Nightly** | Scheduled | Source contract test (live fetch) | Allowed to fail loudly |
| **On demand** | Before prompt/model changes | Eval suite | Reported as scores |

Only the commit tier gates a merge.

---

## Testability gaps — resolved

The five issues found auditing the code before the suite existed. All are
closed; recorded because the fixes are load-bearing and should not be undone.

| Gap | Resolution |
|---|---|
| `random.random()` in critic routing was not injectable | `ingest_wcag(..., sample: Callable[[], float] = random.random)` — tests pin the audit path with a constant |
| `fetch_wcag22` called directly inside `ingest_wcag` | `fetcher` parameter; tests serve the vendored fixture |
| The one test script hit the live W3C URL | Split into fixture-backed regression tests and `test_source_contract.py` |
| No test database isolation | Disposable `copilot_test` database, truncated per test |
| No pytest, no conftest, no CI | `[project.optional-dependencies] test`, `conftest.py`, `.github/workflows/ci.yml` |

### Three bugs found — and where each came from

Worth recording *which activity* caught each, because they argue for different
things:

1. **The SSE stream never closed for an already-finished run** — *found by
   writing a test.* After replay it waited for a `run.finished` event that
   could never arrive, idling on keepalives forever. `run_events` now re-reads
   the run after replay and synthesizes the terminal event. Regression test:
   `test_stream_closes_on_a_finished_run`.
2. **`RunEvent.error` could not be `null`** — *found by the typechecker*, once
   the reducer was extracted into its own module. The server sends `null` on a
   terminal `run.finished`. A latent hole in the client contract.
3. **A run where every clause failed was recorded `succeeded`** — *found by
   attempting a live run with no API key.* All five clauses errored and the run
   reported `{"obligations": 0, "clauses_failed": 5}` with status `succeeded`.
   In a compliance tool a total outage that reads as "0 obligations, clean" is
   the worst possible failure mode. `ingest_wcag` now raises when every unit
   fails; see [04 — Workflows](04-workflows.md) convention 5.

Number 3 is the instructive one: **the suite did not catch it**, because every
test asserted on partial failure and none on total failure. A suite only checks
the cases someone thought of, and "what if literally everything fails" is a case
you think of when it happens to you. The lesson is not "write more tests" — it
is that running the thing for real remains a distinct activity from testing it,
and neither replaces the other.

## Suggested order

1. ~~Vendor the fixture, split the source contract test, pytest with DB
   isolation.~~ **Done.**
2. ~~Layer 1 parser and unit tests.~~ **Done.**
3. ~~Injectable sampler, Layer 2 against `ScriptedModel`.~~ **Done.**
4. ~~Commit-tier CI.~~ **Done** — `.github/workflows/ci.yml`.
5. **Next: the gold set and eval harness.** Deliberately last. The gold set
   should be written *after* a human has read the output of a real ingest,
   because that is what tells you which failure modes it needs to cover.
   Building it from imagination produces an eval that measures the wrong
   things and then gets trusted anyway.

## Screenshots

`backend/scripts/screenshots.py` regenerates everything in `docs/images/`
from a running app. Checked-in screenshots rot — the UI moves, nobody
notices, and a reader is shown a product that no longer exists — so
refreshing them is one command rather than a morning with a cropping tool.

Two things are kept out of them deliberately. Whoever ran it: the capture
rewrites `/Users/<name>` to `~` in the DOM before shooting and prints what it
found. And **somebody else's compliance findings**: the most compelling
screenshot this product can take is its best real result, and a real result is
a named breach in shipped code, with the routes it affects listed. A
screenshot is publication.

`real-finding.png` is that screenshot. It audits an application belonging to
the person who owns this repository, which is the whole reason it needed
nobody's permission. The reasoning is recorded in the script rather than
assumed, because for any other target the default is no, and a later reader
cannot tell a decision from an oversight. Anyone adding a capture of a third
party's code should ask them first.
