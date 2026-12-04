"""Finding rows, built with SQL.

Direct inserts rather than a real ingest or audit: the subject of the tests
that use these is rows — how a diff pairs them, which human ruling governs
them — and producing them through either workflow would make a failure
ambiguous between three of them.
"""

from app import db


async def seed(duties: list[tuple[str, str]]) -> list[int]:
    """One obligation per entry. Repeating a ref puts two duties on one clause."""
    document = await db.fetchrow(
        """INSERT INTO source_document (instrument, version, title, url, content_hash)
           VALUES ('WCAG2.2','2.2','Test','https://example.test','h') RETURNING id"""
    )
    clauses: dict[str, int] = {}
    ids: list[int] = []
    for ref, statement in duties:
        if ref not in clauses:
            row = await db.fetchrow(
                """INSERT INTO clause (document_id, ref, anchor, title, path, level,
                                       body, url, obsolete, content_hash)
                   VALUES ($1,$2,$3,$4,'p','A','body','https://example.test/#x',
                           false,'h')
                   RETURNING id""",
                document["id"], ref, ref, f"Clause {ref}",
            )
            clauses[ref] = row["id"]
        row = await db.fetchrow(
            """INSERT INTO obligation (clause_id, run_id, actor, modality, statement,
                                       trigger_conditions, trigger_logic,
                                       evidence_required, trigger_detectable,
                                       evidence_in_code, machine_decidable,
                                       decidable_with, confidence)
               VALUES ($1, 1, 'author', 'must', $2, $3, 'all', $4,
                       true, true, true, 'source', 0.9)
               RETURNING id""",
            clauses[ref], statement, ["always"], ["evidence"],
        )
        ids.append(row["id"])
    return ids


async def audit_run(**overrides) -> int:
    """An audit run whose `result` says what it audited. Identical by default,
    so a test that wants a difference has to ask for exactly one."""
    result = {
        "repo": "/r", "revision": "abc123", "configuration": "cfg1",
        "source_run": 1, "tier": "source", "obligations": 2, "findings": 2,
    } | overrides
    row = await db.fetchrow(
        """INSERT INTO run (workflow, status, result)
           VALUES ('audit_repo','succeeded',$1) RETURNING id""",
        result,
    )
    return row["id"]


async def finding(run_id: int, obligation_id: int, verdict: str, **extra) -> int:
    """`repo` and `revision` default to the audit_run defaults, because
    `(repo, obligation_id)` is the subject a human ruling attaches to."""
    row = await db.fetchrow(
        """INSERT INTO finding (run_id, obligation_id, repo, revision, applies,
                                verdict, reasoning, absence_means,
                                what_would_breach, agrees_with_prediction,
                                files_searched, hit_count, scope_hits,
                                citations_grounded, citations)
           VALUES ($1,$2,$3,$4,$5,$6,$7,'inconclusive','w',true,1,$8,1,true,$9)
           RETURNING id""",
        run_id, obligation_id,
        extra.get("repo", "/r"), extra.get("revision", "abc123"),
        verdict != "not_applicable", verdict,
        extra.get("reasoning", "because"), extra.get("hit_count", 1),
        extra.get("citations", []),
    )
    return row["id"]


async def decide(finding_id: int, verdict: str = "waived", **extra) -> int:
    row = await db.fetchrow(
        """INSERT INTO decision (subject_type, subject_id, verdict, rationale,
                                 decided_by)
           VALUES ('finding', $1, $2, $3, $4) RETURNING id""",
        finding_id, verdict,
        extra.get("rationale", "accepted risk"),
        extra.get("decided_by", "matteo"),
    )
    return row["id"]
