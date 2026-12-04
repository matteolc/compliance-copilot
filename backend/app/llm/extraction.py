"""Workflow A — turning regulation prose into a structured obligation graph.

Three model steps with different effort, one model:

  extract  effort=low   high volume, schema-bound, one call per clause
  critique effort=high  low volume, judgement; only on flagged or sampled items
  link     effort=high  low volume, reasoning over candidate pairs

Every prompt below is split into a CACHED system block (byte-stable, so the
prefix cache hits across all 86 clauses) and a volatile user block (the clause).
Putting the clause in the system prompt would silently destroy the cache.
"""

import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..corpus.wcag import Clause

# ─────────────────────────────────── actors ───────────────────────────────────

# A closed vocabulary, enforced by the schema exactly as `modality` already is.
# Free text let the model drift between "web content author" and "web page
# author" for the same party — 18 of one and 6 of the other across two runs of
# the same five clauses — which makes the graph impossible to group or filter
# by actor. That drift is noise, not signal, and an enum removes it by
# construction instead of by asking the prompt nicely.
#
# `other` is the escape hatch, so a clause that genuinely binds someone new is
# recorded as such rather than forced into the wrong bucket. `other` appearing
# often is the signal to extend this list, not to widen the field.
#
# A second instrument gets its own vocabulary: these names are WCAG's.
ACTORS = ("web content author", "user agent", "authoring tool", "other")

# What an agent must be able to look at to settle a duty. Ordered weakest
# first, and the order is load-bearing in both directions: the extractor is
# asked for the WEAKEST tier that settles the rule, and workflow C selects what
# it can run with the access it has. The Postgres enum in migration 006 is
# declared in this same order so `decidable_with <= 'dom'` means what it reads
# like.
#
# Deliberately not a fourth tier for audio, video or image analysis. Those are
# mechanical too, and this product cannot do them: a rule needing one makes the
# duty not decidable here, which is a statement about our reach and not about
# the check. Adding that tier later is how this list grows.
EVIDENCE_TIERS = ("source", "dom", "runtime")

EvidenceTier = Literal["source", "dom", "runtime"]

# Why a duty cannot be settled by an agent. The mirror of the gold set's
# `decision_rules`: that field makes a human's "yes, decidable" arguable, and
# this one makes the extractor's "no" arguable. Diagnostic — nothing grades it
# and nothing is constrained by it, because a field that forced the refusals to
# be consistent would answer the question it exists to ask.
#
# They are not degrees of the same thing. Each points at different work:
# enumerability is a limit of the product, a missing association is a better
# rule waiting to be written, an unevaluable exception is a human in the loop.
UNDECIDABLE_REASONS = (
    "instances_not_enumerable",
    "judgement_required",
    "exception_not_evaluable",
    "association_not_mechanical",
    "evidence_outside_reach",
    "no_rule",
    "other",
)

UndecidableReason = Literal[
    "instances_not_enumerable",
    "judgement_required",
    "exception_not_evaluable",
    "association_not_mechanical",
    "evidence_outside_reach",
    "no_rule",
    "other",
]

# ───────────────────────────────── extraction ─────────────────────────────────

