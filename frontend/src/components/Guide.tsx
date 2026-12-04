import { useState } from "react";
import { startIngest, type RunSummary } from "../api";
import { guideFrom, type GuideStep } from "../guideState";
import type { View } from "../urlState";
import { AuditForm } from "../App";
import { Assess } from "./Assess";

/**
 * What to do, in order, and where the answer will appear.
 *
 * The dense view puts three peer disclosures and a run picker on one screen
 * and assumes you know which to touch first. That is the right screen once
 * you know the product and the wrong one the first time: a reader could not
 * tell what needed doing, where results would show up, or what was happening.
 *
 * So this is the same three actions, numbered, each saying what it produced
 * in plain words. It is not a wizard that locks you in — every step stays
 * reachable, because the second thing you want after understanding the order
 * is to ignore it.
 *
 * The one piece of sequencing that is real: reading the standard has to come
 * first, because the other two have nothing to work on without it. Narrowing
 * is optional and never blocks checking — skip it and every requirement gets
 * checked, which is the safe default rather than an error.
 */
export function Guide({
  runs,
  view,
  onView,
  onStarted,
  onError,
  busy,
}: {
  runs: RunSummary[];
  view: View;
  onView: (patch: Partial<View>) => void;
  onStarted: (runId: number, workflow: string) => void;
  onError: (message: string | null) => void;
  busy: boolean;
}) {
  const { steps, current } = guideFrom(runs);
  const [open, setOpen] = useState<GuideStep["key"] | null>(null);
  // The step whose controls are showing: whatever you last clicked, or the
  // one you ought to do next.
  const showing = open ?? current;

  return (
    <section className="guide">
      {steps.map((step, index) => (
        <Step
          key={step.key}
          step={step}
          index={index + 1}
          // Not while it is already going: the summary says "Reading…", and
          // a step cannot be both under way and the thing to do next.
          next={step.key === current && step.state !== "running"}
          showing={step.key === showing}
          onShow={() => setOpen(step.key === showing ? null : step.key)}
        >
          {step.key === "read" && (
            <ReadStandard onStarted={onStarted} onError={onError} busy={busy} />
          )}
          {step.key === "narrow" && (
            <Assess runs={runs} view={view} onView={onView} onError={onError} bare />
          )}
          {step.key === "check" && (
            <AuditForm
              runs={runs}
              onStarted={onStarted}
              onError={(message) => onError(message)}
              disabled={busy}
              open
              onOpen={() => {}}
              bare
            />
          )}
        </Step>
      ))}
    </section>
  );
}

const TITLE: Record<GuideStep["key"], { title: string; what: string }> = {
  read: {
    title: "Read the standard",
    what: "We fetch WCAG 2.2 and pull out every requirement it puts on you.",
  },
  narrow: {
    title: "Narrow it to your product",
    what:
      "A few questions about what you have built — video, logins, timeouts — " +
      "rules out requirements you cannot breach.",
  },
  check: {
    title: "Check your code",
    what:
      "We search a repository, or a running page, for evidence about each " +
      "requirement and say what we found. The requirements are the ones " +
      "step 1 read out of WCAG — a check always records which reading it " +
      "used, because two readings of the same standard do not agree and a " +
      "result that cannot name its source is not reviewable.",
  },
};

function Step({
  step,
  index,
  next,
  showing,
  onShow,
  children,
}: {
  step: GuideStep;
  index: number;
  next: boolean;
  showing: boolean;
  onShow: () => void;
  children: React.ReactNode;
}) {
  const { title, what } = TITLE[step.key];
  return (
    <article className={`guide__step guide__step--${step.state}`}>
      <button className="guide__head" onClick={onShow} aria-expanded={showing}>
        <span className={`guide__num guide__num--${step.state}`}>
          {step.state === "done" ? "✓" : index}
        </span>
        <span className="guide__title">
          {title}
          {step.key === "narrow" && <span className="guide__optional">optional</span>}
          {next && <span className="guide__next">do this next</span>}
        </span>
        <span className="guide__summary">{step.summary}</span>
      </button>
      {showing && (
        <div className="guide__body">
          <p className="guide__what">{what}</p>
          {children}
        </div>
      )}
    </article>
  );
}

/** The ingest control, said in words rather than in the schema's. */
function ReadStandard({
  onStarted,
  onError,
  busy,
}: {
  onStarted: (runId: number, workflow: string) => void;
  onError: (message: string | null) => void;
  busy: boolean;
}) {
  const [limit, setLimit] = useState("5");
  const [working, setWorking] = useState(false);

  async function go() {
    setWorking(true);
    onError(null);
    try {
      const parsed = limit.trim() === "" ? null : Number(limit);
      const { run_id } = await startIngest(
        Number.isFinite(parsed) ? parsed : null,
      );
      onStarted(run_id, "ingest_wcag");
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setWorking(false);
    }
  }

  return (
    <div className="guide__controls">
      <label className="decide__field">
        <span>
          How many sections to read{" "}
          <span className="muted">
            WCAG 2.2 has 86. Leave it blank for all of them; 5 is enough to see
            how it works and costs a few cents.
          </span>
        </span>
        <input
          className="limit"
          value={limit}
          placeholder="all"
          onChange={(event) => setLimit(event.target.value)}
        />
      </label>
      <button onClick={go} disabled={working || busy}>
        {working ? "Starting…" : "Read the standard"}
      </button>
    </div>
  );
}
