"""Layer 1 — parser regression tests against the vendored fixture.

A failure here means **we broke the parser**. For "W3C changed the document",
see test_source_contract.py.
"""

from collections import Counter

import pytest
from bs4 import BeautifulSoup

from app.corpus.wcag import parse_wcag22

# Expected shape of WCAG 2.2, taken from the document itself:
# 86 current success criteria plus 4.1.1 Parsing, marked obsolete and removed.
EXPECTED_TOTAL = 87
EXPECTED_CURRENT = 86
EXPECTED_LEVELS = {"A": 31, "AA": 24, "AAA": 31}


def test_criterion_counts(wcag_document):
    assert len(wcag_document.clauses) == EXPECTED_TOTAL
    current = [c for c in wcag_document.clauses if not c.obsolete]
    assert len(current) == EXPECTED_CURRENT


def test_conformance_level_split(wcag_document):
    current = [c for c in wcag_document.clauses if not c.obsolete]
    assert Counter(c.level for c in current) == EXPECTED_LEVELS
    assert sum(EXPECTED_LEVELS.values()) == EXPECTED_CURRENT


def test_no_duplicate_refs(wcag_document):
    duplicates = [r for r, n in Counter(c.ref for c in wcag_document.clauses).items() if n > 1]
    assert duplicates == []


def test_no_empty_bodies(wcag_document):
    assert [c.ref for c in wcag_document.clauses if not c.body.strip()] == []


def test_every_clause_has_an_anchor(wcag_document):
    assert [c.ref for c in wcag_document.clauses if not c.anchor] == []


# ── regression: bugs that actually occurred ──────────────────────────────────


def test_guideline_sections_are_not_parsed_as_criteria(wcag_document):
    """`class="guideline"` marks BOTH guidelines and the criteria nested inside.

    Matching a descendant `h4` made every guideline match its first criterion:
    100 clauses instead of 87, with guideline text as criterion bodies.
    """
    # A success criterion ref always has three components (1.1.1), a guideline two.
    assert all(len(c.ref.split(".")) == 3 for c in wcag_document.clauses)

    non_text = next(c for c in wcag_document.clauses if c.ref == "1.1.1")
    # The bug produced the enclosing guideline's anchor here.
    assert non_text.anchor == "non-text-content"
    assert non_text.anchor != "text-alternatives"
    assert non_text.body.startswith("All non-text content")


def test_editorial_change_badges_excluded_from_body(wcag_document):
    """`<p class="change">New</p>` is editorial chrome, not normative text."""
    target_size = next(c for c in wcag_document.clauses if c.ref == "2.5.8")
    assert not target_size.body.startswith("New")
    assert target_size.body.startswith("The size of the target for pointer inputs")
    for clause in wcag_document.clauses:
        assert clause.body.strip() not in {"New", "Changed"}


def test_obsolete_criterion_is_kept_and_flagged(wcag_document):
    """4.1.1 Parsing was removed in WCAG 2.2. Dropping it silently would make
    "what happened to 4.1.1?" unanswerable."""
    parsing = next(c for c in wcag_document.clauses if c.ref == "4.1.1")
    assert parsing.obsolete is True
    assert [c.ref for c in wcag_document.clauses if c.obsolete] == ["4.1.1"]


def test_refs_sort_numerically_not_lexically(wcag_document):
    """1.4.10 must come after 1.4.9, not between 1.4.1 and 1.4.2."""
    refs = [c.ref for c in wcag_document.clauses]
    assert refs == sorted(refs, key=lambda r: [int(p) for p in r.split(".")])
    assert refs.index("1.4.10") > refs.index("1.4.9")


# ── citations ────────────────────────────────────────────────────────────────


def test_citation_urls_resolve_to_a_real_anchor(wcag_document, wcag_html):
    """The worst failure this system can have is a citation that does not open.

    Every clause.url fragment must exist as an element id in the document.
    """
    ids = {el["id"] for el in BeautifulSoup(wcag_html, "html.parser").find_all(id=True)}
    unresolved = [
        (c.ref, c.url) for c in wcag_document.clauses if c.url.split("#")[-1] not in ids
    ]
    assert unresolved == []


def test_citation_urls_are_deep_links(wcag_document):
    for clause in wcag_document.clauses:
        assert clause.url.startswith("https://www.w3.org/TR/WCAG22/#")


# ── hierarchy and hashing ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "ref,expected_path",
    [
        ("1.1.1", "Perceivable > Text Alternatives > Non-text Content"),
        ("2.4.7", "Operable > Navigable > Focus Visible"),
        ("3.3.8", "Understandable > Input Assistance > Accessible Authentication (Minimum)"),
    ],
)
def test_principle_guideline_hierarchy(wcag_document, ref, expected_path):
    clause = next(c for c in wcag_document.clauses if c.ref == ref)
    assert clause.path == expected_path


def test_content_hash_is_stable_and_distinct(wcag_html):
    first = parse_wcag22(wcag_html)
    second = parse_wcag22(wcag_html)
    by_ref = {c.ref: c.content_hash for c in first.clauses}

    # Stable across runs — drift detection depends on this.
    assert all(by_ref[c.ref] == c.content_hash for c in second.clauses)
    # Distinct per clause — a shared hash would make drift undetectable.
    assert len(set(by_ref.values())) == len(by_ref)
