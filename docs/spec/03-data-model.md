# 03 — Data model

Schema: [`backend/migrations/`](../../backend/migrations/) — [`001_init.sql`](../../backend/migrations/001_init.sql), then one numbered
file per change. Both are applied; the test database is built from all of
them in order, so it cannot drift from a fresh install.

## Six memories, one Postgres

Each tier fails differently if collapsed into another. That is the test for
whether a memory deserves to be separate — not novelty.

| # | Memory | Tables | Written by | Read by | Status |
|---|---|---|---|---|---|
| 1 | Semantic — the corpus | `source_document`, `clause` | ingest | retrieval (workflow B+) | **Built** |
| 2 | Structured — obligation graph | `obligation`, `obligation_link` | workflow A | SQL queries, planners | **Built** |
| 3 | Working — one run's state | `run`, `step` | every workflow | the trace UI, resume | **Built** |
| 4 | Episodic — past runs and findings | `run`, `step`, `finding` by recency | every workflow | drift watch, "seen before" | **Partial** — rows exist, no retrieval |
| 5 | Procedural — learned search strategies | *(none yet)* | a reflection step | workflow C planner | **Not built** |
| 6 | Decision — human authority | `decision` | humans only | everything | **Built** |

### Why not one vector store

Tier 2 answers *"how many Level AA obligations are checkable in code and
unresolved?"* Embeddings cannot. That query is `WHERE` and `COUNT`, and a
delivery lead will ask it every week.

Tier 6 answers *"has a human already excused this?"* with authority. A
similarity score cannot carry authority.

## Precedence

When memories disagree — and they will, constantly:

```
human decisions  >  obligation graph  >  past runs
                 >  procedural hints  >  semantic retrieval
```

Enforce this in code, not in a prompt. "Whatever scored highest in retrieval" is
not a position you can defend to an auditor.

`GET /api/obligations` implements the top of this order already: a `LATERAL` join
pulls each obligation's most recent `decision` as `human_verdict`, so a waived
obligation is visibly waived regardless of what the model concluded.

## Tier 1 — semantic memory

```
source_document  instrument, version, title, url, content_hash
clause           ref, anchor, title, path, level, body, url,
                 obsolete, content_hash, embedding vector(384), tsv
```

**Invariants**

- A clause is produced by a **deterministic parser**, never a model
  ([ADR 0003](../decisions/0003-deterministic-structure-parsing.md)).
- `clause.url` is a deep link with a fragment, resolving to the exact anchor a
  human can open. This is the citation target; everything downstream cites it.
- `UNIQUE (document_id, ref)` plus `ON CONFLICT DO UPDATE` makes re-ingest
  idempotent. Asserted in `tests/test_persistence.py`.
- `content_hash` is per-clause, so a re-fetch can identify exactly which clauses
  changed — the hook drift watch will need when an instrument is revised.
- `obsolete` is kept, not filtered at parse time. WCAG 2.2 removed 4.1.1 Parsing;
  a tool that silently drops it cannot answer "what happened to 4.1.1?"

**Indexes:** HNSW on `embedding` (cosine), GIN on `tsv`. Both exist for hybrid
retrieval; neither is queried yet. Workflow B is the first consumer.

## Tier 2 — structured memory

```
obligation       clause_id, run_id, actor, modality, statement,
                 trigger_conditions[], trigger_logic, evidence_required[],
                 trigger_detectable, evidence_in_code, machine_decidable,
                 decidable_with, undecidable_because,
                 quote, quote_grounded,
                 checkable_in_code, confidence,
                 critic_verdict, critic_notes, superseded_by, embedding
obligation_link  src_id, dst_id, kind (overlaps|refines|conflicts), rationale
```

**Field semantics**

