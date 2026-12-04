-- 008 — findings. Tier 4 (episodic), promised in 001 and not created until now.
--
-- An obligation says what the law requires. A finding says what ONE repository
-- does about it, and it is the first row in this schema whose subject is the
-- second corpus.
--
-- Until this migration the repository half of the product ran as a script that
-- printed to a terminal: no run row, no persistence, no way to decide on what
-- it found. Three real defects in the reference app were discovered that
-- way and survive only because someone transcribed them into a document by
-- hand. `decision.subject_type` has accepted 'finding' since 001 — the
-- authority was wired up before there was anything to exercise it on.
--
-- What is stored is deliberately more than the verdict. A verdict a reader
-- cannot re-derive is an assertion, so the row carries the whole chain:
-- the patterns that were run, how many files they ran over, the lines they
-- matched, what was pre-registered to follow from matching nothing, and
-- whether the model's citations survived the grounding check.

CREATE TYPE finding_verdict AS ENUM (
    'satisfied',      -- the duty is met, and the row cites where
    'violated',       -- the duty is breached, and the row cites where
    'needs_human',    -- the evidence is here; settling it needs a person
    'not_applicable'  -- nothing in this repository is governed by the duty
);

CREATE TABLE finding (
    id            BIGSERIAL PRIMARY KEY,
    run_id        BIGINT NOT NULL REFERENCES run(id)        ON DELETE CASCADE,
    obligation_id BIGINT NOT NULL REFERENCES obligation(id) ON DELETE CASCADE,

    -- What was audited. `repo` is the path as the operator gave it, `revision`
    -- the commit if the target was a checkout — without it a finding cannot be
    -- re-checked, because the lines it cites may have moved.
    repo          TEXT NOT NULL,
    revision      TEXT,

    applies       BOOLEAN         NOT NULL,
    verdict       finding_verdict NOT NULL,
    reasoning     TEXT            NOT NULL,

    -- The plan, recorded because it was fixed BEFORE the search ran. A verdict
    -- resting on absence cannot be grounded by citation — there is nothing to
    -- quote — so the evidence is this pre-registration plus a re-runnable
    -- search. Storing it after the fact would prove nothing, which is the
    -- whole reason it is a column and not a narrative sentence.
    absence_means          TEXT    NOT NULL,
    what_would_breach      TEXT    NOT NULL,
    agrees_with_prediction BOOLEAN NOT NULL,
    patterns               JSONB   NOT NULL DEFAULT '[]'::jsonb,  -- [{regex,what,finds}]

    -- The search, as numbers a reader can sanity-check against the evidence.
    files_searched INT NOT NULL,
    hit_count      INT NOT NULL,
    scope_hits     INT NOT NULL,   -- what decides `applies`, counted apart

    -- Mean pairwise overlap of the hit sets from independently drawn plans.
    -- 1.0 means the samples were interchangeable; a low number means this
    -- verdict depended on which draw came back, and a reader should know.
    plan_agreement NUMERIC(4, 3),

    -- The matched lines, and the model's citations with the verdict of the
    -- deterministic grounding check on each.
    evidence  JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [{file,line,text,finds,what}]
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [{file,snippet,grounded}]

    -- False when the model cited something that is not in the file it named.
    -- Such a finding is STORED rather than dropped, exactly as a rejected
    -- obligation is: it is the only evidence of how the auditor failed, and
    -- correcting it would destroy that record. The API filters it out of the
    -- default view; it never deletes it.
    citations_grounded BOOLEAN NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- "If applies is false, verdict is not_applicable" is stated in the audit
    -- prompt, and a rule that lives only in a prompt is a request. Here it is
    -- a constraint, so a model that ignores it fails loudly instead of
    -- producing a finding that reads as a pass.
    CONSTRAINT verdict_matches_applies
        CHECK ((verdict = 'not_applicable') = (NOT applies)),

    -- One run audits an obligation once. A second row for the same pair is a
    -- double-write, not a second opinion; re-auditing starts a new run.
    UNIQUE (run_id, obligation_id)
);

CREATE INDEX finding_run_idx        ON finding (run_id, id);
CREATE INDEX finding_obligation_idx ON finding (obligation_id);
-- The reading an operator actually asks for: the breaches, newest first.
CREATE INDEX finding_verdict_idx    ON finding (verdict, created_at DESC);
