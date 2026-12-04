import { useEffect, useMemo, useState } from "react";
import {
  getDiff,
  type DiffMove,
  type DiffRow,
  type DiffSide,
  type RunDiff,
  type RunSummary,
} from "../api";
import type { View } from "../urlState";
import { when } from "../guideState";
import { Ruling } from "./Ruling";

/**
 * Two audit runs, side by side.
 *
 * The product promises that a re-run tells you what regressed rather than
 * repeating the whole list. This is where that is read.
 *
 * What this component must not do is let the movement be read as news about
 * the codebase when it is news about the tool. A verdict moves for three
 * different reasons and the server says which one applies; the caveat is
 * rendered at the top, before the counts, because a reader who sees "1 better"
 * first has already drawn the wrong conclusion.
 */

const MOVE_LABEL: Record<DiffMove, string> = {
  worse: "worse",
  // Not "better". A verdict that became a referral is a decision the tool
  // stopped reaching, which it can do because the code improved OR because
  // it saw more and grew less sure — run 114's 2.4.2 was the second, and the
  // old ladder counted that hand-confirmed breach going quiet as a fix.
  unsettled: "no longer decided",
  settled: "now decided",
  better: "better",
  // Satisfied and not_applicable are equally settled. Moving between them is
  // a change in what the clause governs, not in the health of the code.
  sideways: "scope changed",
  added: "new here",
  dropped: "not re-audited",
  same: "unchanged",
};

const MOVE_ORDER: DiffMove[] = [
  "worse",
  "unsettled",
  "settled",
  "better",
  "sideways",
  "added",
  "dropped",
  "same",
];