| Field | Meaning |
|---|---|
| `actor` | Who is bound, in the instrument's own words. Never an invented org role. |
| `modality` | `must` / `should` / `may`. A WCAG success criterion is a conformance requirement → `must`. |
| `statement` | One imperative sentence, self-contained. Readable without the clause. |
| `trigger_conditions` | When it applies. Exceptions from the clause live here as conditions. Empty = always. Meaningless without `trigger_logic`. |
| `trigger_logic` | `all` = every condition must hold; `any` = one is enough. Without it a flat list cannot distinguish "A and B" from "A or B", which decides whether the obligation applies at all. Mixed logic is split into separate obligations instead of nested. |
| `evidence_required` | What artefact would demonstrate compliance. |
| `trigger_detectable` | Can an agent tell from the code that this duty *applies here*? About `trigger_conditions`, not the duty. A time limit being set, or a correction suggestion being "known", is not detectable — so the duty can never be reported breached, however clean its rule. |
| `evidence_in_code` | Can an agent find and quote the artefact bearing on this duty, even if judging it needs a person? |
| `decidable_with` | Decidable with *what*: `source` < `dom` < `runtime`, the weakest evidence that settles the duty. Non-null exactly when `machine_decidable`, enforced by a CHECK constraint and a validator. The boolean alone cannot route workflow C — an agent holding a checkout can run the `source` rules and neither of the others. A rule needing more than these three (an audio track, a video frame) makes the duty not decidable *here*, which is a statement about this product's reach and not about the check. |
| `undecidable_because` | Why not, when not: one of `instances_not_enumerable`, `judgement_required`, `exception_not_evaluable`, `association_not_mechanical`, `evidence_outside_reach`, `no_rule`, `other`. Non-null exactly when **not** `machine_decidable`. Diagnostic — nothing grades it and it constrains nothing, because a field that forced the refusals to be consistent would answer by construction the question it exists to ask. The mirror of the gold set's `decision_rules`: that makes a human's acceptance arguable, this makes the extractor's refusal arguable. The reasons point at different work — enumerability is a product limit, a missing association is a better rule, an unevaluable exception is a human in the loop. |
| `machine_decidable` | Can an agent reach a defensible *failure* verdict alone? Requires both of the above, enforced by a CHECK constraint and by a Pydantic validator that withdraws the claim rather than asserting the prerequisites. This is the honesty boundary of the product. Note it does not mean certifying compliance: a rule that catches the clear failures is enough. |
| `checkable_in_code` | **Deprecated.** One flag asked both questions above; measured against a human-labelled gold set the two readings agreed 0.204 of the time while both followed the same written rule. Kept for runs before migration 004, NULL after. |
| `confidence` | The extractor's self-calibration, used to route to the critic. |
| `quote` | The verbatim span the obligation was drawn from. Kept, not just checked: it is the one claim a reader would want to verify, and an audit trail that discards its evidence is not one. |
| `trigger_conditions` | Scope and exceptions in one list — scope says whether the clause governs this content, exceptions whether this instance is excused. `trigger_detectable` is about the scope entries only; an exception no agent can evaluate lands on `machine_decidable` instead. Keeping them in one column is a known compromise: see the eval README. |
| `quote_grounded` | Did that span appear in the clause body at extraction time? Presence only, decided by code. Whether it *supports* the statement is the critic's call. |
| `critic_verdict` | `valid` / `not_an_obligation` / `spliced_citation` / `weak_citation` / `should_be_split` / `incomplete`, or NULL if never critiqued. Derived in code from the grounding state plus the critic's four answers, not chosen by the model. Only `not_an_obligation` means the duty is not there; the two citation verdicts keep the duty and condemn the evidence. |
| `superseded_by` | Re-ingest supersedes rather than deletes. History is evidence. |

`obligation_link` is where cross-instrument overlap lands — GDPR Art. 35 and AI
Act Art. 27 cover much of the same ground, and EN 301 549 incorporates WCAG by
reference. Nothing populates it yet.

## Tier 3/4 — working and episodic memory

```
run   workflow, status, input, result, error, cost_usd, started_at, ended_at
step  run_id, parent_id, seq, name, kind, status, model, effort,
      input, output, usage, cost_usd, error, started_at, ended_at
```

`run.status` ∈ `running | awaiting_input | succeeded | failed | cancelled`.
`awaiting_input` is reserved for human-in-the-loop gates (workflows B and C) and
is not yet produced by any workflow.

`step.kind` ∈ `llm | tool | deterministic | gate`. The trace UI colours by kind,
which is how you see at a glance how much of a run was model calls.

`step.usage` stores the full token breakdown including `cache_read_input_tokens`.
That is not bookkeeping — it is how you verify prompt caching is working at all
(see [05 — Model strategy](05-model-strategy.md)).

**Episodic retrieval is not built.** The rows accumulate; nothing queries them by
similarity or recency yet. Drift watch is the first consumer.

### `finding` — what one repository does about one obligation

Added in migration 008. Promised in 001 and empty until workflow C existed;
before that the repository half ran as a script that printed to a terminal,
and its verdicts survived only if someone transcribed them.

```
finding  run_id, obligation_id, repo, revision, captured_at,
         applies, verdict, reasoning,
         absence_means, what_would_breach, agrees_with_prediction, patterns,
         files_searched, hit_count, scope_hits, plan_agreement,
         evidence, citations, citations_grounded, created_at
```

`repo` is a filesystem path at the `source` tier and a base URL at the `dom`
tier: the audited target's identity, whichever kind of thing it is.

`revision` and `captured_at` answer one question between them — *what state
of that target was this verdict reached against?* A checkout has a commit; a
rendered deployment has only the moment it was fetched, so the DOM tier
records that and leaves `revision` NULL (migration 010). Two places need the
answer and would be **wrong** rather than merely vaguer without it: the diff
attributes a moved verdict to the code, the configuration, both or nothing,
and reports `nothing` as instability — so two DOM runs comparing NULL to NULL
would blame the tool for a deployment that changed underneath it. And a
carried human ruling is qualified with `same_revision`, where NULL = NULL
would claim a waiver was signed against the page in front of you.

`verdict` ∈ `satisfied | violated | needs_human | not_applicable`, and a
`CHECK` enforces `verdict = 'not_applicable'` exactly when `applies` is
false. That rule is stated in the audit prompt, where it is a request; here
it is a constraint, so a model that ignores it fails loudly instead of
producing a row that reads as a pass.

