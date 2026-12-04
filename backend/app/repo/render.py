"""Workflow C's second evidence source: a rendered page, captured as text.

The source tier reads a checkout. This one reads a **running deployment** and
writes down what it is actually serving, one element per line:

    [  41] role=button name="Close" tag=button box=20x20 at=1204,88
           fg=#6f6b63 bg=#ffffff font=15px/400 large=no contrast=4.21 text="x"

That shape is the whole design. A capture is a `dict[route, text]` with the
same contract as `scan.collect()`'s `dict[path, text]`, so `run_search`,
`select_hits`, `redact` and `citation_grounded` are reused rather than
reimplemented — `Hit.line` becomes the element index, and a citation of
`/dashboard` line 41 resolves the way `file:line` does. Retrieval is the part
of this system that has produced a wrong verdict before; there should be one
of it. See [ADR 0007](../../../docs/decisions/0007-dom-tier-renders-a-url.md).

Two things are deliberately NOT the model's job:

  - **Arithmetic.** Contrast ratios and box sizes are computed here, in code,
    from the colours and rectangles the browser reports. The model reads
    `contrast=4.21`; it never derives it. Six of the 23 DOM obligations are
    contrast duties and two are target-size duties, and a verdict that rests
    on a model's mental arithmetic is not defensible.
  - **Judgement.** Whether text is incidental, a logo, or essential to the
    information conveyed is in the clause and stays with the model. This
    module prints facts and no verdicts.

`large=` is the one derived flag, and it is derived from the clause rather
than invented: WCAG defines large-scale text as 18pt, or 14pt bold, which is
24px / 18.66px bold at the default scale. It is arithmetic on the computed
font, not an opinion about the element.

Playwright is imported lazily, exactly as `sentence_transformers` is in
`embeddings.py`: the module imports, the app starts and the whole test suite
runs without a browser installed. The arithmetic and formatting below are
pure functions and are tested directly; only the browser call is stubbed.
"""

import asyncio
import re
import urllib.parse
from typing import Any

from pydantic import BaseModel

from .scan import redact

# How many elements of one route reach the inventory. A page is a tree and
# most of it is layout `div`s carrying no duty; the budget keeps one enormous
# route from crowding out the others. Elements are dropped from the END, in
# document order, and the elision is written into the document so the judge
# is told rather than quietly shown less.
MAX_ELEMENTS = 1200

# What a capture renders at. 1280x900 is a desktop viewport; the reflow duties
# (1.4.10) need 320 and 256 and are NOT answerable from this capture — they
# need their own, which is why the viewport is part of the configuration
# fingerprint rather than a constant nobody records.
VIEWPORT = (1280, 900)

# How long one route may take to settle before the capture gives up on it.
NAV_TIMEOUT_MS = 20_000

# Text longer than this is cut on the element's line. Generous: a link's own
# text IS the evidence for 2.4.4, and truncating it mid-phrase is how a duty
# about link purpose gets judged on half a phrase.
MAX_TEXT = 160

# WCAG's definition of large-scale text, in CSS pixels at the default scale.
LARGE_PX = 24.0
LARGE_BOLD_PX = 18.66
BOLD = 700

# The contrast thresholds the instrument itself names: 3:1 for large text and
# for non-text components (1.4.11), 4.5:1 for text (1.4.3), 7:1 for enhanced
# (1.4.6). An element's line lists which of these its ratio falls short of.
#
# This is a derived token and therefore an argument — see principle 0 in
# CLAUDE.md — so it is worth saying what it is NOT. It is arithmetic against
# three numbers written in the standard, like `large=`, and it decides
# nothing: whether the text is incidental, a logo, or part of an inactive
# control are the exceptions that settle the verdict, and they are left
# entirely with the model. Without it a planner cannot express "find the text
# that fails 4.5:1" as a regex over a decimal, and the alternative is matching
# every element with a contrast at all and flooding the hit budget.
CONTRAST_THRESHOLDS = (3.0, 4.5, 7.0)


