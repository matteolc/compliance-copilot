---
name: add-instrument
description: Add a new regulation corpus (EN 301 549, GDPR, EU AI Act, national guidance) to the compliance copilot — writing a deterministic parser, wiring ingest, and adding the assertions that make a source change fail loudly. Use when adding or changing any instrument under backend/app/corpus/.
---

# Adding a new instrument

Reference: [ADR 0003](../../../docs/decisions/0003-deterministic-structure-parsing.md)
and [docs/spec/03-data-model.md](../../../docs/spec/03-data-model.md).

An instrument is a regulation or standard parsed into `clause` rows that
workflow A then turns into obligations.

## Rule one: the parser contains no model

Structure determines citations, and citations are what make a finding
verifiable. A hallucinated clause boundary produces a citation that does not
resolve. Parse deterministically; the model starts afterwards.

If the source is so unstructured that deterministic parsing is impossible, that
is a finding about the instrument — raise it rather than reaching for a model.

## Step 1 — Find the most structured source available

In order of preference:

1. **Official machine-readable** — EUR-Lex publishes Formex and Akoma Ntoso XML
   for EU legislation with article and paragraph structure already marked up.
   **Never PDF-parse the AI Act or GDPR when this exists.**
2. **Well-formed HTML with stable anchors** — W3C specs. What `wcag.py` uses.
3. **PDF** — last resort. Expect to need native document `citations`, and note
   they are incompatible with `output_config.format`, so grounding and
   structured extraction must be separate calls.

Download the source once and inspect the real markup before writing anything:

```bash
curl -sS -o /tmp/source.html <url>
grep -o '<section id="[a-z0-9-]*" class="[a-z- ]*"' /tmp/source.html | sort -u | head -20
```

Do not write a parser against markup you have not read. The WCAG parser had two
bugs from assumed structure that only inspection and assertions caught.

## Step 2 — Write the parser

New module in `backend/app/corpus/<instrument>.py`, mirroring `wcag.py`:

```python
INSTRUMENT = "EN301549"          # stable key, matches source_document.instrument

@dataclass
class Clause:                    # or import the shared one
    ref: str                     # "9.1.1.1" — canonical, as the instrument numbers it
    anchor: str                  # fragment id for the citation URL
    title: str
    path: str                    # "Chapter > Section > Clause" for human context
    level: str | None            # conformance level, if the instrument has one
    body: str                    # normative text only
    url: str                     # DEEP LINK with #fragment — the citation target
    obsolete: bool = False
    content_hash: str = ""       # per-clause, for drift detection

async def fetch_<instrument>(url: str = URL) -> str: ...
def parse_<instrument>(html: str, url: str = URL) -> ParsedDocument: ...
```

### Parser pitfalls that have actually occurred

- **Shared CSS classes across hierarchy levels.** In WCAG, `class="guideline"`
  marks both guidelines and the criteria nested inside them. `find("h4")`
  searches descendants, so every guideline matched its first criterion. Match on
  the element's **own** header: `section.find("div", class_="header-wrapper",
  recursive=False).find("h4", recursive=False)`.
- **Editorial chrome in normative bodies.** `<p class="change">New</p>` badges,
  "Understanding…" doc links, conformance-level markers. Exclude by class.
- **Obsolete clauses.** WCAG 2.2 removed 4.1.1 Parsing. **Keep it, flagged** —
  a tool that silently drops it cannot answer "what happened to 4.1.1?"
- **Numeric sort.** `1.10` must sort after `1.9`. Sort on
  `[int(p) for p in ref.split(".")]`, and in SQL on
  `string_to_array(ref, '.')::int[]`.

## Step 3 — Assert the shape against the real document

This is the step that makes a source change fail loudly instead of silently
halving the corpus. Add to `backend/tests/test_parser.py`:

```python
document = parse_en301549(await fetch_en301549())
assert len(document.clauses) == <N>, f"expected <N> clauses, got {len(document.clauses)}"
assert Counter(c.level for c in document.clauses if not c.obsolete) == {...}
assert not [c.ref for c in document.clauses if not c.body], "clause with empty body"
assert not duplicates(c.ref for c in document.clauses)
```

Get the expected numbers from the document itself (its table of contents or a
"what's new" section), not from memory.

**Vendor a fixture and split the two tests.** A parser test against a stored
copy means "we broke the parser"; a test against the live URL means "the
publisher changed the document". They need different fixtures, cadences and
reactions — see [docs/spec/08-testing.md](../../../docs/spec/08-testing.md).

## Step 4 — Wire ingest

Add a workflow in `backend/app/workflows/` following `ingest.py`, and a route.
Most of `ingest.py` is instrument-agnostic — if you find yourself copying more
than the fetch/parse steps, extract the shared part instead.

`_store_document` is already generic: it keys on `(instrument, version)` and
upserts clauses, so re-ingest is idempotent. Keep it that way.

## Step 5 — Calibrate extraction, do not assume it transfers

`EXTRACT_SYSTEM` encodes WCAG-specific judgements, most importantly *"a success
criterion is a conformance requirement, so modality is `must`"*. That is wrong
for an instrument full of recitals and advisory text.

Before trusting a full ingest:

1. Run with `limit=5` and **read every obligation produced.**
2. Check whether `modality` and `checkable_in_code` are being assigned sensibly
   for this instrument's style.
3. Adjust the system prompt, or write an instrument-specific one. Do not bend
   the instrument to fit the WCAG prompt.
4. Watch the critic rejection rate. Very low means the threshold is too lax for
   this corpus; very high means the prompt does not fit it.

## Step 6 — Link to existing instruments

Populate `obligation_link` where this instrument overlaps one already ingested —
EN 301 549 incorporates WCAG by reference; GDPR Art. 35 and AI Act Art. 27 cover
much of the same ground. Kinds: `overlaps`, `refines`, `conflicts`.

## Checklist

- [ ] Most structured source available, inspected before coding
- [ ] Parser is deterministic, no model
- [ ] `url` deep-links to a fragment that resolves in a browser
- [ ] `content_hash` per clause
- [ ] Obsolete clauses kept and flagged
- [ ] Fixture vendored; count and level assertions in `test_parser.py`, taken from the document itself
- [ ] Source contract test added (`@pytest.mark.network`); `pytest` passes
- [ ] Extraction calibrated on `limit=5` with every obligation read by a human
- [ ] `obligation_link` populated against existing instruments
- [ ] [docs/spec/01-product.md](../../../docs/spec/01-product.md) scope updated
