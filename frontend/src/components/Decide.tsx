import { useState } from "react";
import { DECISION_VERDICTS, recordDecision, type DecisionVerdict } from "../api";

/**
 * Recording a human judgement over one obligation or one finding.
 *
 * `POST /api/decisions` shipped in the first migration and nothing called it
 * until 2026-11-27. "Human decisions outrank the model" was enforced by the
 * database, asserted in tests, and unreachable from the only surface anyone
 * uses — which makes it a property of the schema rather than of the product.
 *
 * Append-only, so there is no edit control and there never will be: changing
 * your mind means recording another decision, and an auditor gets the waiver
 * that was later revoked as well as the revocation.
 */

const WHO_KEY = "copilot.decided_by";

export type Subject = "obligation" | "finding";

/** The labels say what each verdict means, because "waived" and "rejected"
 *  are not self-explanatory to someone deciding — and because they mean
 *  different things about a duty than they do about a verdict on code. */
const MEANING: Record<Subject, Record<DecisionVerdict, string>> = {
  obligation: {
    accepted: "the duty is real and in scope",
    rejected: "the extractor was wrong about this",
    waived: "real, and we are accepting the risk",
    false_positive: "nothing in the clause imposes this",
  },
  finding: {
    accepted: "the finding is right, and we will act on it",
    rejected: "the auditor misread the code",
    waived: "real, and we are accepting the risk",
    false_positive: "the duty does not govern this code",
  },
};

function rememberedName(): string {
  // Wrapped: storage throws in a private window and returns null when the
  // viewer has cleared site data. A forgotten name is a small inconvenience;
  // a component that fails to render over it is not.
  try {
    return window.localStorage.getItem(WHO_KEY) ?? "";
  } catch {
    return "";
  }
}

export function Decide({
  subjectType,
  subjectId,
  decided,
  open,
  onOpen,
  onRecorded,
}: {
  subjectType: Subject;
  subjectId: number;
  decided: boolean;
  /** From the URL, and at most one card's form is open at a time. This is a
   *  fieldset of four radios, two text inputs and a submit button that no
   *  DOM capture could see while every card on the page was collapsed. */
  open: boolean;
  onOpen: (open: boolean) => void;
  onRecorded: () => void;
}) {
  const [verdict, setVerdict] = useState<DecisionVerdict>("accepted");
  const [rationale, setRationale] = useState("");
  const [who, setWho] = useState(rememberedName);
  const [ticket, setTicket] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  // Unique per subject KIND as well as per id: an obligation and a finding
  // can share an id, and sharing a radio group would make selecting one
  // silently clear the other.
  const group = `verdict-${subjectType}-${subjectId}`;
  const meaning = MEANING[subjectType];

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!rationale.trim() || !who.trim()) return;
    setBusy(true);
    setFailed(false);
    setStatus(null);
    try {
      await recordDecision({
        subject_type: subjectType,
        subject_id: subjectId,
        verdict,
        rationale: rationale.trim(),
        decided_by: who.trim(),
        ticket_ref: ticket.trim() || null,
      });
      try {
        window.localStorage.setItem(WHO_KEY, who.trim());
      } catch {
        // Not remembering the name costs one retype.
      }
      setRationale("");
      setTicket("");
      setStatus(`Recorded “${verdict}”. Decisions are append-only.`);
      onRecorded();
    } catch (err) {
      setFailed(true);
      setStatus((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details
      className="decide"
      open={open}
      onToggle={(event) => onOpen(event.currentTarget.open)}
    >
      <summary>{decided ? "Record another decision" : "Record a decision"}</summary>

      <form className="decide__form" onSubmit={submit}>
        <fieldset className="decide__verdicts">
          <legend>Verdict</legend>
          {DECISION_VERDICTS.map((option) => (
            <label key={option} className="decide__option">
              <input
                type="radio"
                name={group}
                value={option}
                checked={verdict === option}
                onChange={() => setVerdict(option)}
              />
              <span>
                {option.replace(/_/g, " ")}
                <span className="muted"> — {meaning[option]}</span>
              </span>
            </label>
          ))}
        </fieldset>

        <label className="decide__field">
          <span>
            Rationale <span className="muted">(required — it is the audit trail)</span>
          </span>
          <textarea
            value={rationale}
            onChange={(event) => setRationale(event.target.value)}
            rows={3}
            required
          />
        </label>

        <div className="decide__row">
          <label className="decide__field">
            <span>Your name</span>
            <input
              value={who}
              onChange={(event) => setWho(event.target.value)}
              required
            />
          </label>
          <label className="decide__field">
            <span>
              Ticket <span className="muted">(optional)</span>
            </span>
            <input value={ticket} onChange={(event) => setTicket(event.target.value)} />
          </label>
        </div>

        <button type="submit" disabled={busy || !rationale.trim() || !who.trim()}>
          {busy ? "Recording…" : "Record decision"}
        </button>
      </form>

      {/* role=status announces the outcome without stealing focus, which is
          what 4.1.3 asks for — and this app is the thing auditing 4.1.3. */}
      <p role="status" className={failed ? "error" : "muted"}>
        {status}
      </p>
    </details>
  );
}