class Element(BaseModel):
    """One rendered element: what it is, where it is, and how it looks."""

    index: int
    role: str
    name: str
    tag: str
    box: tuple[int, int, int, int]          # width, height, x, y
    fg: str                                  # "#rrggbb"
    bg: str                                  # "#rrggbb", resolved through ancestors
    font_px: float
    weight: int
    text: str = ""
    decoration: str = "none"
    border: str | None = None
    outline: str | None = None
    # Computed in `join`, where the colours are still numbers. Deliberately a
    # stored field rather than something `element_line` derives: by the time a
    # colour is a hex string the alpha has already been composited away, and
    # re-parsing it would quietly give a different answer.
    contrast: float | None = None


# ── colour, luminance, contrast ──────────────────────────────────────────────

_RGB = re.compile(
    r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)\s*(?:[,/]\s*([\d.]+%?)\s*)?\)"
)


def parse_color(css: str) -> tuple[float, float, float, float] | None:
    """`rgb()` / `rgba()` to (r, g, b, alpha), or None if it is not a colour.

    Chromium reports every computed colour in one of these two forms, so this
    does not need to understand named colours or hex. Returning None rather
    than a default matters: an unparseable colour must make the contrast
    UNKNOWN, not quietly make it perfect.
    """
    found = _RGB.match(css.strip())
    if not found:
        return None
    r, g, b, a = found.groups()
    if a is None:
        alpha = 1.0
    elif a.endswith("%"):
        alpha = float(a[:-1]) / 100
    else:
        alpha = float(a)
    return float(r), float(g), float(b), max(0.0, min(1.0, alpha))


