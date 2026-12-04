-- 012 — the applicability interview (workflow B).
--
-- "Which obligations apply to us?" answered in one shot is a guess. The
-- conditions that discriminate are facts only the team knows: is there a
-- login, does it take payments, is there a video. So the tool asks, and each
-- answer prunes the candidate set.
--
-- WHAT IS STORED, AND WHY IT IS NOT THE LIVE SET. `assessment.candidates` is
-- what retrieval found, fixed at the start. The set still in play is DERIVED
-- by subtracting what each answer eliminated. Storing both would be two
-- sources of truth for one fact, and the first time they disagreed the trace
-- would be arguing with the answer — in a product whose trace IS the
-- deliverable (principle 3). Deriving is cheap at 125 obligations and it
-- means the audit trail cannot drift from the result.
--
-- ANSWERS ARE WRITE-ONCE, like `decision`. An answer is a human statement
-- about the system under assessment, and a question whose answer can be
-- quietly rewritten is not evidence of anything. Changing your mind starts a
-- new assessment, which keeps the old one readable rather than mutating it.

CREATE TABLE assessment (
    id          BIGSERIAL PRIMARY KEY,

    -- The interview's own run, so every turn lands in the same trace tree
    -- that workflows A and C write to. `run.status` is where the
    -- human-in-the-loop gate lives: 'awaiting_input' between turns, which
    -- `runs/liveness.py` deliberately never reaps.
    run_id      BIGINT NOT NULL REFERENCES run(id) ON DELETE CASCADE,

    -- The ingest whose obligations are being narrowed. An assessment is
    -- always against a named extraction, for the same reason an audit is:
    -- "47 obligations apply" is not answerable without saying which 47 and
    -- from which reading of the law.
    source_run  BIGINT NOT NULL REFERENCES run(id),

    scope       TEXT   NOT NULL,              -- free text: what is being built
    candidates  BIGINT[] NOT NULL,            -- what retrieval found, fixed
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE INDEX assessment_run_idx ON assessment (run_id);

CREATE TABLE assessment_question (
    id            BIGSERIAL PRIMARY KEY,
    assessment_id BIGINT NOT NULL REFERENCES assessment(id) ON DELETE CASCADE,
    seq           INT    NOT NULL,

    question      TEXT   NOT NULL,            -- asked in the team's language
    rationale     TEXT   NOT NULL,            -- "why are you asking?"

    -- The clause conditions this one question stands for. 125 obligations
    -- carry 294 trigger conditions in 237 distinct phrasings, so almost
    -- nothing groups by string equality — a model clusters them and this
    -- column records which phrases it decided were the same question. It is
    -- what makes the grouping reviewable rather than a black box.
    asks_about    TEXT[] NOT NULL,

    -- Obligations that need a YES to stay in play. A NO eliminates exactly
    -- these; a YES eliminates nothing, because a condition being met does
    -- not rule any duty out.
    governs       BIGINT[] NOT NULL,

    answer        TEXT,                       -- yes | no | unsure; null = open
    eliminated    BIGINT[] NOT NULL DEFAULT '{}',
    asked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    answered_at   TIMESTAMPTZ,

    UNIQUE (assessment_id, seq),
    CONSTRAINT answer_is_known CHECK (answer IS NULL OR answer IN ('yes','no','unsure'))
);

CREATE INDEX assessment_question_idx ON assessment_question (assessment_id, seq);

-- Write-once, enforced here rather than remembered in the application. The
-- same reasoning as `decision`'s rules: an authority that the code can edit
-- is not an authority.
CREATE FUNCTION assessment_answer_is_final() RETURNS TRIGGER AS $$
BEGIN
    IF OLD.answer IS NOT NULL AND NEW.answer IS DISTINCT FROM OLD.answer THEN
        RAISE EXCEPTION
            'assessment_question %: answered % already; an answer is write-once',
            OLD.id, OLD.answer;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER assessment_answer_is_final
    BEFORE UPDATE ON assessment_question
    FOR EACH ROW EXECUTE FUNCTION assessment_answer_is_final();