Everything after `reasoning` exists so a reader can disagree with the verdict.
`absence_means` is the load-bearing one: it is fixed **before** the search
runs, because a verdict resting on absence cannot be grounded by citation —
there is nothing to quote. A pre-registered prediction plus a re-runnable
search is the substitute, and recording it afterwards would prove nothing.

`citations_grounded` is false when the model cited a snippet that is not in
the file it named. Those rows are kept, like a critic-rejected obligation:
correcting or deleting one destroys the only record of how the auditor failed.

`UNIQUE (run_id, obligation_id)` — one run audits an obligation once. A second
row for the same pair is a double-write, not a second opinion; re-auditing
starts a new run.

## Tier 6 — decision memory

```
decision  subject_type, subject_id, verdict, rationale, decided_by,
          ticket_ref, decided_at
```

**Append-only, enforced in the database:**

```sql
CREATE RULE decision_no_update AS ON UPDATE TO decision DO INSTEAD NOTHING;
CREATE RULE decision_no_delete AS ON DELETE TO decision DO INSTEAD NOTHING;
```

An auditor needs the whole history, including the waiver that was later revoked.
"Current verdict" is therefore a query (`ORDER BY decided_at DESC LIMIT 1`), not
a column. `tests/test_persistence.py` asserts that both UPDATE and DELETE are no-ops.

`subject_id` deliberately has **no foreign key**: a decision must outlive the
obligation it was made about, because re-ingest supersedes obligations and the
audit trail must not be cascaded away.

**Never model-written.** The only writer is `POST /api/decisions`.

### What a ruling about a finding attaches to

`subject_id` points at a finding id, and re-auditing an obligation makes a
**new** finding. So a ruling about a finding used to expire on the next run: a
waived breach came back as though nobody had ever looked at it, and the
precedence above held for exactly one run — the one where it matters least.

The missing concept was the finding's **subject**: `(repo, obligation_id)` —
this repository, this duty. A ruling recorded against any finding with that
subject governs every later finding with the same one. Migration 009 adds the
index and nothing else; the carry is a read-time join
([`app/api/precedence.py`](../../backend/app/api/precedence.py)), so nothing is
written, copied or back-filled and `decision` keeps its append-only rules.

Neither `revision` nor `captured_at` is part of the subject — including
either would mean a ruling never carried past the commit, or the second, it
was made on, which is the bug.

**A carried ruling is not a confirmed one.** A waiver was signed against
evidence a person actually read; if this run cites different lines, that
signature does not cover what is in front of you, and presenting it as though
it did would suppress a real breach under someone else's name. So a carried
ruling always arrives qualified — which finding and run hold the signature,
whether the commit is the same, and whether the citations still match
(`evidence_changed`). Deciding what to do about a stale one is a person's job.
The system's job is to refuse to hide that it is stale.

`repo` is the resolved path, so the same checkout at a different path is a
different subject. The honest key would be the remote URL, which this schema
does not record.

## Tier 5 — procedural memory (not built)

Learned search strategies, written by a reflection step after a successful
evidence hunt: *"for alt-text obligations, grep `<img`, `aria-label`, and the
i18n catalog; skip `__tests__`."*

Deliberately deferred until findings are trustworthy — there is no value in
remembering how to produce unreliable results faster.

**When it lands, it is an injection surface.** Procedural memories are derived
from untrusted repo content. See
[07 — Security and trust](07-security-and-trust.md) before implementing.

## Open questions

- **Instrument versioning.** `source_document` is unique on `(instrument,
  version)`, so WCAG 2.2 → 2.3 is a new row and new clauses. How findings carry
  across a version bump is undecided.
- **Multi-tenant.** No project or tenant column anywhere. Adding one later is a
  migration across every table; worth deciding before findings exist.
- **Embedding dimension** is hardcoded to 384 in the schema and read from config
  in code. Changing the model requires a migration. Fine for now, documented so
  it is not a surprise.

## `assessment` / `assessment_question` — workflow B

Migration 012. An interview narrowing "which obligations apply to us?" by
asking facts only the team knows.

`assessment.candidates` is what the source run contained, fixed at the start.
**The live set is derived**, by subtracting what each answer eliminated, and
is deliberately not a column: two sources of truth for one fact is how a
trace ends up arguing with the result it exists to explain.

`assessment_question` is append-only in the same sense `decision` is — a
trigger refuses to change an answer once given. An answer is a human
statement about the system under assessment, and one that can be quietly
rewritten is not evidence of anything. Changing your mind starts a new
assessment, which leaves the old one readable.

`asks_about` holds the clause conditions, verbatim, that one question was
grouped from. 125 obligations carry 294 conditions in 237 distinct phrasings,
so a model decided which were the same question — and this column is how a
reader checks that rather than taking the narrowing on trust.

Only a **no** eliminates anything. A condition being met rules no duty out,
and `unsure` prunes nothing by design: a tool that narrows an audit on the
strength of "I'm not sure" is worse than one that asks again.
