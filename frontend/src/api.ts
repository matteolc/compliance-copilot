const BASE = "";

export type Usage = {
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
};

export type Step = {
  id: number;
  seq: number;
  name: string;
  kind: "llm" | "tool" | "deterministic" | "gate";
  status: "running" | "ok" | "error" | "skipped";
  model?: string | null;
  effort?: string | null;
  usage?: Usage | null;
  cost_usd?: number | null;
  output?: Record<string, unknown> | null;
  error?: string | null;
};

export type Obligation = {
  id: number;
  actor: string;
  modality: "must" | "should" | "may";
  statement: string;
  trigger_conditions: string[];
  // How to read the list above: every condition, or any one of them.
  trigger_logic: "all" | "any";
  evidence_required: string[];
  // Two questions, not one: can an agent find the artefact, and can it
  // reach the verdict alone. The second implies the first.
  trigger_detectable: boolean;
  evidence_in_code: boolean;
  machine_decidable: boolean;
  // Decidable with WHAT: the weakest evidence that settles the duty, ordered
  // source < dom < runtime. Null exactly when the duty is not decidable.
  decidable_with: "source" | "dom" | "runtime" | null;
  // Why not, when not. Diagnostic: it makes the extractor's refusal as
  // arguable as the gold set's decision_rules make an acceptance.
  undecidable_because: string | null;
  confidence: number;
  // The verbatim span the obligation was drawn from. This is the thing a
  // reader checks the clause against, so the UI shows it rather than
  // asking them to take the attribution on trust.
  quote: string | null;
  quote_grounded: boolean | null;
  critic_verdict: string | null;
  critic_notes: string | null;
  clause_ref: string;
  clause_title: string;
  level: string | null;
  url: string;
  human_verdict: string | null;
  human_rationale: string | null;
};

/** One line the deterministic search matched, with where it was. */
export type Evidence = {
  file: string;
  line: number;
  text: string;
  // Which question the pattern was asked: whether the clause governs anything
  // here at all, whether something breaches it, or whether something meets it.
  finds: "scope" | "breach" | "compliance";
  what: string;
};

/** A citation the model offered, and whether it survived the grounding check.
 *  `grounded: false` means the snippet is not in the file it named. */
export type FindingCitation = {
  file: string;
  snippet: string;
  grounded: boolean;
  /** Where the snippet starts, 1-based. Null when the model reflowed the
   *  quote across line breaks — it is still grounded, just not pinned. */
  line?: number | null;
  /** Built by the server at read time: the page itself at the dom tier, an
   *  editor link at the source tier. Null for a citation that is not
   *  grounded, since there may be nothing there to open. */
  url?: string | null;
};

/**
 * The human ruling that stands over a finding.
 *
 * A decision points at a finding id and a re-run makes a new finding, so
 * until migration 009 a waiver expired on the next audit. It now follows the
 * finding's SUBJECT — this repository, this duty — which means a ruling
 * arrives here having been recorded against evidence somebody read at some
 * earlier point.
 *
 * `carried` and `evidence_changed` are how the UI avoids the harm that makes
 * this worth doing carefully: a stale waiver rendered as authoritative would
 * suppress a real breach under someone else's name.
 */
export type Decision = {
  verdict: string;
  rationale: string;
  decided_by: string;
  // Which finding carries the signature, and which run produced it. A reader
  // who disagrees has to be able to go and read what that person saw.
  finding_id: number;
  run_id: number;
  // False when the ruling was recorded against this very finding.
  carried: boolean;
  same_revision: boolean;
  // True when this run cites different lines than the ruling was made on.
  // The ruling still stands; it has not been confirmed against what is here.
  evidence_changed: boolean;
};

/**
 * What one repository does about one obligation.
 *
 * Everything below the verdict is there so a reader can disagree with it: the
 * patterns that ran, over how many files, what was pre-registered to follow
 * from matching nothing, and the lines that matched. A verdict nobody can
 * re-derive is an assertion.
 */
