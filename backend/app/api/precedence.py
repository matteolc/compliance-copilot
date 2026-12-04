"""Which human ruling governs a finding.

Principle 5 — human decisions outrank the model — was true of the database
and of one run. `decision` points at a finding id, and re-auditing an
obligation makes a *new* finding, so a waived breach came back on the next
audit as though nobody had ever looked at it. The authority existed and
expired the moment it was most useful.

What was missing is the finding's **subject**: this repository, this duty.
`(repo, obligation_id)`, already stored, already indexed by migration 009. A
ruling recorded against any finding with that subject governs every later
finding with the same one.

Nothing is written, copied or back-filled. The carry is this read-time join,
so `decision` keeps its append-only rules and the ruling is never duplicated
into a row that could drift from the original.

**Carrying a ruling forward is not the same as it still being right**, and
this is the part that needed care rather than SQL. A waiver was recorded
against evidence a person actually read. If the code has moved since, or the
audit now rests on different lines, that signature does not cover what is in
front of you — and presenting it as though it did would suppress a real
breach under someone else's name, which is worse than losing the waiver.

So a carried ruling always arrives qualified: which finding and run it was
recorded on, whether the commit is the same, and whether it still cites the
same lines. Deciding what to do with a stale one is a person's job; this
module's only job is to refuse to hide that it is stale.
"""

from typing import Any

#: The latest ruling over the finding's subject, whichever run recorded it.
#:
#: A SQL fragment rather than two copies in two endpoints, because two copies
#: of a precedence rule is how a product ends up with two precedence rules.
#: The outer query must alias `finding` as `f`, and must select the aliases in
#: `SELECTED` below.
GOVERNING_DECISION = """
          LEFT JOIN LATERAL (
              SELECT d.verdict, d.rationale, d.decided_by, d.decided_at,
                     d.ticket_ref, d.subject_id AS finding_id,
                     g.run_id, g.revision, g.captured_at, g.citations
                FROM decision d
                JOIN finding g ON g.id = d.subject_id
               WHERE d.subject_type = 'finding'
                 AND g.repo = f.repo
                 AND g.obligation_id = f.obligation_id
               ORDER BY d.decided_at DESC
               LIMIT 1
          ) d ON true
"""

#: What the outer query must select for `attach()` to work. The first three
#: keep the names they had when a decision could only be direct, so a reader
#: of `GET /api/findings` sees the same fields and now sees them filled in on
#: a re-run as well.
SELECTED = """
               d.verdict AS human_verdict, d.rationale AS human_rationale,
               d.decided_by AS human_decided_by,
               d.decided_at AS human_decided_at,
               d.ticket_ref AS human_ticket_ref,
               d.finding_id AS decided_on_finding, d.run_id AS decided_on_run,
               d.revision AS decided_on_revision,
               d.captured_at AS decided_on_captured_at,
               d.citations AS decided_on_citations
"""

_INTERNAL = (
    "decided_on_finding",
    "decided_on_run",
    "decided_on_revision", "decided_on_captured_at",
    "decided_on_citations",
    "human_decided_at",
    "human_ticket_ref",
)


def _cited(citations: Any) -> list[tuple[str, str]]:
    """What a finding rested on, in a form two findings can be compared by.

    File and snippet only. `grounded` is the result of a check, not part of
    the evidence, so including it would report "the evidence changed" when
    all that changed is that one citation stopped resolving.
    """
    return sorted(
        (str(c.get("file", "")), str(c.get("snippet", "")))
        for c in (citations or [])
    )


def _same_state(row: dict) -> bool:
    """Was the carried ruling made against the same state of the target?

    A commit at the source tier, a capture time at the DOM tier. Both are
    NULL on the other tier's findings, so comparing `revision` alone would
    answer True for every pair of DOM findings — claiming a waiver was signed
    against the page in front of you when all that is known is that both were
    rendered from the same URL at two different moments.
    """
    return (
        row["revision"] == row["decided_on_revision"]
        and row.get("captured_at") == row.get("decided_on_captured_at")
    )


def governing(row: dict) -> dict[str, Any] | None:
    """The ruling that stands over this finding, with what qualifies it."""
    if row.get("human_verdict") is None:
        return None

    carried = row["decided_on_finding"] != row["id"]
    return {
        "verdict": row["human_verdict"],
        "rationale": row["human_rationale"],
        "decided_by": row["human_decided_by"],
        "decided_at": row["human_decided_at"],
        "ticket_ref": row["human_ticket_ref"],
        # Where the signature actually is. A reader who disagrees needs to be
        # able to go and read the finding the person was looking at.
        "finding_id": row["decided_on_finding"],
        "run_id": row["decided_on_run"],
        "carried": carried,
        # Both default to the reassuring answer when the ruling is direct,
        # because then there is nothing to have changed.
        "same_revision": not carried or _same_state(row),
        "evidence_changed": carried
        and _cited(row["citations"]) != _cited(row["decided_on_citations"]),
    }


def attach(row: Any) -> dict[str, Any]:
    """One finding row, with `decision` resolved and the join's scratch gone."""
    data = dict(row)
    decision = governing(data)
    for key in _INTERNAL:
        data.pop(key, None)
    data["decision"] = decision
    return data
