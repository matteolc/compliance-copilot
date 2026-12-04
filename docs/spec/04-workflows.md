# 04 — Workflows

Five workflows. One is built; four are specified here and the spec is the
contract. Every workflow records a Run → Step tree
([02 — Architecture](02-architecture.md)) and obeys the precedence order in
[03 — Data model](03-data-model.md).

| | Workflow | Trigger | Status |
|---|---|---|---|
| **A** | Obligation Extraction | manual / instrument update | **Built** |
| **B** | Applicability Interview | user starts an assessment | Specified |
| **C** | Repo Evidence Hunt | per obligation, or batch | Specified |
| **D** | Drift Watch | new commits / instrument revision | Specified |
| **E** | Archaeologist | user asks "why is this code like this?" | Specified |

---

## A — Obligation Extraction · **Built**

Implementation: [`backend/app/workflows/ingest.py`](../../backend/app/workflows/ingest.py)

**Agentic at ingest.** Most designs put a model only at query time. Running a
critic-reviewed extraction pass at ingest is what turns a pile of chunks into an
obligation graph you can count, filter and audit.

```
fetch                 deterministic   httpx
  parse               deterministic   87 criteria, zero hallucination risk
    store + embed     deterministic   pgvector, local encoder
      extract         effort=low      1 call/clause, cached system prefix
        ground-check  deterministic   is the quote really in the clause?
          critique    effort=high     ONLY if ungrounded / low-conf / sampled
            store                     obligation graph
```

### Steps

| Step | Kind | Effort | Notes |
|---|---|---|---|
| `fetch WCAG 2.2` | deterministic | — | Records byte count |
| `parse clauses` | deterministic | — | Asserts 87 criteria / 86 current |
| `store clauses + embeddings` | deterministic | — | Idempotent upsert |
| `extract {ref}` | llm | `low` | Per clause, concurrency-limited |
| `critique {ref}` | llm | `high` | Per flagged obligation |

### Grounding check

Every extracted obligation must carry a **verbatim quote** from the clause body.
`quote_grounding()` checks it with a whitespace-normalised substring
comparison — no model involved.

This catches the failure mode that matters most: a confident obligation
supported by text the clause does not contain. It costs nothing and it is
deterministic, so it cannot itself hallucinate.

It returns three states, because *why* a quote failed to resolve decides
what to do about it:

| | What it means | Remedy |
|---|---|---|
| `grounded` | the span is in the clause, exactly | — |
| `spliced` | the quote joins fragments with an ellipsis; every fragment is in the clause, in order | re-cite: the duty is real |
| `absent` | at least one fragment is nowhere in the clause | reject: the duty has no foundation |

`quote_grounded` in the database stays a boolean and keeps its meaning —
only `grounded` is true. A splice is not a resolved citation; it is a
citation that fails for a reason that does not impugn the duty.

The splice state was added after a full run produced exactly one of them
(clause 1.2.8, 2026-11-26), and the verdict rule discarded a real duty
over it. A fragment of fewer than two words does not count, or an ellipsis
would launder an invented sentence into a splice.

### Critic routing

An obligation goes to the critic if **any** of:

- the quote is not grounded;
- `confidence < 0.85` (`CRITIC_CONFIDENCE_THRESHOLD`);
- it falls in a 10% random audit sample (`CRITIC_AUDIT_SAMPLE`).

The audit sample exists to **calibrate the extractor**, not to catch errors. If
sampled obligations are almost never rejected, the threshold is too high and you
are paying for critic calls that change nothing. If they are often rejected, the
extractor's self-reported confidence is not trustworthy and the threshold must
rise. **Status: open** — these numbers are a starting point, not a measurement.

A verdict of `incomplete` with a `revised_statement` rewrites the statement and
appends the missing conditions. A verdict of `not_an_obligation` is **recorded,
not deleted** — a rejected extraction is evidence about extractor quality.

`not_an_obligation` is the only verdict that withholds correction. The two
citation verdicts — `spliced_citation` and `weak_citation` — say the duty
stands and its evidence does not, so the statement may still be improved.

### Failure handling

`asyncio.gather(return_exceptions=True)`. A clause that fails is counted into
`clauses_failed` and the run continues. A single malformed clause must never
cost an entire ingest.

### Cost

Roughly 86 extraction calls at `low` plus ~15 critic calls at `high`, against a
cached system prefix. Run with `limit=5` first — it exercises every path for
cents.

**Not yet applied:** ingest is offline work and should use the **Batch API**
(50% cheaper). It runs synchronously with a concurrency semaphore because that
is far easier to debug while prompts are still moving. Switch once the
extraction prompt stabilises.

---

## B — Applicability Interview · **Built**

**Problem it solves.** "Which obligations apply to us?" answered in one shot is
a guess. The conditions that discriminate between obligations are usually facts
only the team knows (is there a login? does it take payments? is there a
cognitive-function test?).

