import { useCallback, useEffect, useMemo, useState } from "react";
import {
  getStats,
  listRuns,
  startAudit,
  startIngest,
  type RunSummary,
  type Stats,
} from "./api";
import { FindingList } from "./components/FindingList";
import { Assess } from "./components/Assess";
import { Guide } from "./components/Guide";
import { describeIngest } from "./guideState";
import { ObligationList } from "./components/ObligationList";
import { RunComparison } from "./components/RunComparison";
import { RunTrace } from "./components/RunTrace";
import { useView } from "./urlState";

export default function App() {
  // The run this tab started, if any. Only two things need it: the polling
  // that keeps the counters current while work is happening, and knowing to
  // refresh the picker once it ends. What is DISPLAYED is `viewing`.
  const [live, setLive] = useState<number | null>(null);
  const [limit, setLimit] = useState("5");
  const [stats, setStats] = useState<Stats | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  // Everything a reader can point at lives in the address bar — see
  // urlState.ts for why, which is mostly that this app is audited by its own
  // DOM tier and that tier can only see the states a URL names.
  const [view, onView] = useView();
  // The run the list picked because nobody had chosen one. Deliberately NOT
  // in the URL: it is "the newest finished run", which is a different run
  // tomorrow, and a link that silently retargets is worse than no link.
  const [picked, setPicked] = useState<number | null | undefined>(undefined);

  // Three states, not two. `undefined` means "we do not know yet which run
  // to show", and it is distinct from null, which means "every run, stacked".
  //
  // Collapsing them raced: the first render fetched unscoped stats, the run
  // list then selected run 19 and fetched again, and the unscoped query —
  // scanning 1478 rows instead of 125 — resolved last and won. The page
  // showed every run's totals under a picker that said run 19.
  //
  // A URL that names a run resolves it on the first render, so the deep-link
  // case never enters that state at all.
  const viewing = view.run !== undefined ? view.run : picked;

  const selected = useMemo(
    () => runs.find((item) => item.id === viewing) ?? null,
    [runs, viewing],
  );
  // Two workflows share this page and share nothing else: one produces
  // obligations from a standard, the other findings about a repository.
  // Counting an audit run with the obligation query returns zeros, which
  // reads as "this run found nothing" rather than "wrong question".
  const auditing = selected?.workflow === "audit_repo";

  const refresh = useCallback(() => {
    if (viewing === undefined) return;
    setReloadKey((key) => key + 1);
    if (auditing) return;
    getStats(viewing)
      .then(setStats)
      .catch((err: Error) => setError(err.message));
  }, [viewing, auditing]);

  // Guided by default; the dense view is a choice you can link to, and a
  // preference that is remembered for next time. The URL wins when it says,
  // which is what makes "?view=expert" sendable.
  const [remembered, setRemembered] = useState(() => {
    try {
      return localStorage.getItem("cc.view") === "expert";
    } catch {
      // Private window, blocked storage. A default is not worth an error.
      return false;
    }
  });
  const expert = view.expert ?? remembered;
  function setExpert(next: boolean) {
    setRemembered(next);
    onView({ expert: next });
    try {
      localStorage.setItem("cc.view", next ? "expert" : "guided");
    } catch {
      // Remembering is a convenience; not remembering is not a failure.
    }
  }

  useEffect(refresh, [refresh]);

  const reloadRuns = useCallback(
    (select = false) =>
      listRuns()
        .then((rows) => {
          setRuns(rows);
          if (!select) return;
          // The newest run THIS PAGE CAN SHOW. It used to be the newest
          // succeeded run of any workflow, which after workflow B shipped
          // meant landing on an interview run — and the panel below asks for
          // that run's obligations, of which an interview has none.
          const newest =
            rows.find(
              (r) =>
                r.status === "succeeded" &&
                (r.workflow === "ingest_wcag" || r.workflow === "audit_repo"),
            ) ??
            rows.find((r) => r.status === "succeeded") ??
            rows[0];
          // null when there are no runs at all, which still resolves the
          // undefined state and lets the first fetch go out.
          setPicked((current) => (current === undefined ? newest?.id ?? null : current));
        })
        .catch((err: Error) => setError(err.message)),
    [],
  );

  useEffect(() => {
    void reloadRuns(true);
  }, [reloadRuns]);

  // Cheap and good enough: the trace is the live view, this just keeps the
  // counters and the lists roughly current while a run is going.
  useEffect(() => {
    if (live === null) return;
    const timer = setInterval(() => {
      refresh();
      void reloadRuns();
    }, 4000);
    return () => clearInterval(timer);
  }, [live, refresh, reloadRuns]);

  async function started(run_id: number, workflow: string) {
    setLive(run_id);
    // Show it immediately rather than waiting for the next poll: the picker
    // is the thing that decides what the trace and the counters display.
    setRuns((prev) => [
      { id: run_id, workflow, status: "running", started_at: "" },
      ...prev,
    ]);
    // A choice, so it is addressable: the URL now names the run you started,
    // and the tab can be sent to somebody while it is still going.
    onView({ run: run_id, compare: null, decide: null });
  }

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const parsed = limit.trim() === "" ? null : Number(limit);
      const { run_id } = await startIngest(Number.isFinite(parsed) ? parsed : null);
      await started(run_id, "ingest_wcag");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <header className="header">
        <div>
          <h1>Compliance Copilot</h1>
          <p className="muted">
            Reads WCAG 2.2, works out which requirements apply to you, then
            checks your code against them — showing its working at every step.
          </p>
        </div>

        <div className="controls">
          {/* The way back to the other view, from either side. Named for
              where it takes you, not for where you are. */}
          <button className="linkish" onClick={() => setExpert(!expert)}>
            {expert ? "Show me the steps" : "Show everything"}
          </button>
          {expert && (
          <label className="check">
            showing
            <select
              value={viewing ?? ""}
              disabled={viewing === undefined}
              onChange={(event) =>
                onView({
                  run: event.target.value ? Number(event.target.value) : null,
                  // Both name a row of the run being left behind.
                  compare: null,
                  decide: null,
                })
              }
            >
              <option value="">every ingest run (stacked)</option>
              {runs.map((item) => (
                <option key={item.id} value={item.id}>
                  run {item.id} · {describeRun(item)}
                  {item.status !== "succeeded" ? ` · ${item.status}` : ""}
                </option>
              ))}
            </select>
          </label>
          )}
          {expert && (
            <>
              <label className="check">
                sections
                <input
                  className="limit"
                  value={limit}
                  onChange={(event) => setLimit(event.target.value)}
                  placeholder="all"
                  inputMode="numeric"
                />
              </label>
              <button onClick={run} disabled={busy}>
                {busy ? "Starting…" : "Read the standard"}
              </button>
            </>
          )}
        </div>
      </header>

      {expert ? (
        <>
          {/* Before checking a repository, which requirements even apply to
              it. Workflow B sits above workflow C for the same reason it
              does in the spec: checking 125 duties when 90 govern you is
              noise. */}
          <Assess runs={runs} view={view} onView={onView} onError={setError} />

          <AuditForm
            runs={runs}
            onStarted={started}
            onError={setError}
            disabled={busy}
            open={view.audit}
            onOpen={(open) => onView({ audit: open })}
          />
        </>
      ) : (
        <Guide
          runs={runs}
          view={view}
          onView={onView}
          onStarted={started}
          onError={setError}
          busy={busy}
        />
      )}

      {auditing && selected ? (
        <>
          <AuditBar run={selected} />
          {/* The second visit. Everything above describes one run; this is
              the only thing in the product that joins a finding to the
              finding before it. */}
          {viewing != null && (
            <RunComparison
              run={viewing}
              runs={runs}
              view={view}
              onView={onView}
            />
          )}
        </>
      ) : (
        // Telemetry about the extraction, not about your product: how many
        // clauses parsed, how many duties the critic rejected. Useful once
        // you are working on the tool and pure noise on a first run, where
        // it renders as seven zeros in the densest jargon on the page. The
        // guided steps carry the numbers that answer "how did it go" in
        // words, and "Show everything" is one click away.
        expert &&
        stats && (
          <>
            <div className="statbar">
              <Stat label="clauses" value={stats.clauses} />
              <Stat label="obligations" value={stats.obligations} />
              <Stat label="evidence in code" value={stats.evidence_in_code} />
              <Stat label="machine decidable" value={stats.machine_decidable} />
              {/* The subset an agent can settle from a checkout alone. The
                  tile above counts duties that still need a rendered page or
                  a driven one, and an audit cannot treat those alike. */}
              <Stat label="decidable from source" value={stats.decidable_from_source} />
              <Stat label="rejected by critic" value={stats.critic_rejected} />
              <Stat label="human decisions" value={stats.decisions} />
            </div>
            <Blockers stats={stats} />
          </>
        )
      )}
      {error && <p className="error">{error}</p>}

      <main className="columns">
        <RunTrace runId={viewing ?? null} />
        {auditing ? (
          <FindingList
            reloadKey={reloadKey}
            run={viewing ?? null}
            view={view}
            onView={onView}
            onChanged={refresh}
          />
        ) : (
          <ObligationList
            reloadKey={reloadKey}
            reasons={Object.keys(stats?.by_reason ?? {})}
            run={viewing ?? null}
            view={view}
            onView={onView}
            onChanged={refresh}
          />
        )}
      </main>
    </div>
  );
}

