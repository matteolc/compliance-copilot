/**
 * Which step of the guided flow you are on, worked out from what has run.
 *
 * Pure, so it is testable without a browser — and because "what should I do
 * next?" is the question the whole guided view exists to answer, getting it
 * wrong is the one failure that makes the guide worse than no guide.
 */

import type { RunSummary } from "./api";

export type StepState = "todo" | "running" | "done" | "failed";

export type GuideStep = {
  key: "read" | "narrow" | "check";
  state: StepState;
  /** The run that most recently spoke for this step, if any. */
  run: RunSummary | null;
  /** One line of plain English about where this step stands. */
  summary: string;
};

export type Guide = {
  steps: GuideStep[];
  /** The step a reader should act on, or null when everything is done. */
  current: GuideStep["key"] | null;
};

const WORKFLOW = {
  read: "ingest_wcag",
  narrow: "assess_applicability",
  check: "audit_repo",
} as const;

function latest(runs: RunSummary[], workflow: string): RunSummary | null {
  // `runs` arrives newest first from the API; do not assume it and sort.
  const mine = runs
    .filter((run) => run.workflow === workflow)
    .sort((a, b) => b.id - a.id);
  return mine[0] ?? null;
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

function describe(key: GuideStep["key"], run: RunSummary | null): string {
  if (run === null) {
    return {
      read: "Not done yet — this is where everything else comes from.",
      narrow: "Optional. Skip it and we check every requirement.",
      check: "Nothing checked yet.",
    }[key];
  }
  if (run.status === "running") {
    return { read: "Reading…", narrow: "Waiting on your answer…", check: "Checking…" }[key];
  }
  if (run.status === "failed" || run.status === "interrupted") {
    return run.status === "interrupted"
      ? "Stopped before it finished — nothing is working on it. Run it again."
      : `Failed: ${run.error ?? "no reason recorded"}`;
  }

  const result = run.result ?? {};
  if (key === "read") {
    const n = typeof result.obligations === "number" ? result.obligations : null;
    return n === null ? "Done." : `${plural(n, "requirement")} read out of WCAG 2.2.`;
  }
  if (key === "narrow") {
    if (typeof result.applies !== "number") return "Answer the questions to narrow it.";
    return (
      `${result.applies} of ${result.candidates} apply to your product` +
      ` — ${plural(result.questions_asked ?? 0, "question")} answered.`
    );
  }
  const checked = typeof result.findings === "number" ? result.findings : 0;
  const problems = typeof result.violated === "number" ? result.violated : 0;
  const unsure = typeof result.needs_human === "number" ? result.needs_human : 0;
  const moot = typeof result.not_applicable === "number" ? result.not_applicable : 0;

  const parts = [`${plural(checked, "requirement")} checked`];
  if (problems) parts.push(`${plural(problems, "problem")} found`);
  if (unsure) parts.push(`${unsure} need a person`);

  // "Nothing broken" when every requirement turned out not to govern this
  // code is true and misleading: nothing was broken because nothing was
  // tested. A reader seeing it concludes they are compliant, which is the
  // one misreading this product cannot afford — the non-goals in 01 say it
  // must never imply broader coverage than it has.
  if (checked && moot === checked) {
    parts.push("none of them govern this code");
  } else if (!problems && !unsure && checked) {
    parts.push("nothing broken");
  }
  return parts.join(" · ") + ".";
}

function stateOf(run: RunSummary | null): StepState {
  if (run === null) return "todo";
  if (run.status === "running" || run.status === "awaiting_input") return "running";
  if (run.status === "succeeded") return "done";
  return "failed";
}

export function guideFrom(runs: RunSummary[]): Guide {
  const steps = (["read", "narrow", "check"] as const).map((key) => {
    const run = latest(runs, WORKFLOW[key]);
    return { key, run, state: stateOf(run), summary: describe(key, run) };
  });

  const byKey = Object.fromEntries(steps.map((s) => [s.key, s])) as Record<
    GuideStep["key"],
    GuideStep
  >;

  // Reading has to happen first: there is nothing to narrow or check without
  // it. Narrowing is optional, so it never blocks checking — a reader who
  // skips it gets every requirement checked, which is the safe default and
  // not an error.
  let current: GuideStep["key"] | null = null;
  if (byKey.read.state !== "done") current = "read";
  else if (byKey.narrow.state === "running") current = "narrow";
  else if (byKey.check.state !== "done") current = "check";

  return { steps, current };
}


/** When something happened, said the way a person would say it. */
export function when(iso: string): string {
  if (!iso) return "";
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const today = new Date();
  const sameDay =
    at.getFullYear() === today.getFullYear() &&
    at.getMonth() === today.getMonth() &&
    at.getDate() === today.getDate();
  const time = at.toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
  });
  if (sameDay) return time;
  // Date AND time, because several readings of the same standard on the same
  // day is the normal case while you are working on one — and "125
  // requirements · read Nov 26" three times over is a choice nobody can make.
  const day = at.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return `${day}, ${time}`;
}

/**
 * One reading of the standard, described by what it produced and when.
 *
 * "run 19 · 125 requirements" names a row in our database. A reader has no
 * idea what a run is, and the number is the least informative thing about
 * it — so lead with what it got and when it got it, which is what somebody
 * choosing between two readings actually needs.
 */
export function describeIngest(item: RunSummary): string {
  const count =
    typeof item.result?.obligations === "number" ? item.result.obligations : null;
  const at = when(item.started_at);
  const what = count === null ? "unfinished" : `${count} requirements`;
  return at ? `${what} · read ${at}` : what;
}
