"""Layer 1 — deterministic units: grounding, pricing, schema conformance."""

import pytest

from app.corpus.wcag import Clause
from app.llm import extraction
from app.llm.client import PRICING, price, usage_dict


def clause(body: str) -> Clause:
    return Clause(
        ref="1.1.1", anchor="a", title="t", path="p", level="A", body=body, url="u"
    )


# ── grounding check ──────────────────────────────────────────────────────────
#
# This is the cheapest high-value check in the system: it catches a confident
# obligation supported by text the clause does not contain.


@pytest.mark.parametrize(
    "body,quote,grounded",
    [
        ("All non-text content has a text alternative.", "has a text alternative", True),
        ("All non-text content has a text alternative.", "HAS A TEXT ALTERNATIVE", True),
        # The parser collapses whitespace, so the check must too.
        ("All non-text   content\nhas an alt.", "non-text content has an alt", True),
        ("All non-text content has a text alternative.", "", False),
        ("All non-text content has a text alternative.", "   ", False),
        # The failure that matters: plausible, fluent, not in the source.
        ("All non-text content has a text alternative.", "must include an aria-label", False),
        # Near-miss paraphrase must NOT pass.
        ("All non-text content has a text alternative.", "has text alternatives", False),
    ],
)
def test_quote_grounding(body, quote, grounded):
    assert extraction.quote_is_grounded(clause(body), quote) is grounded


def test_grounding_is_substring_not_fuzzy():
    """No fuzzy matching. A quote is either in the source or it is not."""
    c = clause("The size of the target for pointer inputs is at least 24 by 24 CSS pixels")
    assert extraction.quote_is_grounded(c, "at least 24 by 24 CSS pixels")
    assert not extraction.quote_is_grounded(c, "at least 44 by 44 CSS pixels")


# ── splices: not grounded, and not fabrications either ───────────────────────

WCAG_128 = (
    "An alternative for time-based media is provided for all prerecorded "
    "synchronized media and for all prerecorded video-only media."
)


@pytest.mark.parametrize(
    "quote,expected",
    [
        # Verbatim, the only thing that counts as resolved.
        ("all prerecorded video-only media", "grounded"),
        # Observed on 1.2.8, 2026-11-26: half a conjunction elided away. Both
        # fragments are in the clause, in order, so the duty is real — but no
        # such span exists, so the citation does not resolve.
        (
            "An alternative for time-based media is provided for ... all "
            "prerecorded video-only media",
            "spliced",
        ),
        ("An alternative for time-based media … all prerecorded video-only media", "spliced"),
        # Order is part of a quote. Fragments reassembled backwards are not a
        # citation of anything.
        ("all prerecorded video-only media ... An alternative for time-based", "absent"),
        # A fragment this short is not evidence; allowing it would let an
        # ellipsis launder an invented sentence into a "splice".
        ("An ... media", "absent"),
        # One fragment missing is a fabrication, ellipsis or not.
        ("An alternative for time-based media ... for all live media", "absent"),
    ],
)
def test_quote_grounding_three_states(quote, expected):
    assert extraction.quote_grounding(clause(WCAG_128), quote) == expected


def test_a_splice_is_still_not_grounded():
    """`quote_grounded` keeps its meaning: the span was found, exactly. The new
    state changes what happens next, never what the column claims."""
    spliced = "An alternative for time-based media is provided for ... all prerecorded video-only media"
    assert extraction.quote_grounding(clause(WCAG_128), spliced) == "spliced"
    assert not extraction.quote_is_grounded(clause(WCAG_128), spliced)


# ── cost accounting ──────────────────────────────────────────────────────────


class FakeUsage:
    def __init__(self, inp=0, out=0, cache_read=0, cache_write=0):
        self.input_tokens = inp
        self.output_tokens = out
        self.cache_read_input_tokens = cache_read
        self.cache_creation_input_tokens = cache_write


def test_price_matches_the_published_rates():
    usage = FakeUsage(inp=1_000, out=500, cache_read=10_000, cache_write=2_000)
    expected = (1_000 * 4.00 + 500 * 20.00 + 10_000 * 0.20 + 2_000 * 5.00) / 1_000_000
    assert price("claude-opus-5-5", usage) == pytest.approx(expected)
    assert price("claude-opus-5-5", usage) == pytest.approx(0.026)