export type Finding = {
  id: number;
  run_id: number;
  obligation_id: number;
  /** A path at the source tier, a base URL at the dom tier: the audited
   *  target's identity, and what a human ruling attaches to. */
  repo: string;
  revision: string | null;
  /** DOM tier: when the page was rendered. Null at the source tier,
   *  where `revision` answers the same question. */
  captured_at?: string | null;
  applies: boolean;
  verdict: "satisfied" | "violated" | "needs_human" | "not_applicable";
  reasoning: string;
  // Fixed BEFORE the search ran. A verdict resting on absence cannot be
  // grounded by citation — there is nothing to quote — so this plus a
  // re-runnable search is what stands in for one.
  absence_means: string;
  what_would_breach: string;
  // False when the judge overruled the prediction. Not a fault: the planner
  // never saw the repository.
  agrees_with_prediction: boolean;
  patterns: { regex: string; what: string; finds: string }[];
  files_searched: number;
  hit_count: number;
  // What decides `applies`, counted apart from the rest.
  scope_hits: number;
  // Mean overlap of the hit sets from independently drawn plans. Low means
  // this verdict depended on which draw came back.
  plan_agreement: number | null;
  evidence: Evidence[];
  citations: FindingCitation[];
  citations_grounded: boolean;
  created_at: string;
  statement: string;
  decidable_with: string | null;
  clause_ref: string;
  clause_title: string;
  level: string | null;
  clause_url: string;
  // Kept under their original names: a direct ruling reads exactly as it
  // always did. `decision` is the same ruling with what qualifies it.
  human_verdict: string | null;
  human_rationale: string | null;
  human_decided_by: string | null;
  decision: Decision | null;
};

// ── comparing two audit runs ─────────────────────────────────────────────────

/** One run's half of a compared obligation. */
export type DiffSide = {
  finding_id: number;
  verdict: Finding["verdict"];
  applies: boolean;
  reasoning: string;
  hit_count: number;
  scope_hits: number;
  files_searched: number;
  citations: number;
  fabricated: number;
  plan_agreement: number | null;
};

/** How one obligation's verdict changed.
 *
 *  Two axes, deliberately not collapsed into one. `worse` and `better` rank
 *  severity, between verdicts that exist; `sideways` is a change between two
 *  equally settled ones — satisfied and not_applicable — which is a change of
 *  scope, not of health. `unsettled` and `settled` are the other axis: whether
 *  the tool managed to reach a verdict at all. A referral is not a mild
 *  breach, so it is not on the severity ladder. */
export type DiffMove =
  | "worse"
  | "unsettled"
  | "settled"
  | "better"
  | "sideways"
  | "added"
  | "dropped"
  | "same";

export type DiffRow = {
  obligation_id: number;
  clause_ref: string;
  clause_title: string;
  clause_url: string;
  level: string | null;
  statement: string;
  moved: DiffMove;
  before: DiffSide | null;
  after: DiffSide | null;
  // The ruling over this obligation in this repository, from whichever run
  // recorded it, qualified against the later finding — the one being read.
  decision: Decision | null;
};

/** What a run audited, as opposed to what it found. */
export type Audited = {
  run: number;
  repo: string | null;
  captured_at?: string | null;
  revision: string | null;
  /** The pages a DOM capture covered; null at the source tier. */
  routes?: string[] | null;
  configuration: string | null;
  source_run: number | null;
  tier: string | null;
  obligations: number | null;
  findings: number | null;
};

/**
 * What changed between two audit runs.
 *
 * `comparable` is the half that stops this from being a lie. A verdict can
 * move because the code changed, because the audit configuration changed, or
 * because the model answered the same question twice and disagreed with
 * itself — and only the first is drift. The caveat is the server's own
 * sentence about which of those happened; render it, do not summarise it.
 */
export type RunDiff = {
  before: Audited;
  after: Audited;
  comparable: {
    same_repo: boolean;
    same_revision: boolean;
    same_configuration: boolean;
    // Did the two runs capture the same pages? Only deep links made this
    // question real: while the DOM tier had one state to look at, every
    // route list was ["/"].
    same_routes: boolean;
    attributable_to:
      | "code"
      | "configuration"
      | "coverage"
      | "code_and_configuration"
      | "nothing"
      | "different_repository";
    caveat: string | null;
  };
  summary: Record<DiffMove | "unstable", number>;
  rows: DiffRow[];
};

export const getDiff = (before: number, after: number) =>
  json<RunDiff>(`/api/findings/diff?before=${before}&after=${after}`);

