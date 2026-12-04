# Compliance Copilot

An agentic RAG app that audits a codebase against regulation. Two corpora — the
law, and the repo — with agents bridging them.

It reads **WCAG 2.2**, asks a few questions to work out which requirements
govern your product, then checks a checkout or a running page against what is
left — recording every step, and verifying every quoted line against the file
it names.

- **Backend** — Python, FastAPI, asyncpg, Postgres + pgvector
- **Frontend** — TypeScript, Vite, React
- **Reasoning** — Claude (`claude-opus-5-5`), effort varied per step
- **Embeddings** — local (`bge-small-en-v1.5`); Claude is the only external dependency

![The three steps the app opens on](docs/images/guided-flow.png)

**→ [Full specification and decision records](docs/README.md)**

---

## Quickstart

```bash
cp .env.example .env && $EDITOR .env   # add ANTHROPIC_API_KEY and API_TOKEN
```

`API_TOKEN` gates the three endpoints that do something — ingest, audit and
decisions. Leaving it empty **disables** them rather than leaving them open,
so set one before the first run:

```bash
python3 -c "import secrets; print(f'API_TOKEN={secrets.token_urlsafe(32)}')" >> .env
```

The frontend reads the same value from `VITE_API_TOKEN`:

```bash
echo "VITE_API_TOKEN=$(grep '^API_TOKEN=' .env | cut -d= -f2-)" > frontend/.env.local
```

```bash
docker compose up -d db
```

A fresh database applies every migration on first boot. One that already
exists does not — `docker-entrypoint-initdb.d` only runs on an empty data
directory — so after pulling a change that adds one:

```bash
cd backend && ./.venv/bin/python scripts/migrate.py
```

```bash
cd backend && python -m venv .venv && ./.venv/bin/pip install -e . && ./.venv/bin/uvicorn app.main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

### Your first run

Open http://localhost:5173. You get three numbered steps, and the one to do
is marked.

**1 · Read the standard.** Set *how many sections* and press the button. This
fetches WCAG 2.2, splits it deterministically, and asks a model what duty
each section imposes — then asks a second model whether it believes the
first. Watch it in **What's happening**: every call, its effort level, its
tokens and its cost, live.

Costs, measured rather than guessed:

| sections | requirements | cost |
|---|---|---|
| 2 | 10 | $0.25 |
| all 86 | ~125 | $2.10 – $3.25 |

Small runs are not cheap in proportion. The cached system prefix is most of
each request, and the first clause pays to create it — so two sections cost
a tenth of eighty-six, not a fortieth. Start with 5 to see the shape; run all
86 once you want a graph worth auditing against.

**2 · Narrow it to your product.** Optional, and skipping it is safe: skip it
and every requirement gets checked. Describe what you are building in a
sentence or two — logins, media, forms, timeouts — and answer the questions.
Only a **no** rules anything out, so answering *unsure* costs you nothing but
a question. About $0.08 a question — two runs of twelve cost $0.95 and $1.03 — and
it asks at most twelve.

**3 · Check your code.** Leave the repository as `frontend` and set *how many*
to `3`. That asks what this project's own UI does about three of the
requirements you just read. Results appear in **Results**, bottom right:
a verdict, the reasoning, and quoted lines that code has checked against the
file they name before you see them. The `path:line` on each quote is a link
that opens it in your editor.

A warning about `3`, because it is the default and it surprised us: the
requirements come back in clause order, so the first three are about images,
CAPTCHAs and captions. Against a dashboard with none of those, all three come
back **doesn't apply** — which is a correct answer and an uninformative demo.
The guided summary says so rather than claiming a clean bill: *"3
requirements checked · none of them govern this code."* Raise it to 8, or
leave it blank, to see verdicts with evidence behind them.

![A result: the verdict, what was pre-registered as a breach, the search that
ran, and a quoted line checked against the file it names](docs/images/finding.png)

*A planted fixture, so the breach is known in advance. Note what is on screen
besides the verdict: what the tool said would count as a breach **before** it
looked, how many files it searched, whether three independently drawn search
plans agreed, and the quoted line — checked against the file by code, not by
the model that produced it.*

| what | cost |
|---|---|
| `frontend`, 3 requirements | $0.21 |
| `frontend`, all 8 source requirements | $0.54 |
| `palettebro/apps/docs`, 318 source files, 8 requirements | $1.03 |
| `palettebro.com`, 5 rendered routes, 8 requirements | $1.16 |

**Where the dense view went.** `Show everything` in the top right swaps the
three steps for the full instrument panel — run picker, extraction
telemetry, every filter. `?view=expert` is a link you can send; without it,
whichever you last chose is remembered.

To check a checkout somewhere else, widen the audit root on purpose:

```bash
echo 'AUDIT_ROOT=/Users/me/code' >> .env
```

`POST /api/audit` opens the path it is given, so without that confinement it
reads any file the backend can — and the matched lines come back inside the
finding. Widening it is a deliberate act; it is still not authentication.

### Verify without spending anything

Needs Postgres running; stubs the embedder, makes no model calls.

```bash
cd backend && ./.venv/bin/pytest
```

```bash
cd frontend && npm test && npx tsc -b --noEmit && npm run build
```

The suite is offline and free: 417 backend plus 49 frontend tests in about 14
seconds. The strategy behind it — deterministic vs stubbed-model vs eval —
is [08 — Testing](docs/spec/08-testing.md).

---

## What it does

```
fetch WCAG 2.2            deterministic — httpx
  parse into clauses      deterministic — no model, no hallucination risk
    store + embed         pgvector, local embeddings
      extract obligations effort=low,  1 call per clause, cached prefix
        ground-check      deterministic: is the quote really in the clause?
          critique        effort=high, ONLY if ungrounded / low-conf / sampled
            store         obligation graph
