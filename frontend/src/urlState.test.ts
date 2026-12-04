import { describe, expect, it } from "vitest";
import { DEFAULT_VIEW, readView, writeView, type View } from "./urlState";

/**
 * The URL is a contract with two readers: a person sharing a link, and this
 * app's own DOM tier, which can only audit a state some URL names. Both
 * break the same way — a link that renders a different page than the one it
 * was copied from — so the round trip is the thing worth asserting.
 *
 * Kept pure on purpose. The hook around these functions is four lines of
 * React; the vocabulary is where the mistakes live.
 */

const view = (overrides: Partial<View>): View => ({ ...DEFAULT_VIEW, ...overrides });

describe("writeView", () => {
  it("writes nothing for the default view", () => {
    expect(writeView(DEFAULT_VIEW)).toBe("");
  });

  it("leaves a default out rather than spelling it", () => {
    expect(writeView(view({ run: 19 }))).toBe("?run=19");
  });

  it("distinguishes 'every run stacked' from 'nobody has chosen'", () => {
    expect(writeView(view({ run: null }))).toBe("?run=all");
    expect(writeView(view({ run: undefined }))).toBe("");
  });

  it("gives one state exactly one address, whatever order it was built in", () => {
    const one = writeView(view({ level: "AA", run: 19, decidable: true }));
    const other = writeView(view({ decidable: true, run: 19, level: "AA" }));
    expect(one).toBe(other);
    expect(one).toBe("?run=19&level=AA&decidable=1");
  });
});

describe("readView", () => {
  it("round-trips every parameter", () => {
    const original = view({
      run: 19,
      level: "AAA",
      decidable: true,
      decidableWith: "dom",
      blockedBy: "judgement_required",
      verdict: "violated",
      compare: 54,
      audit: true,
      decide: 731,
    });
    expect(readView(writeView(original))).toEqual(original);
  });

  it("reads an empty query as the default view", () => {
    expect(readView("")).toEqual(DEFAULT_VIEW);
    expect(readView("?")).toEqual(DEFAULT_VIEW);
  });

  it("drops a value its select has no option for", () => {
    // Otherwise the control renders blank and the list filters to nothing:
    // an empty page under a dropdown that looks unset.
    expect(readView("?level=XYZ").level).toBe("");
    expect(readView("?decidable_with=telepathy").decidableWith).toBe("");
    expect(readView("?verdict=probably").verdict).toBe("");
  });

  it("passes a blocker reason through unchecked", () => {
    // The vocabulary is extraction output and grows with the corpus, so
    // there is nothing static to validate against. An unknown one filters
    // to zero rows, which is a truthful answer.
    expect(readView("?blocked_by=invented_yesterday").blockedBy).toBe(
      "invented_yesterday",
    );
  });

  it("ignores a run that is not a positive integer", () => {
    expect(readView("?run=abc").run).toBeUndefined();
    expect(readView("?run=-3").run).toBeUndefined();
    expect(readView("?run=1.5").run).toBeUndefined();
  });

  it("ignores parameters it does not know", () => {
    expect(readView("?utm_source=slack&run=19")).toEqual(view({ run: 19 }));
  });

  it("normalises a junk URL to the state it will actually render", () => {
    // The hook writes writeView(readView(search)) back on first paint, so
    // this is what the address bar ends up saying. A capture is keyed by
    // route string; an address that outlives its meaning would key evidence
    // to a page nobody can get back to.
    expect(writeView(readView("?level=XYZ&run=19&decidable=yes"))).toBe("?run=19");
  });
});

describe("guided or dense", () => {
  it("says nothing when the link did not choose", () => {
    expect(readView("").expert).toBeNull();
    expect(writeView({ ...DEFAULT_VIEW })).toBe("");
  });

  it("carries an explicit choice either way", () => {
    expect(readView("?view=expert").expert).toBe(true);
    expect(readView("?view=guided").expert).toBe(false);
    expect(writeView({ ...DEFAULT_VIEW, expert: true })).toBe("?view=expert");
    expect(writeView({ ...DEFAULT_VIEW, expert: false })).toBe("?view=guided");
  });

  it("ignores a value it has no view for", () => {
    expect(readView("?view=wizard").expert).toBeNull();
  });
});
