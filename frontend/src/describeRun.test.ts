import { describe, expect, it } from "vitest";
import { describeRun } from "./App";
import type { RunSummary } from "./api";

/**
 * The run picker shows two workflows that have nothing in common but a trace.
 * Labelling them alike is how an audit run came to read "– obligations",
 * which looks like a run that found nothing rather than the wrong question.
 */

const run = (overrides: Partial<RunSummary>): RunSummary => ({
  id: 1,
  workflow: "ingest_wcag",
  status: "succeeded",
  started_at: "",
  ...overrides,
});

describe("describeRun", () => {
  it("counts an ingest run in obligations", () => {
    expect(describeRun(run({ result: { obligations: 125 } }))).toBe("125 obligations");
  });

  it("marks an ingest run that has not recorded a result yet", () => {
    expect(describeRun(run({ status: "running" }))).toBe("– obligations");
  });

  it("counts an audit run in findings, and names the repository", () => {
    const item = run({
      workflow: "audit_repo",
      result: { repo: "/srv/code/web-portal", findings: 8, violated: 2 },
    });
    expect(describeRun(item)).toBe("audit web-portal · 8 findings, 2 violated");
  });

  it("leaves the violation count off when there are none", () => {
    const item = run({
      workflow: "audit_repo",
      result: { repo: "/srv/code/frontend", findings: 8, violated: 0 },
    });
    expect(describeRun(item)).toBe("audit frontend · 8 findings");
  });

  it("falls back to the requested path while the run is still going", () => {
    // `result` only exists once the run finishes, but the picker has to
    // label the row the moment the audit starts.
    const item = run({
      workflow: "audit_repo",
      status: "running",
      input: { repo: "/srv/code/frontend" },
    });
    expect(describeRun(item)).toBe("audit frontend");
  });

  it("says something sensible when it knows neither", () => {
    expect(describeRun(run({ workflow: "audit_repo" }))).toBe("audit repo");
  });
});

describe("a workflow the label did not know about", () => {
  it("describes an applicability interview by what it concluded", () => {
    expect(
      describeRun({
        id: 159,
        workflow: "assess_applicability",
        status: "succeeded",
        started_at: "",
        result: { applies: 104, candidates: 125, questions_asked: 9 },
      } as never),
    ).toBe("applies to 104 of 125 · 9 question(s)");
  });

  it("never prints a list where it expected a count", () => {
    // `result.obligations` is a count for an ingest and a LIST of ids for an
    // interview. The fallback printed the list: "1354,1355,1356,… obligations".
    expect(
      describeRun({
        id: 158,
        workflow: "assess_applicability",
        status: "succeeded",
        started_at: "",
        result: { obligations: [1354, 1355, 1356] },
      } as never),
    ).toBe("applicability interview");
  });
});
