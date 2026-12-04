# 0006 — Run embeddings locally; Claude is the only external dependency

**Status:** Accepted · 2026-11-24

## Context

The system needs embeddings for clause and obligation retrieval. Anthropic does
not serve an embeddings endpoint, so this is necessarily a second provider —
unless it runs locally.

A related question was raised and answered at the same time: could the **whole**
system run with no API keys at all, using a local generation model?

## Decision

**Embeddings run locally** (`sentence-transformers`, `BAAI/bge-small-en-v1.5`,
384 dimensions). **Generation uses Claude.** No air-gapped generation mode for
now.

## Rationale

The quality split between local and hosted is not uniform:

| Layer | Local quality | Verdict |
|---|---|---|
| Embeddings | Near-parity for this corpus | **Local** |
| Reranking | Near-parity (cross-encoders are small) | Local, when built |
| Extraction / critique / verification | Falls off a cliff | **Claude** |

Retrieval over 86 well-written clauses is not a hard embedding problem. Pulling
clean structured obligations out of legal prose, and adversarially verifying a
claim against code, is exactly where small local models produce confident
garbage — and the verifier is where this product's credibility lives.

Running embeddings locally also removes a second vendor from the stack, which is
an easier conversation in a public-sector context than "we send your regulation
corpus to two providers".

## Consequences

**Good**

- One external service. One key. One place where data leaves the machine.
- Embedding cost is zero, so re-embedding on every ingest is free and nobody is
  tempted to skip it.
- No per-call latency to a second API during ingest.

**Costs**

- First run downloads model weights (~130 MB) and needs `torch`, which dominates
  the backend's install size. Mitigated by lazy-loading: `embeddings.py` imports
  `sentence_transformers` **inside** the function, so the app imports and the
  smoke test run without it. That property is asserted by the test suite running
  without `sentence-transformers` installed.
- Encoding is CPU-bound and runs via `asyncio.to_thread`. Fine for 87 clauses;
  will need revisiting for a large repo corpus in workflow C.
- `vector(384)` is hardcoded in the schema. Changing the embedding model is a
  migration.

## On the air-gapped mode

A fully keyless mode (Ollama for generation) was specified and deferred, not
rejected. It is genuinely valuable for a public-sector demo — "this runs with no
data leaving your network" answers a real objection.

If it is built, the shape is: **one thin protocol**
(`generate(messages, schema, effort)`) with two implementations. Nothing more
abstract than that, and specifically **not** a framework adopted for
provider-swappability — that trade is argued in
[ADR 0005](0005-own-orchestration-and-persistence.md).

The honest caveat to state alongside such a demo: verification quality on a
local model has not been measured, and the product's value depends on it.

## Alternatives considered

- **Voyage embeddings.** Better retrieval, and it has law- and code-tuned
  variants that map suspiciously well onto this product's two corpora. Rejected
  for now: a second vendor and a second key, for a gain that is unmeasured on a
  corpus this small and well-structured. Worth revisiting once the repo corpus
  (workflow C) exists, where the gap is likelier to matter.
- **`bge-m3`.** Stronger multilingual and long-context behaviour, ~2 GB. Rejected
  as too heavy for a scaffold; a reasonable upgrade once ingest is routine.
- **Fully local generation now.** Rejected: it would make the verifier
  untrustworthy, which is the one thing that cannot be compromised early.