export type Stats = {
  clauses: number;
  obligations: number;
  evidence_in_code: number;
  machine_decidable: number;
  // The subset settleable from a checkout alone, with no rendered page.
  decidable_from_source: number;
  // Breakdowns, not totals: "77 undecidable" is a number you can do nothing
  // with, and "23 need evidence this product cannot reach" is a roadmap.
  by_tier: Record<string, number>;
  by_reason: Record<string, number>;
  critic_rejected: number;
  decisions: number;
};

export type RunEvent = {
  type:
    | "run.started"
    | "run.progress"
    | "run.finished"
    | "step.started"
    | "step.finished"
    | "step.replay"
    | "replay.done";
  run_id: number;
  step_id?: number;
  message?: string;
  status?: string;
  // The server sends these as null (not absent) on a terminal run.finished.
  result?: Record<string, unknown> | null;
  error?: string | null;
  run_cost_usd?: number;
} & Partial<Step>;

/** The server's own sentence, not its JSON envelope.
 *
 *  The diff endpoint refuses two comparisons it cannot answer honestly, and
 *  each refusal says what to do instead. Rendering that as
 *  `409 {"detail":"..."}` throws away the only part worth reading. */
async function explain(response: Response): Promise<string> {
  const body = await response.text();
  try {
    const parsed = JSON.parse(body) as { detail?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch {
    // Not JSON. Fall through to the raw body, which is better than nothing.
  }
  return `${response.status} ${body}`;
}

/** The shared token for the three endpoints that do something.
 *
 *  This is a LOCAL tool and the token is a build-time value, so it ships in
 *  the bundle: anyone who can open the page can read it. That is honest for
 *  what it defends against — a process on this machine, or anything that can
 *  reach the port, starting audits that bill an API key — and useless
 *  against someone who can already load the app. A deployment that serves
 *  this page to people who should not spend money needs a user model, which
 *  docs/spec/07 still lists as unbuilt. */
const TOKEN = import.meta.env.VITE_API_TOKEN ?? "";

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) throw new Error(await explain(response));
  return response.json() as Promise<T>;
}

export const getStats = (run?: number | null) =>
  json<Stats>(run == null ? "/api/stats" : `/api/stats?run=${run}`);

export type RunSummary = {
  id: number;
  // 'ingest_wcag' produces obligations; 'audit_repo' produces findings. The
  // picker has to tell them apart, because they are counted differently and
  // the trace is the only thing they have in common.
  workflow: string;
  status: string;
  started_at: string;
  input?: { repo?: string; source_run?: number; tier?: string } | null;
  /** Why a run ended badly. `failed` means the workflow raised; `interrupted`
   *  means the process executing it went away, which is a different thing to
   *  tell somebody. */
  error?: string | null;
  result?: {
    /** A COUNT for an ingest run and a LIST of ids for an interview, which
     *  is why every reader has to narrow it. Declaring it `number` is what
     *  let the run picker print "run 158 · 1354,1355,1356,… obligations". */
    obligations?: number | number[];
    /** Workflow B. */
    applies?: number;
    candidates?: number;
    questions_asked?: number;
    ruled_out?: number;
    configuration?: string;
    findings?: number;
    violated?: number;
    needs_human?: number;
    satisfied?: number;
    not_applicable?: number;
    repo?: string;
    revision?: string | null;
    fabricated_citations?: number;
  } | null;
};

/** Newest first. The UI defaults to the newest finished one, because nothing
 *  supersedes an obligation across runs: unfiltered, every clause comes back
 *  once per ingest and a reader cannot tell which rows are current. */
export const listRuns = () => json<RunSummary[]>("/api/runs?limit=50");

export const listObligations = (params: {
  level?: string;
  evidence?: boolean;
  decidable?: boolean;
  tier?: string;
  reason?: string;
  run?: number | null;
}) => {
  const query = new URLSearchParams();
  if (params.level) query.set("level", params.level);
  if (params.evidence !== undefined) query.set("evidence", String(params.evidence));
  if (params.decidable !== undefined) query.set("decidable", String(params.decidable));
  if (params.tier) query.set("tier", params.tier);
  if (params.reason) query.set("reason", params.reason);
  if (params.run != null) query.set("run", String(params.run));
  return json<Obligation[]>(`/api/obligations?${query}`);
};

export const listFindings = (params: {
  run?: number | null;
  verdict?: string;
  grounded?: boolean;
}) => {
  const query = new URLSearchParams();
  if (params.run != null) query.set("run", String(params.run));
  if (params.verdict) query.set("verdict", params.verdict);
  if (params.grounded !== undefined) query.set("grounded", String(params.grounded));
  return json<Finding[]>(`/api/findings?${query}`);
};

