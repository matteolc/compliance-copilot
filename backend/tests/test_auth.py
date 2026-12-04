"""The three endpoints that do something, and who may call them.

07 has listed "no auth" and "no rate limiting on an endpoint that spends
money" as deployment blockers since it was written. These are the assertions
that say the gate is shut rather than merely present.
"""

import os

import httpx
import pytest

from app.config import settings

from .conftest import TEST_TOKEN

DOES_SOMETHING = ("/api/ingest/wcag", "/api/audit", "/api/decisions")
READS_ONLY = ("/api/runs", "/api/obligations", "/api/findings", "/api/stats")


@pytest.fixture
async def holder():
    """A caller holding the suite's token."""
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {TEST_TOKEN}"},
    ) as c:
        yield c


@pytest.fixture
def ceiling(monkeypatch):
    """Set MAX_RUNS_PER_HOUR through the environment, which is how every
    other setting is overridden here — `settings()` is lru_cached, so the
    env var plus a cache clear is the only override that actually lands."""

    def set_to(value: int):
        monkeypatch.setenv("MAX_RUNS_PER_HOUR", str(value))
        settings.cache_clear()
        from app.api import limits
        limits.forget_everything()

    yield set_to
    monkeypatch.delenv("MAX_RUNS_PER_HOUR", raising=False)
    settings.cache_clear()


@pytest.fixture
async def anyone():
    """A caller with no token at all."""
    from app.main import app

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def test_an_endpoint_that_spends_or_writes_refuses_an_anonymous_caller(anyone):
    for path in DOES_SOMETHING:
        response = await anyone.post(path, json={})
        assert response.status_code == 401, path
        assert "Bearer" in response.json()["detail"]


async def test_the_wrong_token_is_refused(anyone):
    for path in DOES_SOMETHING:
        response = await anyone.post(
            path, json={}, headers={"Authorization": "Bearer not-the-token"}
        )
        assert response.status_code == 401, path


async def test_a_token_is_not_a_scheme(anyone):
    """`Authorization: <token>` without `Bearer` is not a near miss to be
    helpful about — it is a different protocol."""
    response = await anyone.post(
        "/api/audit", json={}, headers={"Authorization": TEST_TOKEN}
    )
    assert response.status_code == 401


async def test_reading_needs_no_token(anyone):
    """The gate is on doing, not on looking. A deployment that must not leak
    findings needs a user model, which 07 still says is unbuilt."""
    for path in READS_ONLY:
        assert (await anyone.get(path)).status_code == 200, path


async def test_an_unset_token_disables_rather_than_opens(anyone, monkeypatch):
    """The blocker was an endpoint anyone could call. A guard that is off
    until configured is that blocker restated, so unset means refuse.
    """
    monkeypatch.setenv("API_TOKEN", "")
    settings.cache_clear()
    try:
        for path in DOES_SOMETHING:
            response = await anyone.post(path, json={})
            assert response.status_code == 503, path
            assert "API_TOKEN" in response.json()["detail"]
    finally:
        os.environ["API_TOKEN"] = TEST_TOKEN
        settings.cache_clear()


async def test_the_spend_ceiling_stops_a_runaway_caller(holder, ceiling):
    """Each run bills an API key once per obligation. Before this, anything
    that could reach the port could start them in a loop."""
    ceiling(3)

    # A bad body is a 422 — it got past the gate, which is what is asserted.
    seen = [
        (await holder.post("/api/audit", json={})).status_code for _ in range(4)
    ]
    assert seen[-1] == 429, seen
    assert all(code != 429 for code in seen[:3]), seen


async def test_the_ceiling_says_when_to_come_back(holder, ceiling):
    ceiling(1)

    await holder.post("/api/audit", json={})
    refused = await holder.post("/api/audit", json={})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0
    assert "MAX_RUNS_PER_HOUR" in refused.json()["detail"]
