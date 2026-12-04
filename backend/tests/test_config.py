"""Settings built from the ENVIRONMENT, not from defaults.

Every other test in this suite constructs `Settings()` with nothing set and
then monkeypatches the attribute it cares about. That is convenient and it is
why `AUDIT_ORIGINS` was broken for as long as it was: the field is a
`list[str]`, pydantic-settings calls `json.loads` on the raw string inside the
source, and the unbracketed spelling the file documents —

    AUDIT_ORIGINS=https://staging.example.com

— raised a JSONDecodeError before any validator ran. The validator written to
accept exactly that spelling had never executed once. The app died at import,
so the failure was total rather than subtle, and no test saw it because no
test ever put a value in the environment.

These do. They are cheap, they make no model call, and the thing they guard is
a guard rail: `audit_origins` is what stops the DOM tier fetching a URL of the
caller's choosing, and `audit_root` is what stops the source tier reading a
file of the caller's choosing.
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.config import ROOT, Settings  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    """A clean environment, and no .env file underneath it.

    `Settings` reads `.env` at the repository root, which on a developer's
    machine has real values in it. Pointing `env_file` at a path that does not
    exist is what makes these tests say the same thing in CI and locally.
    """
    for name in ("AUDIT_ORIGINS", "AUDIT_ROOT"):
        monkeypatch.delenv(name, raising=False)

    def build(**pairs: str) -> Settings:
        for key, value in pairs.items():
            monkeypatch.setenv(key, value)
        return Settings(_env_file=None)

    return build


# ── audit_origins ────────────────────────────────────────────────────────────


def test_a_single_origin_is_read_as_one_entry(env):
    """The spelling `config.py` documents, and the one that used to crash."""
    assert env(AUDIT_ORIGINS="https://staging.example.com").audit_origins == [
        "https://staging.example.com"
    ]


def test_a_comma_separated_list_is_split(env):
    settings = env(AUDIT_ORIGINS="https://a.example.com, https://b.example.com")
    assert settings.audit_origins == [
        "https://a.example.com",
        "https://b.example.com",
    ]


def test_a_json_list_still_works(env):
    """`NoDecode` turns the source's json.loads off, so the validator owns it.

    Anyone who already wrote the bracketed form into their .env — which was
    the only form that worked — must not be broken by the fix for the form
    that did not.
    """
    assert env(AUDIT_ORIGINS='["https://a.example.com"]').audit_origins == [
        "https://a.example.com"
    ]


def test_unset_falls_back_to_localhost(env):
    assert env().audit_origins == ["http://localhost", "http://127.0.0.1"]


def test_a_blank_origins_allows_nothing(env):
    """`AUDIT_ORIGINS=` narrows to nothing rather than falling back.

    The opposite of `audit_root`, deliberately. A blank root would RESOLVE to
    the working directory and widen filesystem access, so `_no_blank_root`
    refuses it. A blank origin list widens nothing — it allows no URL at all —
    so failing closed is the right reading of an operator who typed the key
    and left the value empty.
    """
    assert env(AUDIT_ORIGINS="").audit_origins == []


# ── audit_root ───────────────────────────────────────────────────────────────


def test_a_blank_root_does_not_widen(env):
    """pydantic takes "" over the default, and Path("") is the CWD."""
    assert env(AUDIT_ROOT="").audit_root == str(ROOT)
    assert env(AUDIT_ROOT="   ").audit_root == str(ROOT)


def test_a_root_is_taken_as_given(env):
    assert env(AUDIT_ROOT="/srv/code").audit_root == "/srv/code"
