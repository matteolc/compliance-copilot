#!/usr/bin/env python3
"""Run an eval and print what it measured.

    ./.venv/bin/python scripts/run_eval.py critic
    ./.venv/bin/python scripts/run_eval.py stability --runs 6 7
    ./.venv/bin/python scripts/run_eval.py extraction --run 7 --split test
    ./.venv/bin/python scripts/run_eval.py audit --run 19

`critic` and `audit` spend money — `audit` runs a real audit per planted
repository, roughly $0.07 each. `stability` and `extraction` read runs that
already happened and cost nothing.

This is a measurement, not a test. It prints scores and always exits 0 unless
something actually broke; a score you dislike is information, not a failure.
"""

import argparse
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import db  # noqa: E402
from app.corpus.wcag import fetch_wcag22  # noqa: E402
from evals import harness  # noqa: E402

DIM, BOLD, GREEN, YELLOW, RED, OFF = (
    "\033[2m", "\033[1m", "\033[32m", "\033[33m", "\033[31m", "\033[0m"
)

# Floors, not pass marks. Crossing one downward is the signal to look; sitting
# above one proves nothing on its own. They are first guesses except where a
# dimension is a correctness invariant rather than a quality score.
FLOORS = {
    "grounding": 1.0,            # a citation that does not resolve is a bug
    "citation_substance": 0.9,
    "critic_agreement": 0.75,
    "critic_verdict_exact": 0.5,
    "obligation_count": 0.8,
    "modality": 0.9,
    "trigger_detectable": 0.7,
    "evidence_in_code": 0.7,
    "machine_decidable": 0.7,
    "no_false_positives": 1.0,   # inventing duties from nothing is a bug
    "stability_count": 0.85,
    "stability_modality": 0.9,
    "stability_checkable": 0.85,
    # Workflow C. Two of these are invariants rather than quality scores: a
    # planted breach reported clean is the failure the product exists to not
    # have, and a search that cannot surface a planted line in a four-file
    # repository is broken rather than merely weak.
    "missed_violations": 1.0,
    "false_alarms": 0.9,
    "verdict_exact": 0.8,
    "applies_correct": 0.9,
    "planted_line_found": 1.0,
    "cites_planted_line": 0.8,
    "citations_resolve": 1.0,
}

FIXTURE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "wcag22.html"


def show(result: harness.EvalResult) -> None:
    print(f"\n{BOLD}{result.mode} eval{OFF}  {DIM}{result.at}{OFF}")
    print(f"  model         : {result.model}")
    print(f"  configuration : {result.configuration}  {DIM}(prompts + schemas){OFF}")
    if result.mode in ("extraction", "audit"):
        print(f"  gold labels   : {result.gold}  {DIM}(the answers scored against){OFF}")
    print(f"  cost          : ${result.cost_usd:.4f}")

    if result.coverage:
        print(f"\n{BOLD}Coverage{OFF}")
        for key, value in result.coverage.items():
            if key in ("unlabelled_refs", "unlabelled_ids"):
                continue
            print(f"  {key:22} {value}")
        missing = (result.coverage.get("unlabelled_refs")
                   or result.coverage.get("unlabelled_ids") or [])
        if missing:
            print(f"  {YELLOW}unlabelled: {', '.join(missing)}{OFF}")
            print(f"  {DIM}these are not scored — a gap, not a pass{OFF}")

    if not result.scores:
        print(f"\n{YELLOW}Nothing scored.{OFF}")
        return

    print(f"\n{BOLD}Scores{OFF}  {DIM}(floors are first guesses, not pass marks){OFF}")
    for score in result.scores:
        floor = FLOORS.get(score["name"])
        value = score["value"]
        mark = " "
        if floor is not None:
            mark = f"{GREEN}ok{OFF}" if value >= floor else f"{RED}below {floor:.2f}{OFF}"
        print(f"  {score['name']:24} {value:5.3f}  {mark:22} {DIM}{score['detail']}{OFF}")


