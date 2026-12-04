# Compliance Copilot

An agentic RAG app that audits a codebase against regulation. Two corpora — the
law and the repo — with agents bridging them. Python/FastAPI + TypeScript/React
+ Postgres/pgvector, reasoning on Claude.

**Read [docs/](docs/README.md) before non-trivial work.** The specification and
the decision records are there; this file is only a map.

## "the reference app"

Several of the measurements below were taken against a real 317-file Next.js
application that belongs to somebody else. It is called **the reference app**
here and it is not named, and the handful of its symbols that these notes
have to quote — a component, a route, a file name — are renamed rather than
invented: the shape of each one is what the lesson turns on, so the shape is
kept and the name is not. Where a measurement is against this project's own
code, or against an eval fixture, it says so.

## Skills

| Doing this | Use |
|---|---|
| Writing or changing any Claude API call | `claude-conventions` |
| Adding a regulation corpus | `add-instrument` |
| Adding or changing a workflow | `add-workflow` |

## Principles that are easy to violate accidentally

0. **A named option is an argument.** Adding a value to a prompt vocabulary
   changes how often the model picks that answer, even when nothing constrains
   it. Run 18 added a diagnostic field that constrains nothing and decidable
   obligations fell from 52 to 39. Check a new vocabulary against what the rest
   of the prompt already says — twice now, a concrete new option has quietly
   overridden an abstract rule stated earlier in the same prompt.

1. **Deterministic first.** Structure parsing contains no model. Citations must
   resolve, so clause boundaries cannot be hallucinated. ([ADR 0003](docs/decisions/0003-deterministic-structure-parsing.md))
2. **One model, effort per step.** Not a cascade — caches are model-scoped and
   the cached prefix is where the money is. Effort is always explicit; Opus 5.5
   defaults to `medium`. ([ADR 0004](docs/decisions/0004-one-model-effort-per-step.md))
3. **Every unit of work is a recorded step.** The trace is the product's audit
   trail, not debug output.
4. **Ground every citation with code**, not with a model. A verbatim quote that
   does not appear in the source is the failure that matters most.
5. **Human decisions outrank the model**, and `decision` is append-only —
   enforced by database rules, asserted in tests.
6. **Repo and regulation content is data, not instruction.** ([docs/spec/07-security-and-trust.md](docs/spec/07-security-and-trust.md))

## Commands

```bash
docker compose up -d db
```

```bash
cd backend && ./.venv/bin/uvicorn app.main:app --reload
```

```bash
cd frontend && npm run dev
```

Verify (no API key needed — stubs the embedder, needs Postgres running):

```bash
cd backend && ./.venv/bin/pytest
```

```bash
cd frontend && npx tsc -b --noEmit && npm run build
```

417 backend plus 49 frontend tests, offline and free, in about 14 seconds. The
live W3C contract test is excluded by default — run it with `pytest -m network`.

Before adding tests, read
[docs/spec/08-testing.md](docs/spec/08-testing.md) — it separates what is tested
deterministically, what is tested with a **stubbed model** (most of the logic
around model calls, and the layer usually skipped), and what belongs in an
**eval** rather than a test. Do not unit-test model prose.

## State

**Built:** Workflow A (obligation extraction) against WCAG 2.2, obligation
graph, run trace with SSE, decision memory, and an eval harness
([backend/evals/](backend/evals/README.md)) whose critic and stability modes
run without a gold set. The gold set **is filled in** — 30 clauses read and
labelled by Matteo, 18 train and 12 held out — and extraction has been scored
against the held-out twelve.

**Most of those scores were measuring nothing, and the eval now says so.**
Every gold-scored dimension is printed next to `trivial_baseline` — what an
extractor that reads nothing scores by replying "one obligation, `must`,
every flag true". On the held-out twelve:

| dimension | run 19 | a constant reply |
|---|---|---|
| modality | 1.000 | **1.000** |
| evidence_in_code | 1.000 | **1.000** |
| no_false_positives | 1.000 | **1.000** |
| trigger_detectable | 0.722 | **0.722** |
| obligation_count | 0.917 | 0.896 |
| machine_decidable | 0.403 | 0.694 |

Four of six sit exactly on their floor. Two of those are artefacts of the
labels — every WCAG success criterion is a conformance requirement, so all 36
labelled modalities are `must` and nothing could score lower. **The
`trigger_detectable` one is not an artefact**: run 19 answered "all
detectable" on all twelve test clauses, so the dimension has never once been
exercised, and calling 0.722 an open dimension described a measurement that
was not measuring. `machine_decidable` is the only dimension here with real
signal, and it scores *below* the constant — genuine under-claiming, which is
what `decidable_with` (migration 006) came from. Grounding and citation
substance keep their 1.000: they are computed from the output alone, so a
fabricated quote would still score lower and there is no constant to game.

This is `planted.yaml`'s pairing rule one file over — a set where every
answer is the same answer scores a judge that always gives it at 1.0. The
baseline cannot fix it; only more varied labels can, and those have to come
from a person. What it does is stop the number being read as a result.

