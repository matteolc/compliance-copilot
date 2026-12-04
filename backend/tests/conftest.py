"""Test fixtures.

Two properties the suite depends on:

1. **A disposable database.** Tests never touch the dev database. A test
   database is created once per session from `001_init.sql` and dropped after.
2. **Isolation between tests.** Every table is truncated *before* each test, so
   a failing test leaves its rows behind for inspection rather than being
   cleaned up before you can look.

`TRUNCATE` is used rather than `DELETE` deliberately: `decision` carries
`ON DELETE DO INSTEAD NOTHING` rules, so `DELETE` is a no-op there by design.
"""

import os
import pathlib
from urllib.parse import urlparse, urlunparse

import asyncpg
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Every migration, in numbered order — not just 001. A new numbered file is
# picked up without touching this, and the test schema cannot drift from the
# one a fresh database would get.
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))
FIXTURES = pathlib.Path(__file__).parent / "fixtures"

TEST_DB = "copilot_test"
TABLES = (
    "source_document", "clause", "obligation", "obligation_link",
    "run", "step", "decision", "finding",
)


def _swap_database(url: str, name: str) -> str:
    parts = urlparse(url)
    return urlunparse(parts._replace(path=f"/{name}"))


#: The suite's shared API token. Any value; it only has to match.
TEST_TOKEN = "test-token-not-a-secret"


@pytest.fixture(scope="session", autouse=True)
async def database():
    """Create a disposable test database, point settings at it, tear it down."""
    from app.config import Settings, settings

    dev_url = os.environ.get("DATABASE_URL") or Settings().database_url
    admin_url = _swap_database(dev_url, "postgres")
    test_url = _swap_database(dev_url, TEST_DB)

    admin = await asyncpg.connect(admin_url)
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await admin.close()

    conn = await asyncpg.connect(test_url)
    try:
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
    finally:
        await conn.close()

    # Environment beats the .env file in pydantic-settings, but settings() is
    # lru_cached — clear it so every later import sees the test database.
    os.environ["DATABASE_URL"] = test_url
    # The three endpoints that do something are default-deny, so the suite
    # has to hold a token like any other caller. Tests that assert the
    # refusal clear it deliberately.
    os.environ["API_TOKEN"] = TEST_TOKEN
    settings.cache_clear()

    from app import db

    await db.init_pool()
    yield
    await db.close_pool()

    admin = await asyncpg.connect(admin_url)
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
    finally:
        await admin.close()


@pytest.fixture(autouse=True)
async def clean_tables(database):
    """Truncate before each test, so a failure leaves evidence behind."""
    from app import db

    await db.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
    yield


@pytest.fixture(scope="session")
def wcag_html() -> str:
    """The vendored spec. Offline, deterministic, pinned.

    Parser tests run against THIS. The live document is checked separately in
    test_source_contract.py — a failure there means W3C changed the document,
    which is a different incident from breaking the parser.
    """
    return (FIXTURES / "wcag22.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def wcag_document(wcag_html: str):
    from app.corpus.wcag import parse_wcag22

    return parse_wcag22(wcag_html)


@pytest.fixture
def stub_embed():
    """Deterministic stand-in for the local encoder — keeps torch out of CI."""

    async def _embed(texts: list[str]) -> list[list[float]]:
        from app.config import settings

        dim = settings().embedding_dim
        return [[0.01 * (i % 7) for i in range(dim)] for _ in texts]

    return _embed


@pytest.fixture(autouse=True)
def _forget_the_spend_ceiling():
    """The run counter lives in this process, so it would otherwise carry
    from one test to the next and trip a later one for no reason."""
    from app.api import limits

    limits.forget_everything()
    yield
    limits.forget_everything()