def over(top: tuple[float, float, float, float],
         bottom: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Composite `top` onto `bottom` — source-over, the browser's own rule.

    Needed because a half-transparent foreground over white is not the same
    colour as the foreground, and contrast computed from the raw value would
    flatter it.
    """
    a = top[3]
    if a >= 1.0:
        return top
    return (
        top[0] * a + bottom[0] * (1 - a),
        top[1] * a + bottom[1] * (1 - a),
        top[2] * a + bottom[2] * (1 - a),
        1.0,
    )


def _channel(value: float) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: tuple[float, float, float, float]) -> float:
    """WCAG relative luminance. The formula, not an approximation of it."""
    r, g, b = (_channel(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: tuple[float, float, float, float],
                   bg: tuple[float, float, float, float]) -> float:
    """(L1 + 0.05) / (L2 + 0.05), lighter over darker. Rounded to 2 places.

    Two decimals because the thresholds are 3, 4.5 and 7, and a ratio printed
    as 4.5 that is really 4.4996 would be read as passing.
    """
    light, dark = sorted(
        (relative_luminance(fg), relative_luminance(bg)), reverse=True
    )
    return round((light + 0.05) / (dark + 0.05), 2)


def hex_of(rgb: tuple[float, float, float, float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in rgb[:3])


def is_large(font_px: float, weight: int) -> bool:
    """WCAG's large-scale text: 18pt, or 14pt bold."""
    return font_px >= LARGE_PX or (weight >= BOLD and font_px >= LARGE_BOLD_PX)


# ── the inventory document ───────────────────────────────────────────────────


def _quote(value: str) -> str:
    """One line, quoted, bounded. Newlines would break the line contract."""
    flat = " ".join(value.split())[:MAX_TEXT]
    return '"%s"' % flat.replace('"', "'")


def element_line(element: Element) -> str:
    """One element, one line. Stable `key=value` tokens, because the planner
    writes regexes against these and a format that drifts breaks every plan.
    """
    width, height, x, y = element.box
    parts = [
        f"[{element.index:4d}]",
        f"role={element.role or '-'}",
        f"name={_quote(element.name)}",
        f"tag={element.tag}",
        f"box={width}x{height}",
        f"at={x},{y}",
        f"fg={element.fg}",
        f"bg={element.bg}",
        f"font={element.font_px:g}px/{element.weight}",
    ]
    if element.text:
        parts.append(f"large={'yes' if is_large(element.font_px, element.weight) else 'no'}")
        if element.contrast is not None:
            parts.append(f"contrast={element.contrast:.2f}")
            short = [t for t in CONTRAST_THRESHOLDS if element.contrast < t]
            if short:
                parts.append("below=" + ",".join(f"{t:g}" for t in short))
    if element.decoration and element.decoration != "none":
        parts.append(f"decoration={element.decoration}")
    if element.border:
        parts.append(f"border={element.border}")
    if element.outline:
        parts.append(f"outline={element.outline}")
    if element.text:
        parts.append(f"text={_quote(element.text)}")
    return " ".join(parts)


def inventory(elements: list[Element], *, route: str, captured_at: str) -> str:
    """The text document for one route.

    The header is evidence too: a verdict about a page is a verdict about a
    page AS RENDERED, and the viewport and capture time are the two facts that
    make it re-checkable. They are lines 1-3, so element N is at line N+4.
    """
    kept = elements[:MAX_ELEMENTS]
    head = [
        f"# route {route}",
        f"# captured {captured_at} at {VIEWPORT[0]}x{VIEWPORT[1]}",
        f"# {len(kept)} rendered elements"
        + (
            f" — {len(elements) - len(kept)} more were dropped at the "
            f"MAX_ELEMENTS={MAX_ELEMENTS} budget and were NOT examined"
            if len(elements) > len(kept)
            else ""
        ),
        "",
    ]
    return "\n".join(head + [element_line(e) for e in kept]) + "\n"


_ROLE = re.compile(r"\brole=(\S+)")
_TAG = re.compile(r"\btag=(\S+)")


def vocabulary(pages: dict[str, str]) -> str:
    """The roles and tags this capture actually contains.

    The same job `scan.vocabulary()` does for a checkout, and for the same
    reason: a planner writing `role=img` against a page whose images are all
    `role=presentation` finds nothing and reports a duty satisfied that it
    never looked at. Read mechanically off the inventory, so it is a list of
    names and evidence of nothing.
    """
    roles: set[str] = set()
    tags: set[str] = set()
    for text in pages.values():
        roles.update(_ROLE.findall(text))
        tags.update(_TAG.findall(text))
    return (
        "routes: " + ", ".join(sorted(pages)) + "\n"
        "roles: " + ", ".join(sorted(r for r in roles if r != "-")) + "\n"
        "tags: " + ", ".join(sorted(tags))
    )


# ── where a capture is allowed to point ──────────────────────────────────────


def resolve_origin(url: str, allowed: list[str]) -> str:
    """Refuse a capture target outside the allowlist, and normalise it.

    `POST /api/audit` takes this string and this process fetches it, which on
    an endpoint with no authentication is a request-forgery primitive: the
    rendered body comes back inside the audit's evidence, so an internal
    metadata endpoint would be read out through a finding. Confining the
    target to configured origins does not make the endpoint safe to expose
    (see docs/spec/07-security-and-trust.md) — it keeps a local
    misconfiguration from becoming a request to an arbitrary host.

    Comparison is on the parsed scheme/host/port, never on the string: a
    prefix check would accept `http://localhost.evil.test`.
    """
    parsed = urllib.parse.urlsplit(url if "://" in url else f"http://{url}")
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"{url!r} is not an http(s) URL")
    if not parsed.hostname:
        raise ValueError(f"{url!r} has no host")
    origin = f"{parsed.scheme}://{parsed.netloc}"

    for entry in allowed:
        want = urllib.parse.urlsplit(entry if "://" in entry else f"http://{entry}")
        if want.hostname != parsed.hostname:
            continue
        if want.scheme and want.scheme != parsed.scheme:
            continue
        # A port in the allowlist pins it; no port allows any port on that host.
        if want.port is not None and want.port != parsed.port:
            continue
        return origin
    raise ValueError(
        f"{origin} is not in AUDIT_ORIGINS ({', '.join(allowed) or 'empty'})"
    )


