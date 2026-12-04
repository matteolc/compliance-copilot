"""Who may make this process spend money, read the filesystem, or rule.

[07 — Security and trust](../../../docs/spec/07-security-and-trust.md) has
listed "no auth" as a deployment blocker since it was written, next to an
unauthenticated endpoint that reads a path off the request and an
unauthenticated endpoint that bills an API key. This closes the half that can
be closed without inventing a user model: the three endpoints that DO
something are gated on a shared token, and the read endpoints are not.

WHY DEFAULT-DENY RATHER THAN DEFAULT-OPEN. A guard that is off until somebody
configures it is the blocker, restated. So an unset `API_TOKEN` does not mean
"allow": it means those three endpoints refuse, with a message saying what to
set. The cost is one line in `.env` before the first audit; the alternative
is a tool that reads `/etc` for anyone who can reach the port, which is what
`AUDIT_ROOT` is a guard rail against rather than a defence.

WHAT THIS IS NOT. A shared token is not identity. It cannot say WHO recorded
a decision — `decision.decided_by` is still a string the caller supplies, and
principle 5 rests on that string being honest. It is the difference between
"anyone on the network" and "anyone with the token", which is worth having
and is not authentication of a person. Real deployment still needs a user
model, and 07 still says so.
"""

import hmac

from fastapi import Header, HTTPException

from ..config import settings


def require_token(authorization: str | None = Header(default=None)) -> None:
    """Gate an endpoint on the shared token. Raises, returns nothing."""
    configured = settings().api_token
    if not configured:
        raise HTTPException(
            status_code=503,
            detail="This endpoint is disabled until API_TOKEN is set in the "
                   "server's environment. It spends money, reads the "
                   "filesystem or records a ruling, so it does not run "
                   "unauthenticated.",
        )

    scheme, _, presented = (authorization or "").partition(" ")
    # compare_digest on both halves: a plain `==` on the token leaks its
    # length and prefix to anyone who can time the response, and this is the
    # one comparison in the codebase where that matters.
    if scheme.lower() != "bearer" or not hmac.compare_digest(presented, configured):
        raise HTTPException(
            status_code=401,
            detail="Authorization: Bearer <API_TOKEN> required.",
        )
