import { useEffect, useState } from "react";
import { listObligations, type Obligation } from "../api";
import type { View } from "../urlState";
import { Decide } from "./Decide";

/**
 * The obligation graph, read back out of SQL.
 *
 * This is the view that justifies tier 2 existing at all: filtered, counted,
 * and grouped — none of which a vector store can do.
 *
 * The filters live in the URL rather than here. Two copies of a filter is
 * how a product ends up with two filters, and a reader who narrowed to the
 * three AA duties nobody can decide should be able to send that page on.
 */
export function ObligationList({
  reloadKey,
  reasons,
  run,
  view,
  onView,
  onChanged,
}: {
  reloadKey: number;
  reasons: string[];
  run: number | null;
  view: View;
  onView: (patch: Partial<View>) => void;
  onChanged: () => void;
}) {
  const [obligations, setObligations] = useState<Obligation[]>([]);
  const [error, setError] = useState<string | null>(null);
  // `decidable` filters on decidability, the stricter of the two: it is the
  // one that answers "what could an agent settle on its own?"
  //
  // `decidableWith` and `blockedBy` are mutually exclusive by construction —
  // a tier exists only when the duty IS decidable and a reason only when it
  // is not — so picking one clears the other rather than silently returning
  // nothing.
  const { level, decidable, decidableWith, blockedBy } = view;
  const filtered = Boolean(level || decidable || decidableWith || blockedBy);

  useEffect(() => {
    // A stale response must not win. On first paint `run` is null for one
    // render, so this fires once unfiltered and once for the chosen run —
    // and the unfiltered one, being the larger query, routinely landed
    // last. The page then said "Obligations 200", which is every duty of
    // every ingest stacked: a number that is true of nothing anyone asked
    // about, shown under a picker naming one run.
    let current = true;
    listObligations({
      level: level || undefined,
      decidable: decidable ? true : undefined,
      tier: decidableWith || undefined,
      reason: blockedBy || undefined,
      run,
    })
      .then((rows) => {
        if (!current) return;
        setObligations(rows);
        setError(null);
      })
      .catch((err: Error) => current && setError(err.message));
    return () => {
      current = false;
    };
  }, [level, decidable, decidableWith, blockedBy, run, reloadKey]);

  const groups = new Map<string, Obligation[]>();
  for (const obligation of obligations) {
    const key = `${obligation.clause_ref} — ${obligation.clause_title}`;
    groups.set(key, [...(groups.get(key) ?? []), obligation]);
  }

  return (
    <section className="panel">
      <h2>
        Requirements <span className="muted">{obligations.length}</span>
      </h2>

      {/* Four dropdowns that narrow nothing are not a feature. They stay
          whenever a filter IS set, though, or a filter that returns no rows
          would hide the control that clears it. */}
      {(obligations.length > 0 || filtered) && (
      <div className="filters">
        {/* aria-label because this select has no visible label, unlike the
            two beside it. Found by this app's own DOM-tier audit, run 75:
            `role=combobox name=""` — the browser computed no accessible
            name, so a screen reader announced "combobox" and nothing else.
            An accessibility tool with a 1.1.1 breach in its own filter bar
            is not a good look. */}
        <select
          aria-label="conformance level"
          value={level}
          onChange={(event) => onView({ level: event.target.value })}
        >
          <option value="">Any level</option>
          <option value="A">Level A</option>
          <option value="AA">Level AA</option>
          <option value="AAA">Level AAA</option>
        </select>
        <label className="check">
          <input
            type="checkbox"
            checked={decidable}
            onChange={(event) => onView({ decidable: event.target.checked })}
          />
          Only ones we can check automatically
        </label>

        <label className="check">
          needs
          <select
            value={decidableWith}
            onChange={(event) =>
              onView({
                decidableWith: event.target.value,
                blockedBy: event.target.value ? "" : blockedBy,
              })
            }
          >
            <option value="">anything</option>
            <option value="source">just the code</option>
            <option value="dom">a rendered page</option>
            <option value="runtime">a page you click through</option>
          </select>
        </label>

        <label className="check">
          can't be automated because
          <select
            value={blockedBy}
            onChange={(event) =>
              onView({
                blockedBy: event.target.value,
                decidableWith: event.target.value ? "" : decidableWith,
              })
            }
          >
            <option value="">any reason</option>
            {reasons.map((value) => (
              <option key={value} value={value}>
                {value.replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </label>
      </div>
      )}

      {error && <p className="error">{error}</p>}
      {!error && obligations.length === 0 && (
        <p className="empty">Nothing read yet — start with step 1, Read the standard.</p>
      )}

      <div className="obligations">
        {[...groups.entries()].map(([clause, items]) => (
          <article key={clause} className="clause">
            <h3>
              <a href={items[0].url} target="_blank" rel="noreferrer">
                {clause}
              </a>
              {items[0].level && <span className="tag tag--level">{items[0].level}</span>}
            </h3>
            {items.map((obligation) => (
              <ObligationCard
                key={obligation.id}
                obligation={obligation}
                open={view.decide === obligation.id}
                onOpen={(open) => onView({ decide: open ? obligation.id : null })}
                onChanged={onChanged}
              />
            ))}
          </article>
        ))}
      </div>
    </section>
  );
}

function ObligationCard({
  obligation,
  open,
  onOpen,
  onChanged,
}: {
  obligation: Obligation;
  open: boolean;
  onOpen: (open: boolean) => void;
  onChanged: () => void;
}) {
  return (
    <div className="obligation">
      <p className="obligation__statement">
        <span className={`tag tag--${obligation.modality}`}>{obligation.modality}</span>
        {obligation.statement}
      </p>
      <p className="muted">
        <strong>Whose job:</strong> {obligation.actor} &nbsp;·&nbsp;
        <strong>Confidence:</strong> {obligation.confidence.toFixed(2)}
        {/* Decidable implies evidence, so showing both tags would be
            noise — the stronger claim stands for the pair. */}
        {obligation.machine_decidable ? (
          <span className="tag tag--code">
            machine decidable{obligation.decidable_with && ` · ${obligation.decidable_with}`}
          </span>
        ) : (
          obligation.evidence_in_code && (
            <span className="tag tag--evidence">
              evidence in code
              {obligation.undecidable_because &&
                ` · ${obligation.undecidable_because.replace(/_/g, " ")}`}
            </span>
          )
        )}
        {obligation.critic_verdict && obligation.critic_verdict !== "valid" && (
          <span className="tag tag--warn">critic: {obligation.critic_verdict}</span>
        )}
        {/* Human decisions outrank everything the model produced. */}
        {obligation.human_verdict && (
          <span className="tag tag--human">human: {obligation.human_verdict}</span>
        )}
      </p>
      {obligation.human_rationale && (
        <p className="obligation__rationale">
          <strong>Decided:</strong> {obligation.human_rationale}
        </p>
      )}
      {/* The citation, shown rather than summarised: this is what a reader
          checks the clause against, and an obligation whose quote does not
          carry the duty should be obvious without opening the standard. */}
      {obligation.quote && (
        <blockquote className="obligation__quote">
          “{obligation.quote}”
          {obligation.quote_grounded === false && (
            <span className="tag tag--warn">not found in clause</span>
          )}
        </blockquote>
      )}
      {obligation.trigger_conditions.length > 0 && (
        <details>
          <summary>
            {obligation.trigger_conditions.length} condition(s)
            {/* The connective only carries meaning once there are two. */}
            {obligation.trigger_conditions.length > 1 &&
              (obligation.trigger_logic === "any" ? " — any one" : " — all")}
          </summary>
          <ul>
            {obligation.trigger_conditions.map((condition) => (
              <li key={condition}>{condition}</li>
            ))}
          </ul>
        </details>
      )}
      {obligation.evidence_required.length > 0 && (
        <details>
          <summary>Evidence required</summary>
          <ul>
            {obligation.evidence_required.map((evidence) => (
              <li key={evidence}>{evidence}</li>
            ))}
          </ul>
        </details>
      )}
      <Decide
        subjectType="obligation"
        subjectId={obligation.id}
        decided={obligation.human_verdict != null}
        open={open}
        onOpen={onOpen}
        onRecorded={onChanged}
      />
    </div>
  );
}
