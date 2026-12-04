-- 004 — one flag asked two questions, so it answered neither.
--
-- `checkable_in_code` collapsed "a machine can settle this" and "the evidence
-- lives in the repo". Measured against a human-labelled gold set the two
-- readings scored 0.204 agreement while both sides were applying the *same*
-- written rule: the model read it strictly (23 of 131 obligations) and the
-- labeller read it loosely (18 of 20 duties). Neither was wrong. The field was.
--
-- Split in two, with an implication between them:
--
--   evidence_in_code    an agent can find and quote the artefact that bears on
--                       this duty, even if judging it needs a person.
--   machine_decidable   an agent can reach the verdict itself, because the
--                       failing condition is a rule nobody would dispute.
--
-- machine_decidable implies evidence_in_code; the reverse does not hold. That
-- is enforced in code, not just asked for in a prompt, because it is a logical
-- property of the pair rather than a judgement.
--
-- This is also what makes workflow C's three outcomes coherent
-- (docs/spec/04-workflows.md): `satisfied` / `violated` need
-- machine_decidable, `needs-human` needs only evidence_in_code, and an
-- obligation with neither is out of scope for a repository audit entirely.

ALTER TABLE obligation
    ADD COLUMN evidence_in_code  BOOLEAN,
    ADD COLUMN machine_decidable BOOLEAN;

-- Runs 2-9 predate the split. Their single flag is the best available reading
-- of both, and marking it as such beats leaving two NULL columns that look
-- like missing data rather than a vocabulary that did not exist yet.
UPDATE obligation
   SET evidence_in_code  = checkable_in_code,
       machine_decidable = checkable_in_code
 WHERE evidence_in_code IS NULL;

COMMENT ON COLUMN obligation.checkable_in_code IS
    'DEPRECATED, kept for runs before migration 004. New runs leave it NULL; '
    'use evidence_in_code and machine_decidable.';
COMMENT ON COLUMN obligation.evidence_in_code IS
    'Can an agent find and quote the artefact bearing on this duty?';
COMMENT ON COLUMN obligation.machine_decidable IS
    'Can an agent reach the verdict itself? Implies evidence_in_code.';

-- The implication, enforced where it cannot be argued with.
ALTER TABLE obligation
    ADD CONSTRAINT machine_decidable_implies_evidence
    CHECK (NOT (machine_decidable AND NOT evidence_in_code));
