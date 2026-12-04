"""The DOM tier's deterministic half.

Everything here runs without a browser. That is the point of the split: the
arithmetic a contrast verdict rests on, the line format a planner writes
regexes against, and the allowlist that decides what may be fetched at all
are pure functions, and they are tested as such. Only `capture()`'s call into
Playwright is stubbed, the way `embeddings.embed` is — see
docs/spec/08-testing.md.

The numbers below are checked against the standard's own worked values, not
against what this implementation happens to return.
"""

import pytest

from app.repo import render
from app.repo.render import Element

WHITE = (255.0, 255.0, 255.0, 1.0)
BLACK = (0.0, 0.0, 0.0, 1.0)


def element(**overrides) -> Element:
    base = dict(
        index=0, role="button", name="Close", tag="button",
        box=(44, 44, 10, 20), fg="#000000", bg="#ffffff",
        font_px=16.0, weight=400,
    )
    return Element(**{**base, **overrides})


# ── colour ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("css, expected", [
    ("rgb(255, 255, 255)", (255.0, 255.0, 255.0, 1.0)),
    ("rgba(0, 0, 0, 0)", (0.0, 0.0, 0.0, 0.0)),
    ("rgba(17, 34, 51, 0.5)", (17.0, 34.0, 51.0, 0.5)),
    ("rgb(1 2 3 / 50%)", (1.0, 2.0, 3.0, 0.5)),
])
def test_computed_colours_parse(css, expected):
    assert render.parse_color(css) == expected


def test_an_unparseable_colour_is_none_rather_than_a_default():
    """A default would make the contrast of an unknown colour look computed.

    Returning None makes it absent from the line, which is the honest answer:
    nobody measured it.
    """
    assert render.parse_color("currentColor") is None
    assert render.parse_color("") is None


def test_a_transparent_foreground_is_composited_before_it_is_measured():
    """Half-opaque black on white is grey, and its contrast is grey's.

    Measuring the raw colour would flatter every faded control on the page.
    """
    composited = render.over((0.0, 0.0, 0.0, 0.5), WHITE)
    assert composited == (127.5, 127.5, 127.5, 1.0)
    assert render.contrast_ratio(composited, WHITE) < render.contrast_ratio(BLACK, WHITE)


# ── contrast, against the standard's own numbers ─────────────────────────────


def test_black_on_white_is_twenty_one_to_one():
    assert render.contrast_ratio(BLACK, WHITE) == 21.0


def test_contrast_is_symmetric():
    """Lighter over darker, whichever way round they arrive."""
    grey = (119.0, 119.0, 119.0, 1.0)
    assert render.contrast_ratio(grey, WHITE) == render.contrast_ratio(WHITE, grey)


def test_a_known_failing_pair_is_reported_as_failing():
    """#777 on #fff is 4.48:1 — just under 4.5, and the reason the ratio is
    printed to two decimals rather than one."""
    assert render.contrast_ratio((119.0, 119.0, 119.0, 1.0), WHITE) == 4.48


def test_large_scale_text_follows_the_standard_not_a_round_number():
    assert render.is_large(24.0, 400)
    assert not render.is_large(23.0, 400)
    assert render.is_large(18.66, 700)       # 14pt bold
    assert not render.is_large(18.66, 400)   # same size, not bold


# ── the line a planner writes regexes against ────────────────────────────────


def test_an_element_without_a_name_says_so_in_a_matchable_way():
    """`name=""` is the single most useful token on the line: twelve of the
    twenty-three DOM obligations are about accessible names."""
    assert 'name=""' in render.element_line(element(role="img", name="", tag="img"))


def test_contrast_is_absent_when_the_element_has_no_text_of_its_own():
    """A wrapper div inherits a colour it never paints text in. Printing a
    ratio for it would put hundreds of irrelevant numbers in the budget."""
    line = render.element_line(element(text="", contrast=2.0))
    assert "contrast=" not in line
    assert "large=" not in line