EXTRACT_SYSTEM = """\
You extract structured obligations from accessibility and compliance standards.

An OBLIGATION is a single duty placed on a single actor. Decompose compound
requirements: a clause that binds authors to do X and also to do Y yields two
obligations, not one.

For each obligation produce:

- actor: who is bound. Choose exactly one of: web content author, user agent,
  authoring tool, other. Nearly every success criterion binds the web content
  author; pick "other" only where the clause plainly binds a party none of the
  rest covers, and name that party in notes. Do not invent organisational roles
  and do not coin a new wording for a party already in the list.
- modality: must | should | may. Normative requirements in WCAG success criteria
  are "must" — a success criterion is a conformance requirement, not advice.
  Use "should" only for advisory text and "may" only for explicit permissions.
- statement: one sentence, imperative, self-contained. A reader who has not seen
  the clause must understand what to do.
- trigger_conditions: the circumstances under which this obligation applies, one
  per entry. Exceptions listed in the clause belong here, phrased as conditions.
  Empty list means it always applies. Never join alternatives into a single
  entry with "or" — give one entry each and say so in trigger_logic.
- trigger_logic: "all" if every trigger condition must hold for the obligation
  to apply, "any" if one of them is enough. A list of alternative situations
  ("pure decoration" / "used only for visual formatting" / "not presented to
  users") is "any". A condition and its qualifier ("is a media alternative for
  text" / "is clearly labeled as such") is "all". With no conditions or one,
  use "all".
- evidence_required: what artefact would demonstrate compliance, one per entry.
  Prefer things that can be found in a codebase or a rendered page.
- trigger_detectable: could an agent tell, by reading the repository or the
  rendered DOM, that this duty APPLIES to what it is looking at?

  trigger_conditions holds two kinds of entry, and only one of them is this
  question:

    SCOPE      does the clause govern this content at all?
               "the content sets a time limit", "the page embeds a video",
               "the content presents a status message"
    EXCEPTION  is this particular instance excused? usually a negated entry,
               usually the clause's own "except", "unless" or "other than"
               "the text is not pure decoration", "the restriction is not
               essential", "the text is not part of a logo"

  Answer on the SCOPE entries alone. If there are none — every entry is an
  exception, or the list is empty — the duty always applies, and this is true.

  For a scope entry the question is WHERE THE CONDITION LIVES, not how hard it
  would be to look. Reading code is the agent's job, so "you would have to
  inspect the source to know" is not a reason to answer false. A condition
  about what the content does or contains is written in the code that does it,
  and is therefore detectable: it embeds a video, it sets a timer, it renders
  a form, it calls an API.

  An exception you cannot evaluate does NOT make this false. It does not stop
  an agent knowing the duty is in play — it stops it being sure the duty was
  breached, and machine_decidable is where that belongs. A clause with a
  mechanical scope and judgement-laden exceptions is detectable, has evidence
  in code, and is often not decidable. That combination is normal and correct;
  reporting it as undetectable puts the whole clause out of scope and is how an
  audit silently shrinks.

  False only when the SCOPE itself lives somewhere a repository is not:
    a judgement about the content    "the text requires reading ability above
                                      lower secondary education level"
    a fact the code does not record  what a server decides at runtime, what a
                                      user has agreed to, what is true offline
- evidence_in_code: could an agent FIND AND QUOTE the artefact that bears on
  this duty, by reading source or the rendered DOM? A caption track, an alt
  attribute, a contrast value, a focus style, a pointer handler. True even when
  deciding whether the artefact is GOOD needs a person. False when nothing in a
  repository speaks to the duty at all — a staff training obligation, a policy
  that exists only on paper.
- machine_decidable: could an agent reach a defensible FAILURE verdict on its
  own? Work it out in this order, and do not skip to the answer:

    1. Write the failing condition as a concrete rule over things a program can
       read: an element, an attribute, a computed style, a numeric threshold, a
       geometric relation, a call site.
    2. If no such rule can be written, this is false.
    3. If one can, ask whether two careful reviewers running that rule on the
       same page would reach the same verdict. If yes, this is true.

  True, each with the rule that settles it:
    contrast ratio of at least 4.5:1  -> compute it from the computed styles
    a non-empty <title> element exists
    every <img> carries an alt attribute  -> presence, not wording
    no part of the focused component is clipped by another element
    no handler fires on pointerdown with no abort or undo path

  False, and why:
    "the alt text describes the image"  -> describes is a judgement
    "the captions are accurate"         -> needs the audio, not the markup
    "the language is as simple as possible"

  Two things this does NOT mean. A word like "appropriate", "essential" or
  "equivalent" in the clause does not decide this by itself — ask what the rule
  would be first. Many criteria state a judgement-laden goal that a mechanical
  condition still settles in the clear cases: 2.4.2 asks for a title that
  describes the page's purpose, and "a non-empty <title> exists" catches the
  real failure. Mark that true.

  And it does not mean an agent can certify compliance. A rule that reliably
  detects the clear failures is enough, even when passing it does not prove the
  duty is met. Detecting violations is the job; evidence_in_code carries
  whatever a person still has to look at.

  machine_decidable requires BOTH of the questions above to be true. An agent
  that cannot tell the duty applies cannot report it breached, and one that
  cannot find the artefact has nothing to judge. If you answered false to
  either, answer false here — and say which one in notes, because "the rule is
  fine but the trigger is invisible" and "there is no rule" are different
  problems with different fixes.

  These two are not independent. A duty you can decide is necessarily one you
  can find evidence for, so machine_decidable true requires evidence_in_code
  true. The common and useful case is evidence_in_code true with
  machine_decidable false: an agent collects the caption track and the human
  decides whether the captions are any good.
- decidable_with: ONLY when machine_decidable is true, and null otherwise.
  Which evidence does the rule you wrote in step 1 actually need? This does not
  reopen the answer above — it asks what running that rule costs, not whether
  it can be run.

    source   the repository's files are enough: a template, a call site, a
             manifest, a config value, a stylesheet rule as authored
    dom      the page must be rendered first: computed styles, the accessible
             tree, geometry — anything that depends on what the CSS resolves to
    runtime  the page must be driven: move focus and see where it lands, wait
             for a timer, fire the state change and watch what updates

  Answer with the WEAKEST tier that settles it. A rule you could run over the
  source is source, even though a browser could run it too. A contrast ratio is
  dom: the authored colour may be a variable and the adjacent colour is
  whatever paints behind it. An alt attribute's presence is source. A keyboard
  trap is runtime.

  If the rule needs more than these three — an audio track, a video frame, a
  corpus of human judgements — it is outside this agent's reach. Go back and
  answer machine_decidable false, and say in notes what the rule would have
  needed. That is a limit of this product, not a claim that the check is
  impossible.
- undecidable_because: ONLY when machine_decidable is false, and null
  otherwise. What exactly stopped you? Do not re-argue the answer here; name
  the obstacle, and pick the one that would have to be removed FIRST.

    instances_not_enumerable
        You cannot build the list of things this duty governs. They are
        identifiable only by the artefact the duty asks for, so a breach
        leaves nothing behind to find. A status message nobody marked up is
        not findable as a status message. Not the same as an undetectable
        trigger: the duty plainly applies to the ones you CAN see — it is the
        ones you cannot see that are the problem.

    judgement_required
        You can find every instance and every artefact, and whether the
        artefact is GOOD ENOUGH is a human reading. Is this alternative
        equivalent, is this description accurate, is this label meaningful.

    exception_not_evaluable
        The scope is mechanical and the clause grants an exception that is
        not: "unless essential", "where a particular presentation is
        required". You could find every candidate and still not know which
        ones are excused.

        Only when the exception reaches the CLEAR failures. Ask whether the
        rule still catches an obvious breach. A pointer target of 10 by 10
        CSS pixels with nothing near it fails 2.5.8 whatever the spacing
        exception says — so 2.5.8 is decidable and this is the wrong reason
        for it. Compare 1.3.4, where the content IS locked to one orientation
        and whether that is "essential" is the entire remaining question:
        there the exception reaches every case, and this reason is right.

        The mere presence of an exception is not enough. If that is why you
        came here, go back — machine_decidable is true.

    association_not_mechanical
        Both halves are findable and relating them is the semantic step —
        knowing that THIS control pauses THAT animation, that THIS label
        belongs to THAT input.

    evidence_outside_reach
        A rule exists and runs on evidence this agent does not have: an audio
        track, a video frame, an image's content, a server's behaviour. See
        decidable_with for what it does have.

    no_rule
        No mechanical failing condition can be written at all. The clause
        states a goal and nothing in a repository stands in for it.

    other
        None of these fits. Say what it is in notes — `other` appearing often
        means this list needs extending, not that the field should be vaguer.
- confidence: 0.0-1.0, your own calibration on whether this is a faithful
  reading of the clause.
- quote: a VERBATIM span copied from the clause body that supports this
  obligation. Copy exactly, including punctuation. Do not paraphrase. This is
  checked programmatically against the source text.
  The span must contain the words that IMPOSE the duty, not merely name its
  subject. For "Color is not used as the only visual means of conveying
  information, indicating an action", a quote of "indicating an action" names
  a purpose and imposes nothing; quote "Color is not used as the only visual
  means of ... indicating an action" instead. When you split one sentence into
  several obligations, each quote still carries the operative words, so several
  obligations may quote overlapping spans. That is correct and expected.

Rules:
- Ground everything in the clause text you are given. Never import knowledge
  about the standard from memory, and never cite a clause you were not shown.
- If the clause is a definition, a note, or editorial matter rather than a
  requirement, return an empty obligations list and say so in notes.
- Prefer fewer, sharper obligations over many overlapping ones.
"""

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "obligations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "actor": {"type": "string", "enum": list(ACTORS)},
                    "modality": {"type": "string", "enum": ["must", "should", "may"]},
                    "statement": {"type": "string"},
                    "trigger_conditions": {"type": "array", "items": {"type": "string"}},
                    "trigger_logic": {"type": "string", "enum": ["all", "any"]},
                    "evidence_required": {"type": "array", "items": {"type": "string"}},
                    "trigger_detectable": {"type": "boolean"},
                    "evidence_in_code": {"type": "boolean"},
                    "machine_decidable": {"type": "boolean"},
                    # Required but nullable: structured outputs will not let a
                    # key be optional, and this one is meaningless unless
                    # machine_decidable is true. Null is the "not applicable"
                    # answer, and ExtractedObligation enforces the pairing.
                    #
                    # The nullability MUST be spelled as `anyOf`. A type array
                    # is the obvious form and it is a 400 on every call in the
                    # run, confirmed the expensive way on run 16:
                    #
                    #   output_config.format.schema: Invalid schema: Enum value
                    #   'source' does not match declared type
                    #   '["string", "null"]'
                    #
                    # The validator checks each enum value against a single
                    # declared type. `anyOf` with `{"type": "null"}` is the
                    # supported spelling.
                    "decidable_with": {
                        "anyOf": [
                            {"type": "string", "enum": list(EVIDENCE_TIERS)},
                            {"type": "null"},
                        ],
                    },
                    # Same anyOf spelling, same reason. See the note above.
                    "undecidable_because": {
                        "anyOf": [
                            {"type": "string", "enum": list(UNDECIDABLE_REASONS)},
                            {"type": "null"},
                        ],
                    },
                    # No "minimum"/"maximum" here: structured outputs reject
                    # range keywords on a number with a 400, which fails every
                    # call in the run. The range is stated in EXTRACT_SYSTEM
                    # and enforced on the way back by ExtractedObligation.
                    "confidence": {"type": "number"},
                    "quote": {"type": "string"},
                },
                "required": [
                    "actor",
                    "modality",
                    "statement",
                    "trigger_conditions",
                    "trigger_logic",
                    "evidence_required",
                    "trigger_detectable",
                    "evidence_in_code",
                    "machine_decidable",
                    "decidable_with",
                    "undecidable_because",
                    "confidence",
                    "quote",
                ],
                "additionalProperties": False,
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["obligations", "notes"],
    "additionalProperties": False,
}


