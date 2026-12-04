#!/usr/bin/env python3
"""Run workflow C from the terminal: audit a repository against a run's obligations.

    cd backend && ./.venv/bin/python scripts/run_audit.py --run 19 --repo frontend
    ./.venv/bin/python scripts/run_audit.py --run 19 --repo frontend --limit 3

A relative `--repo` is relative to AUDIT_ROOT, **not** to the directory you
are standing in — the API has no meaningful working directory, and one rule
for both callers is worth more than the convenience of `../frontend`.

The target must sit under AUDIT_ROOT, which defaults to this project. To audit
a checkout elsewhere, widen it deliberately in `.env`:

    AUDIT_ROOT=/Users/me/code

This replaces `spike_repo_audit.py`, whose logic now lives in `app/repo/scan.py`
(deterministic), `app/llm/audit.py` (the two prompts) and
`app/workflows/audit.py` (the run). The difference that matters is the last
line of each finding: it has an id, because it is a row.

Needs ANTHROPIC_API_KEY (or an `ant auth login` profile) and a running Postgres.
"""

import argparse
import asyncio
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


from app import db  # noqa: E402
from app.config import ROOT, settings  # noqa: E402
from app.runs.tracker import RunTracker  # noqa: E402
from app.workflows.audit import audit_repo  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from run_ingest import print_events  # noqa: E402

DIM = "\033[2m"
BOLD = "\033[1m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"
OFF = "\033[0m"

MARK = {
    "violated": f"{RED}VIOLATED{OFF}",
    "satisfied": f"{GREEN}satisfied{OFF}",
    "needs_human": f"{YELLOW}needs human{OFF}",
    "not_applicable": f"{DIM}does not apply{OFF}",
}


async def report(run_id: int) -> None:
    """Print the findings by reading them BACK from the database.

    Deliberately a query rather than the workflow's return value: the thing
    this script exists to demonstrate is that an audit now leaves rows behind,
    and printing the in-memory result would prove nothing about that.
    """
    rows = await db.fetch(
        """
        SELECT f.id, f.verdict::text AS verdict, f.applies, f.reasoning,
               f.absence_means, f.what_would_breach, f.agrees_with_prediction,
               f.files_searched, f.hit_count, f.scope_hits,
               f.plan_agreement::float8 AS plan_agreement,
               f.citations, f.citations_grounded, f.patterns,
               c.ref, c.title, c.level, o.statement
          FROM finding f
          JOIN obligation o ON o.id = f.obligation_id
          JOIN clause c     ON c.id = o.clause_id
         WHERE f.run_id = $1
         ORDER BY CASE f.verdict
                    WHEN 'violated' THEN 0 WHEN 'needs_human' THEN 1
                    WHEN 'satisfied' THEN 2 ELSE 3 END,
                  string_to_array(c.ref, '.')::int[], f.id
        """,
        run_id,
    )

    print(f"\n{BOLD}Findings{OFF}  ({len(rows)})")
    for row in rows:
        print(f"\n{BOLD}{row['ref']} {row['title']}{OFF} "
              f"{DIM}(Level {row['level']}){OFF}  {MARK[row['verdict']]} "
              f"{DIM}#{row['id']}{OFF}")
        print(f"  {DIM}{row['statement'][:110]}{OFF}")
        print(f"  {CYAN}searched{OFF} {row['files_searched']} files, "
              f"{row['hit_count']} matches ({row['scope_hits']} scope)"
              f"  {DIM}absence would mean: {row['absence_means']}{OFF}")

        agreement = row["plan_agreement"] or 0.0
        shade = GREEN if agreement >= 0.8 else (YELLOW if agreement >= 0.4 else RED)
        print(f"  {DIM}plans found {OFF}{shade}{agreement:.0%}{OFF}"
              f"{DIM} of the same lines, union {len(row['patterns'])} patterns{OFF}")

        if not row["agrees_with_prediction"]:
            print(f"  {YELLOW}overruled the pre-registered prediction{OFF}")
        for citation in row["citations"]:
            ok = f"{GREEN}+{OFF}" if citation["grounded"] else f"{RED}FABRICATED{OFF}"
            print(f"    {ok} {citation['file']}: {citation['snippet'][:90]}")
        # Not truncated. The reasoning is what a reader checks the verdict
        # against, so cutting it to fit a terminal throws away the product.
        print(f"  {DIM}{row['reasoning']}{OFF}")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=int, required=True,
                        help="the ingest run supplying obligations")
    parser.add_argument("--repo", required=True,
                        help="path to audit (source tier), or the base URL "
                             "to render (dom tier)")
    parser.add_argument("--tier", default="source", choices=("source", "dom"))
    parser.add_argument("--route", action="append", dest="routes",
                        metavar="PATH",
                        help="dom tier: a page to render, repeatable. "
                             "Defaults to /. Nothing outside these is looked "
                             "at, and the duties about a SET of pages need "
                             "more than one.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--obligation", type=int, action="append", dest="obligation_ids",
                        metavar="ID",
                        help="audit only this duty, repeatable. The workflow has "
                             "taken `obligation_ids` since it was written and the "
                             "API exposes it; re-measuring one clause from the "
                             "terminal meant a throwaway script until now.")
    parser.add_argument("--plan-samples", type=int, default=3,
                        help="how many times to draw each search plan. The "
                             "patterns union; a disagreement about what "
                             "absence means collapses to inconclusive.")
    parser.add_argument("--include-tests", action="store_true",
                        help="audit *.test.* too; off by default, since a test "
                             "file renders to nobody")
    args = parser.parse_args()

    has_credentials = bool(
        settings().anthropic_api_key
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        or (pathlib.Path.home() / ".config" / "anthropic").is_dir()
    )
    if not has_credentials:
        print(
            f"{RED}No Anthropic credentials found.{OFF}\n"
            f"  Put ANTHROPIC_API_KEY in {ROOT / '.env'},\n"
            f"  export it in your shell, or run `ant auth login`."
            f" Nothing was spent.",
            file=sys.stderr,
        )
        return 2

    await db.init_pool()
    tracker = await RunTracker.create(
        "audit_repo",
        {"repo": args.repo, "source_run": args.run, "tier": args.tier,
         "limit": args.limit, "obligation_ids": args.obligation_ids,
         "plan_samples": args.plan_samples,
         "include_tests": args.include_tests, "routes": args.routes},
    )
    stop = asyncio.Event()
    printer = asyncio.create_task(print_events(tracker.run_id, stop))

    print(f"{BOLD}Run {tracker.run_id}{OFF}  model={settings().model}  "
          f"auditing {args.repo} against run {args.run} at tier {args.tier}\n")
    try:
        summary = await audit_repo(
            tracker,
            source_run=args.run,
            repo=args.repo,
            tier=args.tier,
            limit=args.limit,
            obligation_ids=args.obligation_ids,
            plan_samples=args.plan_samples,
            include_tests=args.include_tests,
            routes=args.routes,
        )
        await tracker.finish(summary)
    except Exception as exc:
        await tracker.fail(f"{type(exc).__name__}: {exc}")
        stop.set()
        await printer
        print(f"\n{RED}Run failed: {type(exc).__name__}: {exc}{OFF}", file=sys.stderr)
        await db.close_pool()
        return 1

    stop.set()
    await printer

    print(f"\n{BOLD}Summary{OFF}")
    for key, value in summary.items():
        print(f"  {key:24} {value}")

    await report(tracker.run_id)
    print(f"\n{DIM}These are rows. "
          f"GET /api/findings?run={tracker.run_id}{OFF}")
    await db.close_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
