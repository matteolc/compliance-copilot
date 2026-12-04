# 01 — Product

## The problem

Public-sector and regulated digital services carry obligations from several
instruments at once — WCAG 2.2 and EN 301 549 for accessibility, GDPR, the EU AI
Act. Two questions recur and are both expensive to answer:

1. **Which obligations apply to us?** Today this is a person reading a standard
   and forming a judgement, repeated per team, unrecorded.
2. **Does our code actually satisfy them?** Today this is an audit, months
   apart, by someone who was not there when the code was written.

Neither answer survives the next sprint. The code drifts; nobody re-checks; the
audit finding arrives a year later with no trace of why the code is that way.

## What this is

**A compliance agent that audits a codebase against regulation.**

Two corpora with different shapes — the law, and the repo (code plus git
history) — with agents bridging them. A finding cites both sides: the clause
that creates the obligation, and the `file:line` plus commit that satisfies or
violates it.

Crossing two corpora is what makes the agentic layer earn its place. Single-corpus
retrieval rarely needs an agent; a retrieve-and-answer call is enough. Planning a
search strategy against a repo from a sentence of legal prose, then adversarially
verifying what comes back, is not something one call does.

## Who it is for

| User | Needs |
|---|---|
| **Engineer on a public-sector service** | "What do I have to do, and does my code do it?" with citations they can check in seconds |
| **Delivery lead** | A countable position: *47 obligations apply, 12 unresolved, 3 waived* |
| **Auditor / reviewer** | An append-only trail of what was decided, by whom, and on what evidence |

## What it produces

1. **An obligation graph** — regulation prose turned into structured, countable,
   queryable duties, each anchored to a clause citation.
2. **Findings** — per obligation, a verdict of satisfied / violated / needs-human,
   with evidence from the codebase and the history of how it drifted.
3. **A decision record** — human waivers and overrides, append-only, outranking
   anything the model produced.

## Scope

**In scope**

- Instruments published in a machine-readable or well-structured form
- Obligations whose satisfaction is visible in source code or a rendered DOM
- Read-only analysis of a repository

**Out of scope**

- Legal advice. This tool produces evidence and citations, not conclusions about
  liability. Every finding is reviewable and every verdict is a human's to make.
- Writing or fixing code to achieve compliance.
- Runtime or behavioural testing (a real accessibility audit still needs
  assistive-technology testing with actual users — see non-goals).

## Non-goals

- **Replacing an accessibility audit.** Roughly a third of WCAG success criteria
  are not mechanically checkable at all. The tool reports what it can prove and
  says `needs-human` for the rest; it must never imply broader coverage than it
  has. `obligation.checkable_in_code` exists to make that boundary explicit.
- **A chat interface.** The product is a worked audit with a visible trace, not a
  conversation. Chat hides the mechanism, which is the opposite of what a
  defensible compliance tool needs.
- **Supporting every instrument at once.** Each instrument needs a parser and a
  calibrated extraction pass. Breadth before accuracy makes the tool untrustworthy.

## Success criteria

The product is working when:

1. A finding can be verified by a human in **under a minute** — open the clause
   link, open the code link, agree or disagree. **Met.** The clause link has
   always been stored at ingest; the code link was a path rendered as text
   until `citation.line` and `api/links.py`, which is the grounding check
   keeping the line it already had to find.
2. The **false-positive rate is low enough that findings get read.** A compliance
   tool that cries wolf is turned off, and then it has negative value.
3. **Counts are defensible.** "47 obligations apply" must survive someone asking
   which 47 and why.
4. A **re-run after a code change** tells you what regressed, not the whole list
   again.

## Current state

**Built:** Workflow A (obligation extraction) end to end against WCAG 2.2,
Workflow B (the applicability interview), Workflow C (repository audit, source
and rendered-DOM tiers) with an eval over 20 planted repositories, the
obligation graph, the run-trace infrastructure, decision memory that survives
a re-run, and the run-to-run finding diff that success criterion 4 asks for.

All four success criteria are now met rather than three. Criterion 1 — verify
a finding in under a minute — was the last, and the missing half was a code
link: a citation rendered as text meant finding the file by hand.

**Not built:** Workflows D and E, and the `runtime` tier. The diff is D's
comparison without D's trigger. The archaeology half of the product is still
specified only — git is used once, to record the commit a finding was reached
at, and nothing reads `git log` or `git blame`. See
[04 — Workflows](04-workflows.md).