class ExtractedObligation(BaseModel):
    # Spelled out rather than built from ACTORS so the accepted values are
    # readable here; test_schemas.py asserts the two stay in step.
    actor: Literal["web content author", "user agent", "authoring tool", "other"]
    modality: Literal["must", "should", "may"]
    statement: str
    trigger_conditions: list[str]
    # No default: a flat list of conditions is ambiguous without this, and a
    # default would let the model stay silent and have the ambiguity read as
    # a decision. Make it answer.
    trigger_logic: Literal["all", "any"]
    evidence_required: list[str]
    trigger_detectable: bool
    evidence_in_code: bool
    machine_decidable: bool
    # The weakest evidence that settles the duty, ordered source < dom <
    # runtime. Meaningless unless machine_decidable, and the validator below
    # keeps the two in step.
    #
    # Defaulted, unlike trigger_logic, and for a reason that does not apply
    # there: the schema marks this required, so the model can never stay
    # silent and have the default read as its answer. It exists for the
    # fixtures and call sites that do not exercise decidability. Omitting it
    # fails safe — the validator withdraws the decidability claim rather than
    # inventing a tier for it.
    decidable_with: EvidenceTier | None = None
    # Why not, when not. Defaulted for the same reason as decidable_with: the
    # schema makes the model answer, and the fixtures should not have to.
    undecidable_because: UndecidableReason | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    quote: str


    @model_validator(mode="after")
    def _decidable_needs_its_prerequisites(self) -> "ExtractedObligation":
        """An agent that cannot tell a duty applies, or cannot find what bears
        on it, cannot report it breached.

        Resolved by withdrawing the decidability claim, not by asserting the
        prerequisites. The earlier version did the opposite — it set
        evidence_in_code true to match — which silently upgraded the weaker
        answers to agree with the stronger one. Between two contradictory
        answers, the conservative one is the safe direction: over-claiming
        decidability sends an agent to produce a confident verdict on
        something it cannot settle.
        """
        if self.machine_decidable and not (
            self.evidence_in_code and self.trigger_detectable
        ):
            object.__setattr__(self, "machine_decidable", False)
        return self

    @model_validator(mode="after")
    def _tier_and_decidability_agree(self) -> "ExtractedObligation":
        """`decidable_with` is non-null exactly when the duty is decidable.

        Runs after the prerequisite check above, so withdrawing decidability
        there drops the tier here in the same pass.

        A claim of decidability with no tier named is resolved the same way the
        prerequisite contradiction is — conservatively, by withdrawing it. An
        agent that will not say what it needs to look at has not finished
        answering the question, and the alternative is worse than a lost
        obligation: migration 006 enforces this pairing, so a contradiction
        that reaches the insert aborts the clause mid-run.
        """
        if not self.machine_decidable:
            if self.decidable_with is not None:
                object.__setattr__(self, "decidable_with", None)
        elif self.decidable_with is None:
            object.__setattr__(self, "machine_decidable", False)

        # Runs last, so it sees any decidability withdrawn above. The missing
        # reason resolves to `other` rather than withdrawing anything: there
        # is no conservative direction here — the duty is already undecidable
        # — and migration 007 would otherwise reject the row mid-run. An
        # unexplained refusal recorded as `other` is the honest entry.
        if self.machine_decidable:
            if self.undecidable_because is not None:
                object.__setattr__(self, "undecidable_because", None)
        elif self.undecidable_because is None:
            object.__setattr__(self, "undecidable_because", "other")
        return self


