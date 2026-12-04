"""Comparing one audit run against another.

Success criterion 4 in [01 — Product](../../../docs/spec/01-product.md): *a
re-run after a code change tells you what regressed, not the whole list
again.* Until this module there was nothing in the product that joined a
finding to the finding before it — the comparison that produced run 54's
write-up was done by hand, in SQL, by someone who already knew what to look
for.

The join itself is trivial. What is not trivial, and what the rest of this
file is about, is that **a verdict can move for three different reasons and
only one of them is drift**:

1. the repository changed — the finding is about the code, and this is the
   reading the whole feature exists for;
2. the audit configuration changed — prompts or the retrieval budget moved,
   so the verdict says something about the tool and nothing about the code;
3. neither changed — the same question was answered two different ways, which
   is instability, and is the one case no other part of this product measures.

Runs 40 and 54 of this project are case 2: same repository, same commit, same
source extraction, a different `configuration_hash`. A diff that reported
"1.1.1 improved" would be stating something false about the reference app,
which did not change at all. So attribution is computed first and carried at
the top of the response, and the per-row movement is deliberately named
`moved` rather than `regressed` — the row reports what changed, the header
reports what could have caused it.
"""

from typing import Any

from . import precedence

# How close a verdict is to a breach. `needs_human` is NOT on this scale.
#
# `not_applicable` and `satisfied` deliberately share a rank. Both say "there
# is nothing to do here", and ranking them against each other would turn a
# change in what the clause governs into a regression or a fix, neither of
# which it is. The move between them is reported as `sideways`.
SEVERITY = {"not_applicable": 0, "satisfied": 0, "violated": 1}

# `needs_human` used to sit at rank 1, between the settled verdicts and
# `violated`, which made becoming unsettled an improvement from one side and a
# regression from the other. Run 114 is where that bit: 2.4.2 went from a
# hand-confirmed `violated` to a referral and the diff reported "2 better" on
# a pair where a real breach had stopped being called.
#
# The ladder was conflating two questions. How bad is this finding, and did
# the tool manage to settle it at all? A referral is not a mild breach, it is
# the absence of a verdict — so crossing that line is its own kind of move,
# named in the direction it went, and severity is ranked only between verdicts
# that exist. The row still shows `before -> after` side by side, so a reader
# who wants to know which way a referral resolved can see it; what they can no
# longer do is read it off a count that was never measuring that.
UNDECIDED = "needs_human"

#: What the run-level header can blame a movement on.
ATTRIBUTIONS = (
    "code",
    "configuration",
    "coverage",
    "code_and_configuration",
    "nothing",
    "different_repository",
)

CAVEATS = {
    # The intended reading, and the only one that needs no warning.
    "code": None,
    "configuration": (
        "The repository is unchanged and the audit configuration is not. A "
        "verdict that moved here says something about the tool, not about "
        "the code."
    ),
    "code_and_configuration": (
        "Both the repository and the audit configuration changed, so no "
        "movement can be attributed to either. Re-run the earlier commit "
        "under the current configuration to separate them."
    ),
    "nothing": (
        "Same repository, same commit, same configuration. Anything that "
        "moved here moved on its own: that is instability, not drift."
    ),
    "coverage": (
        "These runs captured different pages. A verdict can move because "
        "evidence exists on a page only one of them looked at, so nothing "
        "here separates a change in the deployment from a change in what "
        "was examined. Re-run both over the same routes to compare them."
    ),
    "different_repository": (
        "These runs audited different repositories. This is a comparison "
        "between two codebases, not a history of one."
    ),
}


def _same_routes(before: dict, after: dict) -> bool:
    """Did the two runs look at the same pages?

    Compared as a set, because the route list is what was captured and not
    an order the judge reads in. Both `None` at the source tier, where there
    are no routes and the question does not arise.

    This exists because deep links made the question real. While this app
    offered the DOM tier one state, every capture was `["/"]` and the route
    list could not move; now a reader can point the auditor at
    `/?run=19&audit=1`, and widening the list from one page to four is
    neither a change in the deployment nor a change in the configuration —
    the two causes `attribution()` knew about. Without this, the run that
    looks at more would read as the deployment having changed.
    """
    old, new = before.get("routes"), after.get("routes")
    if old is None or new is None:
        return old == new
    return sorted(old) == sorted(new)


def moved(before: dict | None, after: dict | None) -> str:
    """How one obligation's verdict changed between the two runs.

    `added` and `dropped` are not failures — they are usually the `limit` on
    one of the runs, or a narrowed `obligation_ids`. They are reported rather
    than hidden because a diff that silently drops the obligations only one
    side audited would understate its own coverage.
    """
    if before is None and after is None:
        raise ValueError("an obligation must appear on at least one side")
    if before is None:
        return "added"
    if after is None:
        return "dropped"
    was, now = before["verdict"], after["verdict"]
    if was == now:
        return "same"
    if now == UNDECIDED:
        return "unsettled"
    if was == UNDECIDED:
        return "settled"
    delta = SEVERITY[now] - SEVERITY[was]
    if delta > 0:
        return "worse"
    if delta < 0:
        return "better"
    return "sideways"


