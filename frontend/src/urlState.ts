import { useCallback, useEffect, useState } from "react";

/**
 * The view, in the address bar.
 *
 * Two reasons, and the second is the one that paid for this.
 *
 * The ordinary one: a reader who has filtered down to the AA duties nobody
 * can decide should be able to send that page to somebody.
 *
 * The other is that this app is audited by its own DOM tier, and a tier that
 * renders a URL can only ever see the states a URL can name. Before this, a
 * single-page app offered it exactly one — whatever the default happened to
 * be — and run 76 could not confirm a fix to a control that renders only
 * when an ingest run is selected, because no URL selected one. The judge
 * said so itself, about the only trace of the element left on the page:
 * "That describes a select from another run and is not present in this
 * capture." Every state named here is a state the auditor can now be
 * pointed at.
 *
 * Three rules keep the vocabulary honest.
 *
 * **The URL carries what is being READ, never what is about to be RUN.**
 * The audit form's base URL, routes, tier and limit stay out of it. A link
 * that pre-loads a host for this server to fetch is not a view; it is a
 * request wearing a view's clothes, and this endpoint has no authentication
 * in front of it. A disclosure's open/closed state IS view state — it
 * decides what is on the page — so that part of a form is addressable and
 * its values are not.
 *
 * **A default is absent.** `/` and `/?level=` are the same page, so a link
 * carries only what somebody chose, and "has the view moved" is a string
 * comparison.
 *
 * **A choice is addressable; a fallback is not.** The run picker defaults to
 * the newest finished run, which is a different run tomorrow. Writing that
 * into the URL would mint links that rot. The default stays in React state
 * and only a choice reaches the address bar.
 *
 * Names here follow the UI labels rather than the API's parameters, because
 * this is the address of a view and not a call: `decidable_with` is what the
 * select says, though `/api/obligations` calls it `tier` — a name already
 * spoken for, by the evidence tier an audit runs at.
 */

export type View = {
  /**
   * Three states, as in the component this replaced. `undefined` means
   * nobody has chosen, so the run list picks; `null` means every run,
   * stacked; a number means that run.
   */
  run: number | null | undefined;
  level: string;
  decidable: boolean;
  decidableWith: string;
  blockedBy: string;
  verdict: string;
  /** The earlier run in the comparison. Present also means "panel open". */
  compare: number | null;
  /** Guided flow or the dense one. Three states, not two: `null` means the
   *  link did not say, so the reader's own remembered preference decides.
   *  An explicit choice is addressable — a link to the dense view opens the
   *  dense view for whoever you send it to — while the preference is a
   *  fallback and stays in localStorage, by the same rule that keeps the run
   *  picker's "newest finished run" out of the URL. */
  expert: boolean | null;
  /** The audit form's disclosure. */
  audit: boolean;
  /** The applicability interview being read. A question and what it has
   *  ruled out so far is state someone sends to a colleague; the scope box
   *  is about to be RUN, so it stays out of the URL like the audit form's. */
  assess: number | null;
  /**
   * The id of the one card whose decision form is open — an obligation or a
   * finding, according to which panel is showing. That form is a fieldset of
   * radios, two text inputs and a submit button that the DOM tier could not
   * see at all while every card was collapsed.
   */
  decide: number | null;
};

export const DEFAULT_VIEW: View = {
  run: undefined,
  level: "",
  decidable: false,
  decidableWith: "",
  blockedBy: "",
  verdict: "",
  compare: null,
  expert: null,
  audit: false,
  assess: null,
  decide: null,
};

const LEVELS = ["A", "AA", "AAA"];
const TIERS = ["source", "dom", "runtime"];
const VERDICTS = ["violated", "needs_human", "satisfied", "not_applicable"];

/** A value outside its vocabulary is dropped, not passed through.
 *
 *  A `<select>` holding a value none of its options carry renders blank and
 *  filters to nothing, so a mistyped URL would show an empty page under a
 *  control that looks unset. Falling back to the default is the honest
 *  reading of a parameter that names no state. */
function oneOf(value: string | null, allowed: string[]): string {
  return value !== null && allowed.includes(value) ? value : "";
}

function asRun(value: string | null): number | null | undefined {
  if (value === null) return undefined;
  if (value === "all") return null;
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined;
}

function asId(value: string | null): number | null {
  const parsed = Number(value);
  return value !== null && Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

export function readView(search: string): View {
  const query = new URLSearchParams(search);
  return {
    run: asRun(query.get("run")),
    level: oneOf(query.get("level"), LEVELS),
    decidable: query.get("decidable") === "1",
    decidableWith: oneOf(query.get("decidable_with"), TIERS),
    // Blocker reasons are extraction output, not a fixed vocabulary, so
    // there is nothing here to check one against. An unknown reason filters
    // to zero rows, which is the truthful answer to the question it asks.
    blockedBy: query.get("blocked_by") ?? "",
    verdict: oneOf(query.get("verdict"), VERDICTS),
    compare: asId(query.get("compare")),
    expert:
      query.get("view") === "expert"
        ? true
        : query.get("view") === "guided"
          ? false
          : null,
    audit: query.get("audit") === "1",
    assess: asId(query.get("assess")),
    decide: asId(query.get("decide")),
  };
}

/** The query string for a view, `""` when it is the default.
 *
 *  Insertion order is fixed, so one state has exactly one address. That is
 *  not tidiness: a DOM capture is keyed by its route string, so two spellings
 *  of the same page would be two documents in the evidence and a citation
 *  against one would not resolve against the other. */
export function writeView(view: View): string {
  const query = new URLSearchParams();
  if (view.run !== undefined) {
    query.set("run", view.run === null ? "all" : String(view.run));
  }
  if (view.level) query.set("level", view.level);
  if (view.decidable) query.set("decidable", "1");
  if (view.decidableWith) query.set("decidable_with", view.decidableWith);
  if (view.blockedBy) query.set("blocked_by", view.blockedBy);
  if (view.verdict) query.set("verdict", view.verdict);
  if (view.compare !== null) query.set("compare", String(view.compare));
  if (view.expert !== null) query.set("view", view.expert ? "expert" : "guided");
  if (view.audit) query.set("audit", "1");
  if (view.assess !== null) query.set("assess", String(view.assess));
  if (view.decide !== null) query.set("decide", String(view.decide));
  const text = query.toString();
  return text ? `?${text}` : "";
}

/**
 * The view, and one way to move it.
 *
 * The URL is a projection of the state rather than a second copy of it: the
 * effect writes whatever the view currently is, so there is no path on which
 * the two can disagree. On first paint that also rewrites a URL carrying
 * junk — `?level=XYZ` becomes `/` — so the address bar names the state
 * actually on screen, which is the one property the DOM tier depends on.
 */
export function useView(): [View, (patch: Partial<View>) => void] {
  const [view, setView] = useState<View>(() => readView(window.location.search));

  useEffect(() => {
    const search = writeView(view);
    if (search === window.location.search) return;
    // replaceState, not push: these are refinements of one page, and a Back
    // button that undoes a dropdown is worse than no Back button at all.
    window.history.replaceState(null, "", search || window.location.pathname);
  }, [view]);

  // Nothing here pushes a history entry, so this fires only when the browser
  // navigates on its own — the reader editing the address bar, or arriving
  // back at this page. Cheap, and it closes the one gap where the URL and
  // the view could part company.
  useEffect(() => {
    const onPop = () => setView(readView(window.location.search));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const change = useCallback((patch: Partial<View>) => {
    setView((current) => ({ ...current, ...patch }));
  }, []);

  return [view, change];
}
