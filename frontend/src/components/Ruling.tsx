import type { Decision } from "../api";

/**
 * A human ruling, and what it does and does not vouch for.
 *
 * A decision now follows the finding's subject rather than its id, so a
 * waiver survives a re-run. That is the useful half. The dangerous half is
 * that the ruling may have been recorded against evidence this run no longer
 * finds — and a stale waiver rendered as authoritative would suppress a real
 * breach under somebody else's name.
 *
 * So the signature is never shown on its own. When it was carried, it comes
 * with where it was recorded and whether this run rests on the same lines.
 */

/** True when the ruling stands but has not been confirmed against this run. */
function unconfirmed(decision: Decision): boolean {
  return decision.carried && decision.evidence_changed;
}

export function RulingTag({ decision }: { decision: Decision | null }) {
  if (!decision) return null;
  return (
    <span className={`tag ${unconfirmed(decision) ? "tag--warn" : "tag--human"}`}>
      human: {decision.verdict}
      {unconfirmed(decision) ? " (unconfirmed)" : decision.carried ? " (carried)" : ""}
    </span>
  );
}

export function Ruling({ decision }: { decision: Decision | null }) {
  if (!decision) return null;
  return (
    <p className={unconfirmed(decision) ? "ruling ruling--unconfirmed" : "ruling"}>
      <strong>{decision.verdict}</strong>
      {decision.decided_by && ` by ${decision.decided_by}`}: {decision.rationale}
      {decision.carried && (
        <span className="muted">
          {" "}
          — recorded on finding #{decision.finding_id} in run {decision.run_id}
          {decision.same_revision ? "" : ", at a different commit"}.{" "}
          {decision.evidence_changed
            ? "This run cites different lines, so nobody has confirmed the ruling against what is here now."
            : "This run cites the same lines."}
        </span>
      )}
    </p>
  );
}
