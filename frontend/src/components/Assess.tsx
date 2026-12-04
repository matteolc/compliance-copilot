import { useCallback, useEffect, useState } from "react";
import {
  answerAssessment,
  getAssessment,
  startAssessment,
  type Assessment,
  type RunSummary,
} from "../api";
import type { View } from "../urlState";

/**
 * Workflow B — the applicability interview.
 *
 * "Which obligations apply to us?" answered in one shot is a guess. The
 * conditions that discriminate are facts only the team knows, so the tool
 * asks and each answer prunes the set.
 *
 * Two things this panel must show that a plain question-and-answer would not.
 *
 * WHAT IT COST YOU. The count of what is still live sits beside every
 * question, so a reader watches the set shrink rather than being handed a
 * number at the end. An answer that eliminates nothing — every YES, and
 * every `unsure` — looks like what it is.
 *
 * WHY IT IS ASKING. The rationale and the verbatim condition phrases the
 * question was grouped from are one disclosure away. 125 obligations carry
 * 294 conditions in 237 phrasings, so a model decided those phrases were the
 * same question, and a reader who cannot check that grouping is taking the
 * narrowing on trust.
 */
export function Assess({
  runs,
  view,
  onView,
  onError,
  bare = false,
}: {
  runs: RunSummary[];
  view: View;
  onView: (patch: Partial<View>) => void;
  onError: (message: string | null) => void;
  /** Rendered inside the guided flow, which supplies its own heading and
   *  decides when this is showing. The disclosure is the dense view's way
   *  of keeping three peer actions out of each other's way; a numbered step
   *  that is already open does not need one. */
  bare?: boolean;
}) {
  const ingests = runs.filter(
    (item) => item.workflow === "ingest_wcag" && item.status === "succeeded",
  );
  const [sourceRun, setSourceRun] = useState<number | null>(null);
  const [scope, setScope] = useState("");
  const [state, setState] = useState<Assessment | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (sourceRun === null && ingests.length) setSourceRun(ingests[0].id);
  }, [ingests, sourceRun]);

  const load = useCallback(
    (id: number) => {
      getAssessment(id)
        .then(setState)
        .catch((err: Error) => onError(err.message));
    },
    [onError],
  );

  useEffect(() => {
    if (view.assess === null) setState(null);
    else load(view.assess);
  }, [view.assess, load]);

  async function begin() {
    if (sourceRun === null || scope.trim().length < 3) return;
    setBusy(true);
    onError(null);
    try {
      const turn = await startAssessment(sourceRun, scope);
      onView({ assess: turn.assessment_id });
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function reply(answer: string) {
    if (!state?.question) return;
    setBusy(true);
    onError(null);
    try {
      await answerAssessment(state.id, state.question.id, answer);
      load(state.id);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const body = (
      <div className="assess">
        {state === null ? (
          <div className="assess__start">
            <label className="check">
              against
              <select
                value={sourceRun ?? ""}
                onChange={(event) => setSourceRun(Number(event.target.value))}
              >
                {ingests.map((item) => (
                  <option key={item.id} value={item.id}>
                    run {item.id}
                  </option>
                ))}
              </select>
            </label>
            <textarea
              aria-label="what you are building"
              placeholder="What are you building? Mention logins, media, forms, payments, timeouts — whatever is true of it."
              value={scope}
              rows={3}
              onChange={(event) => setScope(event.target.value)}
            />
            <button onClick={begin} disabled={busy || scope.trim().length < 3}>
              {busy ? "Thinking…" : "Start"}
            </button>
            {ingests.length === 0 && (
              <p className="empty">Nothing extracted yet. Run an ingest.</p>
            )}
          </div>
        ) : (
          <>
            <p className="assess__count">
              <strong>{state.live.length}</strong> of {state.candidates} still
              apply
              {state.answered.length > 0 &&
                ` · ${state.candidates - state.live.length} ruled out by ` +
                  `${state.answered.length} ` +
                  `${state.answered.length === 1 ? "answer" : "answers"}`}
            </p>

            {state.question ? (
              <div className="assess__question">
                <p className="assess__ask">{state.question.question}</p>
                <div className="assess__replies">
                  {["yes", "no", "unsure"].map((answer) => (
                    <button key={answer} onClick={() => reply(answer)} disabled={busy}>
                      {answer}
                    </button>
                  ))}
                </div>
                <p className="muted">
                  A <strong>no</strong> rules out{" "}
                  {state.question.governs.length}{" "}
                  {state.question.governs.length === 1
                    ? "requirement"
                    : "requirements"}
                  . Yes and unsure rule out none.
                </p>
                <details>
                  <summary>Why are you asking?</summary>
                  <p className="finding__reasoning">{state.question.rationale}</p>
                  {/* The grouping, verbatim. A model decided these phrasings
                      were the same question; this is where that is checked. */}
                  <ul className="finding__citations">
                    {state.question.asks_about.map((phrase, index) => (
                      <li key={index}>
                        <blockquote className="obligation__quote">{phrase}</blockquote>
                      </li>
                    ))}
                  </ul>
                </details>
              </div>
            ) : (
              <p className="assess__done">
                Finished — {state.live.length}{" "}
                {state.live.length === 1 ? "requirement applies" : "requirements apply"}{" "}
                to this system, from {state.answered.length}{" "}
                {state.answered.length === 1 ? "answer" : "answers"}.
              </p>
            )}

            {state.answered.length > 0 && (
              <details>
                <summary>{state.answered.length} answered</summary>
                <ul className="assess__answered">
                  {state.answered.map((item) => (
                    <li key={item.id}>
                      <span className={`tag tag--${item.answer}`}>{item.answer}</span>{" "}
                      {item.question}{" "}
                      <span className="muted">
                        ({item.eliminated?.length ?? 0} ruled out)
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
  );

  if (bare) return body;
  return (
    <details
      className="audit"
      open={view.assess !== null}
      onToggle={(event) => {
        if (!event.currentTarget.open && view.assess !== null) {
          onView({ assess: null });
        }
      }}
    >
      <summary>Work out what applies</summary>
      {body}
    </details>
  );
}
