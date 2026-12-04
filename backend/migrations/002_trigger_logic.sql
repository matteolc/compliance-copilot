-- 002 — how a list of trigger conditions is meant to be read.
--
-- `trigger_conditions` has always been a flat list with no connective, so a
-- clause whose exception is "A and B" and one whose exception is "A or B" were
-- stored identically. That is not cosmetic: it decides whether an obligation
-- applies at all. WCAG 1.1.1's decoration exception is three alternatives, any
-- one of which is enough; 1.2.2's is two conditions that must both hold. The
-- critic flagged the ambiguity on three separate runs, and the extractor had
-- been working around it by joining alternatives with "or" inside a single
-- condition string — which hides the structure instead of recording it.
--
-- Deliberately flat, one connective per obligation. Genuinely mixed logic —
-- (A and B) or C — is not representable here and is meant to be split into
-- separate obligations; the critic's `single_obligation` check is what catches
-- that case. Nesting would buy little and cost both the model and every query
-- that has to walk it.

CREATE TYPE trigger_logic AS ENUM ('all', 'any');

-- 'all' for rows that predate the column: it is what every consumer already
-- assumed, so the default changes no behaviour for data already extracted.
ALTER TABLE obligation
    ADD COLUMN trigger_logic trigger_logic NOT NULL DEFAULT 'all';

COMMENT ON COLUMN obligation.trigger_conditions IS
    'When the obligation applies. Meaningless without trigger_logic.';
COMMENT ON COLUMN obligation.trigger_logic IS
    'all = every condition must hold; any = one of them is enough.';
