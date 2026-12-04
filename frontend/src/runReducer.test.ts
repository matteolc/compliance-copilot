import { describe, expect, it } from "vitest";
import type { RunEvent, Step } from "./api";
import { cachedTokens, stepCost, upsert } from "./runReducer";

const started = (id: number, name: string): RunEvent => ({
  type: "step.started",
  run_id: 1,
  step_id: id,
  seq: id,
  name,
  kind: "llm",
  effort: "low",
});

const finished = (id: number, extra: Partial<Step> = {}): RunEvent => ({
  type: "step.finished",
  run_id: 1,
  step_id: id,
  status: "ok",
  cost_usd: 0.001,
  ...extra,
});

const fold = (events: RunEvent[]): Step[] => events.reduce(upsert, [] as Step[]);

describe("upsert", () => {
  it("defaults a started step to running", () => {
    const [step] = fold([started(1, "extract 1.1.1")]);
    expect(step.status).toBe("running");
    expect(step.name).toBe("extract 1.1.1");
  });

  it("merges finished onto started without losing earlier fields", () => {
    const [step] = fold([started(1, "extract 1.1.1"), finished(1)]);
    expect(step.status).toBe("ok");
    expect(step.name).toBe("extract 1.1.1"); // step.finished carries no name
    expect(step.effort).toBe("low");
    expect(step.cost_usd).toBe(0.001);
  });

  it("is idempotent — replay then live must not duplicate", () => {
    // Every event may arrive twice: once in the replay, once live.
    const replay: RunEvent = {
      type: "step.replay",
      run_id: 1,
      id: 1,
      seq: 1,
      name: "extract 1.1.1",
      kind: "llm",
      status: "ok",
    };
    const steps = fold([replay, replay, finished(1)]);
    expect(steps).toHaveLength(1);
    expect(steps[0].status).toBe("ok");
  });

  it("keys replay events off `id` and live events off `step_id`", () => {
    const steps = fold([
      { type: "step.replay", run_id: 1, id: 7, name: "a", kind: "llm", status: "ok" },
      finished(7, { status: "error" }),
    ]);
    expect(steps).toHaveLength(1);
    expect(steps[0].status).toBe("error");
  });

  it("tolerates a finished arriving before its started", () => {
    const steps = fold([finished(1), started(1, "extract 1.1.1")]);
    expect(steps).toHaveLength(1);
    // The later event wins on conflict; both were merged.
    expect(steps[0].name).toBe("extract 1.1.1");
    expect(steps[0].cost_usd).toBe(0.001);
  });

  it("ignores events with no step id", () => {
    const before: Step[] = [{ id: 1, seq: 1, name: "a", kind: "llm", status: "ok" }];
    const after = upsert(before, { type: "run.progress", run_id: 1, message: "hi" });
    expect(after).toBe(before);
  });

  it("preserves arrival order across many steps", () => {
    const steps = fold([started(1, "a"), started(2, "b"), started(3, "c"), finished(2)]);
    expect(steps.map((s) => s.id)).toEqual([1, 2, 3]);
    expect(steps[1].status).toBe("ok");
  });

  it("does not mutate the previous array", () => {
    const before: Step[] = [{ id: 1, seq: 1, name: "a", kind: "llm", status: "running" }];
    const after = upsert(before, finished(1));
    expect(before[0].status).toBe("running");
    expect(after[0].status).toBe("ok");
    expect(after).not.toBe(before);
  });
});

describe("cachedTokens", () => {
  const usage = (cached: number) => ({
    input_tokens: 10,
    output_tokens: 5,
    cache_read_input_tokens: cached,
    cache_creation_input_tokens: 0,
  });

  it("sums cache reads across steps", () => {
    const steps = fold([
      started(1, "a"),
      finished(1, { usage: usage(100) }),
      started(2, "b"),
      finished(2, { usage: usage(250) }),
    ]);
    expect(cachedTokens(steps)).toBe(350);
  });

  it("treats steps with no usage as zero", () => {
    expect(cachedTokens(fold([started(1, "a")]))).toBe(0);
  });
});

describe("stepCost", () => {
  it("sums what the steps on screen cost", () => {
    const steps = fold([
      started(1, "a"),
      finished(1, { cost_usd: 0.0125 }),
      started(2, "b"),
      finished(2, { cost_usd: 0.002 }),
    ]);
    expect(stepCost(steps)).toBeCloseTo(0.0145, 6);
  });

  it("is zero rather than NaN when no step reports a cost", () => {
    // Deterministic steps carry no cost, and a trace is mostly those until
    // the model calls land. A NaN here renders as "$NaN".
    expect(stepCost(fold([started(1, "a")]))).toBe(0);
    expect(stepCost([])).toBe(0);
  });

  it("is what a replayed run has instead of a running total", () => {
    // `step.replay` carries no run_cost_usd — only `step.finished` does — so
    // opening a run that finished days ago reported $0.0000 until this
    // existed. The run-level figure still wins when an event supplies one.
    const replayed = fold([
      started(1, "extract"),
      finished(1, { cost_usd: 1.5 }),
      started(2, "critique"),
      finished(2, { cost_usd: 1.74 }),
    ]);
    expect(stepCost(replayed)).toBeCloseTo(3.24, 6);
  });
});
