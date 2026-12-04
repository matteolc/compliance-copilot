-- 006 — decidable with WHAT?
--
-- `machine_decidable` has always been a boolean over an unstated premise. The
-- gold set's held-out twelve made the premise visible: asked for the rule
-- behind each duty they called decidable, the labeller wrote
--
--   "background sounds are 20db lower than the foreground"   (1.4.7)
--   "focus can be moved away"                                (2.1.2)
--   "status messages are determined through role or properties" (4.1.3)
--
-- Three real checks needing three different kinds of access: an audio stream,
-- a page you can drive, and markup you can read. One boolean cannot route
-- those, and workflow C has to — an agent holding a checkout can run the
-- third and neither of the others.
--
-- So the tier comes out as its own column. It does NOT change what
-- `machine_decidable` means: the extractor was already told that a check
-- needing "the audio, not the markup" is false, so the boundary existed and
-- was merely unwritten. The 30 human labels keep their meaning, which is the
-- reason this is an additive column and not a redefinition.
--
--   source   the repository's own files: code, templates, config, manifests
--   dom      the rendered markup and computed styles, without interacting
--   runtime  driving the page: focus, keyboard, timers, state changes
--
-- Declared cheapest first on purpose. Postgres orders an enum by declaration,
-- so `decidable_with <= 'dom'` asks "what can I settle without driving a
-- browser?" without a lookup table.
--
-- Anything beyond these three remains machine_decidable = false. That is the
-- product's reach, not a statement about what is computable: analysing an
-- audio track is perfectly mechanical and this system still cannot do it.

CREATE TYPE evidence_tier AS ENUM ('source', 'dom', 'runtime');

ALTER TABLE obligation
    ADD COLUMN decidable_with evidence_tier;

COMMENT ON COLUMN obligation.decidable_with IS
    'The weakest evidence that settles this duty: source < dom < runtime. '
    'Non-null exactly when machine_decidable — it answers "decidable with '
    'what?", so it says nothing about a duty that is not decidable.';

-- Rows from before this column are machine_decidable with no tier recorded.
-- NULL would break the constraint below and guessing a tier would invent data
-- the model was never asked for, so the constraint is NOT VALID: it binds
-- every row written from now on and leaves the history alone.
ALTER TABLE obligation
    ADD CONSTRAINT decidable_with_iff_decidable
    CHECK ((decidable_with IS NOT NULL) = machine_decidable)
    NOT VALID;