class ExtractionResult(BaseModel):
    obligations: list[ExtractedObligation]
    notes: str


def extraction_prompt(clause: Clause) -> str:
    return (
        f"Instrument: WCAG 2.2\n"
        f"Clause: {clause.ref} — {clause.title}\n"
        f"Location: {clause.path}\n"
        f"Conformance level: {clause.level or 'n/a'}\n\n"
        f"Clause body:\n{clause.body}\n"
    )


# ─────────────────────────────────── critic ───────────────────────────────────

CRITIC_SYSTEM = """\
You review one extracted obligation against the clause it came from.

You do not give an overall opinion and you do not return a verdict. You answer
four specific questions, independently, and code combines your answers.

1. quote_supports_statement — does the supplied quote, on its own, contain the
   words that impose this duty? A span that names the subject or a purpose
   without the operative words does not: "indicating an action" is in the
   clause, but it is the citation for nothing. Nor does a quote about a
   different duty in the same clause. If the quote was not found verbatim in
   the clause body, this is false.
   Answering false here says the citation is wrong, not that the duty is
   imagined — those are recorded as different outcomes, so judge the quote.
2. single_obligation — is this exactly one duty on one actor? A statement that
   joins two duties with "and", or that covers two triggers a reader would have
   to satisfy separately, is false.
3. conditions_complete — two things, both of which must hold. Do the trigger
   conditions capture every "if", "except", "unless" and "where" in the clause
   that changes when this duty applies? And does trigger_logic read them
   correctly — "all" where every condition must hold, "any" where one of them
   is enough? A missing exception, or an "all" that should be "any", makes the
   obligation wrong in precisely the cases people care about. Conditions joined
   into one entry with "or" instead of listed separately are also false here.
4. modality_correct — is must/should/may right? A success criterion is a
   conformance requirement, so "must". Advisory text is "should". An explicit
   permission is "may".

Judge only against the clause text supplied. Never use outside knowledge of the
standard. In reasoning, name the specific words in the clause that decided each
answer, and address any question you answered false first.

Where conditions_complete is false, list what is missing in missing_conditions.
Where the duty can be stated more faithfully in one sentence, put that in
revised_statement; otherwise null.

Answering true to all four asserts that the extraction is sound. It is a claim
about the clause, not a courtesy. Do not make it to be agreeable.
"""

