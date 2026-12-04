"""Where to open a citation.

Success criterion 1 is that a person can verify a finding in under a minute:
open the clause, open the code, agree or disagree. The clause half has always
worked — `clause.url` is stored at ingest. The code half was a filename
rendered as text, so "open the code" meant reading a path and going to find
it by hand, which is the step that put the minute out of reach.

The link is built HERE, at read time, rather than stored on the finding. A
`finding` row is durable evidence and the editor someone uses is not a fact
about the audit: baking `vscode://` into a row would make the evidence carry
one reader's tooling, and would freeze it for every later reader. The line
number IS a fact and is stored.
"""

from urllib.parse import urljoin, urlparse
from typing import Any

from ..config import settings


def _is_url(repo: str) -> bool:
    return urlparse(repo).scheme in ("http", "https")


def citation_url(repo: str, citation: dict[str, Any]) -> str | None:
    """A link that opens the cited evidence, or None if nothing sensible does.

    Two tiers, two kinds of target. At the DOM tier the citation's "file" is a
    route and the repo is an origin, so the link is the page itself — exactly
    what a reader needs to check a rendered element. At the source tier it is
    a path under the audited checkout, and the link goes to an editor.

    A fabricated citation gets no link. The file it names may not exist, and
    an editor asked to open a path that is not there opens an empty buffer,
    which reads as "the line is gone" rather than "this was never real".
    """
    if not citation.get("grounded"):
        return None

    name = citation.get("file") or ""
    if not name:
        return None

    if _is_url(repo):
        return urljoin(repo.rstrip("/") + "/", name.lstrip("/"))

    # Line 1 when the line is unknown, because the link's job is to open the
    # right file. The UI shows a line number only when there is one, so this
    # never claims precision the citation did not have.
    path = f"{repo.rstrip('/')}/{name.lstrip('/')}"
    return settings().source_link.format(path=path, line=citation.get("line") or 1)


def with_links(row: dict[str, Any]) -> dict[str, Any]:
    """Attach `url` to every citation on a finding row."""
    citations = row.get("citations") or []
    row["citations"] = [
        {**c, "url": citation_url(row.get("repo") or "", c)} for c in citations
    ]
    return row
