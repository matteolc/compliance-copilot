import json
import pathlib
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# `.env` lives at the repository root, but the backend is normally run from
# `backend/`. A relative `env_file` resolves against the CWD, so the same file
# is found from one directory and silently missed from the other — and a missed
# .env looks exactly like an empty one. Anchor it to this file instead.
ROOT = pathlib.Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / "backend" / ".env"), extra="ignore"
    )

    # The Anthropic SDK reads ANTHROPIC_API_KEY from the real process
    # environment; it knows nothing about .env. Carrying the key through
    # settings is what makes a key written into .env actually work. Left None,
    # the SDK falls back to its own resolution (env var or `ant auth login`).
    anthropic_api_key: str | None = None

    database_url: str = "postgresql://copilot:copilot@localhost:5434/copilot"

    # Reasoning. Effort is chosen per step in code (see llm/client.py), because
    # effort — not model choice — is the first cost/quality dial, and because
    # prompt caches are model-scoped: one model means one cache namespace.
    model: str = "claude-opus-5-5"
    llm_concurrency: int = 6

    # Embeddings run locally, so Claude is the only external dependency.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    cors_origins: list[str] = ["http://localhost:5173"]

    # Every repository an audit may read, and nothing above it.
    #
    # `POST /api/audit` takes a filesystem path and this process opens what it
    # names. On an endpoint with no authentication that is an arbitrary-file-
    # read primitive — the matched lines come back in the finding — so the
    # target is resolved and then required to sit under this root.
    #
    # It defaults to this project, which is enough to audit `frontend/` and
    # nothing else. Auditing a checkout elsewhere means widening it on
    # purpose, in .env, rather than discovering that it was never narrow:
    #
    #     AUDIT_ROOT=/Users/me/code
    #
    # This is a guard rail, not authentication. The endpoint still spends
    # money unauthenticated — see docs/spec/07-security-and-trust.md.
    audit_root: str = str(ROOT)

    # Every origin a DOM-tier capture may render, and nothing else.
    #
    # The counterpart to `audit_root`, for the counterpart risk. `audit_root`
    # confines an arbitrary-file-read; this confines an arbitrary-fetch: the
    # rendered body comes back inside a finding's evidence, so without it an
    # unauthenticated endpoint would read out any URL this process can reach,
    # a cloud metadata service included.
    #
    # Localhost only by default. Auditing a deployment means widening it on
    # purpose, in .env:
    #
    #     AUDIT_ORIGINS=https://staging.example.com
    #
    # An entry with a port pins that port; without one, any port on that host
    # is allowed. Matching is on the parsed host, never the string — see
    # `repo/render.py:resolve_origin`. Like `audit_root`, a guard rail and not
    # authentication.
    # `NoDecode` is load-bearing, not decoration. pydantic-settings decodes a
    # `list[str]` field by calling `json.loads` INSIDE the source, before any
    # validator on the field runs — so `_split_origins` below, which exists
    # precisely to accept the unbracketed spelling, never saw the value and
    # `AUDIT_ORIGINS=https://example.com` died at import with a JSONDecodeError.
    # The one setting whose natural spelling is documented three lines up
    # crashed the process on startup, in both .env and the environment, and no
    # test caught it because every test built Settings() from defaults.
    audit_origins: Annotated[list[str], NoDecode] = [
        "http://localhost", "http://127.0.0.1",
    ]

    # How a source-tier citation opens in an editor. `{path}` is absolute,
    # `{line}` is where the cited snippet starts (1 when it could not be
    # pinned down — the link's job is the file).
    #
    # A setting rather than a constant because it is the one piece of this
    # product that depends on the reader's machine rather than on the audit.
    # JetBrains is `jetbrains://idea/navigate/reference?path={path}:{line}`;
    # a hosted checkout would be a GitHub blob URL.
    source_link: str = "vscode://file/{path}:{line}"

    # The shared token for the three endpoints that do something: ingest,
    # audit and decisions. Empty means those endpoints are DISABLED, not
    # open — see `api/auth.py` for why that way round.
    #
    #     API_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
    api_token: str = ""

    # How many runs one token may start per hour. Each one bills an API key,
    # so this is a money ceiling rather than a traffic shaper. 0 disables it.
    max_runs_per_hour: int = 20

    # How often a process says the runs it owns are still being worked on,
    # and how long a claim may go unrefreshed before a reaper calls the run
    # interrupted. The gap between them is deliberately many heartbeats wide:
    # a slow query or a GC pause must never cost a live run its status.
    run_heartbeat_seconds: int = 10
    run_stale_after: int = 90

    @field_validator("audit_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept `A`, `A,B` and a JSON list, from .env or the environment.

        This validator is only reached because the field is marked `NoDecode`.
        Without it pydantic-settings json.loads the raw string in the SOURCE,
        and the unbracketed `AUDIT_ORIGINS=https://staging.example.com` — the
        spelling this file documents — raised a JSONDecodeError at import. The
        validator was written for that case and had never once run.

        Taking `NoDecode` means this method owns BOTH spellings, so the JSON
        branch is decoded here rather than left to pydantic.
        """
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [part.strip() for part in text.split(",") if part.strip()]
        return value

    @field_validator("audit_root")
    @classmethod
    def _no_blank_root(cls, value: str) -> str:
        """A blank `AUDIT_ROOT=` in .env must not widen the root.

        pydantic takes the empty string over the default, and `Path("")`
        resolves to the working directory — so the one setting whose job is
        to confine filesystem access would silently follow wherever uvicorn
        happened to be started from.
        """
        return value.strip() or str(ROOT)


@lru_cache
def settings() -> Settings:
    return Settings()
