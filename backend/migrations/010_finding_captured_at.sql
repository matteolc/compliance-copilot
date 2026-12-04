-- When a DOM-tier finding looked at the page.
--
-- `revision` answers "what state of the audited thing was this verdict
-- reached against?" for a checkout. A rendered deployment has no commit to
-- offer: it has whatever was being served at the moment it was captured. So
-- the DOM tier records that moment, and `revision` stays NULL.
--
-- Two places depend on it, and both would be WRONG without it rather than
-- merely less informative:
--
--   * `GET /api/findings/diff` attributes a moved verdict to the code, the
--     configuration, both, or nothing — and "nothing" is reported as
--     INSTABILITY. Two DOM runs both have `revision IS NULL`, so without a
--     second column they compare equal, and a deployment that changed under
--     the tool would be reported as the tool being unstable.
--
--   * A carried human ruling is qualified with `same_revision`. NULL = NULL
--     would claim a waiver was signed against the same state of the page,
--     which is the one claim the qualification exists to avoid making.
--
-- Additive and nullable: every existing row is a source-tier finding and
-- NULL is the right answer for all of them.
ALTER TABLE finding ADD COLUMN captured_at TIMESTAMPTZ;

COMMENT ON COLUMN finding.captured_at IS
  'DOM tier: when the page was rendered. NULL at the source tier, where '
  'revision answers the same question.';