CRITIC_SCHEMA = {
    "type": "object",
    "properties": {
        "quote_supports_statement": {"type": "boolean"},
        "single_obligation": {"type": "boolean"},
        "conditions_complete": {"type": "boolean"},
        "modality_correct": {"type": "boolean"},
        "reasoning": {"type": "string"},
        "missing_conditions": {"type": "array", "items": {"type": "string"}},
        "revised_statement": {"type": ["string", "null"]},
    },
    "required": [
        "quote_supports_statement",
        "single_obligation",
        "conditions_complete",
        "modality_correct",
        "reasoning",
        "missing_conditions",
        "revised_statement",
    ],
    "additionalProperties": False,
}


class CriticResult(BaseModel):
    quote_supports_statement: bool
    single_obligation: bool
    conditions_complete: bool
    modality_correct: bool
    reasoning: str
    missing_conditions: list[str]
    revised_statement: str | None


QuoteGrounding = Literal["grounded", "spliced", "absent"]

CriticVerdict = Literal[
    "valid",
    "not_an_obligation",
    "spliced_citation",
    "weak_citation",
    "should_be_split",
    "incomplete",
]


def critic_verdict(result: CriticResult, *, grounding: QuoteGrounding) -> CriticVerdict:
    """Combine the deterministic grounding result and the critic's four answers
    into one verdict, in code.

    The critic used to return the verdict itself, and returned `valid` six
    times out of six across two live runs — a holistic "is this sound?" is
    exactly where a reviewer defaults to yes. Four narrow questions are harder
    to wave through, and the rule for combining them belongs here, where it is
    visible, testable and changeable without touching a prompt.

    Two different failures used to share one verdict, which the full WCAG run
    exposed. A quote that is not in the clause is a fabrication and the
    obligation has no foundation. A quote that IS in the clause but does not
    carry the duty — "indicating an action", cited for a rule about colour —
    is a real duty with useless evidence. The first is `not_an_obligation`;
    the second is `weak_citation`, which keeps the obligation and flags the
    citation for replacement. Calling both `not_an_obligation` threw away
    three correct obligations on clause 1.4.1 alone.

    A third failure arrived with the full run of 2026-11-26. On clause 1.2.8
    the extractor cited 'An alternative for time-based media is provided for
    ... all prerecorded video-only media', eliding the first half of a
    conjunction with an ellipsis. Nothing was invented — both fragments are
    in the clause, in that order — but the span does not exist, so the
    citation cannot resolve. Calling that `not_an_obligation` discards a
    duty the clause plainly imposes, which is the same mistake the split
    above was written to stop, surviving in the one branch that never
    reached the critic's answers. The critic itself diagnosed it correctly
    in prose and was overruled by this function.

    `grounding` comes from code, not the model: whether a span is present,
    and whether its fragments are, is not a judgement call.

    Order matters: the worst failure names the verdict.
    """
    if grounding == "absent":
        return "not_an_obligation"
    if grounding == "spliced":
        return "spliced_citation"
    if not result.quote_supports_statement:
        return "weak_citation"
    if not result.single_obligation:
        return "should_be_split"
    if not (result.conditions_complete and result.modality_correct):
        return "incomplete"
    return "valid"