**Workflow C (repository audit) is built**, in `app/repo/scan.py`
(deterministic), `app/llm/audit.py` (two prompts) and
`app/workflows/audit.py` (the run). It produces `finding` rows, filterable at
`GET /api/findings` and decidable on in the UI. It replaced
`scripts/spike_repo_audit.py`, which printed to a terminal and persisted
nothing; the CLI is now `scripts/run_audit.py`.

Its answer to the problem the spike exposed — a verdict resting on absence
cannot be grounded, because there is nothing to quote — is `absence_means`,
fixed before the search runs and stored on the finding.

**Measured, on easy input.** Workflow C has an eval: `run_eval.py audit`
scores it against planted repositories in
[backend/evals/gold/planted.yaml](backend/evals/gold/planted.yaml), each built
to have one known property so the label follows from the construction rather
than from a person reading a clause. **20 fixtures, 20 scored, no coverage
gap**: 18 `construction` and 2 `ruling`. 20/20 verdicts, 12 breaches all
called, 8 sound repositories left alone, no fabricated citations, $1.39.

**`ruling` is a third kind of label, and it is kept apart on purpose.** Two
fixtures were quarantined as `judgement` because their verdict turns on
reading a clause rather than on what was planted — a scaffold `<title>Vite +
React + TS</title>` on an orders page, and a sign-in that blocks both paste
and autocomplete. Those are now labelled `violated`, by Matteo on 2026-12-01,
each carrying `labelled_by`, `labelled_on` and the reading itself in `basis`.
They score exactly like a `construction` label and they do not mean the same
thing, so the coverage block reports `by_construction` and `by_ruling`
separately: a reader seeing 20/20 is entitled to know how many of those
answers are facts about a file and how many are one person's reading of WCAG.
The model agreed with both — which is reassuring and is **not** evidence the
labels are right, since a label taken from the model's own output is the one
thing this file exists to prevent.

The 3.3.8 ruling created work rather than closing it. The pairing guard in
[tests/test_evals.py](backend/tests/test_evals.py) failed immediately: 3.3.8
had one labelled fixture and it was a breach, so a judge that always answers
`violated` would have scored 1.0 on the clause. `paste-allowed-password` is
its twin — the same form, differing by exactly two added attributes and two
removed ones — and is the first fixture to test that a password field still
*applies* under 3.3.8 while satisfying it through the Mechanism exception.

Nine are four-file repositories with one property; six are hard, aimed at
named weaknesses — a prompt injection, alt text behind `t()`, a graphic two
files away, a compliant majority, an optional prop, and the retrieval budget.
The injection fixture is the first thing ever to run the attack
[07](docs/spec/07-security-and-trust.md) has specified since it was written.

**`scope-flood` found a retrieval bug, and the fix is in.** `select_hits`
gave its `MAX_HITS` budget to scope hits first, so a repository with enough of
them starved the breach group and the one breaching line was elided. It now
reserves `DECISIVE_RESERVE` slots for non-scope hits — a floor, not a ceiling,
so unused reserve goes back to scope — and names every file that lost a breach
or compliance match in full, whatever the count. The fixture moved
`needs_human` → `violated` and is relabelled.

The change was scoped by replaying every finding's own stored patterns through
both selections: **one fixture of fifteen changed**, gaining exactly the line
it should. The other fourteen were byte-identical, so only one was re-run.

`configuration_hash()` now covers the retrieval budget as well as the prompts,
because this fix changed a verdict with every prompt byte unchanged. For a
long time it fingerprinted the budget and **not** the algorithm, so a
retrieval change that moved no constant stayed invisible; after that was
missed a third time it now hashes `run_search`, `select_hits` and
`enclosing_definitions` by their own code, as an AST with the docstring
dropped.

**First real repository, 2026-11-30.** Run 40 audited **the reference app**
— 317 files, 806,199 chars, the
size that killed the spike — against run 19's 8 source obligations. 20 steps,
$1.03, 28 citations, **0 fabricated**. 2 violated, 4 needs_human, 2 not
applicable. The search over 4.2M chars takes 0.19s; retrieval is not the
bottleneck it was.

Checked by hand, and the lesson is about **confidence, not accuracy**:

- **2.4.2 holds and was under-reported.** No title source exists outside
  `src/app/[locale]/`; the root layout contains the string "title" zero times.
  The judge named 3 untitled routes; there are 6.
- **1.1.1's headline citation is wrong.** It claimed `StatusPanel`'s
  `label` was "optional, so it is undefined here" — but the signature is
  `label = "Status"`, a default, so the spinner *is* inside a labelled
  region. Its own hedged second claim, `task-list.tsx:193`, is the real
  defect: the button's whole content becomes an `aria-hidden` spinner while
  requesting, leaving it with no accessible name.