/** What a run is, in the words that matter for that workflow. An audit run
 *  counted in obligations would always read "– obligations". */
export function describeRun(item: RunSummary): string {
  if (item.workflow === "audit_repo") {
    const repo = (item.result?.repo ?? item.input?.repo ?? "repo").split("/").pop();
    const findings = item.result?.findings;
    const violated = item.result?.violated;
    if (findings == null) return `audit ${repo}`;
    return `audit ${repo} · ${findings} findings${violated ? `, ${violated} violated` : ""}`;
  }
  if (item.workflow === "assess_applicability") {
    const applies = item.result?.applies;
    if (typeof applies !== "number") return "applicability interview";
    return (
      `applies to ${applies} of ${item.result?.candidates}` +
      ` · ${item.result?.questions_asked} question(s)`
    );
  }
  // An ingest's `result.obligations` is a COUNT. An interview's is the LIST
  // of ids that still apply, and this fallback printed it — "run 158 ·
  // 1354,1355,1356,… obligations" — because a new workflow reached a label
  // that assumed there were only two.
  const obligations = item.result?.obligations;
  return `${typeof obligations === "number" ? obligations : "–"} obligations`;
}

/**
 * Start an audit: a repository, and the ingest run whose obligations to use.
 *
 * The second field is not a convenience. Obligations are themselves model
 * output and two ingests do not agree, so a finding that cannot name the
 * extraction behind it is not reviewable.
 *
 * Whether this is OPEN is in the URL; what is typed into it is not. A
 * disclosure decides what is on the page, so the DOM tier needs an address
 * for it — these six controls were invisible to every capture before. The
 * values are a different thing: `?repo=http://169.254.169.254/` would be a
 * link that makes this server fetch a host of the sender's choosing, and
 * `resolve_origin` is a guard rail rather than a reason to build the
 * primitive. See urlState.ts.
 */
