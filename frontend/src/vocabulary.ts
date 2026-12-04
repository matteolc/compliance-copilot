/**
 * The words the app says out loud, and the words it means underneath.
 *
 * Every label here was a domain term first. "Obligation", "clause",
 * "ingest", "decidable", "scope hits" are precise and they are what the
 * schema, the spec and the API are built on — and a person opening this for
 * the first time does not have any of that. The feedback that produced this
 * file was exactly that: a reader could not tell what to do, where results
 * would appear, or what was happening.
 *
 * So the UI speaks plainly and keeps the technical term one hover away. The
 * rule is NOT that the jargon is wrong: it is that the first reading should
 * not require it, and the second reading should still be able to find it,
 * because the technical term is what the docs, the API and the database all
 * use and a reader who learns it can go deeper.
 *
 * `term()` returns both so a component can render the plain word with the
 * precise one as its title.
 */

export type Term = { plain: string; technical: string; meaning: string };

export const TERMS = {
  obligation: {
    plain: "requirement",
    technical: "obligation",
    meaning: "One duty pulled out of the standard — something you must do.",
  },
  clause: {
    plain: "section",
    technical: "clause",
    meaning: "A numbered section of WCAG, like 1.4.3 Contrast (Minimum).",
  },
  ingest: {
    plain: "read the standard",
    technical: "ingest",
    meaning: "Fetch WCAG and extract the requirements from it.",
  },
  finding: {
    plain: "result",
    technical: "finding",
    meaning: "What one repository does about one requirement.",
  },
  assessment: {
    plain: "which apply to you",
    technical: "assessment",
    meaning:
      "A short interview that rules out requirements your product cannot breach.",
  },
  machine_decidable: {
    plain: "can be checked automatically",
    technical: "machine decidable",
    meaning:
      "A reviewer could settle this by reading code or a rendered page, with no judgement call.",
  },
  trigger_conditions: {
    plain: "applies when",
    technical: "trigger conditions",
    meaning: "The requirement only bites if these are true of your product.",
  },
  evidence_required: {
    plain: "what to look for",
    technical: "evidence required",
    meaning: "What would show whether you meet it.",
  },
  actor: {
    plain: "whose job",
    technical: "actor",
    meaning: "Who the standard puts this duty on.",
  },
} as const satisfies Record<string, Term>;

/** What a verdict means, said out loud. */
export const VERDICT = {
  violated: { plain: "problem", hint: "We found something that breaks this." },
  satisfied: { plain: "met", hint: "We checked and it looks met." },
  needs_human: {
    plain: "needs a person",
    hint: "We found the evidence but settling it is a judgement call.",
  },
  not_applicable: {
    plain: "doesn't apply",
    hint: "Nothing in this repository is governed by it.",
  },
} as const;

/** What it takes to check a requirement. */
export const EVIDENCE = {
  source: { plain: "the code", hint: "Readable in the repository itself." },
  dom: { plain: "a rendered page", hint: "Needs the page actually drawn in a browser." },
  runtime: {
    plain: "a page you click through",
    hint: "Needs someone or something to drive the page.",
  },
} as const;

export function verdictLabel(verdict: string): string {
  return (VERDICT as Record<string, { plain: string }>)[verdict]?.plain
    ?? verdict.replace(/_/g, " ");
}

export function evidenceLabel(tier: string | null): string {
  if (!tier) return "—";
  return (EVIDENCE as Record<string, { plain: string }>)[tier]?.plain ?? tier;
}