# ── the capture itself ───────────────────────────────────────────────────────


# One in-page walk. Stamps every element so the accessibility tree can be
# joined back to it, and resolves the EFFECTIVE background by climbing
# ancestors — `backgroundColor` is `rgba(0,0,0,0)` on most elements, and
# contrast computed against transparent is contrast against nothing.
_WALK = """() => {
  const out = {};
  const seen = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return null;
    if (parseFloat(s.opacity) === 0) return null;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return null;
    return [s, r];
  };
  const backdrop = (el) => {
    for (let n = el; n; n = n.parentElement) {
      const c = getComputedStyle(n).backgroundColor;
      const m = /rgba?\\(([^)]+)\\)/.exec(c);
      if (m) {
        const p = m[1].split(/[,/\\s]+/).filter(Boolean);
        if (p.length < 4 || parseFloat(p[3]) > 0) return c;
      }
    }
    return 'rgb(255, 255, 255)';
  };
  let i = 0;
  for (const el of document.body.querySelectorAll('*')) {
    const got = seen(el);
    if (!got) continue;
    const [s, r] = got;
    const ix = String(i++);
    el.setAttribute('data-cc-ix', ix);
    const own = [...el.childNodes]
      .filter((n) => n.nodeType === 3)
      .map((n) => n.textContent)
      .join(' ')
      .trim();
    // Style, not just width: Chromium reports the specified `outline-width`
    // even when `outline-style: none`, so width alone marks every element as
    // outlined and buries the focus indicators 1.4.11 is actually about.
    const bw = s.borderTopStyle !== 'none' ? parseFloat(s.borderTopWidth) || 0 : 0;
    const ow = s.outlineStyle !== 'none' ? parseFloat(s.outlineWidth) || 0 : 0;
    out[ix] = {
      tag: el.tagName.toLowerCase(),
      box: [Math.round(r.width), Math.round(r.height),
            Math.round(r.x), Math.round(r.y)],
      fg: s.color,
      bg: backdrop(el),
      font_px: parseFloat(s.fontSize) || 0,
      weight: parseInt(s.fontWeight, 10) || 400,
      text: own,
      decoration: s.textDecorationLine,
      border: bw > 0 ? s.borderTopColor : null,
      outline: ow > 0 ? s.outlineColor : null,
    };
  }
  return out;
}"""


def _ix_by_backend(node: dict[str, Any], into: dict[int, str]) -> None:
    """Walk the CDP DOM tree once, mapping backendNodeId -> our stamp."""
    attrs = node.get("attributes") or []
    for key, value in zip(attrs[::2], attrs[1::2]):
        if key == "data-cc-ix":
            into[node["backendNodeId"]] = value
    for child in node.get("children") or []:
        _ix_by_backend(child, into)
    content = node.get("contentDocument")
    if content:
        _ix_by_backend(content, into)