def attribution(before: dict, after: dict) -> dict[str, Any]:
    """What differs between the two runs besides their findings.

    Read off `run.result`, which records `repo`, `revision` and
    `configuration` for exactly this purpose. `configuration_hash()`
    fingerprints the prompts *and* the retrieval budget — that coverage was
    extended after a retrieval fix moved a verdict with every prompt byte
    unchanged, which is the failure this function would otherwise report as
    drift.
    """
    same_repo = before.get("repo") == after.get("repo")
    same_configuration = before.get("configuration") == after.get("configuration")
    same_routes = _same_routes(before, after)

    # "The audited thing is in the same state" means a commit at the source
    # tier and a capture time at the DOM tier, because a rendered deployment
    # has no commit. Both DOM runs carry `revision: None`, so comparing that
    # alone would call two captures of a moving deployment identical — and
    # the whole point of this function is that `nothing` is reported as
    # instability. Two captures are never the same state: nobody can prove
    # the server returned the same bytes twice.
    same_revision = (
        before.get("revision") == after.get("revision")
        and before.get("captured_at") == after.get("captured_at")
    )

    if not same_repo:
        cause = "different_repository"
    # Ahead of the rest, because it is the one that makes the *evidence*
    # rather than the verdict the thing that moved, and because at the DOM
    # tier `same_revision` is always false — two captures are never the same
    # state — so a widened route list would otherwise be reported as `code`,
    # which says the deployment changed when only the auditor's reach did.
    elif not same_routes:
        cause = "coverage"
    elif not same_revision and not same_configuration:
        cause = "code_and_configuration"
    elif not same_revision:
        cause = "code"
    elif not same_configuration:
        cause = "configuration"
    else:
        cause = "nothing"

    return {
        "same_repo": same_repo,
        "same_revision": same_revision,
        "same_configuration": same_configuration,
        "same_routes": same_routes,
        "attributable_to": cause,
        "caveat": CAVEATS[cause],
    }


def compare(
    before_rows: list[dict],
    after_rows: list[dict],
    *,
    attributed: dict[str, Any],
) -> dict[str, Any]:
    """Pair findings by obligation and count what moved.

    Pairing is by `obligation_id` and nothing else. Two ingest runs do not
    agree — an obligation is model output — so matching across extractions by
    clause reference would compare two different duties and call the
    difference a regression. The endpoint refuses that comparison outright
    rather than pairing on something weaker here.
    """
    before = {row["obligation_id"]: row for row in before_rows}
    after = {row["obligation_id"]: row for row in after_rows}

    rows = []
    for obligation_id in before.keys() | after.keys():
        old, new = before.get(obligation_id), after.get(obligation_id)
        anchor = new or old
        rows.append(
            {
                "obligation_id": obligation_id,
                "clause_ref": anchor["clause_ref"],
                "clause_title": anchor["clause_title"],
                "clause_url": anchor["clause_url"],
                "level": anchor["level"],
                "statement": anchor["statement"],
                "moved": moved(old, new),
                "before": _side(old),
                "after": _side(new),
                # The ruling that stands over this obligation in this
                # repository, from whichever run recorded it, qualified
                # against the LATER finding — that is the one a reader is
                # deciding about now. Where the later run did not audit this
                # obligation, the earlier finding is all there is to qualify
                # it against.
                "decision": precedence.governing(new or old),
            }
        )

    rows.sort(key=lambda r: (_ORDER[r["moved"]], _ref_key(r["clause_ref"])))

    summary = {move: 0 for move in _ORDER}
    for row in rows:
        summary[row["moved"]] += 1
    # The number nothing else in this product computes: verdicts that moved
    # while the repository, the commit and the configuration all stood still.
    summary["unstable"] = (
        sum(summary[move] for move in ("worse", "better", "sideways",
                                       "unsettled", "settled"))
        if attributed["attributable_to"] == "nothing"
        else 0
    )
    return {"summary": summary, "rows": rows}


# Breaches and movement first: what an operator opened the page to see.
_ORDER = {
    "worse": 0,
    # A decision that became a referral ranks with the regressions rather than
    # with the fixes: something the tool used to settle, it no longer does.
    "unsettled": 1,
    "settled": 2,
    "better": 3,
    "sideways": 4,
    "added": 5,
    "dropped": 6,
    "same": 7,
}


def _ref_key(ref: str) -> list[int]:
    """Sort 1.4.10 after 1.4.2, which a string sort does not."""
    try:
        return [int(part) for part in ref.split(".")]
    except ValueError:
        return []


def _side(row: dict | None) -> dict[str, Any] | None:
    """One run's half of a pair.

    `reasoning` is included rather than left to a second request: the whole
    point of putting two verdicts beside each other is to read why they
    differ, and a diff that makes you go and fetch both halves separately has
    not saved anyone the work they were doing by hand.
    """
    if row is None:
        return None
    citations = row["citations"] or []
    return {
        "finding_id": row["id"],
        "verdict": row["verdict"],
        "applies": row["applies"],
        "reasoning": row["reasoning"],
        "hit_count": row["hit_count"],
        "scope_hits": row["scope_hits"],
        "files_searched": row["files_searched"],
        "citations": len(citations),
        "fabricated": sum(1 for c in citations if not c.get("grounded")),
        "plan_agreement": row["plan_agreement"],
    }