export function AuditForm({
  runs,
  onStarted,
  onError,
  disabled,
  open,
  onOpen,
  bare = false,
}: {
  runs: RunSummary[];
  onStarted: (runId: number, workflow: string) => void;
  onError: (message: string) => void;
  disabled: boolean;
  open: boolean;
  onOpen: (open: boolean) => void;
  /** Rendered inside the guided flow, which supplies the heading and decides
   *  when this is showing. */
  bare?: boolean;
}) {
  const [repo, setRepo] = useState("frontend");
  const [source, setSource] = useState<string>("");
  const [tier, setTier] = useState("source");
  const [routes, setRoutes] = useState("/");
  const [cap, setCap] = useState("3");
  const [busy, setBusy] = useState(false);

  const ingests = useMemo(
    () =>
      runs.filter(
        (item) => item.workflow === "ingest_wcag" && item.status === "succeeded",
      ),
    [runs],
  );

  // Default to the newest finished ingest once the list arrives, without
  // overriding a choice already made.
  useEffect(() => {
    setSource((current) => current || (ingests[0] ? String(ingests[0].id) : ""));
  }, [ingests]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!source) return;
    setBusy(true);
    try {
      const parsed = cap.trim() === "" ? null : Number(cap);
      const { run_id } = await startAudit({
        source_run: Number(source),
        repo: repo.trim(),
        tier,
        routes: tier === "dom" ? parseRoutes(routes) : null,
        limit: Number.isFinite(parsed) ? parsed : null,
      });
      onStarted(run_id, "audit_repo");
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const body = (
      <form className="audit__form" onSubmit={submit}>
        <label className="decide__field">
          <span>
            {tier === "dom" ? "Address of the running page" : "Repository"}{" "}
            <span className="muted">
              {tier === "dom"
                ? "(must match AUDIT_ORIGINS — localhost by default)"
                : "(resolved under AUDIT_ROOT on the server)"}
            </span>
          </span>
          <input value={repo} onChange={(event) => setRepo(event.target.value)} required />
        </label>
        {tier === "dom" && (
          <label className="decide__field">
            <span>
              Routes{" "}
              <span className="muted">
                comma-separated, so a route cannot contain a comma. Nothing
                outside this list is looked at, and a duty about a SET of
                pages needs more than one. A query string names a state:
                <code>/?run=19&amp;decidable=1</code> is a different page from
                <code>/</code> and is captured as one.
              </span>
            </span>
            <input
              value={routes}
              onChange={(event) => setRoutes(event.target.value)}
              placeholder="/"
            />
          </label>
        )}
        {/* With one reading of the standard there is nothing to choose
            between, and a dropdown of one is a question a reader has to
            answer before they can tell it does not matter. The audit still
            records WHICH reading it checked against — that is what makes a
            finding reviewable — it just stops asking when there is only one
            possible answer. */}
        {ingests.length === 1 ? (
          <p className="muted audit__against">
            Checking against the {describeIngest(ingests[0])} from step 1.
          </p>
        ) : (
        <label className="check">
          check against
          <select value={source} onChange={(event) => setSource(event.target.value)}>
            {ingests.length === 0 && (
              <option value="">nothing read yet — do step 1 first</option>
            )}
            {/* By what it produced and when, not by its id. A reader
                choosing between two readings of the standard needs to know
                which got what; "run 19" tells them neither. */}
            {ingests.map((item) => (
              <option key={item.id} value={item.id}>
                {describeIngest(item)}
              </option>
            ))}
          </select>
        </label>
        )}
        <label className="check">
          look at
          <select value={tier} onChange={(event) => setTier(event.target.value)}>
            {/* No `runtime`: the server refuses it, because nothing here
                drives a page, and a tier that is accepted but uncollectable
                spends money auditing the wrong thing. */}
            <option value="source">the code</option>
            <option value="dom">a running page</option>
          </select>
        </label>
        <label className="check">
          how many
          <input
            className="limit"
            value={cap}
            onChange={(event) => setCap(event.target.value)}
            placeholder="all"
            inputMode="numeric"
          />
        </label>
        <button type="submit" disabled={busy || disabled || !source}>
          {busy ? "Starting…" : "Check it"}
        </button>
      </form>
  );

  const note = (
    <p className="muted">
      Each requirement costs three model calls or so. Start with a limit of 3.
    </p>
  );

  if (bare) {
    return (
      <>
        {body}
        {note}
      </>
    );
  }
  return (
    <details
      className="audit"
      open={open}
      onToggle={(event) => onOpen(event.currentTarget.open)}
    >
      <summary>Check a repository</summary>
      {body}
      {note}
    </details>
  );
}

/** "/, /settings" → ["/", "/settings"], and an empty box → null.
 *
 *  Null rather than `["/"]`: the default belongs on the server, where it is
 *  documented, and sending one from here would mean two places to change it. */
function parseRoutes(value: string): string[] | null {
  const parts = value.split(",").map((part) => part.trim()).filter(Boolean);
  return parts.length ? parts : null;
}

/** An audit run's headline, read off the run row rather than re-counted. */
function AuditBar({ run }: { run: RunSummary }) {
  const result = run.result;
  if (!result) {
    return (
      <p className="empty">
        {run.status === "running"
          ? "Checking now — the live view is below."
          : `This run ${run.status} and recorded no result.`}
      </p>
    );
  }
  return (
    <div className="statbar">
      <Stat label="checked" value={result.findings ?? 0} />
      <Stat label="problems" value={result.violated ?? 0} />
      <Stat label="need a person" value={result.needs_human ?? 0} />
      <Stat label="met" value={result.satisfied ?? 0} />
      <Stat label="don't apply" value={result.not_applicable ?? 0} />
      {/* The number that matters most, and the reason the rows are kept
          rather than dropped: a citation that is not in the file it names.
          Said plainly, because a first reader seeing "fabricated citations"
          cannot tell whether 0 is good news or a feature they have not
          switched on. */}
      <Stat
        label="quotes that weren't really there"
        value={result.fabricated_citations ?? 0}
      />
    </div>
  );
}

/**
 * What is standing between the obligation graph and an automated audit.
 *
 * The statbar counts what an agent CAN settle. This counts what stops it, and
 * the two are not the same backlog: `evidence_outside_reach` is a product
 * limit, `association_not_mechanical` is a better rule waiting to be written,
 * `judgement_required` is a person who was always going to look.
 */
function Blockers({ stats }: { stats: Stats }) {
  const reasons = Object.entries(stats.by_reason ?? {});
  const undecidable = stats.obligations - stats.machine_decidable;

  // A run from before migration 007 has undecidable obligations and no reason
  // on any of them. Rendering nothing makes the panel look broken when you
  // switch to an older run; saying why costs one line.
  if (reasons.length === 0) {
    if (undecidable <= 0) return null;
    return (
      <section className="blockers">
        <h2 className="blockers__title">
          {undecidable} obligations are not decidable
        </h2>
        <p className="empty">
          This run predates the blocker vocabulary, so it did not record why.
        </p>
      </section>
    );
  }

  const total = reasons.reduce((sum, [, n]) => sum + n, 0);

  return (
    <section className="blockers">
      <h2 className="blockers__title">
        Why {total} obligations are not decidable
      </h2>
      <ul className="blockers__list">
        {reasons.map(([reason, count]) => (
          <li key={reason} className="blockers__row">
            <span className="blockers__label">{reason.replace(/_/g, " ")}</span>
            <span
              className="blockers__bar"
              style={{ inlineSize: `${Math.round((count / total) * 100)}%` }}
            />
            <span className="blockers__count">{count}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="stat">
      <span className="stat__value">{value}</span>
      <span className="stat__label">{label}</span>
    </div>
  );
}