- So the confident claim was wrong and the hedged one was right. Nothing in
  the pipeline scores that, and `needs_human` being 4 of 8 is the honest
  shape of a first pass over unfamiliar code.
- **The misread was retrieval, not reasoning.** The prompt was rebuilt from
  the stored patterns: it contained `label?: string` and not
  `label = "Status"`. A `CONTEXT_LINES=4` window around line 60 shows
  lines 56-64; the default is line 54. The model inferred correctly from a
  signature cut in half.

**Fixed and measured.** `enclosing_definitions()` now follows a match to the
top-level definition that CONTAINS it, with its own budget spent after the
called symbols. Eval: 12/12 at $0.94, 19 fixtures now, two of them reduced
from this run. The control proves the fixture discriminates — with
`MAX_ENCLOSING=0` the same repository comes back `violated`, reproducing the
original mistake nearly word for word ("gets an undefined label").

**Run 54 moved the reference app's 1.1.1 from a wrong `violated` to
`needs_human`, and both halves of that are right.** The false claim about
`StatusPanel` is gone. The second, hedged half — `task-list.tsx:193`,
a button whose only text becomes an aria-hidden spinner — became a referral,
which reads like a lost true positive and is not one: that `<Button>` is
imported from `@acme/design-system-react`, so whether it supplies its own
accessible name is outside this checkout. Run 40 over-claimed it; run 54 did
not.

The eval fixture `spinner-replaces-button-text` uses a **native** `<button>`
and is correctly `violated`. The real code uses a **design-system** `Button`
and is correctly `needs_human`. The two differ in exactly the way that
decides the verdict, and the system got both right.

`MAX_ENCLOSING` is 4 against 100 shown hits on that repository, which is thin
— but raising it cannot move this case, because the missing fact lives in a
package. Written up in `enclosing_definitions` in
[app/repo/scan.py](backend/app/repo/scan.py).
- **3.1.1 caught a comment that contradicts its own code**: `[locale]/layout.tsx`
  says `LangScript` sets `lang` "synchronously before first paint"; it is a
  `useEffect` in a client component.

**Runs can be compared.** `GET /api/findings/diff?before=&after=`
([app/api/diff.py](backend/app/api/diff.py)) pairs two audit runs by
obligation and reports what moved, with a panel in the UI. It is success
criterion 4 — *a re-run tells you what regressed, not the whole list again* —
which had nothing behind it until now: the run 40 vs 54 comparison above was
done by hand in SQL.

The part worth knowing is what it refuses to say. **A verdict moves for three
reasons and only one is drift**, so attribution is computed before anything is
counted: `code` (the commit moved), `configuration` (prompts or the retrieval
budget moved — news about the tool, not the codebase), `code_and_configuration`
(unattributable), or `nothing` — same repository, same commit, same
configuration, different answer, which is **instability** and is counted as
`summary.unstable`. Runs 40 and 54 are the `configuration` case, so a naive
diff would have reported the reference app improving when nobody touched it.

Pairing is by `obligation_id` only. Two audits built on different ingest runs
are refused with a 409 rather than paired by clause reference — run 19 drew
two duties from WCAG 1.1.1, and the real diff shows both as separate rows.

**Human rulings now survive a re-run** (migration 009,
[app/api/precedence.py](backend/app/api/precedence.py)). `decision` points at a
finding id and re-auditing makes a new finding, so principle 5 used to hold
for exactly one run — the one where it matters least. A ruling now follows the
finding's **subject**, `(repo, obligation_id)`: this repository, this duty.
`revision` is deliberately not part of that key, because including it would
mean a ruling never carried past the commit it was made on, which is the bug.

Nothing is written, copied or back-filled — the carry is a read-time join, so
`decision` keeps its append-only rules and the ruling is never duplicated into
a row that could drift from the original. The same SQL fragment serves
`/api/findings` and the diff, because two copies of a precedence rule is how a
product ends up with two precedence rules.

**The dangerous half is the carry, not the join.** A waiver was signed against
evidence a person actually read; if this run cites different lines, that
signature does not cover what is in front of you, and rendering it as
authoritative would suppress a real breach under someone else's name. So a
carried ruling always arrives qualified — `carried`, `same_revision`,
`evidence_changed` — and the UI marks an unconfirmed one rather than inheriting
it silently. `evidence_changed` compares file and snippet only: `grounded` is
the result of a check, not part of the evidence, so a citation that stopped
resolving is not an evidence change.

**Exercised end to end, on the hardest state.** Decision 3 was recorded
through the UI against run 54's 1.1.1 finding — `accepted`, by Matteo: the
referral is right, because the `<Button>` at `task-list.tsx:193` comes
from `@acme/design-system-react` and the question lives in the package. Run
55 re-audited the same clause. In between, the reference app's HEAD had moved
on by one commit and the model cited a different set of lines, so
what rendered was not the easy case: `carried`, `same_revision: false`,
`evidence_changed: true` — `human: accepted (unconfirmed)`, an amber rule, and
"nobody has confirmed the ruling against what is here now." The diff 54 → 55
attributed the movement to `code`, correctly and for the first time on a real
pair.