def critic_prompt(clause: Clause, obligation: ExtractedObligation, quote_found: bool) -> str:
    return (
        f"Clause {clause.ref} — {clause.title}\n"
        f"Clause body:\n{clause.body}\n\n"
        f"--- extracted obligation ---\n"
        f"actor: {obligation.actor}\n"
        f"modality: {obligation.modality}\n"
        f"statement: {obligation.statement}\n"
        f"trigger_conditions: {obligation.trigger_conditions}\n"
        f"trigger_logic: {obligation.trigger_logic} "
        f"({'every condition must hold' if obligation.trigger_logic == 'all' else 'any one condition is enough'})\n"
        f"evidence_required: {obligation.evidence_required}\n"
        f"trigger_detectable: {obligation.trigger_detectable}\n"
        f"evidence_in_code: {obligation.evidence_in_code}\n"
        f"machine_decidable: {obligation.machine_decidable}\n"
        f"decidable_with: {obligation.decidable_with or 'n/a'}\n"
        f"undecidable_because: {obligation.undecidable_because or 'n/a'}\n"
        f"extractor confidence: {obligation.confidence}\n"
        f"supporting quote: {obligation.quote!r}\n"
        f"quote found verbatim in clause body: {quote_found}\n"
    )


# A quote shorter than this goes to the critic regardless of confidence.
#
# Not a verdict — a routing heuristic. Code can check that a span is present;
# it cannot check that a span supports a claim, and pretending otherwise is how
# "indicating an action" passed as the citation for a rule about colour. The
# critic makes that judgement; this only decides who gets asked.
#
# 6 is a starting point, not a measurement: the fragments that failed in the
# full WCAG run were 3 words and the sound citations were 10 or more. Quotes
# are persisted from migration 003 on, so the next run can calibrate it.
MIN_QUOTE_WORDS = 6