export function RunComparison({
  run,
  runs,
  view,
  onView,
}: {
  run: number;
  runs: RunSummary[];
  view: View;
  onView: (patch: Partial<View>) => void;
}) {
  const audits = useMemo(
    () =>
      runs.filter(
        (item) =>
          item.workflow === "audit_repo" &&
          item.status === "succeeded" &&
          item.id !== run,
      ),
    [runs, run],
  );

  // The obvious comparison, offered by default: the most recent earlier audit
  // of the same repository against the same extraction. Anything else is a
  // choice the reader has to make deliberately, because the server will
  // either refuse it or attach a caveat to every row.
  const suggested = useMemo(() => {
    const current = runs.find((item) => item.id === run);
    const repo = current?.result?.repo ?? current?.input?.repo;
    const source = current?.input?.source_run;
    const older = audits.filter((item) => item.id < run);
    const matching = older.filter(
      (item) =>
        (item.result?.repo ?? item.input?.repo) === repo &&
        item.input?.source_run === source,
    );
    return (matching[0] ?? older[0])?.id ?? null;
  }, [audits, runs, run]);

  // Which run is being compared against lives in the URL, so a regression
  // is a link rather than a set of instructions for reproducing a page. The
  // suggestion is written in when the panel opens rather than being an
  // invisible default: a fallback that changes as runs accumulate would make
  // the same address mean different comparisons on different days.
  const before = view.compare;
  const [open, setOpen] = useState(() => view.compare !== null);

  function toggle(next: boolean) {
    setOpen(next);
    if (next && view.compare === null && suggested !== null) {
      onView({ compare: suggested });
    } else if (!next && view.compare !== null) {
      onView({ compare: null });
    }
  }

  const [diff, setDiff] = useState<RunDiff | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (before === null) {
      setDiff(null);
      setError(null);
      return;
    }
    let cancelled = false;
    getDiff(before, run)
      .then((body) => {
        if (cancelled) return;
        setDiff(body);
        setError(null);
      })
      .catch((err: Error) => {
        if (cancelled) return;
        setDiff(null);
        setError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [before, run]);

  return (
    <details
      className="audit"
      open={open || view.compare !== null}
      onToggle={(event) => toggle(event.currentTarget.open)}
    >
      <summary>Compare with an earlier check</summary>
      <div className="diff">
        <label className="check">
          against
          <select
            value={before === null ? "" : String(before)}
            onChange={(event) =>
              onView({
                compare: event.target.value ? Number(event.target.value) : null,
              })
            }
          >
            <option value="">pick a check</option>
            {/* What each one found and when, like the reading picker: an id
                is the least useful thing to choose a comparison by. */}
            {audits.map((item) => (
              <option key={item.id} value={item.id}>
                {item.result?.findings ?? "–"} checked
                {item.result?.violated
                  ? `, ${item.result.violated} problem${item.result.violated === 1 ? "" : "s"}`
                  : ""}{" "}
                · {when(item.started_at) || `run ${item.id}`}
              </option>
            ))}
          </select>
        </label>

        {audits.length === 0 && (
          <p className="empty">
            Nothing to compare against yet — there is only one finished audit.
          </p>
        )}
        {/* The server's refusals are sentences that say what to do instead,
            so they are shown as written rather than as a status code. */}
        {error && <p className="error">{error}</p>}

        {diff && (
          <>
            <Attribution diff={diff} />
            <Summary diff={diff} />
            <div className="scroll">
              {diff.rows.map((row) => (
                <ComparedRow key={row.obligation_id} row={row} diff={diff} />
              ))}
            </div>
          </>
        )}
      </div>
    </details>
  );
}

/** What the two runs held constant, and therefore what a movement can mean. */
function Attribution({ diff }: { diff: RunDiff }) {
  const { comparable, before, after } = diff;
  return (
    <section className="diff__attribution">
      <p className="diff__runs">
        <RunStamp side={before} label="before" />
        <span className="diff__arrow" aria-hidden="true">
          →
        </span>
        <RunStamp side={after} label="after" />
      </p>
      {comparable.caveat && (
        <p
          className={
            comparable.attributable_to === "nothing"
              ? "diff__caveat diff__caveat--loud"
              : "diff__caveat"
          }
        >
          {comparable.caveat}
        </p>
      )}
    </section>
  );
}

function RunStamp({
  side,
  label,
}: {
  side: RunDiff["before"];
  label: string;
}) {
  return (
    <span className="diff__stamp">
      <span className="diff__label">{label}</span>
      <strong>run {side.run}</strong>
      {/* A commit for a checkout, a capture time for a rendered page. One of
          the two is always null, and showing only `revision` left two DOM
          runs printing identical stamps under an attribution the reader
          could not account for — the capture time is what moved. */}
      <code>
        {side.captured_at
          ? side.captured_at.replace("T", " ").replace("Z", "")
          : (side.revision ?? "no commit").slice(0, 8)}
      </code>
      <code>{(side.configuration ?? "–").slice(0, 8)}</code>
      <span className="muted">
        {side.obligations ?? "–"}{" "}
        {side.obligations === 1 ? "requirement" : "requirements"}
        {/* At the DOM tier, how many pages were looked at is half of what a
            verdict rests on — and now that a state has an address, it is the
            half most likely to differ between two runs. */}
        {side.routes && (
          <>
            {", "}
            {side.routes.length}{" "}
            {side.routes.length === 1 ? "route" : "routes"}
          </>
        )}
      </span>
    </span>
  );
}

function Summary({ diff }: { diff: RunDiff }) {
  return (
    <div className="statbar">
      {MOVE_ORDER.filter((move) => diff.summary[move] > 0).map((move) => (
        <div className="stat" key={move}>
          <span className={`stat__value stat__value--${move}`}>
            {diff.summary[move]}
          </span>
          <span className="stat__label">{MOVE_LABEL[move]}</span>
        </div>
      ))}
      {/* Only non-zero when the repository, the commit and the configuration
          all stood still. Nothing else in this product measures it. */}
      {diff.summary.unstable > 0 && (
        <div className="stat">
          <span className="stat__value stat__value--worse">
            {diff.summary.unstable}
          </span>
          <span className="stat__label">moved on their own</span>
        </div>
      )}
    </div>
  );
}

function ComparedRow({ row, diff }: { row: DiffRow; diff: RunDiff }) {
  return (
    <article className="clause">
      <h3>
        <span className={`tag tag--move-${row.moved}`}>{MOVE_LABEL[row.moved]}</span>{" "}
        <a href={row.clause_url} target="_blank" rel="noreferrer">
          {row.clause_ref} — {row.clause_title}
        </a>
        {row.level && <span className="tag tag--level">{row.level}</span>}
      </h3>

      {/* Two duties can come from one clause, so the reference alone does not
          say which one moved. */}
      <p className="obligation__statement">{row.statement}</p>

      <p className="diff__verdicts">
        <Side side={row.before} label="before" />
        <span className="diff__arrow" aria-hidden="true">
          →
        </span>
        <Side side={row.after} label="after" />
      </p>

      <Ruling decision={row.decision} />

      {(row.before || row.after) && (
        <details>
          <summary>what each run said</summary>
          <div className="diff__reasons">
            {row.before && (
              <Reason side={row.before} run={diff.before.run} />
            )}
            {row.after && <Reason side={row.after} run={diff.after.run} />}
          </div>
        </details>
      )}
    </article>
  );
}

function Side({ side, label }: { side: DiffSide | null; label: string }) {
  return (
    <span className="diff__side">
      <span className="diff__label">{label}</span>
      {side === null ? (
        <span className="muted">not audited</span>
      ) : (
        <>
          <span className={`tag tag--${side.verdict}`}>
            {side.verdict.replace("_", " ")}
          </span>
          <span className="muted">
            {side.hit_count} matches ({side.scope_hits} scope), {side.citations}{" "}
            citations
            {side.fabricated > 0 && (
              <span className="error"> · {side.fabricated} fabricated</span>
            )}
          </span>
        </>
      )}
    </span>
  );
}

function Reason({ side, run }: { side: DiffSide; run: number }) {
  return (
    <div className="diff__reason">
      <p className="muted">
        run {run} · searched {side.files_searched} files
        {side.plan_agreement != null &&
          ` · plan agreement ${side.plan_agreement.toFixed(2)}`}
      </p>
      <p className="finding__reasoning">{side.reasoning}</p>
    </div>
  );
}
