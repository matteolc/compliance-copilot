#!/usr/bin/env python3
"""Write the gold-set skeleton for a human to fill in.

    cd backend && ./.venv/bin/python scripts/make_gold_template.py

Generates `evals/gold/wcag22.yaml`: 30 stratified clauses, each with its text
embedded and its label fields empty. Deterministic — same corpus and seed give
the same 30 clauses, so the selection can be reviewed rather than trusted.

It deliberately does NOT pre-fill labels from a run. Correcting the model's
output is not the same as reading the clause, and a gold set built that way
inherits exactly the blind spots it exists to find. Refuses to overwrite a file
that already has labels in it.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from app.corpus.wcag import fetch_wcag22, parse_wcag22  # noqa: E402
from evals.sample import select  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parents[1] / "evals" / "gold" / "wcag22.yaml"
FIXTURE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "wcag22.html"

HEADER = """\
# Gold set — WCAG 2.2
#
# HUMAN-AUTHORED. Every `expected` block below must be filled in by someone who
# read the clause printed above it. Do not fill these in from a run's output:
# the point of this file is to disagree with the extractor where the extractor
# is wrong, and output you have "corrected" cannot do that.
#
# Regenerate the skeleton with:
#   ./.venv/bin/python scripts/make_gold_template.py
# It will refuse to overwrite labels you have already written.
#
# Fields, per clause:
#   labelled_by        your name. Null means not done; unlabelled clauses are
#                      skipped by the harness and reported as a coverage gap.
#   obligation_count   how many distinct duties this clause imposes. Graded
#                      within +/- 1, because decomposition is a judgement call.
#   modalities         one of must/should/may per expected duty, in any order.
#                      Every WCAG success criterion is a conformance
#                      requirement, so this is almost always all `must`.
#   trigger_detectable how many an agent could tell APPLY here, by reading the
#                      code. A prerequisite for deciding anything.
#   evidence_in_code   how many of those duties an agent could find and quote
#                      the artefact for, even if judging it needs a person.
#   machine_decidable  how many it could reach the verdict on alone. Implies
#                      evidence_in_code, so it can never be larger. Be strict:
#                      over-claiming is penalised twice as hard.
#   decision_rules     optional, one per duty you called machine_decidable: the
#                      concrete check that settles it. Not graded. It turns a
#                      claim into something another reader can argue with.
#   key_duties         one short phrase per expected duty, in your words. Not
#                      graded yet; it is the input for semantic matching, and
#                      it records what you meant by the count above.
#   notes              anything the next reader needs. Disagreements welcome.
#
# Splits are assigned, not chosen: `test` clauses are held out so a prompt
# tuned against `train` can be measured against something it never saw.
"""


def main() -> int:
    if OUT.exists():
        existing = yaml.safe_load(OUT.read_text()) or {}
        if any(c.get("labelled_by") for c in existing.get("clauses", [])):
            print(
                f"{OUT} already contains labels — not overwriting.\n"
                "Delete it deliberately if you really mean to start again.",
                file=sys.stderr,
            )
            return 1

    html = FIXTURE.read_text() if FIXTURE.exists() else None
    if html is None:
        import asyncio

        html = asyncio.run(fetch_wcag22())

    document = parse_wcag22(html)
    chosen = select(document.clauses)

    clauses = [
        {
            "ref": candidate.clause.ref,
            "title": candidate.clause.title,
            "level": candidate.clause.level,
            "url": candidate.clause.url,
            "split": split,
            "strata": candidate.strata,
            "clause_text": candidate.clause.body.strip() + "\n",
            "labelled_by": None,
            "expected": {
                "obligation_count": None,
                "modalities": [],
                "trigger_detectable": None,
                "evidence_in_code": None,
                "machine_decidable": None,
                "decision_rules": [],
                "key_duties": [],
            },
            "notes": "",
        }
        for candidate, split in chosen
    ]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(
        {"instrument": "WCAG 2.2", "clauses": clauses},
        sort_keys=False,
        allow_unicode=True,
        width=78,
        default_flow_style=False,
    )
    OUT.write_text(HEADER + "\n" + body)

    splits = {"train": 0, "test": 0}
    for _, split in chosen:
        splits[split] += 1
    print(f"wrote {OUT.relative_to(pathlib.Path.cwd())}")
    print(f"  {len(chosen)} clauses — {splits['train']} train, {splits['test']} test")
    print("  every label is empty; it is not a gold set until a person fills it in")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
