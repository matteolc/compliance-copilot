import { useEffect, useState } from "react";
import { listFindings, type Finding, type FindingCitation } from "../api";
import type { View } from "../urlState";
import { Decide } from "./Decide";
import { Ruling, RulingTag } from "./Ruling";

/**
 * What a repository does about each obligation.
 *
 * The verdict is the smallest part of this view. An audit nobody can argue
 * with is not an audit, so every card carries the chain that produced it:
 * the patterns that ran, over how many files, what was pre-registered to
 * follow from matching nothing, the lines that matched, and whether each
 * citation survived a check against the file it names.
 */

const ORDER = ["violated", "needs_human", "satisfied", "not_applicable"] as const;

const VERDICT_LABEL: Record<Finding["verdict"], string> = {
  violated: "violated",
  needs_human: "needs human",
  satisfied: "satisfied",
  not_applicable: "does not apply",
};

export function FindingList({
  reloadKey,
  run,
  view,
  onView,
  onChanged,
}: {
  reloadKey: number;
  run: number | null;
  view: View;
  onView: (patch: Partial<View>) => void;
  onChanged: () => void;
}) {
  const [findings, setFindings] = useState<Finding[]>([]);
  const [error, setError] = useState<string | null>(null);
  // In the URL, so "the two violations in run 54" is a link rather than a
  // set of instructions for reproducing a page.
  const verdict = view.verdict;

  useEffect(() => {
    listFindings({ run, verdict: verdict || undefined })
      .then((rows) => {
        setFindings(rows);
        setError(null);
      })
      .catch((err: Error) => setError(err.message));
  }, [run, verdict, reloadKey]);

  const counts = new Map<string, number>();
  for (const finding of findings) {
    counts.set(finding.verdict, (counts.get(finding.verdict) ?? 0) + 1);
  }

  return (
    <section className="panel">
      <h2>
        Results <span className="muted">{findings.length}</span>
      </h2>

      <div className="filters">
        <label className="check">
          show
          <select
            value={verdict}
            onChange={(event) => onView({ verdict: event.target.value })}
          >
            <option value="">all</option>
            {ORDER.map((option) => (
              <option key={option} value={option}>
                {VERDICT_LABEL[option]}
              </option>
            ))}
          </select>
        </label>
        {/* Counts rather than one headline. "2 violations" cannot tell you
            whether the rest passed or were never in scope, and those are
            very different reports. */}
        {!verdict &&
          ORDER.filter((v) => counts.get(v)).map((v) => (
            <span key={v} className={`tag tag--${v}`}>
              {counts.get(v)} {VERDICT_LABEL[v]}
            </span>
          ))}
      </div>

      {error && <p className="error">{error}</p>}
      {!error && findings.length === 0 && (
        <p className="empty">
          No findings for this run. Audit a repository against an ingest run to
          produce some.
        </p>
      )}

      <div className="scroll">
        {findings.map((finding) => (
          <FindingCard
            key={finding.id}
            finding={finding}
            open={view.decide === finding.id}
            onOpen={(open) => onView({ decide: open ? finding.id : null })}
            onChanged={onChanged}
          />
        ))}
      </div>
    </section>
  );
}