def join(styles: dict[str, Any], ax_nodes: list[dict], by_backend: dict[int, str]) -> list[Element]:
    """Join the accessibility tree to the style walk.

    The accessibility tree is the spine, because role and accessible name are
    what twelve of the twenty-three DOM obligations are about and neither can
    be read off an element's attributes — the name comes from a `<label>`, an
    `aria-labelledby`, contained text or an image's `alt`, and computing it by
    hand is how a tool quietly disagrees with the browser.

    Nodes the browser IGNORES are dropped. That is not a shortcut: an element
    hidden from assistive technology carries no duty about its accessible
    name, and including it would produce findings about controls nobody can
    reach.
    """
    out: list[Element] = []
    for node in ax_nodes:
        if node.get("ignored"):
            continue
        stamp = by_backend.get(node.get("backendDOMNodeId", -1))
        if stamp is None or stamp not in styles:
            continue
        style = styles[stamp]
        fg = parse_color(style["fg"])
        bg = parse_color(style["bg"])
        # The backdrop walk returns the first ancestor background with any
        # alpha at all, which can still be partly transparent — so composite
        # it onto white before anything is measured against it. Without this
        # a ratio computed against a half-opaque panel is a ratio against a
        # colour nobody can see, and the arithmetic this tier's verdicts rest
        # on would be exactly wrong in the cases it is least obvious.
        bg = over(bg or (255.0, 255.0, 255.0, 1.0), (255.0, 255.0, 255.0, 1.0))
        if fg is not None:
            fg = over(fg, bg)
        border = parse_color(style["border"] or "") if style.get("border") else None
        outline = parse_color(style["outline"] or "") if style.get("outline") else None
        out.append(Element(
            index=len(out),
            role=(node.get("role") or {}).get("value") or "",
            name=(node.get("name") or {}).get("value") or "",
            tag=style["tag"],
            box=tuple(style["box"]),
            fg=hex_of(fg) if fg else "-",
            bg=hex_of(bg),
            font_px=style["font_px"],
            weight=style["weight"],
            text=style["text"],
            decoration=style["decoration"],
            border=hex_of(border) if border else None,
            outline=hex_of(outline) if outline else None,
            contrast=(
                contrast_ratio(fg, bg) if fg is not None and style["text"] else None
            ),
        ))
    return out


async def capture(
    origin: str, routes: list[str], *, captured_at: str
) -> tuple[dict[str, str], int]:
    """Render each route and return `{route: inventory}` plus the redaction count.

    This is the DOM tier's `scan.collect()`: the one door rendered content
    enters by, redacted on the way in, so nothing downstream can forget to.
    Redaction is line-for-line, so an element's index still resolves.

    A route that fails to load is recorded as a route that failed to load. It
    is not silently dropped — an audit that says `not_applicable` because a
    page 500'd is worse than one that says it could not look.
    """
    from playwright.async_api import async_playwright     # lazy: see module docstring

    pages: dict[str, str] = {}
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        try:
            context = await browser.new_context(
                viewport={"width": VIEWPORT[0], "height": VIEWPORT[1]}
            )
            for route in routes:
                page = await context.new_page()
                try:
                    await page.goto(
                        urllib.parse.urljoin(origin + "/", route.lstrip("/")),
                        wait_until="networkidle",
                        timeout=NAV_TIMEOUT_MS,
                    )
                    styles = await page.evaluate(_WALK)
                    cdp = await context.new_cdp_session(page)
                    ax = (await cdp.send("Accessibility.getFullAXTree"))["nodes"]
                    doc = await cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})
                    by_backend: dict[int, str] = {}
                    _ix_by_backend(doc["root"], by_backend)
                    pages[route] = inventory(
                        join(styles, ax, by_backend),
                        route=route, captured_at=captured_at,
                    )
                except Exception as err:                  # noqa: BLE001
                    pages[route] = (
                        f"# route {route}\n"
                        f"# captured {captured_at} at "
                        f"{VIEWPORT[0]}x{VIEWPORT[1]}\n"
                        f"# THIS ROUTE DID NOT RENDER: {type(err).__name__}: "
                        f"{str(err).splitlines()[0][:200]}\n"
                        f"# nothing below was examined\n"
                    )
                finally:
                    await page.close()
        finally:
            await browser.close()

    redacted = 0
    for route, text in pages.items():
        pages[route], count = redact(text)
        redacted += count
    return pages, redacted


def capture_sync(origin: str, routes: list[str], *, captured_at: str) -> tuple[dict[str, str], int]:
    """For the CLI and anything else outside the event loop."""
    return asyncio.run(capture(origin, routes, captured_at=captured_at))
