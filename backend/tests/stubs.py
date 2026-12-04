"""A scripted stand-in for `call_json`.

The point of this file: almost all of a workflow's logic — critic routing,
failure isolation, step recording, cost accumulation, the concurrency bound —
is deterministic. Only the model's *text* is not. Stub the text and the rest
becomes an ordinary test.

**The stub must record a step**, exactly as `call_json` does. A stub that just
returns a value makes every trace assertion vacuous: a test asserting "5 steps
ran" would pass against a workflow that recorded none.
"""

import asyncio
from typing import Any

from app.runs.tracker import RunTracker

STUB_USAGE = {
    "input_tokens": 10,
    "output_tokens": 20,
    "cache_read_input_tokens": 100,
    "cache_creation_input_tokens": 0,
}
STUB_COST = 0.001


class ScriptedModel:
    """Returns canned results keyed by `step_name` prefix (longest match wins).

    A value that is an Exception is raised instead of returned, which is how
    failure-isolation tests inject a failing clause.
    """

    def __init__(self, script: dict[str, Any], *, latency: float = 0.0):
        self.script = script
        self.latency = latency
        self.calls: list[tuple[str, str]] = []  # (step_name, effort)
        # What was actually sent. Needed to assert a NEGATIVE — that a
        # credential in the repository never reached a prompt — which is not
        # checkable from the result, the trace or the database.
        self.prompts: list[tuple[str, str]] = []  # (step_name, user_content)
        # The CACHED SYSTEM prompt, separately. Which system prompt a step
        # was given is the only evidence that a tier used its own prompts
        # rather than the other tier's — and the result, the trace and the
        # database all look identical either way.
        self.systems: list[tuple[str, str]] = []  # (step_name, cached_system)
        self.in_flight = 0
        self.max_in_flight = 0

    def calls_matching(self, prefix: str) -> list[tuple[str, str]]:
        return [c for c in self.calls if c[0].startswith(prefix)]

    def everything_sent(self) -> str:
        """Every user prompt this stub received, concatenated."""
        return "\n".join(content for _, content in self.prompts)

    def _lookup(self, step_name: str) -> Any:
        matches = [k for k in self.script if step_name.startswith(k)]
        if not matches:
            raise KeyError(f"ScriptedModel has no entry for {step_name!r}")
        return self.script[max(matches, key=len)]

    async def __call__(
        self,
        tracker: RunTracker,
        *,
        step_name: str,
        effort: str,
        result_model: type,
        parent_id: int | None = None,
        user_content: str = "",
        cached_system: str = "",
        **_ignored: Any,
    ) -> Any:
        self.calls.append((step_name, effort))
        self.prompts.append((step_name, user_content))
        self.systems.append((step_name, cached_system))
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            async with tracker.step(
                step_name, "llm", model="stub", effort=effort, parent_id=parent_id
            ) as step:
                if self.latency:
                    await asyncio.sleep(self.latency)
                result = self._lookup(step_name)
                if isinstance(result, BaseException):
                    raise result
                step.usage = dict(STUB_USAGE)
                step.cost_usd = STUB_COST
                step.output = result.model_dump(mode="json")
                return result
        finally:
            self.in_flight -= 1
