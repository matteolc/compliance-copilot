# 06 — API

Implementation: [`backend/app/api/routes.py`](../../backend/app/api/routes.py)
Interactive reference: `http://localhost:8000/docs`

All endpoints are under `/api`. The dev frontend proxies `/api` to
`localhost:8000` (see `vite.config.ts`), keeping the SSE stream same-origin.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/ingest/wcag` | Start workflow A · **token** |
| `POST` | `/api/audit` | Start workflow C against a repository · **token** |
| `GET` | `/api/runs` | Recent runs, `limit` per workflow |
| `GET` | `/api/runs/{run_id}` | One run with its full step tree |
| `GET` | `/api/runs/{run_id}/events` | **SSE** live trace, replay-then-stream |
| `GET` | `/api/obligations` | Query the obligation graph |
| `GET` | `/api/clauses/search` | Hybrid search over the clause corpus |
| `POST` | `/api/assessments` | Start an applicability interview (workflow B) · **token** |
| `GET` | `/api/assessments/{id}` | The interview so far: questions, answers, what is still live |
| `POST` | `/api/assessments/{id}/answers` | Answer the open question · **token** |
| `GET` | `/api/findings` | Query what a repository does about them |
| `GET` | `/api/stats` | Counts for the header bar |
| `POST` | `/api/decisions` | Record a human decision (tier 6) · **token** |
| `GET` | `/health` | Liveness |

![Two checks compared: what moved, and what the movement can be blamed
on](../images/diff.png)

**token** marks the three endpoints that require
`Authorization: Bearer $API_TOKEN`. They are the ones that spend money, read
the filesystem or record a ruling. An unset `API_TOKEN` **disables** them
(503) rather than opening them — see [`api/auth.py`](../../backend/app/api/auth.py).
`MAX_RUNS_PER_HOUR` additionally caps ingest and audit per token (429 with
`Retry-After`). Reads need no token, which is a deliberate gap: a deployment
that must not leak findings needs a user model, and
[07](07-security-and-trust.md) still says so.

The assessment endpoints are the only ones that are **not** background
tasks. A turn is one model call, and the caller wants the question rather
than a run id to poll. Between turns the run sits at `awaiting_input` with no
owner, which `runs/liveness.py` never reaps — that is what lets an interview
survive a restart and a lunch break.

`GET /api/clauses/search` takes `q` and `limit` and returns clauses with
`lexical_rank`, `semantic_rank` and the fused `score` (a float — the RRF
arithmetic is `numeric` in Postgres, which would otherwise reach callers as
a string). Ranks are null where that engine did not return the clause, which
is how a caller tells a hit both engines agreed on from one only the vector
half found.

---

### `POST /api/ingest/wcag`

```json
{ "limit": 5 }
```

`limit` caps the number of clauses processed; `null` means all 86. **Use a small
limit first** — it exercises every path for cents.

Returns immediately; the workflow runs in the background:

```json
{ "run_id": 1, "status": "running" }
```

Subscribe to `/api/runs/1/events` to follow it.

---

### `GET /api/runs`

`limit` (default 20, max 100) is **per workflow**, not overall: the endpoint
returns the most recent `limit` runs of each, interleaved by time.

That is not a convenience. One eval writes a run per fixture — seventeen
`eval_audit` rows in a few minutes — and under a flat `LIMIT 50` that pushed
every `ingest_wcag` run off the end of the list. The UI's obligations panel
only renders when an ingest run is selected, so **running the test suite made
the obligation graph unreachable from the product**, while nothing about it
had changed. An audit is always against a named ingest, so the kind of run
everything else points at is exactly the kind that must not be crowded out by
the kind there are most of. A bigger limit postpones that; it does not fix it.

---

### `GET /api/runs/{run_id}/events`

`Content-Type: text/event-stream`. Each message is `data: {json}`.

**Replay-then-stream.** On connect, every persisted step is replayed as
`step.replay`, then `replay.done`, then live events. A client that connects late
— or reconnects after a refresh — still receives the whole run. The stream ends
after `run.finished`. A `: keepalive` comment is sent every 15s of silence.

#### Event types

| `type` | Fields | When |
|---|---|---|
| `step.replay` | full step row | On connect, one per persisted step |
| `replay.done` | `run_id` | Replay finished, live events follow |
| `run.started` | `workflow` | Run created |
| `step.started` | `step_id`, `parent_id`, `seq`, `name`, `kind`, `model`, `effort` | Step begins |
| `step.finished` | `step_id`, `status`, `output`, `usage`, `cost_usd`, `run_cost_usd` | Step ends (ok or error) |
| `run.progress` | `message` | Human-readable progress note |
| `run.finished` | `status`, `result` \| `error`, `cost_usd` | Terminal |

`usage` carries the full token breakdown including `cache_read_input_tokens` —
the client renders it so prompt-cache behaviour is visible.

**Client contract:** events are keyed by `step_id` and upserted. `step.started`
carries no `status`; the client defaults it to `running`. Any event may be
received twice (replay plus live) and must be idempotent.

---

### `GET /api/obligations`

| Param | Type | Notes |
|---|---|---|
| `level` | `A` \| `AA` \| `AAA` | Conformance level of the source clause |
| `checkable` | bool | `checkable_in_code` |
| `search` | string | `ILIKE` over `statement` |
| `limit` | int | 1–1000, default 200 |

Returns obligations joined to their clause, ordered by clause ref numerically
(`string_to_array(c.ref, '.')::int[]`, so 1.10 sorts after 1.9).

**Precedence is implemented here.** A `LATERAL` join pulls each obligation's most
recent `decision` as `human_verdict` / `human_rationale`, so a waived obligation
is visibly waived regardless of what the model concluded. Only obligations with
`superseded_by IS NULL` are returned.

---

### `POST /api/audit`

```json
{
  "source_run": 19,
  "repo": "frontend",
  "tier": "source",
  "limit": 3,
  "plan_samples": 3
}
```

```json
{
  "source_run": 19,
  "repo": "http://localhost:5199",
  "tier": "dom",
  "routes": ["/", "/settings"]
}
```

Returns `{"run_id": N, "status": "running"}` like the ingest endpoint; the
findings arrive as rows, and the trace streams at
`/api/runs/{run_id}/events`.

`source_run` is the **ingest** run supplying obligations, and it is required
rather than defaulted. Obligations are themselves model output and two
ingests do not agree, so a finding that cannot name the extraction behind it
is not reviewable.

`tier` ∈ `source | dom`, default `source`. `runtime` is **refused**, not
accepted: an obligation that needs a driven page has no evidence source here,
and a tier the endpoint takes but the workflow cannot collect for is a
request that spends money auditing the wrong thing. `dom` was in that
position until 2026-11-30 — accepted, and judged against source text.

`repo` is the audited target, and what it means depends on the tier.

At `tier=source` it is a path, resolved on the server and then required to
sit under `AUDIT_ROOT` (default: the project directory). A path outside it is
a `400`. This endpoint opens what the path names, so without that confinement
it is an arbitrary-file-read primitive — the matched lines come back inside
the finding.

At `tier=dom` it is a base URL, required to match `AUDIT_ORIGINS` (default:
localhost) on its parsed scheme, host and port. A URL outside it is a `400`,
and so is a non-http scheme. The confinement is the same idea for a sharper
risk: the rendered body comes back inside the finding, so an unbounded fetch
reads any URL this process can reach out through the API. `routes` says which
pages to render (default `["/"]`); nothing outside that list is looked at,
and it is a `400` at `tier=source`, which renders nothing.

Both are guard rails, not authentication: the endpoint still spends money
unauthenticated. See [07 — Security and trust](07-security-and-trust.md).

---

### `GET /api/findings`

Query parameters: `run`, `verdict` ∈ `satisfied | violated | needs_human |
not_applicable`, `ref`, `grounded`, `limit`.

Each row carries the obligation it judged, the clause behind it, the human
ruling that governs it, and the whole chain that produced the verdict — the
patterns, the file count, the pre-registered `absence_means`, the matched
lines, and each citation with the result of the grounding check.

`decision` is that ruling, and it follows the finding's **subject** —
`(repo, obligation_id)` — rather than its id, so a waiver survives a re-run
([03 — Data model](03-data-model.md)). It is always qualified: `carried` says
the signature is on an earlier finding (`finding_id`, `run_id`),
`same_revision` whether the commit moved, and `evidence_changed` whether this
run cites different lines than the person was shown. A carried ruling with
`evidence_changed` stands but has not been confirmed against what is here, and
the UI must not render it as though it had. `human_verdict`,
`human_rationale` and `human_decided_by` keep their names and now answer on a
re-run as well.

`grounded=false` selects the findings where the model cited something that is
not in the file it named. Those rows are **kept**, exactly as a rejected
obligation is: they are the only evidence of how the auditor failed, and
deleting them would defeat the check that caught them.

---

### `GET /api/findings/diff`

Query parameters: `before`, `after` — two audit run ids.

Success criterion 4 in [01 — Product](01-product.md): *a re-run after a code
change tells you what regressed, not the whole list again.* Before this
endpoint the product had no way to join a finding to the finding before it,
and the comparison of runs 40 and 54 that corrected the reference app's 1.1.1
was done by hand, in SQL, by someone who already knew what to look for.

The join is a join. What the response is really about is that **a verdict can
move for several reasons and only one of them is drift**:

| `attributable_to` | What moved | How to read a movement |
|---|---|---|
| `code` | the commit, or a DOM capture time | drift — the reading the endpoint exists for |
| `configuration` | prompts or the retrieval budget | news about the tool, not the codebase |
| `coverage` | the route list | news about where the auditor looked |
| `code_and_configuration` | both of the first two | unattributable; re-run the old commit under the new configuration |
| `nothing` | neither | **instability** — the same question answered twice, differently |
| `different_repository` | the repository | a comparison between two codebases, not a history |

`coverage` is reported ahead of the rest, and is a DOM-tier answer: at that
tier `same_revision` is always false, because nobody can prove a server
returned the same bytes twice, so a run that rendered more pages than its
predecessor would otherwise read as `code` — the deployment changed, when
only the auditor's reach did. The booleans `same_repo`, `same_revision`,
`same_configuration` and `same_routes` are all returned, so a headline of
`coverage` does not hide a configuration change underneath it.

Every attribution but `code` carries a `caveat` sentence. `summary.unstable`
counts the verdicts that moved while the repository, the commit *and* the
configuration all stood still — the number no other part of this product
measures.

Each row pairs one obligation's two findings and reports `moved` ∈ `worse |
unsettled | settled | better | sideways | added | dropped | same`.

**Severity and settledness are two axes, and `moved` does not collapse them.**
`worse` and `better` rank a finding against a breach, between verdicts that
exist. `unsettled` and `settled` say whether the tool reached a verdict at
all: a referral is not a mild breach, it is the absence of a decision. The two
were one ladder until run 114, with `needs_human` ranked between the settled
verdicts and `violated` — so becoming unsettled was an improvement from one
side and a regression from the other, and a hand-confirmed breach going quiet
was reported as "better".

`sideways` is a move between `satisfied` and `not_applicable`: both say there
is nothing to do, so ranking them against each other would make "this clause
stopped governing us" read as a fix. `dropped` and `added` are usually the
`limit` on one of the runs, and are reported rather than hidden so the diff
cannot overstate the newer run's coverage.

`summary.unstable` counts every one of the five real movements — including
the two new ones, since a run that simply stops deciding is the quietest
drift there is and would otherwise be the one kind never reported.

A row also carries `decision`: the human ruling over that obligation in that
repository, from whichever run recorded it, qualified against the **later**
finding — the one a reader is deciding about now. Where the later run did not
audit the obligation, it is qualified against the earlier one.

Two comparisons are refused rather than answered badly:

- **a run that is not an audit, or recorded no result** — nothing to compare,
  and nothing to attribute a movement to;
- **two audits built on different ingest runs** (409). Obligations are model
  output and two extractions do not agree, so pairing them by clause reference
  would put two different duties side by side and report the difference as a
  change in the code. Pairing is by `obligation_id` and nothing else — run 19
  drew two duties from WCAG 1.1.1, and the real diff of runs 40 and 54 shows
  both.

---

### `POST /api/decisions`

```json
{
  "subject_type": "obligation",
  "subject_id": 42,
  "verdict": "waived",
  "rationale": "Legacy page, scheduled for removal Q2. Ticket GOV-412.",
  "decided_by": "matteo",
  "ticket_ref": "GOV-412"
}
```

`subject_type` ∈ `obligation | finding`. `verdict` ∈ `accepted | rejected |
waived | false_positive`. `rationale` is required and must be non-empty — a
waiver with no reason is not an audit record.

**Append-only.** There is no update or delete endpoint, and the database refuses
both ([03 — Data model](03-data-model.md)). To change a verdict, record a new
decision; the previous one remains.

---

## Conventions

- **Errors**: FastAPI default shape, `{"detail": "..."}`.
- **Workflow failures are not HTTP errors.** A run that fails returns 200 at
  start and reports `status: "failed"` with an `error` on the run row and in the
  `run.finished` event. The run row is the error channel.
- **No auth.** Deliberate for now and a blocker for any deployment — see
  [07 — Security and trust](07-security-and-trust.md).
- **No pagination** beyond `limit`. Fine at ~90 clauses; revisit when findings
  exist.
