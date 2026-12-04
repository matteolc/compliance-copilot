"""Layer 1 — what a structured-output schema may contain.

Strictness and schema/model agreement are covered in test_units.py. This file
holds the two checks that only a live 400 would otherwise teach you.
"""

import pathlib
import typing

import pytest

from app.llm.extraction import (
    ACTORS,
    CRITIC_SCHEMA,
    EVIDENCE_TIERS,
    EXTRACT_SCHEMA,
    UNDECIDABLE_REASONS,
    ExtractedObligation,
)

from app.llm.audit import AUDIT_SCHEMA, DOM_PLAN_SCHEMA, PLAN_SCHEMA
from app.llm.interview import QUESTION_SCHEMA

# EVERY schema that is sent to the API. It used to be two of five: the audit
# and DOM planners were added without being added here, and a rejected schema
# fails every call in a fan-out, so an unguarded one is a whole run lost to a
# 400 that no offline test can see.
SCHEMAS = {
    "extract": EXTRACT_SCHEMA,
    "critic": CRITIC_SCHEMA,
    "plan": PLAN_SCHEMA,
    "audit": AUDIT_SCHEMA,
    "dom_plan": DOM_PLAN_SCHEMA,
    "question": QUESTION_SCHEMA,
}

# Confirmed on a live run: `{"type": "number", "minimum": 0, "maximum": 1}` is
#
#   output_config.format.schema: For 'number' type, properties maximum,
#   minimum are not supported
#
# A rejected schema is a 400 on *every* call, so one keyword kills a whole run
# — and no stubbed test can see it, because the stub never sends the schema
# anywhere. The sibling range and length keywords are not individually
# confirmed; they are kept out as house policy, because a value range belongs
# in the prompt and in the Pydantic model that validates the response, not in a
# schema whose only job is to shape the output.
UNSUPPORTED_KEYWORDS = frozenset({
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "uniqueItems",
    "pattern",
    "format",
})


def objects(node):
    """Every dict in the schema tree, including nested items and properties."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from objects(item)


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_schema_avoids_keywords_the_api_rejects(name):
    for node in objects(SCHEMAS[name]):
        rejected = UNSUPPORTED_KEYWORDS & node.keys()
        assert not rejected, f"{name}: {sorted(rejected)} in {node}"


def test_actor_enum_matches_the_pydantic_literal():
    """The enum constrains what the model may send; the Literal constrains what
    survives validation. Drift between them means either a value the model is
    told to use is rejected on arrival, or one it is never offered is accepted
    — and the whole point of the enum is that the actor vocabulary is closed."""
    schema_actors = EXTRACT_SCHEMA["properties"]["obligations"]["items"]["properties"][
        "actor"
    ]["enum"]
    literal_actors = typing.get_args(ExtractedObligation.model_fields["actor"].annotation)

    assert tuple(schema_actors) == ACTORS
    assert set(literal_actors) == set(ACTORS)


NULLABLE_ENUM_FIELDS = {
    "decidable_with": EVIDENCE_TIERS,
    "undecidable_because": UNDECIDABLE_REASONS,
}


@pytest.mark.parametrize("field_name,vocabulary", sorted(NULLABLE_ENUM_FIELDS.items()))
def test_every_nullable_enum_matches_its_vocabulary(field_name, vocabulary):
    """Parametrised so the next nullable enum is covered by adding one line
    here, not by remembering to write a test."""
    field = EXTRACT_SCHEMA["properties"]["obligations"]["items"]["properties"][
        field_name
    ]
    values = next(b["enum"] for b in field["anyOf"] if "enum" in b)
    assert tuple(values) == vocabulary

    annotation = ExtractedObligation.model_fields[field_name].annotation
    literal_values = {
        value
        for member in typing.get_args(annotation)
        if member is not type(None)
        for value in typing.get_args(member)
    }
    assert literal_values == set(vocabulary)
    assert type(None) in typing.get_args(annotation)


@pytest.mark.parametrize("field_name", sorted(NULLABLE_ENUM_FIELDS))
def test_a_nullable_enum_is_spelled_as_anyof(field_name):
    """The obvious spelling is a type array, and it is a 400 on every call.

    Run 16 died 86 times over:

        output_config.format.schema: Invalid schema: Enum value 'source' does
        not match declared type '["string", "null"]'

    The schema validator compares each enum value against a single declared
    type. `anyOf` with a `{"type": "null"}` branch is the supported form, and
    this test exists because the earlier version of it asserted the shape I
    assumed rather than the shape the API accepts."""
    field = EXTRACT_SCHEMA["properties"]["obligations"]["items"]["properties"][
        field_name
    ]
    assert "anyOf" in field, "a nullable enum needs anyOf, not a type array"
    assert "type" not in field, "a type beside anyOf is the form that 400s"
    assert {"type": "null"} in field["anyOf"]

    enums = [b for b in field["anyOf"] if "enum" in b]
    assert len(enums) == 1
    assert all(isinstance(v, str) for v in enums[0]["enum"]), (
        "null belongs in its own branch, never among the enum values"
    )


def test_evidence_tier_enum_matches_the_pydantic_literal():
    """Same contract as the actor vocabulary, with one addition: this enum is
    nullable, because the field answers "decidable with what?" and a duty that
    is not decidable has no answer. Null must survive both sides — drop it from
    the schema and every undecidable obligation becomes a 400."""
    field = EXTRACT_SCHEMA["properties"]["obligations"]["items"]["properties"][
        "decidable_with"
    ]
    schema_tiers = next(b["enum"] for b in field["anyOf"] if "enum" in b)
    nullable = {"type": "null"} in field["anyOf"]
    # `EvidenceTier | None` is a union OF a Literal, so one get_args returns
    # the Literal whole. Flatten a level to compare the values themselves.
    members = typing.get_args(
        ExtractedObligation.model_fields["decidable_with"].annotation
    )
    literal_tiers = {
        value
        for member in members
        if member is not type(None)
        for value in typing.get_args(member)
    }

    assert nullable, "an undecidable obligation has no tier to send"
    assert tuple(schema_tiers) == EVIDENCE_TIERS
    assert literal_tiers == set(EVIDENCE_TIERS)
    assert type(None) in members, "null must survive validation, not only the schema"


def test_evidence_tiers_are_ordered_weakest_first():
    """The order is load-bearing in three places: the prompt asks for the
    weakest tier that settles the rule, migration 006 declares the Postgres
    enum in this order so `decidable_with <= 'dom'` is a real comparison, and
    workflow C selects by what access it has. A reordering here would silently
    invert that query."""
    assert EVIDENCE_TIERS == ("source", "dom", "runtime")

    migration = (
        pathlib.Path(__file__).resolve().parents[1]
        / "migrations"
        / "006_decidable_with.sql"
    ).read_text()
    declared = migration.split("CREATE TYPE evidence_tier AS ENUM (")[1].split(")")[0]
    assert [v.strip().strip("'") for v in declared.split(",")] == list(EVIDENCE_TIERS)
