-- Compliance Copilot — schema.
--
-- Deliberately one Postgres, with the memory tiers kept as separate tables
-- rather than separate services. Tier numbering matches the design notes:
--
--   Tier 1  semantic memory      source_document, clause     (vector + FTS)
--   Tier 2  structured memory    obligation, obligation_link (SQL, countable)
--   Tier 3  working memory       run, step                   (the audit trail)
--   Tier 4  episodic memory      run/step history + finding  (queried by recency)
--   Tier 6  decision memory      decision                    (append-only, authoritative)
--
-- Tier 5 (procedural / learned search heuristics) is not created yet — it only
-- earns its place once findings are trustworthy. See README.

CREATE EXTENSION IF NOT EXISTS vector;

-- ─────────────────────────── Tier 1: semantic memory ───────────────────────────

CREATE TABLE source_document (
    id           BIGSERIAL PRIMARY KEY,
    instrument   TEXT        NOT NULL,              -- 'WCAG2.2'
    version      TEXT        NOT NULL,
    title        TEXT        NOT NULL,
    url          TEXT        NOT NULL,
    content_hash TEXT        NOT NULL,
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (instrument, version)
);

-- A clause is a *structural* unit produced by a deterministic parser, never by
-- the model. That is what makes citations trustworthy: `url` deep-links to the
-- exact anchor a human can open and check in five seconds.
CREATE TABLE clause (
    id           BIGSERIAL PRIMARY KEY,
    document_id  BIGINT NOT NULL REFERENCES source_document(id) ON DELETE CASCADE,
    ref          TEXT   NOT NULL,                   -- '1.1.1'
    anchor       TEXT   NOT NULL,                   -- 'non-text-content'
    title        TEXT   NOT NULL,
    path         TEXT   NOT NULL,                   -- 'Perceivable > Text Alternatives > Non-text Content'
    level        TEXT,                              -- 'A' | 'AA' | 'AAA'
    body         TEXT   NOT NULL,
    url          TEXT   NOT NULL,                   -- citation target, with #fragment
    obsolete     BOOLEAN NOT NULL DEFAULT false,
    content_hash TEXT   NOT NULL,
    embedding    vector(384),
    tsv          tsvector GENERATED ALWAYS AS (
                     to_tsvector('english', title || ' ' || body)
                 ) STORED,
    UNIQUE (document_id, ref)
);

CREATE INDEX clause_tsv_idx       ON clause USING GIN  (tsv);
CREATE INDEX clause_embedding_idx ON clause USING hnsw (embedding vector_cosine_ops);
CREATE INDEX clause_level_idx     ON clause (level) WHERE NOT obsolete;

-- ────────────────────────── Tier 2: structured memory ──────────────────────────

CREATE TYPE modality AS ENUM ('must', 'should', 'may');

-- The obligation graph. This is what makes the app able to COUNT:
--   "47 obligations apply, 12 unresolved, 3 waived".
-- Embeddings cannot answer that; SQL can.
CREATE TABLE obligation (
    id                 BIGSERIAL PRIMARY KEY,
    clause_id          BIGINT   NOT NULL REFERENCES clause(id) ON DELETE CASCADE,
    run_id             BIGINT,                      -- ingest run that produced it
    actor              TEXT     NOT NULL,           -- who is bound
    modality           modality NOT NULL,
    statement          TEXT     NOT NULL,           -- normalized, one obligation
    trigger_conditions JSONB    NOT NULL DEFAULT '[]'::jsonb,
    evidence_required  JSONB    NOT NULL DEFAULT '[]'::jsonb,
    checkable_in_code  BOOLEAN  NOT NULL DEFAULT false,
    confidence         REAL     NOT NULL,
    critic_verdict     TEXT,                        -- valid | not_an_obligation | incomplete
    critic_notes       TEXT,
    superseded_by      BIGINT REFERENCES obligation(id),
    embedding          vector(384),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX obligation_clause_idx    ON obligation (clause_id);
CREATE INDEX obligation_checkable_idx ON obligation (checkable_in_code) WHERE superseded_by IS NULL;
CREATE INDEX obligation_embedding_idx ON obligation USING hnsw (embedding vector_cosine_ops);

-- Cross-instrument overlap (GDPR Art.35 <-> AI Act Art.27, WCAG <-> EN 301 549).
CREATE TABLE obligation_link (
    src_id    BIGINT NOT NULL REFERENCES obligation(id) ON DELETE CASCADE,
    dst_id    BIGINT NOT NULL REFERENCES obligation(id) ON DELETE CASCADE,
    kind      TEXT   NOT NULL,                      -- overlaps | refines | conflicts
    rationale TEXT,
    PRIMARY KEY (src_id, dst_id, kind)
);

-- ─────────────────── Tier 3 + 4: working memory / run trace ────────────────────
--
-- Runs are first-class, not request/response. This is both the resume log and
-- the product's audit trail, which is exactly why it is OUR schema and not an
-- opaque framework checkpoint blob.

CREATE TABLE run (
    id         BIGSERIAL PRIMARY KEY,
    workflow   TEXT   NOT NULL,                     -- 'ingest_wcag' | 'evidence_hunt' | ...
    status     TEXT   NOT NULL DEFAULT 'running',   -- running | awaiting_input | succeeded | failed | cancelled
    input      JSONB  NOT NULL DEFAULT '{}'::jsonb,
    result     JSONB,
    error      TEXT,
    cost_usd   NUMERIC(12, 6) NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at   TIMESTAMPTZ
);

CREATE INDEX run_recent_idx ON run (started_at DESC);

CREATE TABLE step (
    id         BIGSERIAL PRIMARY KEY,
    run_id     BIGINT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
    parent_id  BIGINT REFERENCES step(id) ON DELETE CASCADE,
    seq        INT    NOT NULL,
    name       TEXT   NOT NULL,
    kind       TEXT   NOT NULL,                     -- llm | tool | deterministic | gate
    status     TEXT   NOT NULL DEFAULT 'running',   -- running | ok | error | skipped
    model      TEXT,
    effort     TEXT,
    input      JSONB,
    output     JSONB,
    usage      JSONB,                               -- token counts incl. cache hits
    cost_usd   NUMERIC(12, 6),
    error      TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at   TIMESTAMPTZ
);

CREATE INDEX step_run_idx ON step (run_id, seq);

-- ─────────────────────────── Tier 6: decision memory ───────────────────────────
--
-- Human authority. Append-only, never model-written, and it OUTRANKS everything
-- the model produces. Precedence order enforced in app code:
--   decision > obligation graph > past runs > procedural hints > retrieval.

CREATE TABLE decision (
    id           BIGSERIAL PRIMARY KEY,
    subject_type TEXT NOT NULL,                     -- 'obligation' | 'finding'
    subject_id   BIGINT NOT NULL,
    verdict      TEXT NOT NULL,                     -- accepted | rejected | waived | false_positive
    rationale    TEXT NOT NULL,
    decided_by   TEXT NOT NULL,
    ticket_ref   TEXT,
    decided_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX decision_subject_idx ON decision (subject_type, subject_id, decided_at DESC);

-- Append-only enforcement: no updates, no deletes. An auditor needs the whole
-- history, including the waiver that was later revoked.
CREATE RULE decision_no_update AS ON UPDATE TO decision DO INSTEAD NOTHING;
CREATE RULE decision_no_delete AS ON DELETE TO decision DO INSTEAD NOTHING;