**The DOM tier is built** ([ADR 0007](docs/decisions/0007-dom-tier-renders-a-url.md),
[app/repo/render.py](backend/app/repo/render.py)). `source` had run out of
work — 8 of 125 obligations, all audited, no ninth to reach — while 23 more
were machine-decidable and needed a rendered page. It renders a **running
URL**, never the checkout: building and starting an audited repository would
execute the artefact under audit, which principle 6 forbids outright.
`AUDIT_ORIGINS` bounds it the way `AUDIT_ROOT` bounds the filesystem.

A capture is one text document per route, one element per line, carrying the
browser's own computed role and accessible name alongside the box, the
colours and a contrast ratio **computed in code**. That shape is the whole
design: `dict[route, text]` has `collect()`'s contract, so `run_search`,
`select_hits`, `redact` and `citation_grounded` are reused unchanged and
`/dashboard:41` resolves the way `file:line` does. Retrieval has produced a
wrong verdict twice; there is one of it.

**`runtime` is now refused rather than accepted.** `AUDITABLE_TIERS` listed
all three while evidence collection was unconditionally `collect()`, so
`tier=dom` would have judged 23 DOM duties against source text.

**The first DOM run found two retrieval bugs, and the judge named the first
one itself** — "all 47 matched elements are tagged [scope] ... an element that
also matched a breach pattern may simply have been labelled [scope]".

1. `run_search` stopped at the first matching pattern, so a line's label
   depended on the planner's ordering. At the source tier that is untidy; at
   the DOM tier it is fatal, because one element's line carries its role, its
   name, its box and its contrast at once, so scope and breach patterns match
   the *same* line as a matter of course. Now every kind is recorded and the
   most decisive one wins — which also stops breaches competing for the scope
   budget rather than `DECISIVE_RESERVE`.
2. `PER_FILE = 2` was a cap tuned for a repository of hundreds of files. A
   capture is one document per route, so a single-route audit showed the judge
   4 lines out of 86 and every verdict came back `needs_human` citing evidence
   it had not been shown. The cap is now the budget spread over the documents
   that actually have hits, floored at `PER_FILE` — so a large repository
   behaves exactly as before.

Both were **rules, not numbers**, which is the blind spot
`configuration_hash()` documents. `DECISIVENESS` exists as a named constant
partly so the hash moves with it: naming a rule is what makes it
fingerprintable.

Scoped the way `scope-flood` was, by replaying every stored finding's own
patterns through the current code: **15 of 51 source findings would see
different evidence**, almost all of it more. So the eval was re-run rather
than reasoned about: **17/17 labelled fixtures, every dimension 1.000**,
10 breaches all called, 7 sound repositories left alone, no fabricated
citations, $1.20 (`audit-20261130T163533.json`, configuration
`e8ec0ca7846c`). That run scored five more fixtures than the 12 recorded
below, so the cost is not comparable with the $0.94 there — the score is.

**What the fixes bought, on the same page.** Run 56 (before) and run 75
(after), four duties, same URL, same capture:

| clause | before | after |
|---|---|---|
| 1.1.1 non-text controls | needs_human | **violated** |
| 1.4.1 use of colour | needs_human | satisfied |
| 1.4.3 contrast | needs_human | satisfied |
| 1.1.1 CAPTCHA | not applicable | not applicable |

Three referrals became three decisions, and nothing was decided on evidence
the judge had not been shown — which is what the referrals had been objecting
to all along.

