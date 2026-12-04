"""Source contract — does the LIVE document still match our fixture?

Excluded from the commit tier (`-m 'not network'`). Run nightly:

    pytest -m network

**A failure here does not mean the code is broken.** It means W3C republished
the spec. The response is to review the change, re-vendor the fixture, and
re-run the Layer 1 suite — not to hotfix the parser.

Keeping this separate from test_parser.py is the whole point: a red build
because someone edited `wcag.py` and a red build because a standards body
published on a Tuesday are different incidents, and conflating them trains
people to ignore the signal.
"""

import pytest

from app.corpus.wcag import fetch_wcag22, parse_wcag22
from tests.test_parser import EXPECTED_CURRENT, EXPECTED_LEVELS, EXPECTED_TOTAL

pytestmark = pytest.mark.network


@pytest.fixture(scope="module")
async def live_document():
    return parse_wcag22(await fetch_wcag22())


async def test_live_document_still_parses(live_document):
    assert len(live_document.clauses) == EXPECTED_TOTAL, (
        "W3C published a different number of success criteria. Review the "
        "change, re-vendor tests/fixtures/wcag22.html, re-run the suite."
    )
    current = [c for c in live_document.clauses if not c.obsolete]
    assert len(current) == EXPECTED_CURRENT


async def test_live_conformance_levels_unchanged(live_document):
    from collections import Counter

    current = [c for c in live_document.clauses if not c.obsolete]
    assert Counter(c.level for c in current) == EXPECTED_LEVELS


async def test_live_matches_vendored_fixture(live_document, wcag_document):
    """Clause-for-clause comparison. The first thing to look at when the
    nightly run goes red — it names exactly which clauses moved."""
    live = {c.ref: c.content_hash for c in live_document.clauses}
    vendored = {c.ref: c.content_hash for c in wcag_document.clauses}

    assert set(live) - set(vendored) == set(), "new criteria published"
    assert set(vendored) - set(live) == set(), "criteria removed"

    changed = sorted(ref for ref in vendored if live[ref] != vendored[ref])
    assert changed == [], f"normative text changed for: {changed}"
