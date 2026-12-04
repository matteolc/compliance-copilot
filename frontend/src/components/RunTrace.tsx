import { useEffect, useRef, useState } from "react";
import { subscribeToRun, type RunEvent, type Step } from "../api";
import { cachedTokens, stepCost, upsert } from "../runReducer";

/**
 * The glass box.
 *
 * Most RAG apps hide retrieval and model calls behind a chat bubble. Showing
 * the trace is both the most engaging screen in the app and the only practical
 * way to debug an agent — you can see which step was slow, which effort level
 * ran, and whether the prompt cache is actually hitting.
 *
 * It shows any run, not only one started in this tab. `/events` replays every
 * persisted step before it streams, and synthesises the terminal event for a
 * run that already ended, so a finished run needs no separate code path —
 * only the discipline of not assuming "running" before the first event says
 * so, and of taking the cost from the run rather than from a running total
 * that a replay never sends.
 */
/** The status words, said to a reader rather than to a developer. */
const STATUS: Record<string, string> = {
  idle: "nothing running",
  loading: "catching up",
  running: "working",
  succeeded: "done",
  failed: "failed",
  interrupted: "stopped",
  awaiting_input: "waiting for you",
  finished: "done",
};

export function RunTrace({ runId }: { runId: number | null }) {
  const [steps, setSteps] = useState<Step[]>([]);
  const [status, setStatus] = useState<string>("idle");
  const [progress, setProgress] = useState<string>("");
  // null until an event reports the run's own cost. The step sum stands in
  // meanwhile, which is the only figure a replayed run ever supplies.
  const [runCost, setRunCost] = useState<number | null>(null);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (runId === null) return;
    setSteps([]);
    // Not "running": this may be a run that finished last week, and claiming
    // it is in progress until the stream says otherwise is a visible lie.
    setStatus("loading");
    setProgress("");
    setRunCost(null);

    return subscribeToRun(runId, (event: RunEvent) => {
      switch (event.type) {
        case "step.replay":
        case "step.started":
          setSteps((prev) => upsert(prev, event));
          break;
        case "step.finished":
          setSteps((prev) => upsert(prev, event));
          if (event.run_cost_usd !== undefined) setRunCost(event.run_cost_usd);
          break;
        case "replay.done":
          // Every persisted step is in. A run still going will now stream.
          setStatus((current) => (current === "loading" ? "running" : current));
          break;
        case "run.progress":
          setProgress(event.message ?? "");
          break;
        case "run.finished":
          setStatus(event.status ?? "finished");
          setProgress(event.error ?? "");
          if (event.cost_usd != null) setRunCost(event.cost_usd);
          break;
      }
    });
  }, [runId]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [steps.length]);

  const cacheReads = cachedTokens(steps);
  const cost = runCost ?? stepCost(steps);

  if (runId === null) {
    return (
      <section className="panel">
        <h2>What's happening</h2>
        <p className="empty">
          Nothing running. Start one of the steps above and every call it
          makes shows up here, live — what it asked, how long it took and
          what it cost.
        </p>
      </section>
    );
  }

  return (
    <section className="panel">
      <h2>
        What's happening{" "}
        <span
          className="muted"
          title="A run is one time the tool did something — reading the standard, an interview, a check. Each one keeps its own trace, which is this."
        >
          run #{runId}
        </span>
        {/* "loading" is replay, not work: this may be a run that finished
            last week. Saying so beats a spinner that implies otherwise. */}
        <span className={`pill pill--${status}`}>{STATUS[status] ?? status}</span>
      </h2>

      <div className="meters">
        <Meter label="steps" value={String(steps.length)} />
        <Meter label="cost" value={`$${cost.toFixed(4)}`} />
        <Meter label="cached tokens" value={cacheReads.toLocaleString()} />
      </div>
      {progress && <p className="progress">{progress}</p>}

      <div className="trace" ref={scroller}>
        {steps.map((step) => (
          <StepRow key={step.id} step={step} />
        ))}
      </div>
    </section>
  );
}

function StepRow({ step }: { step: Step }) {
  const cached = step.usage?.cache_read_input_tokens ?? 0;
  return (
    <div className={`step step--${step.status}`}>
      <span className="step__seq">{step.seq}</span>
      <span className={`tag tag--${step.kind}`}>{step.kind}</span>
      <span className="step__name">{step.name}</span>
      {/* Grouped so they wrap as one block. Loose in the row, each metric
          broke to its own line in the narrow column and the cost ended up
          under the NEXT step, reading as that step's. */}
      <span className="step__metrics">
        {step.effort && <span className="tag tag--effort">effort: {step.effort}</span>}
        {cached > 0 && (
          <span className="tag tag--cache">cache {cached.toLocaleString()}</span>
        )}
        {step.usage && (
          <span className="muted mono">
            {step.usage.input_tokens}in / {step.usage.output_tokens}out
          </span>
        )}
        {step.cost_usd ? <span className="mono">${step.cost_usd.toFixed(5)}</span> : null}
      </span>
      {step.error && <span className="step__error">{step.error}</span>}
    </div>
  );
}

function Meter({ label, value }: { label: string; value: string }) {
  return (
    <div className="meter">
      <div className="meter__value">{value}</div>
      <div className="meter__label">{label}</div>
    </div>
  );
}