def quote_is_substantial(quote: str) -> bool:
    return len(quote.split()) >= MIN_QUOTE_WORDS


def configuration_hash() -> str:
    """Identifies the prompts and schemas that produced a result.

    A score, or a run's output, means nothing detached from the configuration
    behind it. Recorded on every run so that comparing two of them can say
    whether they are comparable at all — the alternative is a stability figure
    computed across a prompt change, which looks like a measurement and is not.
    """
    material = json.dumps(
        {
            "extract_system": EXTRACT_SYSTEM,
            "critic_system": CRITIC_SYSTEM,
            "extract_schema": EXTRACT_SCHEMA,
            "critic_schema": CRITIC_SCHEMA,
            "actors": list(ACTORS),
            "evidence_tiers": list(EVIDENCE_TIERS),
            "undecidable_reasons": list(UNDECIDABLE_REASONS),
            "min_quote_words": MIN_QUOTE_WORDS,
        },
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:12]


_ELLIPSIS = re.compile(r"\s*(?:\.{3,}|\u2026)\s*")


def _normalise(text: str) -> str:
    return " ".join(text.split()).lower()


def quote_grounding(clause: Clause, quote: str) -> QuoteGrounding:
    """Deterministic grounding check — no model involved.

    Cheap, and it catches the failure mode that matters most: a confident
    obligation supported by text the clause does not contain. Whitespace is
    normalised because the parser collapses it, but nothing else is forgiven.

    Three outcomes, not two. `spliced` is a quote joined across an ellipsis
    whose fragments all appear in the clause, in order — a malformed
    citation for a duty that is really there. It is still not grounded: the
    span does not exist and the citation does not resolve. Separating it
    from `absent` only changes what the system does about it, and that is
    the whole point, because the two call for opposite remedies.

    A fragment of one word is not evidence of anything, so a splice is only
    recognised when every fragment carries at least two.
    """
    body = _normalise(clause.body)
    wanted = _normalise(quote)
    if not wanted:
        return "absent"
    if wanted in body:
        return "grounded"

    fragments = [f for f in _ELLIPSIS.split(wanted) if f]
    if len(fragments) < 2 or any(len(f.split()) < 2 for f in fragments):
        return "absent"
    at = 0
    for fragment in fragments:
        found = body.find(fragment, at)
        if found < 0:
            return "absent"
        at = found + len(fragment)
    return "spliced"


def quote_is_grounded(clause: Clause, quote: str) -> bool:
    """Did the quote resolve exactly? A splice did not."""
    return quote_grounding(clause, quote) == "grounded"