def test_cache_reads_are_an_order_of_magnitude_cheaper():
    """The whole caching argument rests on this ratio. If the table drifts,
    every cost figure in the UI quietly becomes fiction."""
    rates = PRICING["claude-opus-5-5"]
    assert rates["cache_read"] == pytest.approx(rates["in"] / 20)
    assert rates["cache_write"] == pytest.approx(rates["in"] * 1.25)


def test_unknown_model_costs_zero_rather_than_raising():
    assert price("some-future-model", FakeUsage(inp=1000)) == 0.0


def test_usage_dict_tolerates_missing_fields():
    class Sparse:
        input_tokens = 5

    assert usage_dict(Sparse()) == {
        "input_tokens": 5,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }


# ── schema conformance (meta-test) ───────────────────────────────────────────
#
# Enforces the house convention mechanically instead of by code review.


def walk_objects(schema: dict):
    if schema.get("type") == "object":
        yield schema
    for sub in schema.get("properties", {}).values():
        yield from walk_objects(sub)
    if "items" in schema:
        yield from walk_objects(schema["items"])


@pytest.mark.parametrize(
    "name,schema",
    [("EXTRACT_SCHEMA", extraction.EXTRACT_SCHEMA), ("CRITIC_SCHEMA", extraction.CRITIC_SCHEMA)],
)
def test_schema_is_strict(name, schema):
    objects = list(walk_objects(schema))
    assert objects, f"{name}: no object nodes found"
    for node in objects:
        assert node.get("additionalProperties") is False, name
        assert set(node.get("required", [])) == set(node["properties"]), name


@pytest.mark.parametrize(
    "schema,model",
    [
        (extraction.EXTRACT_SCHEMA, extraction.ExtractionResult),
        (extraction.CRITIC_SCHEMA, extraction.CriticResult),
    ],
)
def test_schema_and_pydantic_model_agree(schema, model):
    """The schema is the wire contract; the model validates what comes back.
    If they drift, responses pass the API and fail validation."""
    assert set(schema["properties"]) == set(model.model_fields)


# ── critic verdict ───────────────────────────────────────────────────────────
#
# The critic answers four narrow questions; this function decides what they
# mean together. Keeping the rule in code rather than in the prompt is what
# makes it testable at all, and what stops a verdict shifting silently when
# someone edits prose.


def critique(**overrides) -> extraction.CriticResult:
    return extraction.CriticResult(**{
        "quote_supports_statement": True,
        "single_obligation": True,
        "conditions_complete": True,
        "modality_correct": True,
        "reasoning": "r",
        "missing_conditions": [],
        "revised_statement": None,
        **overrides,
    })


@pytest.mark.parametrize(
    "answers,expected",
    [
        ({}, "valid"),
        ({"quote_supports_statement": False}, "weak_citation"),
        ({"single_obligation": False}, "should_be_split"),
        ({"conditions_complete": False}, "incomplete"),
        ({"modality_correct": False}, "incomplete"),
    ],
)
def test_critic_verdict(answers, expected):
    assert (
        extraction.critic_verdict(critique(**answers), grounding="grounded")
        == expected
    )


def test_an_absent_quote_outranks_every_other_answer():
    """Groundedness is decided in code, not by the critic. A quote that is not
    in the clause is a fabrication whatever the critic thought of it."""
    verdict = extraction.critic_verdict(critique(), grounding="absent")
    assert verdict == "not_an_obligation"


def test_a_spliced_quote_is_a_citation_fault_not_a_rejection():
    """Observed on clause 1.2.8 in the run of 2026-11-26. Both fragments of
    the quote are in the clause and the duty is real; the span joining them
    is not. Rejecting it would discard a duty the clause plainly imposes —
    the mistake the weak-citation split was written to stop, surviving in
    the branch that never reached the critic's answers."""
    verdict = extraction.critic_verdict(critique(), grounding="spliced")
    assert verdict == "spliced_citation"


def test_a_present_but_unsupportive_quote_is_not_a_rejection():
    """The distinction the full WCAG run exposed: three correct obligations on
    clause 1.4.1 were thrown away because a weak citation and an invented duty
    shared one verdict. The duty stands; only the evidence is wrong."""
    verdict = extraction.critic_verdict(
        critique(
            quote_supports_statement=False,
            single_obligation=False,
            conditions_complete=False,
            modality_correct=False,
        ),
        grounding="grounded",
    )
    assert verdict == "weak_citation"