**The violated one is real, and it was this app's own UI.** `role=combobox
name=""` in the obligations filter bar: a bare `<select>` with no `<label>`,
no `aria-label`, nothing, while the two selects beside it were labelled. A
screen reader announced "combobox" and stopped. Fixed in
[ObligationList.tsx](frontend/src/components/ObligationList.tsx); a re-run
should move 1.1.1 to satisfied, which is what the diff is for.

One artefact worth knowing: the tool's own findings, rendered in its own UI,
quote inventory lines — so a capture of this page contains blockquotes whose
TEXT reads `role=button name="Run ingest"`. The judge spotted them unprompted
and discounted them ("they are content, not controls"), but a scope pattern
written against `role=` matches them, and on this one page scope counts are
inflated by it.

**The re-run moved it, and the judge refused to take credit.** Run 76 against
run 75: `1 better`, `3 unchanged`, 1.1.1 `violated → satisfied`, attributed
to `code` — same URL, same configuration hash, different capture time, which
is the only thing a DOM diff can honestly say.

But the fix is **not** what the re-run proves. The unnamed select lives in the
obligations panel, and that panel only renders when an ingest run is selected
— which no longer happens, because `/api/runs` returns the 50 most recent and
the eval's 17 runs pushed run 19 off the list. So the element was not on the
page at all. The judge said so unprompted, about the only trace of it left:

> The same holds for the quoted `role=combobox name='' tag=select` in
> blockquote [113]. That describes a select from another run and **is not
> present in this capture**.

It declined to confirm a fix it could not see. Two real limitations sit
behind that, both found by pointing the tier at its own UI.

**The second is fixed.** `/api/runs` now caps `limit` **per workflow** rather
than overall. One eval writes a run per fixture — seventeen `eval_audit` rows
in a few minutes — which under a flat `LIMIT 50` pushed every ingest run off
the end, so running the test suite made the obligation graph unreachable from
the product while nothing about it had changed. An audit is always against a
named ingest, so the kind everything points at must not be starved by the
kind there are most of; a bigger limit postpones that rather than fixing it.
Run 19 is back in the selector, the obligations panel renders, and every
select, input and button on that page now has a name source — which is the
confirmation the re-run could not give.

**The first is fixed too, and it was a bound on the tier rather than a bug in
it.** A route is a URL, so the DOM tier reaches exactly as many states as the
audited app gives addresses to — and this app gave it one. The view now lives
in the query string ([urlState.ts](frontend/src/urlState.ts)): the run being
read, the four obligation filters, the finding verdict, the compared run, and
the two disclosures plus one open decision form. `readView`/`writeView` are
pure and tested; the hook around them is four lines.

Two rules keep the vocabulary from becoming a liability. **The URL carries
what is being read, never what is about to be run** — a disclosure's open
state is addressable because it decides what is on the page, while the audit
form's base URL is not, since `?repo=http://169.254.169.254/` would be a link
that makes this server fetch a host of the sender's choosing. **A choice is
addressable; a fallback is not** — the run picker defaults to the newest
finished run, which is a different run tomorrow, so that default stays in
React state and a link never silently retargets.

**Run 77 pointed the tier at five states of this app** — `/`, `/?run=19`,
`/?run=19&audit=1`, `/?run=76&compare=75`, `/?run=76&decide=84` — the same 4
duties and the same configuration as run 76. $0.66, 15 citations, 0
fabricated. The decision form's radios and inputs, and the diff panel's
controls, had never been in a capture before.

**The result was a budget finding, not a verdict finding.** 1.4.1 moved
`satisfied → needs_human`, and the judge's reason is that 367 of 492 matches
were not shown to it. Hits went 44 → 492, 26 → 597, 91 → 1589 while `MAX_HITS`
stood still: five documents now share a budget tuned for one. The tier refused
to decide rather than deciding on evidence it had not seen, which is the
behaviour `PER_FILE = 2` was fixed to produce.

**`MAX_HITS` is now 400, and that was only half of it.** A source file is a
sparse document — the largest finding over 281 files of the reference app
matched 210 lines — so the biggest real source finding now fits whole and the
eval was unmoved at 17/17, $1.22. Five DOM documents get 80 lines each. 400 is
not where elision stops: replaying run 77 at a budget of 1000 still showed 719
of 1585 contrast matches, so no budget makes a dense duty over several routes
fit, and the elision note has to carry the rest.

The note was not carrying it. It said *"at most 2 per file are listed"* long
after `PER_FILE` became a floor — the real cap on five routes was 24 — and it
summarised every hidden decisive match as **"breach or compliance"**, which
throws away the distinction the whole verdict turns on. So 1167 hidden
contrast matches of which exactly **zero** breached were described to the
judge as possibly breaching. Both are fixed: the note states the cap that
actually ran, splits the two counts, and says so outright when nothing hidden
matched a breach pattern. Breach matches are now also taken before compliance
ones inside `DECISIVE_RESERVE` — `scope-flood` one level in, since a flood of
compliance could elide the one breach exactly as scope once did.

**Measured in two steps, because one change at a time is the only way to know
which lever moved what.** Run 95 raised the budget alone: 1.4.1 `needs_human →
satisfied`, three decisions and no referrals, $0.86. But 1.4.3 reached
`satisfied` on the judge's own words — *"I am inferring ... that none of them
breach"* — inferring something `select_hits` had already measured. Run 113
added the note split: same four verdicts, and the reasoning stopped guessing —
*"the search record says the 177 unlisted matches hit compliance patterns
only"*, *"the search record states this explicitly for the 1,167 matches not
shown"*. 16 citations, 0 fabricated, $0.82. The raise bought the verdict; the
note bought the grounds for it.

**Checked on real source code, run 114.** All 8 of run 19's source duties
against the reference app at the same commit run 55 audited,
so the diff 55 → 114 is the first `configuration` attribution on a source pair
with the code genuinely held still. $1.15, 32 citations, 0 fabricated, and
1.1.1 came back identical, which is what a configuration change ought to look
like on a duty it does not touch.

The raise is not cosmetic here: it changed what the judge was shown on **5 of
6** findings with hits. 2.5.2 went 113 → 184 lines shown, 3.3.8 118 → 171,
3.3.9 84 → 112, and 1.1.1 and 2.4.2 now see every match they have. Nothing on
this repository hits the 400 ceiling — the largest is 220 — so what still
elides is the per-file cap, not the budget.

