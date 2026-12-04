#!/usr/bin/env python3
"""Run workflow A from the terminal and print everything it produced.

    cd backend && ./.venv/bin/python scripts/run_ingest.py --limit 5

Exists because the `add-instrument` skill says to run with a small limit and
**read every obligation produced** before trusting a full ingest. A UI that
shows counts is not that; this prints the actual text so you can judge it.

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
from app.runs.tracker import RunTracker, broker  # noqa: E402
from app.workflows.ingest import ingest_wcag  # noqa: E402

DIM = "\033[2m"
BOLD = "\033[1m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
OFF = "\033[0m"


async def print_events(run_id: int, stop: asyncio.Event) -> None:
    """Live trace, same event stream the UI consumes."""
    queue = broker.subscribe(run_id)
    try:
        while not stop.is_set():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
            except TimeoutError:
                continue
            if event["type"] == "step.started":
                effort = f" {DIM}effort={event['effort']}{OFF}" if event.get("effort") else ""
                print(f"  {DIM}▸{OFF} {event['name']}{effort}", flush=True)
            elif event["type"] == "step.finished":
                usage = event.get("usage") or {}
                cached = usage.get("cache_read_input_tokens", 0)
                if event["status"] == "error":
                    print(f"    {RED}✗ {event.get('error')}{OFF}", flush=True)
                elif usage:
                    print(
                        f"    {DIM}{usage.get('input_tokens', 0)}in "
                        f"{usage.get('output_tokens', 0)}out  cache={cached}  "
                        f"${event.get('cost_usd', 0):.5f}{OFF}",
                        flush=True,
                    )
            elif event["type"] == "run.progress":
                print(f"  {DIM}… {event['message']}{OFF}", flush=True)
    finally:
        broker.unsubscribe(run_id, queue)


async def report(run_id: int) -> None:
    rows = await db.fetch(
        """
        SELECT c.ref, c.title, c.level, c.url,
               o.actor, o.modality::text AS modality, o.statement,
               o.trigger_conditions, o.trigger_logic::text AS trigger_logic,
               o.evidence_required, o.quote,
               o.evidence_in_code, o.machine_decidable,
               o.decidable_with::text AS decidable_with,
               o.undecidable_because::text AS undecidable_because,
               o.confidence, o.critic_verdict, o.critic_notes
          FROM obligation o JOIN clause c ON c.id = o.clause_id
         WHERE o.run_id = $1
         ORDER BY string_to_array(c.ref, '.')::int[], o.id
        """,
        run_id,
    )

    print(f"\n{BOLD}Obligations produced{OFF}  ({len(rows)})")
    current_ref = None
    for row in rows:
        if row["ref"] != current_ref:
            current_ref = row["ref"]
            print(f"\n{BOLD}{row['ref']} {row['title']}{OFF} "
                  f"{DIM}(Level {row['level']}) {row['url']}{OFF}")
        flags = []
        if row["machine_decidable"]:
            flags.append(f"{GREEN}decidable{OFF} {DIM}via {row['decidable_with']}{OFF}")
        elif row["evidence_in_code"]:
            flags.append(f"{YELLOW}evidence only{OFF} "
                         f"{DIM}({row['undecidable_because']}){OFF}")
        if row["critic_verdict"] and row["critic_verdict"] != "valid":
            flags.append(f"{YELLOW}critic: {row['critic_verdict']}{OFF}")
        elif row["critic_verdict"] == "valid":
            flags.append(f"{DIM}critic: valid{OFF}")
        print(f"  [{row['modality']}] {row['statement']}")
        print(f"      {DIM}actor: {row['actor']}  conf: {row['confidence']:.2f}{OFF}"
              + ("  " + "  ".join(flags) if flags else ""))
        # The connective only means something with more than one condition, and
        # it is the whole point of reading them — show it where it applies.
        conditions = row["trigger_conditions"]
        if len(conditions) > 1:
            how = "all of" if row["trigger_logic"] == "all" else "any of"
            print(f"      {DIM}· applies when {how}:{OFF}")
            for condition in conditions:
                print(f"      {DIM}    – {condition}{OFF}")
        else:
            for condition in conditions:
                print(f"      {DIM}· when: {condition}{OFF}")
        for evidence in row["evidence_required"]:
            print(f"      {DIM}· evidence: {evidence}{OFF}")
        if row["quote"]:
            print(f"      {DIM}· cites: \u201c{row['quote']}\u201d{OFF}")
        if row["critic_notes"]:
            print(f"      {DIM}· critic: {row['critic_notes']}{OFF}")

    usage = await db.fetchrow(
        """
        SELECT count(*) FILTER (WHERE kind = 'llm')                  AS llm_steps,
               coalesce(sum((usage->>'input_tokens')::int), 0)        AS input_tokens,
               coalesce(sum((usage->>'output_tokens')::int), 0)       AS output_tokens,
               coalesce(sum((usage->>'cache_read_input_tokens')::int), 0) AS cached,
               coalesce(sum((usage->>'cache_creation_input_tokens')::int), 0) AS written,
               coalesce(sum(cost_usd), 0)::float8                     AS cost
          FROM step WHERE run_id = $1 AND status = 'ok'
        """,
        run_id,
    )
    print(f"\n{BOLD}Cost{OFF}")
    print(f"  model calls : {usage['llm_steps']}")
    print(f"  tokens      : {usage['input_tokens']} in / {usage['output_tokens']} out")

    # Reads and writes answer different questions, so report them apart. Writes
    # with no reads is a cold fan-out — the prefix is fine, nothing got to reuse
    # it. Neither is the prefix never qualifying for the cache at all. Collapsing
    # both into "cache is being invalidated" points at the wrong fix.
    if usage["llm_steps"] == 0:
        print("  cached      : n/a (no model calls)")
    elif usage["cached"] > 0:
        print(f"  cache reads : {usage['cached']}   {GREEN}✓ prefix cache is hitting{OFF}")
        print(f"  cache writes: {usage['written']}")
    elif usage["written"] > 0:
        print(f"  cache reads : 0   {YELLOW}← wrote {usage['written']} tokens, reused none{OFF}")
        print("                    calls raced ahead of the first write; warm the cache first")
    else:
        print(f"  cache reads : 0   {RED}← cache never engaged{OFF}")
        print("                    prefix below the minimum, or cache_control missing")
    print(f"  total       : ${usage['cost']:.4f}")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=5,
                        help="clauses to process; omit for all 86")
    parser.add_argument("--all", action="store_true", help="process every clause")
    args = parser.parse_args()
    limit = None if args.all else args.limit

    # `anthropic.Anthropic()` does NOT resolve credentials at construction — it
    # fails at request time — so constructing it proves nothing. Check every
    # source the client actually consults: settings (which loads the repo-root
    # .env), the real environment, and an `ant auth login` profile.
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
    tracker = await RunTracker.create("ingest_wcag", {"limit": limit})
    stop = asyncio.Event()
    printer = asyncio.create_task(print_events(tracker.run_id, stop))

    print(f"{BOLD}Run {tracker.run_id}{OFF}  model={settings().model}  limit={limit or 'all'}\n")
    try:
        summary = await ingest_wcag(tracker, limit=limit)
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
        print(f"  {key:22} {value}")

    await report(tracker.run_id)
    await db.close_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
