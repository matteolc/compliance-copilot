"""Choosing which clauses go in the gold set.

Stratified, and derived from the clause text alone — never from a model's
output. A gold set sampled from what the extractor produced would inherit the
extractor's blind spots: a clause it systematically misreads would never be
picked as interesting, and the eval would agree with the model by construction.

The strata come from [08 — Testing](../../docs/spec/08-testing.md): conformance
level, and whether the clause carries exceptions. Both are read off the text.
"""

import random
import re
from dataclasses import dataclass

from app.corpus.wcag import Clause

# "except", "unless", "does not apply" — the words that create the conditions
# an extraction has to carry into trigger_conditions rather than drop. These are
# where extraction gets quietly wrong, so the set over-samples them.
EXCEPTION = re.compile(r"\b(except|unless|does not apply|other than)\b", re.I)

# A clause listing alternatives usually has to become several obligations, and
# is where trigger_logic has to say "any". A crude proxy, deliberately: it only
# steers sampling, and nothing downstream depends on it being right.
ALTERNATIVES = re.compile(r",\s+or\s+|\bor\b.*\bor\b", re.I)

PER_CELL = 5  # 3 levels x {exception, no exception} x 5 = 30 clauses
TEST_PER_CELL = 2  # 12 held out, 18 for tuning
SEED = 20261125


@dataclass(frozen=True)
class Candidate:
    clause: Clause
    level: str
    has_exception: bool
    lists_alternatives: bool

    @property
    def cell(self) -> tuple[str, bool]:
        return (self.level, self.has_exception)

    @property
    def strata(self) -> list[str]:
        return [
            f"level:{self.level}",
            f"exception:{'yes' if self.has_exception else 'no'}",
            f"alternatives:{'yes' if self.lists_alternatives else 'no'}",
        ]


def describe(clause: Clause) -> Candidate:
    return Candidate(
        clause=clause,
        level=clause.level or "?",
        has_exception=bool(EXCEPTION.search(clause.body)),
        lists_alternatives=bool(ALTERNATIVES.search(clause.body)),
    )


def select(clauses: list[Clause], *, seed: int = SEED) -> list[tuple[Candidate, str]]:
    """Pick the gold clauses and assign each a train/test split.

    Deterministic given the same corpus and seed, so the set can be regenerated
    and reviewed rather than treated as a mystery file. Returns (candidate,
    split) pairs ordered by ref.

    Within a cell the pick is shuffled rather than taken in document order:
    the first clauses of any level are the famous ones, and a gold set made
    only of 1.1.1 and friends measures the part of the standard everyone
    already gets right.
    """
    rng = random.Random(seed)
    cells: dict[tuple[str, bool], list[Candidate]] = {}
    for clause in clauses:
        if clause.obsolete:
            continue
        candidate = describe(clause)
        cells.setdefault(candidate.cell, []).append(candidate)

    chosen: list[tuple[Candidate, str]] = []
    for cell in sorted(cells, key=lambda c: (c[0], c[1])):
        members = sorted(cells[cell], key=lambda c: c.clause.ref)
        rng.shuffle(members)

        # Prefer a mix on the third stratum, so a cell is not accidentally all
        # single-duty or all compound.
        with_alts = [c for c in members if c.lists_alternatives]
        without = [c for c in members if not c.lists_alternatives]
        interleaved = [c for pair in zip(with_alts, without) for c in pair]
        interleaved += [c for c in members if c not in interleaved]

        picked = interleaved[:PER_CELL]
        for index, candidate in enumerate(picked):
            chosen.append((candidate, "test" if index < TEST_PER_CELL else "train"))

    return sorted(chosen, key=lambda pair: _ref_key(pair[0].clause.ref))


def _ref_key(ref: str) -> tuple[int, ...]:
    return tuple(int(part) for part in ref.split("."))