def test_the_thresholds_a_ratio_falls_short_of_are_named():
    """Arithmetic against the three numbers the instrument itself states, so
    that "find the text failing 4.5:1" is expressible as a regex over a line
    rather than as a comparison the model has to do in its head."""
    assert "below=4.5,7" in render.element_line(element(text="hi", contrast=4.47))
    assert "below=7" in render.element_line(element(text="hi", contrast=5.0))
    assert "below=" not in render.element_line(element(text="hi", contrast=7.4))


def test_a_newline_in_the_text_cannot_break_the_line_contract():
    """One element per line is what makes `Hit.line` an element index. Text
    comes from a rendered page and can contain anything."""
    line = render.element_line(element(text="first\nsecond", name="a\nb"))
    assert "\n" not in line


def test_an_undrawn_outline_is_not_reported():
    assert "outline=" not in render.element_line(element(outline=None))
    assert "outline=#ff0000" in render.element_line(element(outline="#ff0000"))


# ── the document ─────────────────────────────────────────────────────────────


def test_the_capture_states_its_own_provenance():
    """A verdict about a page is a verdict about a page AS RENDERED, so the
    route, the moment and the viewport are evidence, not decoration."""
    text = render.inventory([element()], route="/x", captured_at="2026-11-30T12:00:00Z")
    assert "# route /x" in text
    assert "2026-11-30T12:00:00Z" in text
    assert f"{render.VIEWPORT[0]}x{render.VIEWPORT[1]}" in text


def test_elements_dropped_at_the_budget_are_declared(monkeypatch):
    """The same rule `select_hits` follows: say what was left out. A page
    truncated in silence reads as a page that ended there."""
    monkeypatch.setattr(render, "MAX_ELEMENTS", 2)
    text = render.inventory(
        [element(index=i) for i in range(5)],
        route="/", captured_at="t",
    )
    assert "3 more were dropped" in text
    assert "were NOT examined" in text
    assert len([ln for ln in text.splitlines() if ln.startswith("[")]) == 2


def test_the_vocabulary_is_read_off_the_capture():
    """The planner is told which roles and tags exist, for the reason the
    source tier is told which components exist: searching for `role=img` on a
    page whose images are all `role=presentation` finds nothing and reports a
    duty satisfied that was never looked at."""
    pages = {"/": render.inventory(
        [element(role="img", tag="img"), element(index=1, role="link", tag="a")],
        route="/", captured_at="t",
    )}
    vocabulary = render.vocabulary(pages)
    assert "img" in vocabulary and "link" in vocabulary
    assert "routes: /" in vocabulary


# ── what may be fetched ──────────────────────────────────────────────────────


def test_an_allowed_origin_resolves():
    assert render.resolve_origin(
        "http://localhost:5199/ignored/path", ["http://localhost"]
    ) == "http://localhost:5199"


def test_a_host_outside_the_allowlist_is_refused():
    with pytest.raises(ValueError, match="AUDIT_ORIGINS"):
        render.resolve_origin("https://example.test", ["http://localhost"])


def test_a_lookalike_host_is_refused():
    """The check is on the parsed host, never the string. A prefix comparison
    would accept this, and the rendered body comes back inside a finding."""
    with pytest.raises(ValueError, match="AUDIT_ORIGINS"):
        render.resolve_origin("http://localhost.evil.test", ["http://localhost"])


def test_a_port_in_the_allowlist_pins_it():
    assert render.resolve_origin("http://localhost:3000", ["http://localhost"])
    with pytest.raises(ValueError):
        render.resolve_origin("http://localhost:3000", ["http://localhost:5199"])


def test_a_non_http_scheme_is_refused():
    """`file://` would read the filesystem through the renderer, around
    AUDIT_ROOT entirely."""
    with pytest.raises(ValueError, match="not an http"):
        render.resolve_origin("file:///etc/passwd", ["http://localhost"])


def test_an_empty_allowlist_allows_nothing():
    with pytest.raises(ValueError):
        render.resolve_origin("http://localhost", [])


