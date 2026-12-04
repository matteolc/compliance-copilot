"""Thin layer over the Anthropic SDK. Deliberately thin.

Everything here exists to make one decision visible: **effort per step, one
model**. Prompt caches are model-scoped, so a multi-model cascade forfeits cache
reuse across its models — and the cached prefix is where the money actually is
when you run the same system prompt over 86 clauses.

Measure before splitting workloads onto a cheaper model. Lower effort on the
current model often beats high effort on a cheaper one, at one cache namespace.
"""

import json
import logging
from functools import lru_cache
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from ..config import settings
from ..runs.tracker import RunTracker

log = logging.getLogger(__name__)

# USD per million tokens. Cache writes bill at ~1.25x input.
PRICING: dict[str, dict[str, float]] = {
    "claude-opus-5-5": {"in": 4.00, "out": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"in": 2.00, "out": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}


@lru_cache
def client() -> anthropic.AsyncAnthropic:
    # A key written into .env reaches us through Settings; the SDK itself only
    # reads the real process environment. With no key in settings, the zero-arg
    # constructor still resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an
    # `ant auth login` profile. Never hardcode a key.
    key = settings().anthropic_api_key
    return anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()


def price(model: str, usage: Any) -> float:
    rates = PRICING.get(model)
    if rates is None:
        return 0.0
    uncached = getattr(usage, "input_tokens", 0) or 0
    output = getattr(usage, "output_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    return (
        uncached * rates["in"]
        + output * rates["out"]
        + cache_read * rates["cache_read"]
        + cache_write * rates["cache_write"]
    ) / 1_000_000


def usage_dict(usage: Any) -> dict[str, int]:
    return {
        "input_tokens": getattr(usage, "input_tokens", 0) or 0,
        "output_tokens": getattr(usage, "output_tokens", 0) or 0,
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }


async def call_json[T: BaseModel](
    tracker: RunTracker,
    *,
    step_name: str,
    cached_system: str,
    user_content: str,
    schema: dict[str, Any],
    result_model: type[T],
    effort: str,
    parent_id: int | None = None,
    max_tokens: int = 16000,
) -> T:
    """One structured-output call, recorded as a step.

    Notes on the request shape, all of which are current-model constraints:

    * `tool_choice: {"type": "any"|"tool"}` returns a 400 on Claude Opus 5.5 —
      forced tool use is gone. Structured outputs replace it for "give me JSON".
    * `effort` must be set explicitly: Opus 5.5 defaults to `medium`, not `high`.
    * `thinking` is omitted, which means adaptive. Sending `{"type":"disabled"}`
      or a `budget_tokens` is a 400 on this model.
    * `cached_system` must be byte-stable across calls or the cache never hits.
      No timestamps, no per-clause text, no unsorted json.dumps() in there.
    """
    model = settings().model

    async with tracker.step(
        step_name, "llm", model=model, effort=effort, step_input={"chars": len(user_content)},
        parent_id=parent_id,
    ) as step:
        response = await client().messages.create(
            model=model,
            max_tokens=max_tokens,
            system=[
                {
                    "type": "text",
                    "text": cached_system,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_content}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        )

        step.usage = usage_dict(response.usage)
        step.cost_usd = price(model, response.usage)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise RuntimeError(
                f"model declined: {getattr(details, 'category', 'unknown')}"
            )
        if response.stop_reason == "max_tokens":
            raise RuntimeError("response truncated at max_tokens; raise the limit")

        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise RuntimeError("no text block in response")

        try:
            parsed = result_model.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError) as exc:
            raise RuntimeError(f"structured output failed validation: {exc}") from exc

        step.output = parsed.model_dump(mode="json")
        return parsed