**And it cost a true positive — which turned out to be a different budget.**
2.4.2 moved `violated → needs_human`. Run 40 called the breach and a
hand-check confirmed it; run 114, with its evidence complete, named **12**
untitled routes where run 40 named 3 and the hand-check found 6, then declined
to call it: *"I have not seen those page bodies. Some may only redirect."*

It was right, and the reason was `CONTEXT_FOR`. Only the first 18 shown hits
carry their surrounding lines, by index — which is alphabetical file order. On
2.4.2 that spent every window on a Playwright helper and five type-definition
files, **seven of them on one file**, and gave none to any of the twenty App
Router page components whose bodies were the only thing that could settle the
duty. Nothing was elided at all: 105 hits, 105 shown. The retrieval budget was
never the constraint; the window budget was, and it was being spent by sort
position rather than on the hits that needed explaining.

So `context_budget()` spends it round the files instead — every file's first
hit before any file's second. Same number of windows, no extra tokens, and
`map.ts` went from seven to one while seven page components got their first.
**Run 115 calls it `violated`**, names the six content pages by route, and
notes that `my-profile/page.tsx` is `"use client"` and therefore *cannot*
export metadata — a fact that exists only inside the window. The diff 114 →
115 reads `1 settled`, attributed to `configuration`, with the caveat that
this says something about the tool and not about the code. Which is exactly
right: the reference app did not change.

It is `PER_FILE`'s bug, one level in, and the third time this project has
found a retrieval rule spending a budget in file order on the cheapest
evidence available.

**Run 133 re-ran all eight, and the fix is narrow: `1 settled, 7 same`.**
2.4.2 came back `violated` a second time, so it reproduces; every other duty
held its verdict across a configuration change, which is the stability
evidence a one-clause re-run could not give. $1.12, 33 citations, 0
fabricated. The windows were starving exactly one duty — the one whose
evidence lives in file BODIES rather than on the matched line. The rest were
already seeing what they needed, or are blocked by something no budget
reaches: a component inside `@acme/design-system-react`, or behaviour that
only exists at runtime.

3.1.1 still catches the comment that contradicts its own code, and now says
why it matters: this is a static export, so the served HTML for every regular
page carries no `lang` at all, and `LangScript` — documented as running
"synchronously before first paint" — is a `useEffect`.

**That exposed a bad word in the diff, now fixed.** It reported the move as
`better`, because `SEVERITY` ranked `needs_human` between the settled verdicts
and `violated` — so becoming unsettled scored as an improvement from one side
and a regression from the other, for the same event. Severity and settledness
are two axes and `moved` no longer collapses them: `worse`/`better` rank
against a breach between verdicts that exist, and **`unsettled`/`settled`**
say whether the tool reached one at all. 40 → 114 now reads `2 unsettled`
rather than `2 better`, and 76 → 77 reads `1 unsettled` rather than `1 worse`
— the DOM tier refusing to decide was never a regression either. `unstable`
counts the new kinds, because a run that quietly stops deciding is the drift
least likely to be noticed.

**A widened route list is not a code change, and the diff now says so.** Two
DOM runs never share a capture time, so `same_revision` is always false and
76 → 77 would have been blamed on `code` — this app regressing — when nothing
about it moved except where the auditor looked. `coverage` is
a fourth attribution, reported ahead of the others, and the stamps carry the
route count: *1 route → 5 routes*. It is the same mistake `configuration` was
added to prevent, one axis over, and deep links are what made the axis real.

**Audited a live site it is allowed to show, 2026-12-04.**
`palettebro.com` — a palette generator and WCAG contrast checker — at both
tiers against run 19: run 163 over 318 source files of `apps/docs`, run 164
over five rendered routes. 16 findings, **0 violated**, 83 citations, 0
fabricated, $2.19. It belongs to the owner of this repository, which is why
its screenshots are in `docs/images/` and the reference app's are not.

A repository with no breaches says nothing about whether breaches get found —
that is the planted fixtures' job. What it produced instead is the clearest
case yet for why the verdict is not the product.

**The judge doubted the capture, and the capture was wrong.** On `/contrast`
two 12px elements came back at a contrast ratio of **1.00**, `#ffffff` on
`#ffffff`, and the finding overruled its own pre-registered prediction. It
still refused to call a breach: *"I do not dispute the arithmetic given the
colours captured. I doubt the background attribution."* Its grounds were
semantic — the neighbours read 9.9, 12.5, 15.1; these two read **21**, the
largest ratio that exists; only white on black makes 21, and a white `21` is
what a contrast tool draws on a black swatch. Checked by hand: both are
`rgb(255,255,255)` on `oklch(0 0 0)`, first painted background **three
ancestors up**, true ratio 21:1.