# ── the join ─────────────────────────────────────────────────────────────────


def _style(**overrides) -> dict:
    base = dict(
        tag="button", box=[44, 44, 0, 0], fg="rgb(0, 0, 0)",
        bg="rgb(255, 255, 255)", font_px=16.0, weight=400, text="Go",
        decoration="none", border=None, outline=None,
    )
    return {**base, **overrides}


def _ax(backend: int, role: str, name: str, ignored: bool = False) -> dict:
    return {
        "backendDOMNodeId": backend, "ignored": ignored,
        "role": {"value": role}, "name": {"value": name},
    }


def test_the_accessibility_tree_is_the_spine():
    """Role and name come from the browser's computation, not from attributes
    — an accessible name can come from a <label>, an aria-labelledby, an
    image's alt or contained text, and a tool that recomputes it by hand
    quietly disagrees with what a screen reader says."""
    joined = render.join(
        {"0": _style()}, [_ax(7, "button", "Submit")], {7: "0"}
    )
    assert len(joined) == 1
    assert joined[0].role == "button"
    assert joined[0].name == "Submit"


def test_elements_hidden_from_assistive_technology_are_left_out():
    """Not a shortcut: an element the browser ignores carries no duty about
    its accessible name, and auditing it produces findings about controls
    nobody can reach."""
    joined = render.join(
        {"0": _style()}, [_ax(7, "generic", "", ignored=True)], {7: "0"}
    )
    assert joined == []


def test_contrast_is_computed_during_the_join_not_during_formatting():
    """By the time a colour is a hex string its alpha has been composited
    away, so re-parsing it would give a different, flattering answer."""
    joined = render.join(
        {"0": _style(fg="rgba(0, 0, 0, 0.5)")}, [_ax(7, "button", "Go")], {7: "0"}
    )
    assert joined[0].contrast == render.contrast_ratio((127.5, 127.5, 127.5, 1.0), WHITE)


def test_an_element_with_no_text_gets_no_ratio():
    joined = render.join(
        {"0": _style(text="")}, [_ax(7, "img", "")], {7: "0"}
    )
    assert joined[0].contrast is None


# ── capture, with the browser stubbed ────────────────────────────────────────


def test_a_rendered_secret_is_redacted_out_of_the_inventory():
    """`capture()` runs `redact()` over every document it returns, for the
    reason `collect()` does: it is the one door rendered content enters by,
    and a page can render a credential into its own markup.
    """
    text = render.inventory(
        [element(text='apiKey: "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx"')],
        route="/", captured_at="t",
    )
    cleaned, count = render.redact(text)
    assert count == 1
    assert "sk-ant-api03" not in cleaned
    assert "[redacted secret]" in cleaned


def test_redaction_keeps_the_line_count(monkeypatch):
    """An element's index is its line, so a redactor that reflowed the
    document would invalidate every citation in the run."""
    text = render.inventory(
        [element(index=i, text='apiKey: "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx"')
         for i in range(4)],
        route="/", captured_at="t",
    )
    cleaned, count = render.redact(text)
    assert count == 4
    assert len(cleaned.splitlines()) == len(text.splitlines())


def test_a_semi_transparent_backdrop_is_flattened_before_it_is_measured():
    """The ancestor walk stops at the first background with ANY alpha, which
    can still be partly transparent. Measuring against it would compute a
    ratio against a colour nobody can see — wrong in exactly the cases where
    it is least obvious."""
    joined = render.join(
        {"0": _style(fg="rgb(0, 0, 0)", bg="rgba(0, 0, 0, 0.5)")},
        [_ax(7, "paragraph", "")], {7: "0"},
    )
    # Half-opaque black over the page's white is mid grey, not black. The
    # hex is rounded for display; the ratio is computed from the unrounded
    # 127.5, because rounding before measuring is a small lie in the one
    # number the verdict rests on.
    assert joined[0].bg == "#808080"
    assert joined[0].contrast == render.contrast_ratio(BLACK, (127.5, 127.5, 127.5, 1.0))
