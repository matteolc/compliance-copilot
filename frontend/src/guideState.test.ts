import { describe, expect, it } from "vitest";
import { describeIngest, guideFrom } from "./guideState";
import type { RunSummary } from "./api";

const run = (over: Partial<RunSummary>): RunSummary =>
  ({ id: 1, workflow: "ingest_wcag", status: "succeeded", started_at: "", ...over }) as RunSummary;

describe("what the reader should do next", () => {
  it("starts by telling you to read the standard", () => {
    const guide = guideFrom([]);
    expect(guide.current).toBe("read");
    expect(guide.steps[0].summary).toMatch(/where everything else comes from/);
  });

  it("does not let an optional step block the one that matters", () => {
    // Narrowing is skippable: a reader who never does it gets every
    // requirement checked, which is safe rather than wrong.
    const guide = guideFrom([run({ id: 1, result: { obligations: 125 } })]);
    expect(guide.current).toBe("check");
  });

  it("sends you back to the open interview while it waits on you", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({ id: 2, workflow: "assess_applicability", status: "awaiting_input" }),
    ]);
    expect(guide.current).toBe("narrow");
  });

  it("has nothing to tell you once all three are done", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({ id: 2, workflow: "assess_applicability",
            result: { applies: 106, candidates: 125, questions_asked: 12 } }),
      run({ id: 3, workflow: "audit_repo", result: { findings: 8, violated: 1 } }),
    ]);
    expect(guide.current).toBeNull();
  });

  it("says what each finished step actually produced, in plain words", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({ id: 2, workflow: "assess_applicability",
            result: { applies: 106, candidates: 125, questions_asked: 12 } }),
      run({ id: 3, workflow: "audit_repo",
            result: { findings: 8, violated: 1, needs_human: 4 } }),
    ]);
    expect(guide.steps[0].summary).toBe("125 requirements read out of WCAG 2.2.");
    expect(guide.steps[1].summary).toBe(
      "106 of 125 apply to your product — 12 questions answered.",
    );
    expect(guide.steps[2].summary).toBe(
      "8 requirements checked · 1 problem found · 4 need a person.",
    );
  });

  it("says a clean check found nothing rather than saying nothing", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({ id: 3, workflow: "audit_repo", result: { findings: 8 } }),
    ]);
    expect(guide.steps[2].summary).toMatch(/nothing broken/);
  });

  it("distinguishes a run that was interrupted from one that failed", () => {
    // `interrupted` means the process went away, not that the workflow
    // raised. Telling someone their audit "failed" when the server was
    // restarted sends them looking for a bug in their code.
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({ id: 3, workflow: "audit_repo", status: "interrupted" }),
    ]);
    expect(guide.steps[2].summary).toMatch(/Stopped before it finished/);
    expect(guide.steps[2].state).toBe("failed");
  });

  it("reads the newest run of each kind, whatever order they arrive in", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 10 } }),
      run({ id: 9, result: { obligations: 125 } }),
    ]);
    expect(guide.steps[0].summary).toBe("125 requirements read out of WCAG 2.2.");
  });
});

describe("a run that is already going", () => {
  it("is not also the thing to do next", () => {
    // The summary says "Reading…". A step cannot be both under way and the
    // next thing to start, and a badge saying so on a running step is the
    // app telling you to do what it is already doing.
    const guide = guideFrom([
      { id: 1, workflow: "ingest_wcag", status: "running", started_at: "" } as never,
    ]);
    expect(guide.steps[0].state).toBe("running");
    expect(guide.steps[0].summary).toBe("Reading…");
    expect(guide.current).toBe("read");
  });
});

describe("describing a reading of the standard", () => {
  it("leads with what it got, not with its id", () => {
    // "run 19 · 125 requirements" names a row in our database. The number is
    // the least informative thing about it to somebody choosing.
    const label = describeIngest({
      id: 19,
      workflow: "ingest_wcag",
      status: "succeeded",
      started_at: "2026-11-30T10:00:00Z",
      result: { obligations: 125 },
    } as never);
    expect(label).toMatch(/^125 requirements · read /);
    expect(label).not.toMatch(/run|19/);
  });

  it("says so when it has no count to report", () => {
    expect(
      describeIngest({
        id: 3,
        workflow: "ingest_wcag",
        status: "running",
        started_at: "",
      } as never),
    ).toBe("unfinished");
  });

  it("survives a timestamp it cannot read", () => {
    expect(
      describeIngest({
        id: 3,
        workflow: "ingest_wcag",
        status: "succeeded",
        started_at: "not a date",
        result: { obligations: 7 },
      } as never),
    ).toBe("7 requirements");
  });
});

describe("a check where nothing applied", () => {
  it("does not call that nothing broken", () => {
    // True and misleading: nothing was broken because nothing was tested.
    // A reader seeing "nothing broken" concludes they are compliant, which
    // is the one misreading 01's non-goals say the product must never
    // invite.
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({
        id: 3,
        workflow: "audit_repo",
        result: { findings: 3, violated: 0, needs_human: 0, not_applicable: 3 },
      }),
    ]);
    expect(guide.steps[2].summary).toBe(
      "3 requirements checked · none of them govern this code.",
    );
  });

  it("still says nothing broken when something was actually tested", () => {
    const guide = guideFrom([
      run({ id: 1, result: { obligations: 125 } }),
      run({
        id: 3,
        workflow: "audit_repo",
        result: { findings: 3, violated: 0, needs_human: 0, not_applicable: 1 },
      }),
    ]);
    expect(guide.steps[2].summary).toBe("3 requirements checked · nothing broken.");
  });
});
