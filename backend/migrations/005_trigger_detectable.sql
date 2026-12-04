-- 005 — can an agent tell whether the duty applies at all?
--
-- Splitting checkability in two (migration 004) separated "can an agent find
-- the artefact" from "can it reach the verdict". Scoring against the gold set
-- showed a third question hiding inside the second.
--
-- Five clauses the model refused to call decidable — 2.2.1, 2.2.6, 2.5.6,
-- 3.1.5, 3.3.3 — share nothing with the outcome problem. A time limit, a
-- known correction suggestion, a reading level above lower secondary: the
-- agent cannot tell whether the obligation is even in play. The outcome rule
-- may be perfectly clean and still never get to run.
--
-- So three questions, not two, and they are prerequisites rather than
-- synonyms:
--
--   trigger_detectable  can an agent tell this duty APPLIES here?
--   evidence_in_code    can it find the artefact bearing on the duty?
--   machine_decidable   can it reach a failure verdict? needs both of the above.
--
-- This is what workflow C's three outcomes actually rest on:
--   trigger undetectable            -> a human decides whether it applies
--   detectable, not decidable       -> agent gathers, human judges
--   decidable                       -> agent may emit `violated` on its own

ALTER TABLE obligation
    ADD COLUMN trigger_detectable BOOLEAN;

-- Rows from before this column: their single decidability answer conflated
-- the two, so a duty called decidable necessarily had a detectable trigger.
-- The rest are unknown, and NULL says so rather than guessing.
UPDATE obligation
   SET trigger_detectable = true
 WHERE trigger_detectable IS NULL AND machine_decidable;

COMMENT ON COLUMN obligation.trigger_detectable IS
    'Can an agent tell from the repository or DOM that this duty applies here? '
    'A prerequisite for machine_decidable, independent of evidence_in_code.';

-- Decidability needs both prerequisites. Stated here because it is a logical
-- property of the three, not a matter of taste.
ALTER TABLE obligation
    DROP CONSTRAINT machine_decidable_implies_evidence;
ALTER TABLE obligation
    ADD CONSTRAINT machine_decidable_needs_its_prerequisites
    CHECK (NOT machine_decidable OR (evidence_in_code AND trigger_detectable));
