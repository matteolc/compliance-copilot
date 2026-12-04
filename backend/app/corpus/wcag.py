"""WCAG 2.2 parser — deterministic, no LLM.

Structure parsing is the step people reflexively hand to a model. Don't: the
W3C spec is well-formed HTML with stable anchors, so a parser gives you exact
clause boundaries and citation targets a human can verify, for free and with
zero hallucination risk. The model's job starts *after* this.

Verified structure (https://www.w3.org/TR/WCAG22/, 2026-11):

    <h2 id="x1-perceivable"><bdi class="secno">1. </bdi>Perceivable</h2>
    <h3 id="x1-1-text-alternatives">Guideline 1.1 Text Alternatives</h3>
    <section id="non-text-content" class="guideline">
      <div class="header-wrapper">
        <h4 id="x1-1-1-non-text-content">
          <bdi class="secno">Success Criterion 1.1.1 </bdi>Non-text Content
        </h4>
      </div>
      <div class="doclinks">...</div>
      <p class="conformance-level">(Level A)</p>
      <p>All non-text content ...</p>
    </section>

87 such sections exist: 86 current success criteria plus 4.1.1 Parsing, which
WCAG 2.2 marks obsolete and removed. The parser keeps it, flagged.
"""

import hashlib
import re
from dataclasses import dataclass, field

import httpx
from bs4 import BeautifulSoup, Tag

WCAG22_URL = "https://www.w3.org/TR/WCAG22/"
INSTRUMENT = "WCAG2.2"

_SC_NUMBER = re.compile(r"Success Criterion\s+([\d.]+)")
_LEVEL = re.compile(r"\(Level\s+(A+)\)")
_GUIDELINE_HEAD = re.compile(r"Guideline\s+(\d+\.\d+)\s+(.+)")
_PRINCIPLE_HEAD = re.compile(r"^(\d+)\.\s*(.+)")


@dataclass
class Clause:
    ref: str
    anchor: str
    title: str
    path: str
    level: str | None
    body: str
    url: str
    obsolete: bool = False
    content_hash: str = field(default="")

    def __post_init__(self) -> None:
        if not self.content_hash:
            payload = f"{self.ref}\x1f{self.title}\x1f{self.level}\x1f{self.body}"
            self.content_hash = hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class ParsedDocument:
    instrument: str
    version: str
    title: str
    url: str
    content_hash: str
    clauses: list[Clause]


async def fetch_wcag22(url: str = WCAG22_URL) -> str:
    async with httpx.AsyncClient(
        timeout=60.0, follow_redirects=True, headers={"User-Agent": "compliance-copilot/0.1"}
    ) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


def _text(node: Tag) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def parse_wcag22(html: str, url: str = WCAG22_URL) -> ParsedDocument:
    soup = BeautifulSoup(html, "html.parser")

    principles: dict[str, str] = {}
    for h2 in soup.find_all("h2", id=True):
        match = _PRINCIPLE_HEAD.match(_text(h2))
        if match and str(h2["id"]).startswith("x"):
            principles[match.group(1)] = match.group(2).strip()

    guidelines: dict[str, str] = {}
    for h3 in soup.find_all("h3", id=True):
        match = _GUIDELINE_HEAD.match(_text(h3))
        if match:
            guidelines[match.group(1)] = match.group(2).strip()

    clauses: list[Clause] = []
    for section in soup.find_all("section", class_="guideline"):
        # class="guideline" is used for BOTH guideline sections and success
        # criterion sections, and criteria nest inside guidelines. Match only on
        # the section's OWN heading (section > div.header-wrapper > h4), never a
        # descendant, or every guideline also matches its first criterion.
        header = section.find("div", class_="header-wrapper", recursive=False)
        if header is None:
            continue
        heading = header.find("h4", recursive=False)
        if heading is None:
            continue
        secno = heading.find("bdi", class_="secno")
        if secno is None:
            continue
        number = _SC_NUMBER.search(_text(secno))
        if number is None:
            continue

        ref = number.group(1)
        title = _text(heading).replace(_text(secno), "", 1).strip()
        anchor = str(section.get("id") or "")

        level_node = section.find("p", class_="conformance-level")
        level_match = _LEVEL.search(_text(level_node)) if level_node else None
        level = level_match.group(1) if level_match else None

        body = _normative_body(section)
        obsolete = "obsolete and removed" in body.lower() or "obsolete and removed" in title.lower()

        principle_key = ref.split(".")[0]
        guideline_key = ".".join(ref.split(".")[:2])
        path = " > ".join(
            part
            for part in (
                principles.get(principle_key),
                guidelines.get(guideline_key),
                title,
            )
            if part
        )

        clauses.append(
            Clause(
                ref=ref,
                anchor=anchor,
                title=title,
                path=path,
                level=level,
                body=body,
                url=f"{url}#{anchor}" if anchor else url,
                obsolete=obsolete,
            )
        )

    clauses.sort(key=lambda c: [int(p) for p in c.ref.split(".")])

    doc_title = _text(soup.find("h1")) if soup.find("h1") else "WCAG 2.2"
    return ParsedDocument(
        instrument=INSTRUMENT,
        version="2.2",
        title=doc_title,
        url=url,
        content_hash=hashlib.sha256(html.encode()).hexdigest(),
        clauses=clauses,
    )


def _normative_body(section: Tag) -> str:
    """Everything in the section except chrome: heading, doclinks, level marker.

    Nested <section> children (notes, examples) are excluded — they belong to
    sub-clauses and would otherwise be duplicated into the parent's body.
    """
    parts: list[str] = []
    for child in section.find_all(["p", "ul", "ol", "dl"], recursive=True):
        if child.find_parent("div", class_="header-wrapper"):
            continue
        if child.find_parent("div", class_="doclinks"):
            continue
        classes = child.get("class") or []
        # "conformance-level" is the (Level AA) marker, captured separately.
        # "change" is the editorial "New" / "Changed" badge, not normative text.
        if "conformance-level" in classes or "change" in classes:
            continue
        if child.find_parent("section", class_="guideline") is not section:
            continue
        text = _text(child)
        if text:
            parts.append(text)
    return "\n\n".join(parts)