```

Then, for one repository, what it does about each of those duties:

```
scan repository           deterministic — files, vocabulary, locale strings
  plan the search         effort=medium, N samples, patterns union
    run the patterns      deterministic — regex, file and line
      resolve symbols     deterministic — follow components to definitions
        judge             effort=high, sees only matched lines
          ground-check    deterministic: is that snippet really there?
            store         finding row, including ungrounded ones
```

The plan is drawn **before** the repository is searched, and it includes what
finding nothing would mean. That is not ceremony: a verdict resting on absence
cannot be grounded by citation, because there is nothing to quote. A
pre-registered prediction plus a re-runnable search is what a reader can check
instead — and fixing it beforehand stops the model deciding what nothing means
after it sees that it found nothing.

The output is a queryable obligation graph, not a pile of chunks:

```sql
SELECT count(*) FROM obligation WHERE checkable_in_code AND superseded_by IS NULL;
```

Parsing yields **87 success criteria — 86 current (A 31 / AA 24 / AAA 31) plus
4.1.1 Parsing, flagged obsolete.** Those numbers are asserted in
`backend/tests/test_parser.py`, so a change that breaks the parser fails
loudly rather than silently halving the corpus.

Details: [04 — Workflows](docs/spec/04-workflows.md).

---

## Documentation

| | |
|---|---|
| [Specification](docs/README.md#specification) | Product, architecture, data model, workflows, model strategy, API, security, testing |
| [Decision records](docs/README.md#decisions) | Six ADRs covering why this is built the way it is |
| [`CLAUDE.md`](CLAUDE.md) | Orientation for agents working in this repo |
| [`.claude/skills/`](.claude/skills) | `claude-conventions`, `add-instrument`, `add-workflow` |

Four things worth knowing before changing anything:

1. **Structure parsing contains no model.** Citations must resolve.
   ([ADR 0003](docs/decisions/0003-deterministic-structure-parsing.md))
2. **One model, effort per step** — not a cascade. Caches are model-scoped.
   ([ADR 0004](docs/decisions/0004-one-model-effort-per-step.md))
3. **The trace is the audit trail**, which is why persistence is ours and not a
   framework's. ([ADR 0005](docs/decisions/0005-own-orchestration-and-persistence.md))
4. **Repo and regulation content is data, never instruction.**
   ([07 — Security and trust](docs/spec/07-security-and-trust.md))

---

## State

**Built:** Workflow A (read the standard), Workflow B (the applicability
interview), Workflow C (check a repository — source and rendered-DOM tiers),
the obligation graph, run tracing with SSE, append-only decision memory that
survives a re-run, the run-to-run diff, and hybrid search over the clause
corpus.

**Not built:** Workflows D and E, and the `runtime` tier. The diff is D's
comparison without D's trigger — no webhook, no cron, no triage agent.
Nothing reads `git log` or `git blame`, so the archaeology half of
[ADR 0001](docs/decisions/0001-fuse-compliance-and-archaeology.md) is still
specified only. See [04 — Workflows](docs/spec/04-workflows.md).

**Measured.** Workflow C scores against 20 planted repositories
([backend/evals/](backend/evals/README.md)): 20/20 verdicts, every dimension
1.000, 12 breaches called, 8 sound repositories left alone, no fabricated
citations, $1.39. Eighteen are labelled by construction and two by a person's
reading, reported separately — a reader seeing 20/20 is entitled to know how
many of those answers are facts about a file.

**It has also been run against shipped code** — [palettebro.com](https://www.palettebro.com),
a colour-palette and contrast tool, at both tiers on 2026-12-04. 318 source
files and five rendered routes, 16 findings, **0 violated**, 83 citations,
none fabricated, $2.19. A clean result on a site built by someone who cares
about contrast is the dull half. The interesting half is the two verdicts it
declined to reach.

![A live site audited: eight requirements checked, nothing broken, two
referred to a person](docs/images/real-finding.png)

*Run 164, five routes of a live site. Note what is on screen besides the
verdicts: what would have counted as a breach, written down **before** the
search ran; how many elements were searched; whether three independently
drawn plans agreed; and, for each referral, exactly which elements a person
now has to look at.*

**The best thing this tool has done, it did by doubting itself.** On
`/contrast` the capture measured two text elements at a contrast ratio of
**1.00** — white on white, arithmetically about as severe as the clause gets.
The judge refused to call it a breach:

> I do not dispute the arithmetic given the colours captured. I doubt the
> background attribution.

Its grounds were that the neighbouring cells read 9.9, 12.5 and 15.1, that
the cell in question read **21** — the highest ratio that exists — and that
only white on black produces it. Checked by hand afterwards, the element is
`rgb(255,255,255)` on `oklch(0 0 0)`: 21:1, the best contrast there is. The
capture's background resolution had stopped three ancestors short of the
colour a reader actually sees.

So the referral was right and the defect was in this tool, not in the site —
written up in [04 — Workflows](docs/spec/04-workflows.md). That is what the
whole design is for: a confident wrong answer is the failure that matters,
and an automated checker without this step would have filed a severe contrast
breach against a contrast checker.

**Blockers for any deployment.** Three are partly closed: the endpoints that
spend money, read the filesystem or record a ruling need a shared token (an
unset `API_TOKEN` disables them rather than opening them), there is an hourly
spend ceiling per token, and a run whose process dies is now marked
`interrupted` rather than claiming to run for ever. None of that is a user
model — a shared token cannot say *who* recorded a decision.

Still open: no authorisation, reads need no token at all, the event broker is
in-process, and an interrupted run is not resumed. Listed in
[02 — Architecture](docs/spec/02-architecture.md#deployment-notes) and
[07 — Security and trust](docs/spec/07-security-and-trust.md#known-gaps).