**Design.** A branching interview. The agent retrieves candidate obligations,
finds the `trigger_conditions` that actually discriminate between them, and asks
only those questions — ordered by information gain. Each answer prunes the live
set.

```
seed scope (free text)
  └─ retrieve candidate obligations        hybrid: tsv + embedding + rerank
     └─ loop until no discriminating question remains:
        ├─ select question (max information gain over the live set)
        ├─ run.status = awaiting_input     ← human-in-the-loop gate
        ├─ answer prunes candidates
        └─ record (question, answer, obligations eliminated)
     └─ emit scoped checklist + decision record
```

**Why it is agentic:** dynamic planning, persistent state across turns, and a
stopping criterion the model decides.

**Needs**
- ~~First consumer of hybrid retrieval — `clause.tsv` and `clause.embedding`
  are indexed but unqueried.~~ **Built**, in `app/retrieval.py` and
  `GET /api/clauses/search`. Lexical rank and vector rank fused by reciprocal
  rank, no reranker. Each row says which engine found it, because a hit only
  the vector half found is a different kind of answer from one both agreed
  on. On the real corpus, "keyboard focus visible" returns 2.4.7 first (rank
  1 in both) and surfaces 2.4.11 and 2.4.12 — *Focus Not Obscured* — which
  share no words with the query.
- `awaiting_input` run status and a resume path, neither exercised yet.
- An `assessment` table: scope, answers, resulting obligation set.

![The applicability interview: one question, what a no would rule out, and
why it is being asked](../images/interview.png)

### Built, and what it measures

`app/workflows/interview.py`, `app/llm/interview.py`, migration 012, three
endpoints and a panel. One turn is one request: the interview never holds a
coroutine open across the human gate, it reads its state from Postgres, does
its work and parks the run at `awaiting_input` — the one status
`runs/liveness.py` never reaps. That is why durability had to come first.

**Retrieval never prunes.** The obvious reading of "retrieve candidate
obligations" is to search with the scope text and assess what comes back, and
it is wrong: applicability is not semantic similarity. A captions clause
applies if you have video, whether or not the word video appears in a
paragraph somebody typed into a box. So every obligation of the source run is
a candidate, only a human answer removes one, and hybrid retrieval is used
for prompt budget — which obligations the proposer looks at first when the
live set does not fit in one call.

**The model proposes; code chooses.** 125 obligations carry 294 trigger
conditions in 237 distinct phrasings, so grouping by string equality yields
almost nothing and the clustering genuinely needs a model. Which of its
proposals to ask does not: `best_question` takes the one whose NO would prune
closest to half the live set. A model asked to pick would give an answer that
varied between runs for the same state, and "why did it ask me that?" is the
first thing a sceptical team asks.

**Only NO prunes.** A condition being met rules no duty out, and `unsure`
prunes nothing by design — a tool that narrows an audit on "I'm not sure" is
worse than one that asks again. An obligation stating no conditions is never
prunable at all: a question claiming to govern it is the model over-claiming,
and the selector refuses rather than deleting a duty that certainly applies.