# ── quote substance ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "quote,substantial",
    [
        ("indicating an action", False),
        ("Color is not used as the only visual means of indicating an action", True),
        ("", False),
        ("one two three four five six", True),
    ],
)
def test_quote_is_substantial(quote, substantial):
    """A routing signal, not a verdict: short quotes go to the critic, which is
    the only thing that can judge whether a span carries a duty."""
    assert extraction.quote_is_substantial(quote) is substantial


def test_the_audit_fingerprint_moves_when_the_retrieval_budget_does():
    """What the judge is shown can decide the verdict, so it is provenance.

    Reserving part of MAX_HITS for non-scope hits moved `scope-flood` from
    needs_human to violated with every prompt byte unchanged. A fingerprint
    over prompts alone would have called those two runs the same
    configuration and the difference a regression.
    """
    from app.llm import audit
    from app.repo import scan

    before = audit.configuration_hash()
    original = scan.DECISIVE_RESERVE
    try:
        scan.DECISIVE_RESERVE = original + 1
        assert audit.configuration_hash() != before
    finally:
        scan.DECISIVE_RESERVE = original
    assert audit.configuration_hash() == before


def test_the_audit_and_extraction_fingerprints_are_independent():
    """Workflow A and workflow C must not share a provenance claim."""
    from app.llm import audit, extraction

    assert audit.configuration_hash() != extraction.configuration_hash()


def test_the_fingerprint_moves_when_the_redaction_patterns_do():
    """Redaction changes what the judge sees and moves no retrieval constant.

    That is the blind spot `configuration_hash` documents, so the patterns
    themselves are in the hash rather than a version number somebody has to
    remember to bump.
    """
    import re

    from app.llm import audit
    from app.repo import scan

    before = audit.configuration_hash()
    original = scan.SECRET_TOKEN
    try:
        scan.SECRET_TOKEN = re.compile(original.pattern + r"|FAKE[0-9]{8}")
        assert audit.configuration_hash() != before
    finally:
        scan.SECRET_TOKEN = original
    assert audit.configuration_hash() == before


def test_the_fingerprint_moves_when_what_is_collected_does():
    """`SKIP_DIRS` is upstream of every other retrieval constant.

    Adding `coverage` to it removed 81% of the reference app's text from the
    audit — a larger change to what the judge sees than any prompt edit in
    this project has made.
    """
    from app.llm import audit
    from app.repo import scan

    before = audit.configuration_hash()
    original = set(scan.SKIP_DIRS)
    try:
        scan.SKIP_DIRS = original | {"vendor"}
        assert audit.configuration_hash() != before
    finally:
        scan.SKIP_DIRS = original
    assert audit.configuration_hash() == before


def test_the_fingerprint_moves_when_the_retrieval_ALGORITHM_does():
    """The blind spot `configuration_hash` used to only warn about.

    Three retrieval changes altered what the judge is shown while moving no
    constant. Two were caught by inventing a constant for the occasion; the
    third — splitting the elision note by kind, and listing breach matches
    before compliance ones — left the hash byte-identical, which would have
    made the diff attribute a tool change to the audited codebase.
    """
    from app.llm import audit
    from app.repo import scan

    before = audit.configuration_hash()
    original = scan.select_hits
    try:
        def select_hits(hits):            # same name, different behaviour
            shown, note = original(hits)
            return shown, note + " and one more thing"
        scan.select_hits = select_hits
        assert audit.configuration_hash() != before
    finally:
        scan.select_hits = original
    assert audit.configuration_hash() == before


def test_the_fingerprint_ignores_comments_and_formatting():
    """Behaviour, not prose. Hashing raw source would make every docstring
    edit read as a configuration change — noisy enough that somebody would
    take the whole thing back out, which is how a safeguard dies.
    """
    from app.llm.audit import _code_of
    from app.repo import scan

    def documented(hits):
        """A docstring, which must not count."""
        # A comment, which must not count either.
        return scan.select_hits(hits)

    def bare(hits):
        return scan.select_hits(hits)

    assert _code_of(documented).replace("documented", "f") == \
        _code_of(bare).replace("bare", "f")
