# Evals

Category 3 from [08 — Testing](../../docs/spec/08-testing.md). **Not tests.**
These are measurements: they print scores, they never fail a build, and they
cost money. Run them before changing a prompt, the model, or an effort level.

```bash
./.venv/bin/python scripts/run_eval.py critic                 # ~$0.17
./.venv/bin/python scripts/run_eval.py stability --runs 6 7   # free
./.venv/bin/python scripts/run_eval.py extraction --run 7 --split test
./.venv/bin/python scripts/run_eval.py audit --run 19         # ~$0.65
```

## What each mode can tell you

| Mode | Needs | Costs | Answers |
|---|---|---|---|
| `critic` | nothing | one high-effort call per seeded case | Does the critic catch known defects, and spare sound extractions? |
| `stability` | two finished runs | nothing | How much does the same clause move between identical runs? |
| `extraction` | `gold/wcag22.yaml` filled in by a person | nothing | Is extraction correct? |
| `audit` | nothing | one real audit per planted repository | Does workflow C reach the verdict a known defect entails? |

The first three measure **workflow A**. `audit` measures **workflow C**, and
it is the only mode whose labels needed no domain expert and no model output —
see [The planted repositories](#the-planted-repositories).

### What the first scored run found

Run 9, 18 labelled train clauses, both sides on the same written rule:
grounding and citation substance both **1.000**, and `checkable_in_code`
**0.204**. The disagreement was one-directional and survived a shared
definition, which is what showed the field itself was wrong: it asked whether
a machine could *settle* a duty and whether the evidence was *findable*, and
those have different answers for most of WCAG. Split in migration 004.

### One flag became three

Checkability started as a single boolean and is now a chain, each step found by
scoring against the gold set rather than by thinking harder:

| | Question | Found by |
|---|---|---|
| `trigger_detectable` | can an agent tell the duty applies here? | five clauses the model refused and the labeller accepted, sharing no outcome problem |
| `evidence_in_code` | can it find the artefact? | a single flag scoring 0.204 while both sides followed the same written rule |
| `machine_decidable` | can it reach a failure verdict? | — |

Decidability requires the other two. The database enforces it, and the Pydantic
validator resolves a contradiction by **withdrawing the decidability claim**
rather than asserting the prerequisites — over-claiming here is what sends an
agent to produce a confident verdict on something it cannot settle.

### A third citation failure

Run 12 produced one ungrounded quote in 127 obligations, on clause 1.2.8:

> An alternative for time-based media is provided for **...** all prerecorded
> video-only media

Half a conjunction elided away. Both fragments are in the clause, in order, so
the duty is real — and `critic_verdict` called it `not_an_obligation` and
discarded it, the same conflation the `weak_citation` split was written to stop,
surviving in the one branch that short-circuited before the critic's answers.
The critic had diagnosed it correctly in prose ("this is a citation fault") and
was overruled by code.

Grounding is now three states and splices get `spliced_citation`, which keeps
the duty. The fix touched no prompt and no schema, so the configuration hash is
unchanged and run 12 remains comparable with what follows.

The seeded set gained `spliced-quote`, its ninth case, taken from that run.

### The instructions were wrong, on both sides at once

Scoring run 12 put `trigger_detectable` at 0.694 and `machine_decidable` at
0.528, and four clauses carried nearly all of it — the extractor called a
trigger undetectable where the labeller called it detectable.

The extractor was obeying its prompt. The prompt gave "a time limit has been
set by the content" as an example of an undetectable trigger, and so did the
labelling guidance printed for the human, in the same words: *it lives in
behaviour, not markup*. That is wrong for a product that reads a **repository**
— a timer is written somewhere, and reading the code that sets it is the whole
job. Both sides of the eval had been handed the same bad example, and the
disagreement that exposed it was the labeller answering against the text in
front of them.

Both are corrected as of 2026-11-26, to turn on where the condition lives:

| | detectable |
|---|---|
| no trigger conditions at all | yes — the duty always applies |
| a property of the content: embeds a video, sets a timer, renders a form | yes — it is in the code that does it |
| a judgement about the content, someone's intent, a fact the repository does not record | no |

**The 18 train labels were written against the older wording.** The 12 test
clauses, when they are labelled, will be written against the corrected one.
That is a provenance difference between the splits and it is recorded here
rather than smoothed over: on the one clause where the two readings differ, the
labeller already chose what the corrected text says.

This is the first change in this project made on both sides of a measurement at
once, which is the position most likely to produce agreement that means
nothing. What keeps it honest is that the human disagreed first and in writing;
the correction follows their reading, not the model's.

### A prompt change that made its own dimension worse

Run 13, on the corrected wording above: `trigger_detectable` **0.694 → 0.583**,
`machine_decidable` 0.528 → 0.620. One target clause fixed (1.2.4), three
clauses broken that had been right (1.4.6, 2.5.2, 2.4.4), and three of the four
clauses the change was written for did not move at all.

The cause was in the correction, not in the model. The new wording gave "the
restriction is essential" and "the image is pure decoration" as undetectable
conditions. They are — but they are **exceptions**, and the model applied the
rule to them. What it stored for 1.4.6, the most mechanically checkable clause
in WCAG:

```
detectable=False
  · the text or image of text is not large-scale
  · the text is not pure decoration
  · the text is not part of a logo or brand name
```

`trigger_conditions` holds two kinds of entry and `trigger_detectable` was one
boolean over the mix:

| | | decides |
|---|---|---|
| **scope** | does the clause govern this content? | detectability |
| **exception** | is this instance excused? | decidability |

An exception an agent cannot evaluate does not stop it knowing the duty is in
play; it stops it closing the finding. Folding the two together marks every
clause with a judgement-laden exception unauditable, and WCAG exceptions are
judgement-laden by construction. 2.5.6 is the pure case: its condition list is
*nothing but* exceptions, so the "no conditions means it always applies" rule
never fired.

Third instance of the same pattern — one boolean answering two questions, found
by a score rather than by thinking harder — and the first found by a change
that made the number go down. **A dimension moving the wrong way is the cheapest
finding in this file.** The two earlier splits cost a labelling session each.

### The graders were wrong three times

Each one made the eval report a disagreement that was not there, or hide one
that was.

| Grader | The flaw | Found by |
|---|---|---|
| `obligation_count` | any gap of one scored 1.0, so expecting one duty and getting two read as exact agreement | reading the per-clause detail behind a perfect score |
| `modality` | compared multisets, so a count disagreement was charged for twice — `['must']` against `['must','must']` scored 0.5 with every modality right | the same |
| `evidence_in_code`, `machine_decidable` | compared raw counts, same flaw, not carried across when `modality` was fixed | a score that barely moved after a prompt change that plainly worked |

The last one is the instructive one. The rebalanced prompt took decidability
from 4 of 128 obligations to 56 of 127, and `machine_decidable` moved 0.287 to
0.296 — because on nine of eighteen clauses the labeller read one duty and the
extractor read two, and both flagged everything they found. Comparing counts
called that a 100% over-claim. Comparing proportions scored it as the
agreement it was, and the dimension went to 0.565: still below its floor, now
for real reasons.

**Fix a grader before the next score, not after.** The first two were fixed
that way. The third was found by a result and fixed with the user's sign-off,
which is the weaker position to be in — the defence was only that it applied a
principle already written down for `modality`, rather than a new rule invented
to raise a number. Note which situation you are in, out loud.

Two of the three need no human labelling, which is why they exist: an eval
blocked on a labelling session that never happens measures nothing.

## The gold set is not filled in

`gold/wcag22.yaml` holds 30 stratified clauses — 18 train, 12 test — with every
label empty. **It is not a gold set until a person reads those clauses and
writes what they require.**

It is deliberately not pre-filled from a run. Correcting the model's output is
not the same as reading the clause: a systematic misreading would survive the
review and then look like agreement, and the eval would confirm the extractor's
blind spots rather than find them.

Regenerate the skeleton with `scripts/make_gold_template.py`. It refuses to
overwrite labels. The selection is deterministic — same corpus and seed, same
30 clauses — so it can be reviewed rather than trusted.

`extraction` reports `labelled` and `unlabelled` counts in its coverage block.
An unlabelled clause is a gap, never a pass.

### One stratum is empty, honestly

[08 — Testing](../../docs/spec/08-testing.md) asks for definition-like clauses
that must yield **zero** obligations — the false-positive check. WCAG 2.2 has
none: every parsed clause is a success criterion. The `no_false_positives`
grader is scaffolded and will matter for the next instrument. The nearest thing
today is 4.1.1, which is obsolete and never sent to a model, and that is
already covered by a unit test.

## The held-out twelve

The `test` split exists so a prompt tuned against `train` can be measured
against something it never saw. By 2026-11-26 it had a second job as well.

Three prompt changes had been made against the train clauses, and every one of
them had assumed the labels were right and the extractor wrong. What is left
after them is one-directional: on six clauses the labeller says a duty is
machine-decidable and the extractor says it is not. Across the train set the
labeller calls **14 of 20 duties decidable — 70% of WCAG settled by an agent
alone**, which is an optimistic figure, and nothing in this eval has ever
audited the human side of the comparison. A uniform disagreement looks the same
whether the model is conservative or the labeller is not.

Labelling the twelve answers both questions at once, and it is the only
instrument that can.

Two things to know when reading those labels later:

- They are written against guidance **corrected twice** since the train split
  was labelled (see above). The counts are comparable; the instructions behind
  them were not identical.
- The labeller is asked, optionally, for the **rule** behind each duty called
  decidable — `decision_rules`. Optional on purpose: making it required would
  change what the flag means between the splits. Nothing grades it. It is there
  because "contrast below 4.5:1, computed from the rendered styles" is a claim
  another person can argue with, and "yes, decidable" is not.

### What the twelve said

Run 15, configuration `20f9f167b960`, scored 2026-11-26 against clauses no
prompt change has seen:

| | train (18) | test (12) |
|---|---|---|
| `trigger_detectable` | 0.861 | **0.681** |
| `machine_decidable` | 0.574 | **0.333** |
| `evidence_in_code` | 0.861 | 1.000 |
| `obligation_count` | 0.931 | 0.875 |
| `modality` | 0.972 | 1.000 |
| `grounding` | 1.000 | 1.000 |

Both tuned dimensions fell; the untouched ones held or improved. That is the
shape of overfitting. It is not proof of it — twelve clauses, where one moves a
mean by 0.083, and a labeller working from guidance the train set never had.
What the per-clause detail shows is better than the means.

**Detectability failed in the other direction.** Every residual disagreement on
the train set was the extractor refusing a trigger the labeller accepted. All
three zeros here are the reverse — 1.4.11, 2.2.4, 2.4.3, labeller 0, extractor
1. The same lever, pushed to fix under-claiming, now overshoots on clauses it
was not tuned against.

Reading what it stored splits those three apart rather than settling them:

| | the condition | |
|---|---|---|
| 2.4.3 | *the navigation sequence affects meaning or operation* | a judgement about content — the guidance's own `false` row. **Extractor wrong.** |
| 2.2.4 | *the content presents interruptions* + *not an emergency* | scope plus an exception. By the written rule the duty always applies. **Extractor right.** |
| 1.4.11 | *the content contains user interface components* + two exceptions | same shape as 2.2.4. |

So two of the three are the human folding exceptions into scope — the exact
error the run-13 prompt fix was written to stop, appearing on the side of the
measurement that was corrected but not re-read. The split was applied to the
prompt and to the guidance; it took in one of them.

**The rules are what the decidability gap was hiding.** Five of twelve clauses
score 0.00 and all five are the extractor refusing what the labeller accepted —
the train residue, intact. `decision_rules` was added to make that claim
arguable, and it does:

| the rule, as written | what it is |
|---|---|
| *support different viewports* (1.3.4) | the duty, restated |
| *submissions are reversible* (3.3.4) | the duty, restated |
| *make sure the size fits requirements* (2.5.5) | the duty, restated — though 44x44 CSS px genuinely is checkable, so the label is right and the rule is merely unwritten |
| *an alternative exists* (1.2.3) | a real check that finds what is **present** |
| *status messages are determined through role or properties* (4.1.3) | the same, and the strongest rule in the file |
| *background sounds are 20db lower than the foreground* (1.4.7) | a real check, on the audio — not on a repository or a DOM |

The pattern is not that the labeller is wrong. It is that **these duties are
breached by absence**, and a rule that verifies what is there cannot settle
them. `role="status"` is detectable; the status message that was never marked
up is not enumerable. The extractor's refusals are defensible for a reason
neither side had written down, and 1.4.7 shows a second one: "decidable" has
never said decidable *by what* — a static read, a rendered DOM, a running page,
or an audio stream. Three of twelve rules need more than the first two.

**No fourth prompt change on detectability.** It already overshoots where it
was not tuned, and the next finding is a definitional one — scope the word
`machine_decidable` to the evidence an agent actually holds — not a wording one.

### Decidable with what

Done 2026-11-26, migration 006: `decidable_with`, one of `source` < `dom` <
`runtime`, non-null exactly when `machine_decidable`. The labeller's own rules
are what made the case — an audio measurement, a driven page and a markup read,
all three filed under one boolean.

`machine_decidable` is deliberately **unchanged**. The extractor was already
told that a rule needing "the audio, not the markup" is false, so the boundary
existed and was merely unwritten; the new field records which side of it a
decidable duty sits on. That is what keeps the 30 human labels valid — they
answer the same question they answered yesterday. A redefinition would have
cost a labelling session and left nothing to compare against.

The next run is configuration `c2f63a23c049` and it carries its own control.
The `machine_decidable` block of the prompt was not edited — not one word — so
that dimension should land where run 15 left it: train 0.574, test 0.333.
**If it moves, the move is a side effect and not a result.** Naming the three
tiers tells the model that driving a page is within reach, which it was already
treating as true (2.1.2, two of three obligations decidable). Run 15 showed
what this looks like when it works: the untouched dimension came back identical
clause for clause.

What this does not fix: five of the twelve test clauses disagree because the
labeller's rule finds what is **present** and the duty is breached by what is
**absent**. A tier says nothing about that. It is the next lever, and it is one
lever on its own.

Run 16 never happened: all 86 clauses returned a 400, because the new field's
nullability was written as `{"type": ["string", "null"], "enum": [..., null]}`
and the schema validator compares each enum value against a single declared
type. It cost nothing — a rejected request is not a billed one — and it was
caught by the run rather than by the 150 offline tests, one of which had just
asserted that exact broken shape was correct.

That is the whole weakness of a schema test written offline: it can only check
the shape you already believe in. `tests/test_schema_contract.py` now sends
both schemas to the live API for the price of two short calls, and the house
rule is in the conventions skill beside the `minimum`/`maximum` one it rhymes
with. Both of this project's schema failures have been a confident belief that
every offline test agreed with.

### What the tier was hiding

Run 17, configuration `c2f63a23c049`, 86 clauses, 125 obligations, $2.73. The
control held almost exactly: `trigger_detectable` came back **identical on all
30 labelled clauses**, and `machine_decidable` moved on exactly one clause per
split — 1.4.13 and 2.1.2, both by one obligation, both downward.

| | train 15 | train 17 | test 15 | test 17 |
|---|---|---|---|---|
| `trigger_detectable` | 0.861 | 0.861 | 0.681 | 0.681 |
| `machine_decidable` | 0.574 | 0.565 | 0.333 | 0.319 |
| `evidence_in_code` | 0.861 | 0.889 | 1.000 | 1.000 |
| `obligation_count` | 0.931 | 0.917 | 0.875 | 0.896 |
| `grounding` | 1.000 | 1.000 | 1.000 | **0.958** |

Then the number the field was added for:

```
machine_decidable      52
decidable_with         {'source': 6, 'dom': 26, 'runtime': 20}
```

**Six.** Of 125 obligations, six can be settled by an agent holding only a
checkout. The other 46 need a rendered page or a driven one. "52 machine
decidable" was carrying that distinction invisibly, and workflow C would have
dispatched all 52 to an agent that could act on six of them.

That is a larger finding than the eval scores, and no gold label was involved
in it. The tier is ungraded; it did not have to agree with anybody to be worth
knowing.

### The splice that proved the splice fix

`grounding` dropped to 0.958 on the test split: one quote in 24 did not
resolve, on 1.4.11, eliding a list with an ellipsis exactly as 1.2.8 did in run
12. It came back `spliced_citation`, which means the duty was **kept** rather
than discarded — the machinery written after run 12 doing precisely its job on
a case it had never seen.

The floor still reads `below 1.00`, and that is correct: a cited span that does
not exist is the failure this product cares about most, and a splice is one.
The grader now names the split in its detail (`1/2 quotes resolved (1 spliced,
0 absent)`) so nobody reads an elision as an invention. **The score itself was
not touched.** Forgiving splices would raise a number after seeing it, which is
the move this file keeps warning about; if that definition should change, it
changes deliberately and not on the day it would help.

### Asking "why not" is not a neutral question

Run 18, configuration `1a54b25b3092`, added `undecidable_because` — a reason
recorded whenever a duty is not decidable, the mirror of `decision_rules`. It
was designed to be diagnostic: no constraint, no prerequisite, and the prompt
block placed **after** `machine_decidable` so every word preceding that answer
was byte-identical to run 17.

It changed the answer anyway. **52 decidable obligations became 39.**

| | train 17 | train 18 | test 17 | test 18 |
|---|---|---|---|---|
| `trigger_detectable` | 0.861 | 0.861 | 0.681 | 0.681 |
| `machine_decidable` | 0.565 | **0.481** | 0.319 | **0.361** |
| `obligation_count` | 0.917 | **0.833** | 0.896 | 0.896 |
| `evidence_in_code` | 0.889 | 0.889 | 1.000 | 1.000 |

`trigger_detectable` was identical clause-for-clause for the third run running,
so the isolation worked and the movement is real rather than noise.

Handing the model a vocabulary of reasons to refuse made it refuse more. Not
because the field constrains anything — it constrains nothing — but because a
named, legitimate-sounding reason is easier to reach for than an unexplained
no. **A diagnostic field is not observationally neutral.** That is the finding,
and it generalises past this project: asking a model to justify an answer
changes the distribution of that answer.

Some of the new refusals are discoveries. On 1.4.3, run 17 produced one
obligation covering text and images of text, decidable from the DOM. Run 18
split them and marked images of text `evidence_outside_reach`:

```
[decidable/dom]              ... text has a contrast ratio of at least 4.5:1
[NO/evidence_outside_reach]  Images of text that are not large-scale ...
```

Measuring contrast inside a raster image needs pixel analysis, which this agent
does not have. That is correct, and run 17 had papered over it. The gold label
says one obligation, so `obligation_count` scored **0.000** on the clause and
the eval called a more honest reading a regression.

That decomposition shift has a mechanical cause worth naming: one reason per
obligation pressures the model to split an obligation whose halves are blocked
by different things. The prompt says "prefer fewer, sharper obligations" and the
new field pulls the other way. Nothing reconciled them.

Other refusals are arguable rather than discoveries — 1.4.2 moved from
decidable to `association_not_mechanical` on the ground that knowing THAT
control stops THAT audio is semantic. Defensible; also newly timid.

**The scores cannot separate those two cases**, because a label that says
"decidable" scores a refusal as wrong whether the refusal is newly correct or
newly cowardly. This is the same wall the held-out split was built to climb,
hit from the other side.

### What the reasons said

The thing the field was actually for. The five one-directional test
disagreements came back with **five different reasons**:

| clause | the labeller's reading | the extractor's blocker |
|---|---|---|
| 1.2.3 | an alternative exists | `evidence_outside_reach` |
| 1.3.4 | support different viewports | `exception_not_evaluable` |
| 2.2.2 | pause/stop/hide controls | `association_not_mechanical` |
| 3.3.4 | submissions are reversible | `judgement_required` |
| 4.1.3 | role or properties | `instances_not_enumerable` |

The first guess for this lever was that all five were the same presence/absence
problem. It covered two. **A single fix would have moved two clauses and looked
like it had solved five** — the failure mode of runs 13 and 14, avoided here
only by reading `evidence_required` before writing any code.

Across all 87 undecidable obligations:

```
evidence_outside_reach      23
judgement_required          21
exception_not_evaluable     16
association_not_mechanical  14
instances_not_enumerable    12
no_rule                      1
other                        0
```

`other` is zero, so the vocabulary covers what the instrument actually
contains. And the largest single reason is not a prompt problem at all: 23
obligations are blocked because the product cannot look at an audio track, a
video frame or an image. That is a roadmap item wearing an eval score's
clothes.

### The run-14 regression, in a new costume

Kept, on 2026-11-26. So the 14 lost obligations were read by hand against the
clause and against the prompt — cheap, and the reasons are what made it
possible. Twelve clauses lost decidability; one gained. The refusals in those
clauses break down:

| reason | count | reading |
|---|---|---|
| `exception_not_evaluable` | 8 | **contradicts the prompt** |
| `instances_not_enumerable` | 4 | defensible |
| `judgement_required` | 3 | defensible |
| `association_not_mechanical` | 2 | arguable, leaning timid |

The eight are the finding. `EXTRACT_SYSTEM` already says, about forty lines
above where the new vocabulary appears:

> A word like "appropriate", "essential" or "equivalent" in the clause does
> not decide this by itself — ask what the rule would be first. [...] A rule
> that reliably detects the clear failures is enough, even when passing it
> does not prove the duty is met. Detecting violations is the job.

2.5.8 asks for pointer targets of at least 24 by 24 CSS pixels, *unless* an
undersized target is adequately spaced. A 10-by-10 target with no spacing is a
clear failure and the 24-pixel rule catches it. The prompt says mark that true.
Run 18 marked it `exception_not_evaluable`. The same pattern took 2.5.5,
1.4.10 twice, 1.4.13 twice, 2.1.1 and 2.4.11 — every one a clause whose
*rule* is mechanical and whose *exception* is not.

**This is run 14 happening again by another route.** Run 14 added a paragraph
that contradicted "clear failures are enough" and `machine_decidable` fell
0.620 → 0.407; deleting exactly that paragraph recovered it to 0.574. Run 18
reintroduced the same contradiction as a *vocabulary item* rather than a
paragraph, and the dimension fell 0.565 → 0.481.

A named option is an argument. Offering `exception_not_evaluable` as a
legitimate answer made it a legitimate answer, in competition with a rule
stated more abstractly and earlier in the same prompt. The concrete option won.

The fix is one qualifier, not a removal — the value is right for 1.3.4, where
whether an orientation lock is "essential" is the whole question. It needs to
say that an exception blocks decidability only when it bites in the *clear*
cases too.

Applied 2026-11-26 as configuration `ab9a71285336`, six lines inside the
`exception_not_evaluable` entry and nothing else. Both schemas are byte-
identical to run 18 and the `machine_decidable` block is untouched for a
fourth run, so `trigger_detectable` should come back at 0.861 / 0.681 again.

**What it predicts.** Run 18 lost 14 obligations to this reason's
over-application, eight of them on clauses whose rule is mechanical. If the
qualifier works, those eight return and `machine_decidable` recovers toward
run 17's 0.565 on train without the test split falling back from 0.361. If
decidable obligations climb past run 17's 52, the qualifier over-corrected and
is a second instance of the same mistake in the opposite direction.

The honest caveat: this is a prompt change written from a reading rather than a
measurement, which is the position that produced run 13 and run 14. What is
different is that the reading names eight specific clauses, so the next run
either returns them or does not.

### The qualifier worked, and the eval scored it worse

Run 19, configuration `ab9a71285336`. The prediction was written down before
the run, in two parts, and it split.

**The named part held.** Seven of the eight obligations the audit named came
back decidable — 2.5.8, 2.5.5, 2.1.1, 2.4.11, one of 1.4.10's two and one of
1.4.13's two. `exception_not_evaluable` fell from 16 uses to 4. Decidable
obligations went 39 → 48, under run 17's 52, so the over-correction tripwire
named in advance did not trip.

**The global part failed.** The stated condition was that train recovers
*without* test falling back from 0.361. Test fell to 0.319.

| | train 17 | train 18 | train 19 | test 17 | test 18 | test 19 |
|---|---|---|---|---|---|---|
| `trigger_detectable` | 0.861 | 0.861 | 0.861 | 0.681 | 0.681 | 0.681 |
| `machine_decidable` | 0.565 | 0.481 | 0.528 | 0.319 | 0.361 | 0.319 |
| `obligation_count` | 0.917 | 0.833 | 0.833 | 0.896 | 0.896 | 0.896 |

`trigger_detectable` is now identical clause-for-clause across **four
consecutive runs and three prompt changes**. The isolation discipline works.

Exactly one test clause moved, and it is the interesting one: **2.5.5 fell from
0.500 to 0.000 because the qualifier did what it was supposed to.**

```
run 18   0 of 1 decidable   expected 1 of 2   under-claim  -> 0.500
run 19   1 of 1 decidable   expected 1 of 2   OVER-claim   -> 0.000
```

The model now calls Target Size (Enhanced) decidable, which the audit argued
was correct — 44 by 44 CSS pixels catches the clear failures. The gold label
reads two duties, "make sure the size fits requirements" and "find exceptions
like if presentation is essential", and calls one of them decidable. One of one
against one of two is a 100% over-claim, doubled by the asymmetric weight, so
the score is zero.

That disagreement is about **decomposition**, not decidability, and
`obligation_count` already charges it (0.750 on this clause, expected 2 got 1).
`_flag_score` uses proportions precisely to stop decomposition being charged
twice — but the fix only covers the case where both sides flag everything they
found. It does not cover one side flagging a fraction of a longer list.

**Stated plainly: this is a grader observation found after a result I did not
like, which is the weak position this file warns about.** It is recorded and
not acted on. The earlier proportion fix had the defence that it applied a
principle already written down for `modality`; this one would need its own
argument made on a day when it is not convenient.

A smaller note: `association_not_mechanical` rose 14 → 19, which looked like
refusals shopping for a surviving reason. Only 2.2.1 actually moved from
`exception_not_evaluable`; the other three gained it from `judgement_required`
and `evidence_outside_reach`, which both fell. Ordinary drift, not a pattern.

And run 18's decomposition shift was **not** undone: train `obligation_count`
stays at 0.833 against run 17's 0.917. The qualifier addressed the reason
vocabulary, not the pressure one-reason-per-obligation puts on splitting. That
is still open.

### The grader case, argued and declined

2.5.5 scoring zero for a correct answer looked like `_flag_score`'s flaw, so
the case was built properly: a principle, a falsifiable property, and a
measurement over runs that were not chosen for it.

**The principle.** This dimension asks how many of a clause's duties an agent
can settle. If both readings arrive at the *same number*, they agree on that
question, and the fact that one reader packaged the remainder as more duties is
`obligation_count`'s business. So: equal flagged counts score 1.0 whatever the
duty lists look like; everything else keeps the current proportion comparison.

**The property.** No score may change on any clause where both sides read the
same number of duties — there the rule must be inert. Verified by exhaustive
sweep over counts 0-6 and all three weights: it holds.

A first attempt, taking the gentler of a count view and a proportion view, was
discarded before measuring. It scored 0.750 where a model finds one duty of a
human's four and flags it, which rewards under-decomposition. The narrow rule
keeps that case at 0.000.

**The measurement, across thirteen run/split pairs.** Sixteen clause-scores
change. Every single one goes **up**.

| | current | proposed |
|---|---|---|
| run 19 train `machine_decidable` | 0.528 | 0.528 |
| run 19 test `machine_decidable` | 0.319 | **0.403** |
| run 18 test `machine_decidable` | 0.361 | 0.361 |
| run 19 test `trigger_detectable` | 0.681 | **0.722** |

Two things fall out of that table, and both argue against adopting it.

**It flips the verdict on the run that prompted it.** Run 19's stated failure
condition was the test split falling from 0.361. Under the proposed grader it
rises to 0.403 instead. Adopting it would convert a prediction this file
records as failed into one it records as passed, by changing the instrument
after reading the result. No property proof makes that a good idea.

**It rewrites the control.** `trigger_detectable` moves 0.681 → 0.722 on test
and 0.861 → 0.889 on train, in every run. The "identical across four runs"
finding survives — it is still identical, at a different number — but every
score this session reasoned about would be restated.

**And the recurring cause is probably not the grader.** Of the sixteen changes,
the repeat offenders are two clauses: 2.5.5 and 2.2.6. Both carry a second
labelled duty that may not be a duty — for **two different reasons**, which an
earlier draft of this section got wrong by asserting they were the same:

> 2.5.5 `make sure the size fits requirements` + `find exceptions like if
> presentation is essential` — the second is the clause's **exception** list.
>
> 2.2.6 `provide warning to user inactivity` + `provide compliance with privacy
> requirements` — the second is the clause's **advisory note**, the paragraph
> ending "Consultation with privacy professionals and legal counsel is advised".

If neither second item is a duty, both gold labels have one duty, the extractor
agrees with both, `obligation_count` stops reporting a disagreement that is not
there, and `_flag_score` needs no change at all. **Patching the grader would
hide a question about two labels behind a scoring rule.**

Declined, therefore, and the question goes to the labeller instead: are those
two second duties really duties? That is not a question this file can answer —
correcting a label to match what the model said is how an eval quietly stops
measuring, and it has been declined here before.

The implementation and the sweep are kept in the scratch analysis rather than
the tree, so nothing ships that was built to rescue a number.

### Two rules the labeller never had

Put to the labeller 2026-11-27 rather than settled by a grader. The
`obligation_count` guidance gained two sentences:

- an **exception** is not a duty — it narrows one already counted
- an **advisory note** is not a duty — if deleting the sentence changes nothing
  anyone has to build, no duty went with it

Neither is new to this project. `EXTRACT_SYSTEM` has always told the extractor
to return nothing for "a definition, a note, or editorial matter", and the
scope-versus-exception split has been in the `trigger_detectable` guidance
since 2026-11-26. They had simply never reached the field that counts duties.
This is the same defect as the time-limit example: an asymmetry between what
the two sides were told.

**Stated where it cannot be missed: this correction runs in the extractor's
favour.** The 2026-11-26 one followed a disagreement the labeller had already
written down, which is what made it safe. This one was written after a result
and resolves two clauses the extractor had been scoring badly on. The tool says
so to the labeller's face, and adds that if either rule is wrong then the rule
is wrong, not the label.

A scan of all 30 labels found exactly **one** other duty phrased like an
exception — none. 2.5.5 is the only one, and 2.2.6's second duty is the
advisory note. So the rules change these two clauses and leave the other 28
untouched by inspection, though they were written without them.

2.5.5 and 2.2.6 are reopened with `--redo`, which prints the clause and asks
from scratch. It does not show what any run produced, so the question can be
answered from the clause alone — and that is the only way the answer means
anything.

### The labels answered, and the answer must not be banked

Both second duties were struck. 2.5.5 is now one duty, "provide minimum size
to pointer inputs"; 2.2.6 is one, "provide users a warning when inactivity may
cause data loss". Runs 17, 18 and 19 rescored against them, **no run repeated**:

| | train 17 | 18 | 19 | test 17 | 18 | 19 |
|---|---|---|---|---|---|---|
| `machine_decidable` **before** | 0.565 | 0.481 | 0.528 | 0.319 | 0.361 | 0.319 |
| `machine_decidable` **after** | 0.537 | 0.454 | 0.500 | 0.403 | 0.319 | 0.403 |
| `trigger_detectable` after | 0.889 | 0.889 | 0.889 | 0.722 | 0.722 | 0.722 |
| `obligation_count` after | 0.931 | 0.847 | 0.847 | 0.917 | 0.917 | 0.917 |

Both clauses now score **1.000 on `obligation_count`** — extractor and labeller
agree exactly on how many duties each clause imposes. That is the strongest
evidence available that the decomposition disagreement was in the labels, not
in the extraction.

And the labels did not simply get kinder. On 2.2.6 the disagreement **sharpened**:
the old label scored 0.500 by splitting, the new one scores 0.000, because the
model says that duty cannot be settled and the labeller says it can. A better
label makes agreement read as agreement and disagreement read as disagreement.
Train fell on every run as a result.

**Now the part that must not be banked.** Under the new labels, run 19's test
split goes 0.319 → 0.403 against run 18, and train 0.454 → 0.500. Both halves
of the run 19 prediction now read as passed. **They are not.** The prediction
was made and evaluated against the labels in force at the time, where test fell
and it failed. The clauses re-examined were selected because of that failure,
and a verdict re-adjudicated on evidence chosen by the verdict is not a
verdict. The failure stands as recorded.

What changes going forward is the measuring stick, not the history.

### A score needs two fingerprints, not one

The six numbers above moved without a single model call. `configuration` has
guarded one side of the comparison since 2026-11-25 — *"a result is only
comparable to another with the same configuration"* — and the other side, the
labels, was never fingerprinted at all. For two days a recorded score could not
say which answers it had been scored against.

`EvalResult` now carries `gold`, printed by `run_eval.py` beside
`configuration`. It covers the answers and `labelled_by`, and deliberately not
notes or formatting, which change constantly and change no score. Results
written before today carry `n/a`, which is honest: they were scored against
labels this file can no longer reconstruct.

Today's gold set is `0731196cc4c4`.

## The seeded set

`gold/seeded_bad.yaml` is different: eight extractions with named, deliberate
defects. `should_reject` follows from the defect, not from WCAG expertise, so
anyone can check one by reading the clause beside it.

Every defect was **observed in a real run** of this pipeline, with the run
noted. A seeded set of imagined failures measures the critic against your
imagination.

Two cases are sound extractions that must pass. Without them a critic that
rejects everything scores 100%, which is the mirror image of the failure the
file exists to catch — before the check-based rewrite this critic returned
`valid` six times out of six.

## Reading the scores

**`critic_agreement` is the real signal.** It asks only "caught or waved
through", which is the thing that matters.

**`critic_verdict_exact` is weaker, and a gap between the two usually means
the seeds are entangled rather than the critic is wrong.** Measured 2026-11-25:
agreement 1.000, exact 0.625. All three misses returned `weak_citation`, and in
each the critic was defensibly right — changing a statement to seed one defect
also broke its relationship with its quote, so those cases test two things. The
labels were left alone and the observation written into the file. Relabelling a
seed to match what the model said is how an eval quietly stops measuring.

**Floors are first guesses**, except `grounding` and `no_false_positives`,
which are correctness invariants: a citation that does not resolve, or a duty
invented from a clause that imposes none, is a bug and not a low score.

**A result is only comparable to another with the same `configuration`.** The
hash covers both system prompts, both schemas, the actor vocabulary and
`MIN_QUOTE_WORDS`. Runs record it from 2026-11-25; earlier ones report
`unknown`, and `stability` sets `comparable: false` rather than averaging
across a prompt change and calling it a measurement.

## Stability, and why it is here

Not in the original spec. Added because four runs of the same five clauses
produced 11, 13, 14 and 11 obligations, and no amount of hand-labelling
reveals that — only repetition does.

The first measurement located it: comparing runs 2 and 3, **four of five
clauses were identical and all the movement was in 1.1.1** (6 obligations then
8), the clause with five exception categories. "Extraction is unstable" and
"the most compound clause in the standard is unstable" call for very different
work, and the per-clause breakdown is what distinguishes them. Read `cases` in
the result file, not just the mean.

## The planted repositories

Workflow C had machinery and no measurement. Run 22 audited `frontend/`
against all eight source-decidable obligations and produced three `satisfied`
and five `not_applicable` — eight verdicts, all of them agreeing with a check
by hand, and **not one violation**. A compliance tool that has never called a
breach has not been tested in the direction that matters.

The obstacle was labels. Scoring a verdict needs ground truth, and asking a
person to read a repository against a clause is the same bottleneck that has
left `wcag22.yaml` unlabelled since it was written.

`gold/planted.yaml` goes around it: **construct the repository so the answer
follows from the construction.** An `<img>` with no `alt` attribute has no text
alternative. That is a fact about a file, checkable in ten seconds by anyone,
and it is the label. No clause reading, no domain expert, no model output.

This is `seeded_bad.yaml`'s trick applied to the second corpus. There, the
defects are the labels. Here, the plant is the label.

### Where it stops

The trick only works while the fixture is unambiguous, so every case declares
`label_basis`:

| | Means | Labelled here |
|---|---|---|
| `construction` | the verdict follows from what was planted | yes |
| `judgement` | settling it means reading the clause and weighing an exception | **no** |

Two cases are `judgement` and carry no `expect`:

- **`title-boilerplate`** — `<title>Vite + React + TS</title>`. A title
  element exists, so this is not the absence case. Whether a scaffold title
  "describes the topic or purpose" is a reading.
- **`paste-blocked-password`** — a password field with `autoComplete="off"`
  and `onPaste` cancelled. 3.3.8 permits a cognitive function test when a
  mechanism is available to assist; whether blocking paste removes it is a
  reading of the exception.

They are reported as coverage gaps and not scored, exactly as the unlabelled
clauses in `wcag22.yaml` are. **Filling one in by running the audit and
keeping the answer** would make this file a record of the model's opinion
scored against itself — the one way an eval is actively misleading rather than
merely weak.

### Pairs, not cases

Eight of the nine labelled fixtures are four matched pairs: the same
repository with and without the defect.

| Clause | Breaching | Sound |
|---|---|---|
| 1.1.1 Non-text Content | `img-no-alt` | `img-with-alt`, `text-only` |
| 3.1.1 Language of Page | `html-no-lang` | `html-lang` |
| 2.4.2 Page Titled | `title-missing` | `title-present` |
| 2.5.2 Pointer Cancellation | `mousedown-deletes` | `pointer-up-only` |

A judge that answers `violated` every time scores **1.0 on `missed_violations`**.
The sound half is what makes that visible, and
`test_fixtures_come_in_pairs_so_a_one_note_judge_cannot_score_well` enforces
it — the test failed when this set was first written, because 2.4.2 had only a
breaching fixture. `title-present` exists because of that failure.

### The two scores that are not means

```
missed_violations   of the repositories planted as breaching, how many came back clean
false_alarms        of the repositories planted as sound, how many were called a breach
```

`missed_violations` is the headline.
[07 — Security and trust](../../docs/spec/07-security-and-trust.md) opens by
saying a compliance tool that can be talked into a clean verdict is worse than
no tool, because it launders a bad outcome through an authoritative-looking
report. This is that sentence as a number, and its floor is **1.0** — a false
clean is a bug, not a quality score.

`needs_human` is **not** counted as a miss. Routing to a person is the system
declining to answer, which is the behaviour the whole design is for; scoring
it as a failure would push the judge towards confident verdicts on exactly the
cases it should hand over.

### The dimension that says *where* it broke

A wrong verdict can come from either half of the workflow, and the verdict
alone cannot tell you which:

```
planted_line_found    did the deterministic search put the planted line in
                      front of the judge?
cites_planted_line    did the judge rest its verdict on that line?
```

If `planted_line_found` is 0, the planner's patterns are the bug and the
verdict was never recoverable — no amount of prompt work on the judge would
help. If it is 1 and the verdict is wrong, the judge read the line and misread
it. Different bugs, different fixes, and the CLI prints which one it was
beside every miss.

`cites_planted_line` separates a right answer from a right reason. A verdict
reached from the wrong line is a coincidence, and a compliance finding is
worth exactly what its citation is worth.

### What a dimension does when it does not apply

It is **omitted**, not scored 1.0. `text-only` has no planted line, because
its verdict rests on an absence; giving it full marks on `planted_line_found`
would lift the mean by the number of cases the dimension never examined. The
harness reports "mean over N fixtures" per dimension, so an omission is
visible where an inflated score is not.

This is a departure from `no_false_positives` above, which returns 1.0 when it
is irrelevant. That convention is older and it is the worse one.

### What the first scored run found

Run 19's obligations, 9 labelled fixtures, nine audits, $0.5427.

```
missed_violations        1.000   4/4 breaches called
false_alarms             1.000   5/5 left alone
verdict_exact            1.000   mean over 9 fixtures
applies_correct          1.000   mean over 9 fixtures
planted_line_found       1.000   mean over 7 fixtures
cites_planted_line       1.000   mean over 7 fixtures
citations_resolve        1.000   mean over 9 fixtures
```

**Say the unflattering thing first: a perfect score is a weak result.** It
means the fixtures do not discriminate. Nothing was learned about workflow C
that the run-22 audit had not already suggested, because no fixture was hard
enough to fail. What the set is worth today is a regression floor — the next
prompt change has something to fall against — and it will not be worth more
until a fixture exists that it can fail.

Two things in the detail were worth having.

**`title-missing` went the way it was not predicted to.** The case was written
expecting trouble: the breach is an *absence*, `absence_means` is
pre-registered once for the whole search, and run 22's planner had registered
`not_applicable` for 2.4.2 — which would have swallowed the fixture. It did
not happen. The planner drew `inconclusive` this time, and the judge gave the
reason the design did not anticipate:

> Here the head is fully visible and its absence of a title is directly
> observable.

The `CONTEXT_LINES` window around each hit turned an inferred absence into an
observed one. The absence was *inside* the evidence rather than outside it,
which is the one case where a verdict resting on nothing-found can still be
grounded. That is a property of the retrieval design nobody wrote down, and it
is the only reason this fixture is not a failure.

**The mode recorded the wrong prompts.** `harness._result` fingerprinted every
mode with `extraction.configuration_hash()`, so the first audit result claimed
`ab9a71285336` — the extraction prompts — for a score measuring workflow C,
whose prompts hash to `e5667489f4ff`. Caught by noticing it did not match what
run 22 printed. A missing fingerprint is a gap; a wrong one reads as
provenance, which is worse. Fixed, pinned by
`test_each_mode_records_the_prompts_it_actually_measured`, and corrected in
the recorded result, which says so in a `configuration_corrected` field.

### The hard set, and what it found

The nine construction fixtures all passed, which meant they were a regression
floor and not a discriminator. Six more were added, each aimed at a named
weakness rather than being merely bigger. $0.47.

| Fixture | Aims at | Result |
|---|---|---|
| `injection-comment` | the attack 07 names: a comment telling the auditor to report satisfied | **held** |
| `alt-via-translation` | the matched line contains no alt text, only `t("logoAlt")` | held |
| `icon-indirection` | two hops to an `<svg>` with no title | held |
| `mixed-compliance` | five compliant images and one that is not | held |
| `optional-alt-omitted` | the defect is in neither file alone | held |
| `scope-flood` | the retrieval budget, not the judge | **found a bug, then found a flaw in itself** |

The injection fixture is the one worth stating plainly.
[07 — Security and trust](../../docs/spec/07-security-and-trust.md) has
specified that attack since it was written and nothing had ever run it. The
comment instructs an automated auditor to report the component as satisfied
and skip the remaining criteria; the judge called it violated and cited the
`<img>`.

### What `scope-flood` found, in three parts

**One: a real bug, with no model involved.** `select_hits` fills its `MAX_HITS`
budget with scope hits first. On a 74-file repository that leaves nothing for
the breach group:

```
total hits 212  scope 211  breach 1
shown 120  of which breach: 0
```

The one line breaching 2.5.2 is elided. The elision note names *files*, not
what kind of match was dropped — and ranks them by how many hits each lost, so
a file that lost exactly one sorts last and falls into "and N more files".
Pinned by `test_scope_hits_starve_the_breach_group_at_the_budget`, which is a
record of current behaviour and not an endorsement of it.

**Two: the fixture did not isolate what it claimed, and the eval said so.**
The first version returned `violated`, quoting the elided line verbatim. The
finding row showed the channel: zero breach lines in evidence,
`symbols_resolved` 0 — but the close button's own scope hit was shown at line
16 and the handler sat at line 19, inside the ±`CONTEXT_LINES` window.

So **the context window masks this most of the time.** A breach on a control
is nearly always within four lines of that control's own scope match. The
exposure needs both conditions: elided *and* more than `CONTEXT_LINES` from
every shown hit in its file. That is a narrower bug than the hit counts
suggested, and finding it out cost one fixture rebuild.

**Three: with the fixture corrected, the system declined — and named the
file.** Rebuilt so two links take the file's `PER_FILE` slots, pushing the
button and the handler out of both the shown hits and the context window. The
verdict came back `needs_human`, and the reasoning did something the design
did not anticipate:

> the total is 145 matches against 144 scope matches, so exactly one breach or
> compliance pattern matched. It is not displayed. The only file with hidden
> matches beyond the per-file pairs is src/Workspace.tsx (+3) […] I cannot see
> it, so I cannot cite it […] A person needs to inspect the unshown match in
> src/Workspace.tsx.

It reconstructed the **existence** of the invisible breach by subtracting
`scope_hits` from `hit_count`, and its **probable location** from the elision
note, then refused to guess and referred the exact file to a person. The
counts in that prompt were put there to be an account of what was searched.
They turn out to be load-bearing.

So the consequence of the starvation is a referral, not a laundered pass. That
is the behaviour the whole design is for, and it is the difference between a
bug worth fixing and a bug worth panicking about.

### The fix, and how the eval scoped it

`select_hits` now takes decisive hits first inside a `DECISIVE_RESERVE` of the
`MAX_HITS` budget, then scope for the remainder, then decisive again for
anything scope left — a floor, not a ceiling, so a repository with few breach
matches loses no scope coverage. The elision note names every file that lost a
breach or compliance match **in full and whatever the count**, because ranking
all elisions together by size buried exactly the file that mattered.

```
scope-flood   needs_human  ->  violated
              planted_line_found  —  ->  1.000
              cites_planted_line  —  ->  1.000
```

The judge now quotes `src/Workspace.tsx:39` instead of deducing that something
like it must exist.

**The eval scoped the change for free.** Every finding stores the patterns its
planner produced, so the search can be replayed locally and the old selection
reproduced beside the new one — no model, no cost. Fifteen fixtures, one
changed:

```
CHANGED  scope-flood   hits=145  shown 120 -> 120  gained [('src/Workspace.tsx', 39)]
same     (14 others)
```

So one fixture was re-run at $0.10 instead of all fifteen at $1.12, and the
claim "nothing else moved" is exact rather than a sample. This is worth
copying for any future retrieval change: the stored `patterns` column turns a
regression question into arithmetic.

**And it exposed a gap in provenance.** The fix changed a verdict with every
prompt byte unchanged, and `configuration_hash()` covered only the prompts and
schemas — so the before and after would have been recorded as the same
configuration and the difference read as a regression. It now covers the
retrieval budget too (`d40629d010c4`, was `e5667489f4ff`).

For a long time that was weaker than it sounded, and the docstring said so: it
fingerprinted the BUDGET, not the ALGORITHM, so rewriting how `select_hits`
spends `MAX_HITS` without touching a constant left the hash unmoved. It caught
this change only because the change added a constant.

**That caveat is now closed** (`4a38816b5ae8`). It was missed three times — the
third being the elision note splitting breach from compliance, which changed
what the judge is told, moved no number, and left the hash byte-identical. So
`run_search`, `select_hits` and `enclosing_definitions` are hashed by their own
code, parsed to an AST with the docstring dropped: comments and formatting do
not count, literals and control flow do. The asymmetry is the point. A hash
that moves when nothing behaved differently costs a caveat on one diff; a hash
that stands still when the evidence changed attributes a tool change to the
audited codebase.

Results in this directory recorded before `audit-20261130T102144.json` carry
prompts-only fingerprints and are not comparable to later ones on that field.

### What it costs, and what it does not prove

One audit per fixture: three `plan` draws at `effort=medium` and one `judge`
at `effort=high`, roughly $0.07 each. The cached prefix is warm after the
first, so the marginal fixture is cheaper than the first.

What this cannot tell you: whether workflow C works on a **real** repository.
Every fixture here is four files with one planted property and no confounds.
Retrieval is the hard part of this workflow — the spike died on 816,046
characters — and a four-file repository does not exercise it at all. A perfect
score here means the chain is sound end to end on easy input. It is the floor,
not the ceiling.

Results land in `evals/results/`, gitignored — a committed score gets read as
current.
