-- 007 — why not?
--
-- Five test clauses disagree one-directionally: the labeller calls the duty
-- machine-decidable and the extractor does not. `decision_rules` made the
-- human's half arguable — "contrast below 4.5:1, computed from the rendered
-- styles" is a claim another reader can push back on, and "yes, decidable" is
-- not. The model's half is still a bare false.
--
-- Reading run 17's evidence_required for those five shows they do not share a
-- blocker. The first guess, that a check which finds what is PRESENT cannot
-- settle a duty breached by what is ABSENT, covers two of them:
--
--   4.1.3  a status message that was never marked up is not findable as one
--   3.3.4  which form constitutes a "legal commitment" is not in the code
--
-- and the other three are stopped by three different things:
--
--   1.2.3  the alternative is findable; whether it is ADEQUATE is a judgement
--   1.3.4  the orientation lock is findable; "unless essential" is not
--   2.2.2  the control and the animation are both findable; knowing that THAT
--          button pauses THAT animation is semantic
--
-- So the field is the reason, not the guess. A vocabulary rather than prose,
-- because the question this answers is "how often, and which" — and because
-- the reasons point at different work: enumerability is a product limit,
-- a missing association is a better rule, an exception is a human in the loop.
--
-- Diagnostic. Nothing grades it, and it does NOT constrain machine_decidable:
-- the point is to find out whether the extractor's refusals are well-founded,
-- and a field that forced them to be consistent would answer that by
-- construction. `other` is the escape hatch; `other` appearing often is the
-- signal to extend this list, not to widen the field.

CREATE TYPE undecidable_reason AS ENUM (
    'instances_not_enumerable',
    'judgement_required',
    'exception_not_evaluable',
    'association_not_mechanical',
    'evidence_outside_reach',
    'no_rule',
    'other'
);

ALTER TABLE obligation
    ADD COLUMN undecidable_because undecidable_reason;

COMMENT ON COLUMN obligation.undecidable_because IS
    'Why this duty cannot be settled by an agent. Non-null exactly when NOT '
    'machine_decidable. Diagnostic only — the mirror of the gold set''s '
    'decision_rules, so a refusal is as arguable as an acceptance.';

-- Non-null exactly when the duty is NOT decidable, the mirror of 006's
-- pairing. NOT VALID for the same reason: rows from runs 1-17 were never
-- asked, and inventing a reason for them would be inventing data.
ALTER TABLE obligation
    ADD CONSTRAINT undecidable_because_iff_not_decidable
    CHECK ((undecidable_because IS NOT NULL) = (NOT machine_decidable))
    NOT VALID;
