"""Schema contract — does the LIVE API still accept the schemas we send?

Excluded from the commit tier (`-m 'not network'`). Run before any run that
costs real money:

    pytest -m network -k schema

This exists because run 16 failed 86 times out of 86 on a schema the whole
offline suite called valid:

    output_config.format.schema: Invalid schema: Enum value 'source' does not
    match declared type '["string", "null"]'

Every other schema test in this repo asserts the shape *we believe* the API
wants. That is a useful check and it cannot catch a belief that is wrong. The
two failures so far — a numeric `minimum`, and a nullable enum written as a
type array — were both found by a 400 on a live run, which is the most
expensive place to learn it and the only place that was looking.

The cost is one short call per schema. A full run is three orders of magnitude
more, so this is cheap insurance and not a test of the model's output: nothing
here asserts anything about what comes back. Acceptance is the whole assertion.
"""

import pytest

from app.llm.client import client
from app.config import settings
from app.llm.extraction import CRITIC_SCHEMA, EXTRACT_SCHEMA

pytestmark = pytest.mark.network


@pytest.mark.parametrize(
    "name,schema",
    [("extract", EXTRACT_SCHEMA), ("critic", CRITIC_SCHEMA)],
)
async def test_the_live_api_accepts_our_schema(name, schema):
    """A 400 here names the offending keyword. Read it and fix the schema —
    do not relax the Pydantic model to match, which is the move that turns a
    rejected schema into a silently weaker contract."""
    response = await client().messages.create(
        model=settings().model,
        max_tokens=2000,
        system=[{"type": "text", "text": "You answer with the requested JSON."}],
        messages=[
            {
                "role": "user",
                "content": (
                    "Clause 0.0.0 — Test\n\nAll images have a text alternative."
                ),
            }
        ],
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": schema},
        },
    )

    # Not asserting on content. The schema compiled and the call returned,
    # which is the only thing a 400 would have denied us.
    assert response.stop_reason is not None, name