function FindingCard({
  finding,
  open,
  onOpen,
  onChanged,
}: {
  finding: Finding;
  open: boolean;
  onOpen: (open: boolean) => void;
  onChanged: () => void;
}) {
  const fabricated = finding.citations.filter((c) => !c.grounded).length;
  const agreement = finding.plan_agreement;

  return (
    <article className="clause">
      <h3>
        <a href={finding.clause_url} target="_blank" rel="noreferrer">
          {finding.clause_ref} — {finding.clause_title}
        </a>
        {finding.level && <span className="tag tag--level">{finding.level}</span>}
        <span className={`tag tag--${finding.verdict}`}>
          {VERDICT_LABEL[finding.verdict]}
        </span>
        {/* Human decisions outrank everything the model produced — and a
            ruling carried from an earlier run says so, because it was made
            against evidence this run may no longer find. */}
        <RulingTag decision={finding.decision} />
      </h3>

      <div className="obligation">
        <p className="obligation__statement">{finding.statement}</p>

        {/* The falsifiable claim, written before the search ran. It is what
            makes the verdict checkable by hand rather than asserted. */}
        <p className="finding__breach">
          <strong>Would breach if:</strong> {finding.what_would_breach}
        </p>

        <p className="muted">
          Searched <strong>{finding.files_searched}</strong> files,{" "}
          <strong>{finding.hit_count}</strong> matches (
          {finding.scope_hits} scope) &nbsp;·&nbsp; absence would have meant{" "}
          <strong>{finding.absence_means}</strong>
          {agreement != null && (
            <>
              {" "}
              &nbsp;·&nbsp; plans agreed on{" "}
              <span
                className={
                  agreement >= 0.8 ? "ok" : agreement >= 0.4 ? "warn" : "error"
                }
              >
                {Math.round(agreement * 100)}%
              </span>{" "}
              of the lines
            </>
          )}
          {/* Not a fault — the planner never saw the repository — but a
              reader should know the judge disagreed with the prediction. */}
          {!finding.agrees_with_prediction && (
            <span className="tag tag--warn">overruled the prediction</span>
          )}
          {fabricated > 0 && (
            <span className="tag tag--warn">
              {fabricated} citation(s) not found in the file named
            </span>
          )}
        </p>

        <Ruling decision={finding.decision} />

        <p className="finding__reasoning">{finding.reasoning}</p>

        {/* Each citation checked against the file it names, by code. A
            snippet that is not there is shown as such rather than dropped:
            it is the evidence of how the auditor failed.

            The path is a LINK, which is half of success criterion 1 — verify
            a finding in under a minute by opening the clause and opening the
            code. The clause half has always worked. This was a filename
            rendered as text, so the code half meant going to find it by hand.
            A citation that is not grounded gets no link: there may be
            nothing at the other end, and an editor opening an empty buffer
            reads as "the line is gone" rather than "this was never real". */}
        {finding.citations.length > 0 && (
          <ul className="finding__citations">
            {finding.citations.map((citation, index) => (
              <li key={index} className={citation.grounded ? "" : "error"}>
                <CitationTarget citation={citation} />
                {citation.grounded ? "" : " — not found in this file"}
                <blockquote className="obligation__quote">
                  {citation.snippet}
                </blockquote>
              </li>
            ))}
          </ul>
        )}

        {finding.evidence.length > 0 && (
          <details>
            <summary>{finding.evidence.length} matched line(s)</summary>
            <ul className="finding__evidence">
              {finding.evidence.map((hit, index) => (
                <li key={index}>
                  <span className={`tag tag--${hit.finds}`}>{hit.finds}</span>
                  <code>
                    {hit.file}:{hit.line}
                  </code>
                  <span className="finding__line">{hit.text}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {/* The search itself, so a reader can tell "nothing was there" from
            "nothing was looked for". */}
        {finding.patterns.length > 0 && (
          <details>
            <summary>{finding.patterns.length} pattern(s) searched for</summary>
            <ul className="finding__patterns">
              {finding.patterns.map((pattern, index) => (
                <li key={index}>
                  <span className={`tag tag--${pattern.finds}`}>{pattern.finds}</span>
                  {pattern.what} <code>{pattern.regex}</code>
                </li>
              ))}
            </ul>
          </details>
        )}

        <p className="muted finding__provenance">
          <code>{finding.repo}</code>
          {finding.revision ? (
            <> at {finding.revision.slice(0, 10)}</>
          ) : (
            /* Without a commit the cited lines cannot be re-checked later,
               because they move. Worth saying rather than leaving blank. */
            <> — not a checkout, so these line numbers are not pinned</>
          )}
        </p>

        <Decide
          subjectType="finding"
          subjectId={finding.id}
          decided={finding.human_verdict != null}
          open={open}
          onOpen={onOpen}
          onRecorded={onChanged}
        />
      </div>
    </article>
  );
}


/** The citation's path, as a link where there is somewhere to go.
 *
 *  The line is shown only when the grounding check could pin it down. The
 *  link still opens the file without one, because opening the right file is
 *  the point; printing `:1` would claim a precision the citation never had.
 */
function CitationTarget({ citation }: { citation: FindingCitation }) {
  const label = (
    <code>
      {citation.file}
      {citation.line ? `:${citation.line}` : ""}
    </code>
  );
  if (!citation.url) return label;
  return (
    <a className="citation__open" href={citation.url} title="Open the cited evidence">
      {label}
    </a>
  );
}
