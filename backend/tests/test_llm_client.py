"""Layer 2 — `call_json` response handling.

Tested against fabricated SDK response objects, **not** an HTTP mock. An HTTP
mock encodes the SDK's wire format and breaks on every SDK upgrade for no
benefit; this stubs the one seam we own.
"""

import json
from types import SimpleNamespace

import pytest

from app import db
from app.llm import client as llm_client
from app.llm.extraction import CRITIC_SCHEMA, CriticResult
from app.runs.tracker import RunTracker

VALID = {
    "quote_supports_statement": True,
    "single_obligation": True,
    "conditions_complete": True,
    "modality_correct": True,
    "reasoning": "because",
    "missing_conditions": [],
    "revised_statement": None,
}

USAGE = SimpleNamespace(
    input_tokens=100,
    output_tokens=50,
    cache_read_input_tokens=2000,
    cache_creation_input_tokens=0,
)


def response(*, text=None, stop_reason="end_turn", stop_details=None, usage=USAGE):
    content = [SimpleNamespace(type="text", text=text)] if text is not None else []
    return SimpleNamespace(
        content=content, stop_reason=stop_reason, stop_details=stop_details, usage=usage
    )


@pytest.fixture
def fake_api(monkeypatch):
    """Patch the SDK client; return a setter for the next response."""
    holder: dict = {}

    async def create(**kwargs):
        holder["request"] = kwargs
        result = holder["response"]
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(
        llm_client,
        "client",
        lambda: SimpleNamespace(messages=SimpleNamespace(create=create)),
    )
    return holder


async def call(fake_api, result, **overrides):
    fake_api["response"] = result
    tracker = await RunTracker.create("test", {})
    kwargs = {
        "step_name": "critique 1.1.1",
        "cached_system": "SYSTEM",
        "user_content": "USER",
        "schema": CRITIC_SCHEMA,
        "result_model": CriticResult,
        "effort": "high",
        **overrides,
    }
    return tracker, await llm_client.call_json(tracker, **kwargs)


# ── happy path ───────────────────────────────────────────────────────────────


async def test_parses_and_validates_the_response(fake_api):
    _, parsed = await call(fake_api, response(text=json.dumps(VALID)))
    assert isinstance(parsed, CriticResult)
    assert parsed.quote_supports_statement is True
    assert parsed.reasoning == "because"


async def test_records_usage_and_cost_on_the_step(fake_api):
    tracker, _ = await call(fake_api, response(text=json.dumps(VALID)))
    row = await db.fetchrow(
        "SELECT usage, cost_usd::float8 AS cost, model, effort, status"
        " FROM step WHERE run_id = $1",
        tracker.run_id,
    )
    assert row["status"] == "ok"
    assert row["effort"] == "high"
    assert row["usage"]["cache_read_input_tokens"] == 2000
    assert row["cost"] == pytest.approx(llm_client.price(row["model"], USAGE))


async def test_request_shape_obeys_the_model_constraints(fake_api):
    """Guards the decisions in docs/spec/05-model-strategy.md against being
    quietly 'fixed' back."""
    await call(fake_api, response(text=json.dumps(VALID)))
    request = fake_api["request"]

    # Forced tool_choice is a 400 on this model.
    assert "tool_choice" not in request
    # Thinking omitted == adaptive; sending disabled/budget_tokens is a 400.
    assert "thinking" not in request
    # Effort explicit, because the default is `medium`.
    assert request["output_config"]["effort"] == "high"
    assert request["output_config"]["format"]["type"] == "json_schema"
    # The stable prefix is cached; the volatile part is not in it.
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert request["system"][0]["text"] == "SYSTEM"
    assert "USER" not in request["system"][0]["text"]


# ── failure handling ─────────────────────────────────────────────────────────


async def test_refusal_raises_with_its_category(fake_api):
    """A silently-empty response is far worse than a failed step."""
    with pytest.raises(RuntimeError, match="declined.*cyber"):
        await call(
            fake_api,
            response(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber")),
        )


async def test_truncation_raises_at_its_real_cause(fake_api):
    """Otherwise it surfaces as a confusing JSON validation error."""
    with pytest.raises(RuntimeError, match="truncated"):
        await call(fake_api, response(text='{"quote_supports_stat', stop_reason="max_tokens"))


async def test_missing_text_block_raises(fake_api):
    with pytest.raises(RuntimeError, match="no text block"):
        await call(fake_api, response())


async def test_malformed_json_raises_validation_error(fake_api):
    with pytest.raises(RuntimeError, match="validation"):
        await call(fake_api, response(text="not json at all"))


async def test_schema_violating_json_raises_validation_error(fake_api):
    # A list field given a string: Pydantic coerces plenty of things,
    # but never this, so the test cannot pass by accident.
    bad = {**VALID, "missing_conditions": "not a list"}
    with pytest.raises(RuntimeError, match="validation"):
        await call(fake_api, response(text=json.dumps(bad)))


async def test_failure_marks_the_step_as_error(fake_api):
    """A failure must be visible in the trace, not swallowed."""
    fake_api["response"] = response(text="not json")
    tracker = await RunTracker.create("test", {})
    with pytest.raises(RuntimeError):
        await llm_client.call_json(
            tracker,
            step_name="critique 1.1.1",
            cached_system="S",
            user_content="U",
            schema=CRITIC_SCHEMA,
            result_model=CriticResult,
            effort="high",
        )
    row = await db.fetchrow(
        "SELECT status, error, ended_at FROM step WHERE run_id = $1", tracker.run_id
    )
    assert row["status"] == "error"
    assert row["ended_at"] is not None
    assert "validation" in row["error"]