def show_critic_cases(result: harness.EvalResult) -> None:
    print(f"\n{BOLD}Cases{OFF}")
    for case in result.cases:
        if case["verdict_exact"]:
            mark, colour = "exact", GREEN
        elif case["caught"]:
            mark, colour = "caught", YELLOW
        else:
            mark, colour = "MISSED", RED
        print(
            f"  {colour}{mark:7}{OFF} {case['id']:24} "
            f"{DIM}expected {case['expected_verdict']}, got {case['verdict']}{OFF}"
        )


MARK = {
    "violated": f"{RED}violated{OFF}",
    "satisfied": f"{GREEN}satisfied{OFF}",
    "needs_human": f"{YELLOW}needs human{OFF}",
    "not_applicable": f"{DIM}not applicable{OFF}",
    None: f"{RED}did not run{OFF}",
}


def show_audit_cases(result: harness.EvalResult) -> None:
    """One line per fixture, then the reasoning behind every wrong verdict.

    The reasoning is printed in full for misses and not at all for hits. A
    correct verdict needs no explanation to act on; a wrong one is only
    useful if you can see what the judge thought it was looking at, and that
    is the whole point of running this rather than reading a score.
    """
    print(f"\n{BOLD}Fixtures{OFF}")
    for case in result.cases:
        ok = case["scores"].get("verdict_exact") == 1.0
        mark = f"{GREEN}ok{OFF}  " if ok else f"{RED}WRONG{OFF}"
        found = case["scores"].get("planted_line_found")
        where = ""
        if not ok and found == 0.0:
            where = f"  {YELLOW}(search never surfaced the planted line){OFF}"
        elif not ok and found == 1.0:
            where = f"  {YELLOW}(the judge saw the planted line){OFF}"
        print(
            f"  {mark} {case['id']:24} {DIM}{case['ref']:6}{OFF} "
            f"expected {case['expected_verdict']:15} got {MARK[case['verdict']]}{where}"
        )

    wrong = [c for c in result.cases if c["scores"].get("verdict_exact") != 1.0]
    if not wrong:
        return
    print(f"\n{BOLD}What the judge said where it was wrong{OFF}")
    for case in wrong:
        print(f"\n  {BOLD}{case['id']}{OFF}  {DIM}run {case.get('run_id')}{OFF}")
        if case.get("error"):
            print(f"    {RED}{case['error']}{OFF}")
            continue
        print(f"    {DIM}absence_means={case['absence_means']}  "
              f"hits={case['hits']} ({case['scope_hits']} scope)  "
              f"plan agreement {case['plan_agreement']:.0%}{OFF}")
        print(f"    {DIM}{case['reasoning']}{OFF}")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("critic", help="seeded defects — does the critic catch them?")
    stability = sub.add_parser("stability", help="compare finished runs")
    stability.add_argument("--runs", type=int, nargs="+", required=True)
    ext = sub.add_parser("extraction", help="score a run against the gold set")
    ext.add_argument("--run", type=int, required=True)
    ext.add_argument("--split", choices=["train", "test"], default=None)
    audit = sub.add_parser(
        "audit", help="planted repositories — does workflow C reach the verdict?"
    )
    audit.add_argument("--run", type=int, required=True,
                       help="the ingest run supplying the obligations")
    audit.add_argument("--only", nargs="+", default=None,
                       help="fixture ids, to re-run one without paying for all")
    audit.add_argument("--plan-samples", type=int, default=3)
    args = parser.parse_args()

    await db.init_pool()
    try:
        if args.mode == "critic":
            html = FIXTURE.read_text() if FIXTURE.exists() else await fetch_wcag22()
            result = await harness.run_critic_eval(html)
            show(result)
            show_critic_cases(result)
        elif args.mode == "stability":
            if len(args.runs) < 2:
                print("stability needs at least two runs", file=sys.stderr)
                return 2
            result = await harness.run_stability_eval(args.runs)
            show(result)
        elif args.mode == "audit":
            result = await harness.run_audit_eval(
                args.run, only=args.only, plan_samples=args.plan_samples
            )
            show(result)
            if result.cases:
                show_audit_cases(result)
        else:
            result = await harness.run_extraction_eval(args.run, split=args.split)
            show(result)
    finally:
        await db.close_pool()

    path = result.save()
    print(f"\n{DIM}recorded in {path.relative_to(pathlib.Path.cwd())}{OFF}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