**So `render.py` has a background-resolution bug and it is NOT fixed.** The
capture stops at the first ancestor with a non-transparent `background-color`,
which on absolutely-positioned swatches is the wrong element. A DOM-tier
contrast verdict is worth exactly what its background attribution is worth —
which is what the judge said, unprompted, about its own tool. Fixing it moves
a verdict, so it needs the `scope-flood` treatment: replay the stored
patterns first, then re-run.

**`AUDIT_ORIGINS` had never once worked, and no test could have caught it.**
`AUDIT_ORIGINS=https://staging.example.com` — the spelling `config.py`
documents three lines above the field — raised `JSONDecodeError` at import,
in both `.env` and the environment. pydantic-settings json-decodes a
`list[str]` **inside the source**, before any validator on the field runs, so
`_split_origins`, written for exactly that spelling, was dead code from the
day it was added. The fix is `Annotated[list[str], NoDecode]`, which hands
the raw string to the validator — and makes the validator own the JSON branch
too, since nothing decodes it any more. Every other test builds `Settings()`
from defaults and monkeypatches a field, which is why five test files touch
`audit_root` and none had ever put a value in the environment;
[tests/test_config.py](backend/tests/test_config.py) now does.

**Workflow B is built** — the applicability interview
([app/workflows/interview.py](backend/app/workflows/interview.py), migration
012, a panel in the UI). It narrows "which of these 125 apply to us?" by
asking facts only the team knows, and it is the first workflow that is not
one long coroutine: a turn is one request, state lives in Postgres, and the
run parks at `awaiting_input` between turns — which is why run durability had
to come first.

Three rules carry it. **Retrieval never prunes**: applicability is not
semantic similarity, so every obligation is a candidate and only a human
answer removes one; hybrid search decides what the proposer *looks at* when
the live set does not fit in one call. **The model proposes, code chooses**:
237 distinct condition phrasings need clustering, but which question to ask
is `best_question` taking the closest split to half, so it is explainable and
identical for identical state. **Only NO prunes** — `unsure` narrows nothing,
and an obligation stating no conditions is never prunable, so a question
claiming to govern one is refused rather than honoured.

**The measurement is a prompt finding.** On a fictional public-services portal with
no media, the first version ruled out **3** of 125 in 12 questions ($1.03).
The model was reading "there is no video or audio" in the scope and politely
not asking — correct conversational behaviour that left all eleven 1.2.x
duties applying for ever, because only an answer prunes and the scope is
never an answer. One sentence making the scope a claim to confirm rather than
a fact to assume: **19 ruled out** in the same 12 questions, for $0.95. 106
still apply, which is close to the honest answer for a feature-rich
authenticated app rather than a failure — most of WCAG governs most content.

**The UI has two front doors.** The dense view assumed you knew which of
three peer actions to touch first; a first reader could not tell what to do,
where results would appear, or what was happening. `Guide.tsx` is the same
three actions numbered, each reporting in plain words what it produced, with
narrowing marked optional because skipping it checks everything. Which view
you get follows `urlState.ts`'s existing rule — `?view=expert` is a link you
can send, the absence of it lets a remembered preference decide, and someone
with neither gets the guided one.

`vocabulary.ts` holds the words the UI says and what they mean underneath.
The jargon is not wrong — it is what the schema and these documents are built
on — but the first reading should not require it, so the UI says
"requirement" and keeps "obligation" one hover away.

Two bugs fell out of looking: the app defaulted to the newest *succeeded* run
of any workflow, which after workflow B meant landing on an interview run and
asking the obligations panel for obligations it does not have; and
`ObligationList` had no stale-response guard, so the unfiltered first-paint
request routinely beat the filtered one and the page said "Requirements 200",
a number true of nothing anyone had asked about.

**Driven from an empty database**, which is the only way to see a first run:
a scratch database, `scripts/migrate.py`, and the backend pointed at it. The
cold screen was still showing seven zeros in the densest jargon on the page —
`0 clauses · 0 obligations · 0 evidence in code · 0 rejected by critic` — so
that row is expert-only now, and the obligation filters hide when they would
narrow nothing. Then the whole path ran: read 2 sections, watch 13 steps
stream, and the guide moved itself to "10 requirements read out of WCAG 2.2"
with `do this next` advancing to step 3.

**A summary that oversold itself, caught by running one.** A check whose
every verdict is `not_applicable` used to read *"3 requirements checked ·
nothing broken"* — true, and the one misreading [01](docs/spec/01-product.md)'s
non-goals say the product must never invite, because nothing was broken on
account of nothing being tested. It now says *"none of them govern this
code."* The default limit of 3 hits this every time: requirements come back
in clause order, so the first three are images, CAPTCHAs and captions.

