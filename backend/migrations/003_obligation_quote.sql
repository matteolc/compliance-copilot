-- 003 — keep the citation.
--
-- The quote that grounds an obligation was checked against the clause and then
-- thrown away. For a tool whose product is an audit trail that is the wrong
-- way round: you could see that an obligation came from clause 1.4.1, but not
-- the words that put it there, so the one claim a reader would want to verify
-- was the one thing not recorded.
--
-- It also made the grounding check unmeasurable. The full WCAG run rejected
-- three correct obligations because their quotes were three-word fragments
-- ("indicating an action") that pass a substring test while carrying none of
-- the duty — and with no stored quote there was no way to see how common that
-- was, or to calibrate anything against it.
--
-- `quote_grounded` is the deterministic result, stored beside the quote rather
-- than recomputed: the clause body can change on re-ingest, and what matters
-- for the audit trail is whether the check passed when the obligation was
-- made.

ALTER TABLE obligation
    ADD COLUMN quote          TEXT,
    ADD COLUMN quote_grounded BOOLEAN;

COMMENT ON COLUMN obligation.quote IS
    'Verbatim span from the clause body that the extractor cited.';
COMMENT ON COLUMN obligation.quote_grounded IS
    'Did that span appear in the clause body when this obligation was made? '
    'Presence only — whether it supports the statement is the critic''s call.';