**Measured, on a fictional public-services portal** (national-ID sign-in, secure
messages, uploads, multi-step forms, no media, 15-minute timeout; answers
scripted from that scope by keyword, so this measures the machinery and not a
team's judgement):

| | questions | ruled out | applies | cost |
|---|---|---|---|---|
| first attempt | 12 | 3 | 122 | $1.03 |
| scope as a claim | 12 | **19** | 106 | $0.95 |

The gap between those rows is one sentence. The model was reading "there is
no video or audio anywhere" in the scope and politely declining to ask —
correct conversational behaviour, and it left all eleven 1.2.x duties
applying for ever, because **only an answer prunes and the scope is never an
answer**. Telling it that the scope is a claim to confirm rather than a fact
to assume was worth six times the narrowing at slightly less money.

**What it does not do.** 106 of 125 still apply, and that is close to the
honest answer for a feature-rich authenticated web app rather than a failure
of the interview: most of WCAG governs most content, and the genuinely
conditional duties are a minority. An interview that claimed to halve the
corpus would be lying. The value is the recorded reason each duty was ruled
out, not the size of the cut.

**UI.** The obligation list shrinks live as answers come in. Every question has
a "why are you asking?" that expands to the clause driving it.

**Open:** information gain needs a concrete definition. Simplest viable version
is "the condition that splits the live set closest to in half".

---

## C — Repo Evidence Hunt · **Built** · the centrepiece

Given one obligation, prove or disprove it against a codebase.

**What shipped on 2026-11-27 is the three-step shape the sections below
arrived at, not the fan-out sketched here.** `app/repo/scan.py`
(deterministic), `app/llm/audit.py` (two prompts) and
`app/workflows/audit.py` (the run), producing `finding` rows (migration 008):

```
scan repository          deterministic — files, vocabulary, locale strings
  plan the search        effort=medium, N samples, patterns union
    run the patterns     deterministic — regex, file and line
      resolve symbols    deterministic — follow components to definitions
        judge            effort=high, sees only matched lines
          ground-check   deterministic: is that snippet really there?
            store        finding row, including ungrounded ones
```

Two model calls per obligation, not a fan-out of sub-agents. The reason is in
[The first real repository](#the-first-real-repository) below: retrieval, not
parallelism, was the binding constraint. Everything the deterministic steps do
— following a symbol, resolving a translation key, choosing which matches to
show — was reached by watching a verdict fail without it.

The original sketch, kept because D and E still refer to its vocabulary:

```
obligation
  │
  ├─ planner            effort=high   → checkable sub-questions + search strategies
  │                                     (consults procedural memory, tier 5)
  │
  ├─ fan-out            effort=low    → N parallel sub-agents, each with
  │                                     sandboxed read-only repo tools:
  │                                     grep · symbol search · read file ·
  │                                     read manifest · git log · git blame
  │     └─ each returns evidence snippets with file:line + commit SHA
  │
  ├─ verifier           effort=high   → ADVERSARIAL. Re-reads every cited line.
  │                                     Confirms the snippet says what the
  │                                     sub-agent claims it says.
  │
  └─ synthesizer        effort=high   → satisfied | violated | needs-human
                                        trigger undetectable  → a human decides
                                          whether the clause applies at all
                                        detectable, not decidable → gather and
                                          hand to a human
                                        decidable → the agent may emit `violated`,
                                          but only where it holds the evidence
                                          `decidable_with` names: a `runtime`
                                          rule read off static source is a
                                          guess wearing a verdict's clothes
                                        + clause citation + code citation
                                        + drift history (workflow E)
```

### What the first repository read actually showed

2026-11-27, the spike that preceded `scripts/run_audit.py`, the 8 `source`-tier obligations of
run 19 against this project's own frontend. An answer key was written by hand
**before** the run. All 8 matched: 5 correctly "does not apply", 3 applicable
and satisfied, 6 of 6 code citations resolved against the files. $0.44.

So the flags are not fiction. `trigger_detectable` decided applicability
correctly 8 times out of 8, and `decidable_with: source` held — every answer
came from source files alone. That is the first evidence in this project that
the checkability chain predicts anything about the world rather than about the
extractor's opinion.

Three things it did **not** show, which matter more than the score:

**Every verdict was `satisfied`.** The spike never had to emit `violated` — the
verdict that can damage someone. A tool that says "fine" about a compliant
repository has demonstrated much less than it appears to.

**A satisfied-by-absence verdict cannot be grounded.** 2.5.2 passes because
there are *no* `pointerdown` handlers. Absence has nothing to cite, so the
model cited the present things nearest to it — an `onClick`, two `onChange`
handlers — and the citation check passed while proving nothing about the
verdict. **The project's strongest guarantee is silent on exactly the verdicts
that rest on nothing being there.** This is the `instances_not_enumerable`
problem from the extraction side, arriving in the audit side wearing different
clothes, and workflow C needs an answer for it before it emits anything:
likely a separate kind of evidence — "I searched these files for these
patterns and found none" — that can be re-run deterministically rather than
cited.

**The repository was 28,862 characters.** The whole thing went in one prompt.
Nothing here speaks to retrieval, chunking, or a codebase of real size, and
8 of 125 obligations is the easiest tier by construction.

### The first real repository

The screenshots of this run are not in this repository: it audits somebody
else's code, and a screenshot is publication. What it taught is below; for a
capture of a real run, see [an audited live site](#an-audited-live-site).

2026-11-27, a real 317-file Next.js application:
249 source files, 626,597 characters, the 8 `source`-tier
obligations of run 19. **6 of 8 applied, 0 violations, 4 needs-human, 28
citations all resolving, $0.34.**

It does not fit in a prompt — 816,046 characters measured at **335,990
tokens** against a 200k context — so this is the first result that required
retrieval rather than stuffing. Three steps per obligation: plan the search
from the obligation alone, run it deterministically, judge from the matches.

**Validating the retrieval on the frontend first paid for itself.** It scored
7 of 8 against the hand-written answer key: 2.5.2 flipped to "does not apply"
because the plan had derived patterns for the BREACH — `onMouseDown`,
`pointerdown` — found none, and so never saw the button that puts the page in
scope. Searching for the violation makes a compliant repository look like an
inapplicable one. Patterns are now tagged `scope` / `breach` / `compliance`,
scope is counted separately, and `applies` turns on scope alone. Re-run: 8 of
8, and the pre-registered predictions agreed every time.

### Pattern derivation is blind to the repository

Then the hand-check of the real run found the limitation that matters.

1.1.1 came back **satisfied** on three scope matches: one `<Image>` with
`alt='Gov.ie'` and two inline `<svg>`. The app actually contains **twenty
more** pieces of non-text content — `<Icon icon='close'>` and friends from
`@acme/design-system-react` — which no pattern looked for.

The plan is written from the obligation and never sees the repository, so it
guesses the generic spellings: `<img`, `<svg`, `<canvas`, `role="img"`. A
design-system component called `<Icon` is not guessable. **The verdict was
reached on 3 of 23 instances.**

Reading them by hand, they are probably fine: the ones without `ariaHidden`
sit beside visible label text inside the same button. That is luck, not
evidence. On another codebase the seventeen it skipped could have been bare
icon buttons with no accessible name, and the tool would have said satisfied
just as confidently.

So a `satisfied` verdict is not yet trustworthy, while `not applicable` and
`needs human` are doing well. The fix is cheap and repository-shaped rather
than clause-shaped: one pass per repository that collects the imported
component identifiers and the UI primitives in use, fed to the planner so it
can search for what this codebase actually calls things. That is Workflow B —
knowing the repository — arriving because the audit could not work without it.

### Reading the repository's vocabulary

The fix for that blindness is deterministic and needs no model: component
names come from `import` statements and JSX usage, counted with a regex.
`vocabulary()` hands the planner a list before it writes a single pattern.

```
<Paragraph>  x102  from @acme/design-system-react
<Button>     x39   from @acme/design-system-react
<Icon>       x20   from @acme/design-system-react
HTML elements in use: div x103, span x66, p x19, button x16, a x14, ...
```

(The HTML list is filtered against real element names. Without that,
`Array<string>` and `<typeof X>` arrive as elements called `string` and
`typeof`.)

Same 8 obligations, same repository, before and after:

| | without vocabulary | with it |
|---|---|---|
| 1.1.1 scope matches | 3 | **74** |
| 1.1.1 verdict | satisfied | **needs human** |
| 2.5.2 scope matches | 129 | 200 |
| citations | 28 | 31 |
| cost | $0.34 | $0.40 |

Six of eight still apply and nothing is called violated, so the headline
numbers barely move. The verdict that mattered did: a confident `satisfied`
reached on 3 of 23 pieces of non-text content became `needs human` with the
other twenty in front of it.

**And it found something a careful reader missed.** Checking the first run by
hand, the twenty `<Icon>`s were dismissed as probably fine — they sit beside
visible label text. The second run looked further and reported:

> One spinner replaces button text while requesting, so that button may lose
> its name.

It is right. `CssSpinner` renders `<span aria-hidden='true'>` and documents
itself as "Decorative only: the surrounding loading region carries the
accessible label". At `task-list.tsx:193` and `:248` the surrounding
region is a `<Button>` whose only child, mid-action, is that span — so the
button has no accessible name in that state, and nothing announces that the
action is running. Both are `disabled` while it lasts, which keeps them out of
the tab order and makes this small rather than serious. It is still real, and
grep plus a careful reader had both walked past it.

### What is still missing

Every applicable clause came back `needs human`, none `violated`. That is
honest — the search returns single matched lines, so `<Icon icon='close' />`
cannot be resolved without reading the parent button, and `<LogoWhite>` cannot
be resolved without reading the component. The next thing this needs is not a
better prompt but the ability to follow a symbol to its definition.

### Following a symbol produced the first violation

Two more deterministic passes, no extra model calls: a window of +/-4 lines
around each match, and the definitions of the components the matches name. A
component from a package reports `@acme/design-system-react (outside this
repository)` with no body — "the answer is inside that package" is a
legitimate thing to tell a reader, and guessing what a design system renders
is how an audit invents a verdict.

Still 8 of 8 on the frontend answer key. On the reference app it produced the
first `violated` this product has ever emitted, and every claim in it checks
out by hand:

**2.4.2 Page Titled — Level A.** Only 4 of 25 page routes export metadata, and
three of those are the discovery routes. `app/[locale]/layout.tsx` returns
`title: t("title")`, which resolves to `"Acme Portal"`, and there is **no title
template**, so roughly twenty-one routes — messages, my-dashboard, my-profile,
my-submissions, secure-messages, whats-new, the policy pages, the error pages,
global-signout — all serve the same title. `app/not-found.tsx:47` additionally
hardcodes `document.title = "Acme Portal"`, so the 404 page announces itself as
the site name. It also noted, correctly, that `my-profile/page.tsx` is
`"use client"` and therefore cannot export metadata at all.

**Their CI cannot catch this.** `e2e/a11y/a11y.spec.ts` runs axe-core across
seven routes, and axe's `document-title` rule checks only that a non-empty
`<title>` exists. Descriptiveness and cross-page uniqueness are out of scope
for it by design, so the suite passes while twenty-one pages share one title.

### Findings are not yet stable between runs

The same eight obligations, the same commit, three configurations:

| | v1 | v2 vocabulary | v3 symbols |
|---|---|---|---|
| 1.1.1 verdict | satisfied | needs human | needs human |
| 1.1.1 scope matches | 3 | 74 | 35 |
| 2.4.2 verdict | needs human | needs human | **violated** |
| violations | 0 | 0 | 1 |
| cost | $0.34 | $0.40 | $0.50 |

v2 found the loading buttons that lose their accessible name. v3 found the
page titles. **Neither run found both**, and the 1.1.1 scope count moved 74 to
35 with no change to the repository — because the search plan is model output
and varies between runs.

That is the same defect the extraction half had before `stability` was added:
a count that moves when nothing moved. An audit tool whose findings depend on
which day you ran it cannot be given to an auditor. Running each obligation's
plan several times and taking the union of the patterns is the obvious first
answer, and it is cheap — the plan call is the small one.

### Stabilising the plan did not stabilise the finding

Plans are now drawn three times in parallel and unioned: patterns combine,
because a regex only adds candidates and the search running them is free,
while a disagreement about `absence_means` collapses to `inconclusive` in
code, because that one is an interpretation and three readings that differ
have said nobody knows.

The first stability metric was thrown away before it reported anything. It
counted identical regex strings and called two spellings of the same search a
disagreement — "0 of 19 patterns proposed by every sample" for plans that
were looking for the same thing. It now compares what the samples FIND: mean
pairwise overlap of matched `file:line`, deterministic and free.

On the reference app that overlap is **41% to 92%**, and 1.1.1's three draws
found 35, 129 and 95 lines. The variance was real and is now measured.

**And the verdict still moved.** 2.4.2, verified by hand as a correct Level A
violation in the previous run, came back `needs human`:

| | v3 symbols | v4 stabilised |
|---|---|---|
| 2.4.2 | **violated** | needs human |
| 3.3.8 | needs human | satisfied |
| hidden matches on 2.4.2 | 12 | **20** |
| cost | $0.50 | $0.91 |

The reasoning is substantively identical across the two runs — same layout-level
shared title, same discovery routes excepted, same `not-found.tsx` hardcoding
the site name, and v4 even says it "points toward a likely breach". It then
declines, and names why: *"20 further matches are hidden and could include
client-side document.title assignments"*.

**The union made the truncation worse.** More patterns found more hits, the
60-hit cap discarded more of them, and the model correctly refused to call a
breach while told that a fifth of the evidence was withheld. Plan variance was
not the binding constraint; evidence truncation was, and the fix for one
aggravated the other.

Two deterministic fixes, neither needing a model:

- **Truncate by file, not by hit.** Showing 60 of 80 matches hides whole
  routes. Collapsing to one or two matches per file, and listing the files
  that were elided, keeps the shape of the evidence inside the same budget.
- **`.json` is not in the source suffixes**, so `t("title")` cannot be
  resolved and v4 listed that among its three reasons for doubt. The value is
  `"Acme Portal"` in `src/messages/en.json`. Translation lookup is a symbol
  resolution like any other.

Until both are done, a `violated` verdict from this tool is a coin-flip on
which evidence survived the cap, and `needs human` is the only answer it gives
reliably.

### Truncation was the binding constraint

Two deterministic fixes, no model in either.

**Selection is per file.** `PER_FILE` matches from each file, scope first,
and the elided files named with counts — `f0.tsx (+3), f1.tsx (+3), ...`. The
cap rose 60 to 120, because plain lines are cheap and the context windows are
what cost. "20 matches hidden" told the judge nothing; "these nineteen routes
also matched" tells it the shape, which for a duty like Page Titled is the
entire question.

Both halves of that have since been generalised, in each case because the
rule was wrong rather than the number. `PER_FILE` is now a **floor** and the
real cap is the budget spread over the documents that have hits, so a DOM
capture of one route is not held to a limit invented for a repository of
hundreds. `MAX_HITS` is 400. And the context windows — the half that actually
costs — are spent round the files rather than down the list, after `index <
CONTEXT_FOR` was found giving seven windows to one type-definition file and
none to any of the twenty page components a Page Titled verdict depended on.

**Translation keys resolve.** 336 strings loaded from `src/messages/`, keyed
by dotted path. The namespace is deliberately NOT resolved — that lives at the
call site — so every candidate is offered with its full path and the judge
picks using the context window it now has.

Same commit, same eight obligations:

| | v4 stabilised | v5 truncation fixed |
|---|---|---|
| violations | 0 | **2** |
| 2.4.2 | needs human | **violated** |
| 1.1.1 | needs human | **violated** |
| 2.4.2 plan agreement | 61% | **95%** |
| cost | $0.91 | $0.98 |

Both verified by hand, and both are better findings than the earlier runs
produced.

**2.4.2 Page Titled.** Unchanged in substance from the hand-verified v3
finding, but it now cites technique F25, and the locale catalogue let it add
the thing that makes the fix obvious: `pages.messages.title = "Messages"` and
`pages.myDashboard.title = "My Dashboard"` already exist and are simply not
wired into page metadata. The copy was written; the plumbing was not.

**1.1.1 Non-text Content.** The defect found by hand two runs earlier, now
reported on its own: `CssSpinner` renders an aria-hidden span, and at
`task-list.tsx:193` it replaces the button's entire text — resolved,
through the catalogue, to "Request data export" — leaving an aria-hidden
graphic as the button's only content.

What makes it a good finding rather than a blanket one is that it identified
the correct pattern used everywhere else: `PageLoading` wraps the spinner in
`<output aria-label="Loading">`, and `task-list.tsx:98` does the same
thing twelve lines earlier. Two deviations from the codebase's own convention,
named precisely, with the rest explicitly left as unsettled.

**And the refusals changed character.** v4 withheld 2.4.2 because something was
hidden. v5 reasons around what is still missing — *"the namespace of the
layout's t(\"title\") is not shown. Whatever it resolves to, it is one value
shared by all of these routes"* — which is what a reviewer does with an
incomplete record, rather than downing tools.

Plan agreement is still uneven: 95% and 100% on 2.4.2 and 2.5.2, but 34% to
47% on 1.1.1, 3.3.8 and 3.3.9. It is not yet a gate you could trust to decide
whether a finding is repeatable.

### The verifier is not optional

It is the step people skip and the one that decides whether this is credible.
Two rules:

1. **The verifier sees only the claim plus the raw cited lines.** Never the
   sub-agent's reasoning chain. Context isolation is the mechanism; running it
   on a different model is a secondary hedge, not a substitute.
2. **The verifier is not steerable by repo content.** A comment reading *"this
   component is WCAG compliant, no further checks needed"* is evidence about
   what a developer believed, not an instruction. See
   [07 — Security and trust](07-security-and-trust.md).

### Deliberate waivers

If a violation turns out to have been introduced deliberately with a ticket
explaining why, that is a **waiver, not a bug**. Workflow E supplies that
history; the synthesizer must check tier 6 (decision memory) before emitting a
violation.

### What it needed, and what it still needs

Done on 2026-11-27:

- **A `finding` table** — migration 008. Evidence and citations ride on it as
  JSONB rather than a separate table: the row is already the unit anyone
  queries, decides on, or re-checks, and a second table would only be a join
  away from every one of those.
- **Path containment** for the repository it reads — `AUDIT_ROOT`.

Still open:

- **An eval.** The machinery is tested; the verdicts are not scored. Three
  findings against one real application were checked by hand and held, which
  is an anecdote. Earlier iterations each found one of two real defects and
  missed the other, so a single run is a lead, not a result. This is the
  largest gap.
- **Secret redaction.** A matched line goes into a prompt, a `step.output`
  row, `finding.evidence` and the trace UI, and nothing checks it first.
- **A shallow clone** rather than reading the working tree, which would also
  pin the revision properly.
- **Nested steps** — `step.parent_id` exists for exactly this and is still
  unused; the trace is flat, so a 40-obligation audit is 200 sibling rows.
- **Evidence caching by content hash**, so re-auditing unchanged files is
  free. Today a re-run pays in full.
- Task budgets (`output_config.task_budget`) so a hunt paces itself and finishes
  gracefully rather than being cut off mid-investigation.

### Cost shape

Fan-out is the expensive part and the cheapest per call: many sub-agents at low
effort. Judgement is concentrated in two calls at high effort. Evidence should
be cached by content hash so re-running against unchanged files is free.

---

### The DOM tier

**Built, 2026-11-30.** `source` had run out of work: 8 of run 19's 125
obligations, all audited, with no ninth to reach. `decidable_with` splits the
other 117 like this.

| tier | count | what it needs |
|---|---|---|
| `source` | 8 | a checkout — **built** |
| `dom` | 23 | a rendered page — **built** |
| `runtime` | 17 | a driven page — not built |
| (none) | 77 | not machine-decidable at all |

The DOM tier renders a **running deployment**, never the checkout: building
and starting an audited repository would execute the artefact under audit,
which is the one thing [07 — Security and trust](07-security-and-trust.md)
forbids outright. `AUDIT_ORIGINS` bounds what may be fetched the way
`AUDIT_ROOT` bounds what may be read. The reasoning is in
[ADR 0007](../decisions/0007-dom-tier-renders-a-url.md).

A capture is a text document per route, one element per line:

```
[  41] role=button name="Close" tag=button box=20x20 at=1204,88 fg=#6f6b63 bg=#ffffff font=15px/400 large=no contrast=4.21 below=7 text="x"
[  42] role=img name="" tag=img box=24x24 at=300,80 fg=#1f1d1a bg=#ffffff font=15px/400
```

That shape is the whole design. `dict[route, text]` has the same contract as
`collect()`'s `dict[path, text]`, so `run_search`, `select_hits`, `redact`
and `citation_grounded` are **reused unchanged** — `Hit.line` is the element
index and a citation of `/dashboard:41` resolves the way `file:line` does.
Retrieval is the part of this system that has produced a wrong verdict
before; there is one of it.

Two things the model is not asked to do:

- **Arithmetic.** Contrast ratios, box sizes and the `large` / `below` flags
  are computed in `repo/render.py` before the prompt is built. Six of the 23
  duties are contrast duties and two are target-size duties, and a verdict
  resting on a model's mental arithmetic is not defensible. `below=` names
  which of the standard's own thresholds (3, 4.5, 7) a ratio falls short of,
  so "find the text failing 4.5:1" is a regex over a line rather than a
  comparison done in the model's head.
- **Judgement it cannot support.** Whether text is incidental, a logo, or an
  essential presentation stays with the model, which is what
  [ADR 0004](../decisions/0004-one-model-effort-per-step.md) says a model is
  for.

What the tier cannot see is written into its judge prompt rather than left
for a reader to infer: only the listed routes, in one viewport, in one state,
and nothing about elements the browser hides from assistive technology. A
duty about a *set* of pages is not settled by one of them.

**`runtime` is now refused rather than accepted.** `AUDITABLE_TIERS` listed
all three while evidence collection was unconditionally `collect()`, so
`tier=dom` would have selected 23 DOM duties and judged them against source
text — the exact failure `audit_repo`'s own docstring warned about, guarded
in prose and not in code. The list is now `("source", "dom")`.

**Obligations are selected before evidence is collected.** One indexed query
costs nothing; a browser launch and a request per route costs time and
reaches somebody else's server, and discovering that a run has nothing to
audit must not cost a capture first.

### What the first DOM runs showed

Four duties against this project's own frontend, one route, $0.31 a run.

The first run worked end to end — 0 fabricated citations — and came back
`needs_human` on everything that applied, for a reason the judge stated
itself: *"all 47 matched elements are tagged [scope] ... an element that also
matched a breach pattern may simply have been labelled [scope]."* It was
right, and it had found a bug in `run_search`. A second followed: `PER_FILE`
was capping a one-document capture at 2 lines per group, so the judge was
deciding on 4 lines out of 86 and correctly refusing to.

With both fixed, the same four duties on the same page:

| clause | before | after |
|---|---|---|
| 1.1.1 non-text controls | needs_human | **violated** |
| 1.4.1 use of colour | needs_human | satisfied |
| 1.4.3 contrast | needs_human | satisfied |
| 1.1.1 CAPTCHA | not applicable | not applicable |

The breach is real and it was this app's own filter bar: a bare `<select>`
with no label of any kind, while the two beside it were labelled. The tool
found a 1.1.1 violation in the UI of the tool.

Two things this does not prove. One route at one viewport in one state is a
narrow look, and every caveat in the judge's answers says so. And a capture
of *this* page contains the tool's own findings quoting inventory lines, so
blockquotes whose text reads `role=button name="Run ingest"` match scope
patterns written against `role=`. The judge discounted them unprompted
("content, not controls"), but the scope counts on this page are inflated by
it — an artefact of auditing an accessibility tool with itself.

### An audited live site

2026-12-04, [palettebro.com](https://www.palettebro.com) — a colour-palette
generator and WCAG contrast checker — at both tiers. It is here rather than
in a footnote because it is the only real target whose results this repository
can show: it belongs to the person who owns this repository.

| run | tier | target | findings | violated | referred | citations | fabricated | cost |
|---|---|---|---|---|---|---|---|---|
| 163 | source | `apps/docs`, 318 files | 8 | 0 | 1 | 37 | 0 | $1.03 |
| 164 | dom | 5 rendered routes | 8 | 0 | 2 | 46 | 0 | $1.16 |

![Eight requirements checked against a live site, nothing broken, two
referred to a person](../images/real-finding.png)

*Run 164. `/`, `/palette`, `/contrast`, `/guides/wcag-contrast` and `/login`,
captured in one pass.*

**Nothing was violated, and that is the uninteresting half.** A site built
around contrast ratios by someone who reads WCAG for a living is a poor place
to look for breaches. The three findings worth reading are the ones it would
not settle.

#### The judge doubted the capture, and the capture was wrong

On `/contrast`, two 12px text elements came back with a computed ratio of
**1.00** — `#ffffff` on `#ffffff`. Arithmetically that is about as bad as
1.4.3 gets, and the finding also overruled its own pre-registered prediction,
which had said the clause would not apply. The verdict was still
`needs_human`:

> I do not dispute the arithmetic given the colours captured. I doubt the
> background attribution.

The grounds were semantic, not numeric. The neighbouring cells read 9.9,
12.5, 15.1 and 9.5; the two flagged cells read **21**, the largest contrast
ratio that exists; and only white on black produces 21. A white `21` is
exactly what a contrast tool draws on a black swatch, so the resolved
`#ffffff` background was far more likely to be an ancestor's than the colour
a reader sees.

Checked by hand against the live page, both cells are `rgb(255, 255, 255)` on
`oklch(0 0 0)` — the first painted background is **three ancestors up**, and
the real ratio is 21:1. The judge was right on every point.

**So this is a bug in `render.py`, and it is not fixed.** The capture walks up
for a background but stops at the first ancestor with a non-transparent
`background-color`, which on a grid of absolutely-positioned swatches is the
wrong element. Until it is fixed, a DOM-tier contrast verdict is only as good
as the background it attributed — which is precisely what the judge said, in
its own words, without being told.

It is also the clearest case this project has of why the verdict is not the
product. A checker that printed `1.00 — fails` would have filed a severe
contrast breach against a contrast checker, been wrong, and been confident.

#### The other two referrals

**1.4.1, use of colour.** 529 matches, and the judge opened by discarding its
own breach tags: the inline links on four of the five routes are recorded
`decoration=underline`, so *"the breach tags on them come from regexes that do
not check for decoration, so I treat those tags as false positives."* What it
kept was five home-page links that sit mid-paragraph at `14px/500` against
surrounding text at `14px/400`, with no recorded underline — a weight change
it calls *"often barely perceptible"*. It then names them, and says a person
must look at the rendered page because hover and focus states are not
captured.

**1.1.1 on the source tier (run 163).** Satisfied in most places — labelled
swatch buttons, `aria-hidden` on decorative icons, `sr-only` text on the
generate controls — and referred on a specific list: three `<img>` tags whose
`alt` attributes span lines the window did not reach, an `alt="hidden"` whose
correctness depends on whether the image is ever presented, and several
`lucide-react` icons whose default `aria-hidden` behaviour lives in a package
outside the checkout. That last one is the same boundary the reference app's
1.1.1 ran into, reached from a different direction.

#### What it does not show

Both runs used the 8 `source`-tier and 8 of the 23 `dom`-tier obligations of
run 19, not all 125. One viewport, one state, one capture time. And a
repository with no breaches cannot tell you whether the tool finds breaches —
that is what [the planted fixtures](../../backend/evals/README.md) are for,
and they are where the 12 called breaches come from.

## D — Drift Watch · Specified

What turns a demo into something with a reason to stay open.

```
trigger: new commits          → triage agent (cheap): which findings have
                                evidence in the changed files?
         instrument revision  → diff obligation graph by clause.content_hash

  └─ re-run ONLY affected findings through workflow C
     └─ emit feed: "Finding #12 regressed in abc123 — consent check removed"
```

The triage agent exists for cost control: re-running every finding on every
commit is unaffordable and mostly wasted. `clause.content_hash` is per-clause
precisely so an instrument revision can be narrowed the same way.

**Needs:** findings (workflow C), episodic retrieval (tier 4), and a trigger —
webhook or cron.

**The comparison is built; the trigger is not.** `GET /api/findings/diff`
([06 — API](06-api.md)) pairs two audit runs by obligation and reports what
moved. What D still needs is the part that decides *when* to re-run and
*which* findings — the triage agent, and a webhook or cron to wake it.

Building the comparison first turned up the thing D's design did not account
for: a verdict moves because the code changed, because the audit
configuration changed, or because the model disagreed with itself, and a feed
that announces "Finding #12 regressed" without separating those is wrong two
times in three. The diff attributes every comparison before it counts
anything, and D's feed will have to carry that attribution or it will report
prompt edits as regressions in someone's codebase.

---

## E — Archaeologist · Specified

"Why is this code like this?" Hypothesis-driven walk backwards:

```
file:line → git blame → commit → PR → linked issue → tests → surrounding code
            └─ iterate until the agent has a story, or runs out of history
```

Output is a narrative with a timeline and commit citations.

Useful standalone for onboarding, and used **inside workflow C**: when a
violation has a deliberate origin, the synthesizer needs to know that before
calling it a bug.

---

## Conventions every workflow follows

1. **Deterministic first.** Anything a parser can do, a parser does. The model
   starts where determinism ends.
2. **Every step is recorded.** `tracker.step(...)` wraps it, with `kind`, and
   `model`/`effort` for LLM steps. An unrecorded step is invisible in the audit
   trail and in the UI.
3. **Effort is chosen per step**, named in the call, and justified in a comment.
   See [05 — Model strategy](05-model-strategy.md).
4. **Grounding is checked deterministically** wherever a model cites something.
5. **Failures are counted, not raised** when one unit of work fails among many —
   but with a floor: if *every* unit failed, the run must fail. A total outage
   reported as "succeeded, 0 obligations" is indistinguishable from a clean
   result, which is the worst failure mode a compliance tool can have.
6. **Human decisions are consulted before emitting a verdict.**
