import type { RunEvent, Step } from "./api";

/**
 * Fold a run's event stream into a list of steps.
 *
 * Extracted from the component because it is the only non-trivial logic in the
 * frontend and it has real invariants: events arrive out of order, the same
 * step arrives twice (once in replay, once live), and `step.started` carries
 * no status. Keeping it pure makes all of that testable without React.
 */
export function upsert(steps: Step[], event: RunEvent): Step[] {
  const id = event.step_id ?? event.id;
  if (id === undefined) return steps;

  const incoming = { ...event, id } as Step;
  const index = steps.findIndex((step) => step.id === id);

  // step.started carries no status, so default it without letting an
  // undefined value from the event clobber the default.
  if (index === -1) {
    return [...steps, { ...incoming, status: incoming.status ?? "running" }];
  }

  const next = [...steps];
  next[index] = { ...next[index], ...incoming };
  return next;
}

/** Total cached-prompt tokens across a run. Zero across a fan-out is a bug. */
/**
 * What the steps on screen cost, summed.
 *
 * Needed because a run cost arrives two different ways. Live, `step.finished`
 * carries a running `run_cost_usd`. Replayed — which is what you get when you
 * open a run that finished days ago — the steps arrive as `step.replay` and
 * carry no running total at all, so a trace of a past run showed $0.0000.
 *
 * The run-level figure, when an event supplies one, is authoritative and
 * should win: this is the floor, not the answer.
 */
export function stepCost(steps: Step[]): number {
  return steps.reduce((total, step) => total + (step.cost_usd ?? 0), 0);
}

export function cachedTokens(steps: Step[]): number {
  return steps.reduce(
    (total, step) => total + (step.usage?.cache_read_input_tokens ?? 0),
    0,
  );
}