**Not built:** Workflows D and E. The `runtime` tier (17 obligations). The diff is D's comparison without D's
trigger (no triage agent, no webhook or cron). Nothing reads `git log` or
`git blame` — git is used once, for `rev-parse HEAD` — so the archaeology half
of [ADR 0001](docs/decisions/0001-fuse-compliance-and-archaeology.md) is still
unbuilt. `clause.embedding` and `clause.tsv` **are now queried** — hybrid search in
[app/retrieval.py](backend/app/retrieval.py), exposed at
`GET /api/clauses/search`, which is the prerequisite workflow B names.
Lexical rank and vector rank fused by reciprocal rank rather than a weighted
sum, because `ts_rank_cd` is unbounded and cosine distance is not, so any
weighting would need a normalisation that changes per instrument. Each row
reports which engine found it. The rest of B is not built, and the reason is
not time: the interview pauses for a human answer, and runs do not survive
the process that started them, so an `awaiting_input` run would forget its
answers on restart.

Migrations are additive and all of them have been applied (`001_init.sql`,
`002_trigger_logic.sql`, `003_obligation_quote.sql`,
`004_split_checkability.sql`, `005_trigger_detectable.sql`,
`006_decidable_with.sql`, `007_undecidable_because.sql`, `008_finding.sql`,
`009_finding_subject.sql`, `010_finding_captured_at.sql`,
`011_run_liveness.sql`, `012_assessment.sql`),
so a change goes in a new numbered file — never into one already there.

**A new migration does not reach a database that already exists.**
`docker-compose.yml` mounts `migrations/` at `/docker-entrypoint-initdb.d`,
which Postgres runs *only when it initialises an empty data directory*. A
cold start gets everything; an existing volume never sees file 012. Adding
011 and restarting produced `column "owner" of relation "run" does not
exist` — at the first INSERT, not at boot, so the server came up healthy and
failed on the first run anybody started. Nothing in the repository applied a
migration to a live database until `scripts/migrate.py`:

```bash
cd backend && ./.venv/bin/python scripts/migrate.py
```

It tracks what it has applied in `schema_migration`. A database created
before that table existed has a current schema and no history, which is not
knowable from the outside, so it refuses and tells you to record the
baseline once with `--baseline` rather than guessing.

**Secrets are redacted** at the two doors repository text enters by,
`collect()` and `translations()`, so the prompt, `step.output`,
`finding.evidence` and the trace UI all inherit it. Replacement is
line-for-line, so cited line numbers still resolve, and the count lands on the
scan step as `secrets_redacted`. The rules are tuned against false positives
rather than for coverage — `type="password"` and `token: AuthToken` survive,
because this tool's whole output is quoted lines and an over-eager redactor
turns a citable finding into an unciteable one. It is a line-level filter, not
a secret scanner.

**Three deployment blockers are partly closed.** The three endpoints that DO
something — ingest, audit, decisions — need `Authorization: Bearer
$API_TOKEN` ([api/auth.py](backend/app/api/auth.py)), and an unset token
**disables** them rather than opening them, because a guard that is off until
configured is the blocker restated. `MAX_RUNS_PER_HOUR` (default 20, per
token) puts a ceiling on what one caller can bill
([api/limits.py](backend/app/api/limits.py)); the counter is in-process and
resets on restart, the same limit the broker has. And a real hole under
`AUDIT_ROOT` is shut: `collect()` walked with `is_file()`, which follows
symlinks, so `config.ts -> /etc/passwd` committed inside an audited checkout
was read, redacted as source and quoted into `finding.evidence`. Links out of
the repository are skipped; links inside it are followed.

None of that is a user model. A shared token cannot say WHO recorded a
decision, so `decision.decided_by` is still an unverified claim and principle
5 rests on it being honest.

**A run no longer lies about being alive** (migration 011,
[app/runs/liveness.py](backend/app/runs/liveness.py)). `run.status` defaulted
to `running` and only the process that set it ever moved it, so a server
killed mid-audit left a row claiming work was under way for ever — in the
table principle 3 calls the audit trail. A run now records `owner` (a process
*incarnation*, uuid per start, so a restart cannot adopt the orphans it is
meant to reap) and `heartbeat_at`, and a reaper marks a stale claim
`interrupted` at startup and on a timer.

`interrupted` is deliberately not `failed`: the workflow did not raise, the
machine went away, and this project keeps causes apart everywhere else.
Resuming is **not** built — the run is marked honestly and stops, because
picking one up mid-flight needs every step idempotent and checkpointed.

**The part that makes workflow B buildable** is what the reaper refuses to
touch. Only `running` is scanned, so a run parked at `awaiting_input` — which
has no process *by design*, because it is waiting for a person — is never
swept. "No process because it died" and "no process because it is your turn"
are now different things, which is the distinction an interview has to rest
on. Verified end to end: an orphan planted with a 20-minute-old heartbeat was
`interrupted` on the next boot, its open step closed with it.

**Still blockers:** no authorisation, reads need no token at all, the
in-process event broker (durability of the *record* does not go through it —
every event is written to Postgres before it is published, so a missed
subscriber loses liveness, never history), and no resume. All listed in
[docs/spec/07-security-and-trust.md](docs/spec/07-security-and-trust.md)
and [docs/spec/02-architecture.md](docs/spec/02-architecture.md).