/** Audit a target against an ingest run's obligations.
 *
 *  `repo` is the audited target and what it means depends on the tier. At
 *  `source` it is a path resolved under AUDIT_ROOT, which defaults to this
 *  project — so `../frontend` works out of the box and `/etc` does not. At
 *  `dom` it is a base URL, checked against AUDIT_ORIGINS, and `routes` says
 *  which pages to render. `runtime` is refused by the server: nothing drives
 *  a page, and a tier that is accepted but uncollectable spends money
 *  auditing the wrong thing. */
export const startAudit = (body: {
  source_run: number;
  repo: string;
  tier?: string;
  routes?: string[] | null;
  limit?: number | null;
  plan_samples?: number;
}) =>
  json<{ run_id: number }>("/api/audit", {
    method: "POST",
    body: JSON.stringify(body),
  });

/** The four verdicts the database accepts. Append-only: a decision is never
 *  edited, so changing your mind means recording another one. */
export const DECISION_VERDICTS = [
  "accepted",
  "rejected",
  "waived",
  "false_positive",
] as const;

export type DecisionVerdict = (typeof DECISION_VERDICTS)[number];

/**
 * Record a human judgement over an obligation or a finding.
 *
 * This endpoint has existed since the first migration and nothing in the UI
 * called it until 2026-11-27, which meant the product's fifth principle —
 * human decisions outrank the model — was true of the database and false of
 * the only thing anyone looks at.
 *
 * `subject_type` was hardcoded to "obligation" for a day after that, because
 * findings did not exist as rows yet. The schema has accepted 'finding' since
 * 001; it is a parameter now that there is something to point it at.
 */
export const recordDecision = (body: {
  subject_type: "obligation" | "finding";
  subject_id: number;
  verdict: DecisionVerdict;
  rationale: string;
  decided_by: string;
  ticket_ref?: string | null;
}) =>
  json<{ id: number; decided_at: string }>("/api/decisions", {
    method: "POST",
    body: JSON.stringify(body),
  });

export const startIngest = (limit: number | null) =>
  json<{ run_id: number }>("/api/ingest/wcag", {
    method: "POST",
    body: JSON.stringify({ limit }),
  });

/** Subscribe to a run's live trace. Returns an unsubscribe function. */
export function subscribeToRun(runId: number, onEvent: (event: RunEvent) => void) {
  const source = new EventSource(`${BASE}/api/runs/${runId}/events`);
  source.onmessage = (message) => onEvent(JSON.parse(message.data) as RunEvent);
  source.onerror = () => source.close();
  return () => source.close();
}

// ── workflow B: the applicability interview ──────────────────────────────────

export type AssessmentQuestion = {
  id: number;
  seq: number;
  question: string;
  /** "why are you asking?" — the clause reasoning behind it. */
  rationale: string;
  /** The condition phrases this one question stands for, verbatim from the
   *  obligations. It is how a reader checks the grouping. */
  asks_about: string[];
  governs: number[];
  answer?: string | null;
  eliminated?: number[];
};

export type AssessmentLive = {
  id: number;
  ref: string;
  statement: string;
  trigger_conditions: string[];
};

export type Assessment = {
  id: number;
  run_id: number;
  source_run: number;
  scope: string;
  complete: boolean;
  candidates: number;
  live: AssessmentLive[];
  question: AssessmentQuestion | null;
  answered: AssessmentQuestion[];
};

export type AssessmentTurn = {
  assessment_id: number;
  run_id?: number;
  status?: string;
  question?: AssessmentQuestion;
  /** Present instead of `question` once the interview is over. */
  applies?: number;
  ruled_out?: number;
  questions_asked?: number;
};

export const startAssessment = (source_run: number, scope: string) =>
  json<AssessmentTurn>("/api/assessments", {
    method: "POST",
    body: JSON.stringify({ source_run, scope }),
  });

export const getAssessment = (id: number) =>
  json<Assessment>(`/api/assessments/${id}`);

export const answerAssessment = (id: number, question_id: number, answer: string) =>
  json<AssessmentTurn>(`/api/assessments/${id}/answers`, {
    method: "POST",
    body: JSON.stringify({ question_id, answer }),
  });
