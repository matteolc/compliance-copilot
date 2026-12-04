"""Workflow B — the applicability interview.

"Which obligations apply to us?" answered in one shot is a guess. The
conditions that discriminate are facts only the team knows, so the tool asks
and each answer prunes the live set.

RETRIEVAL NEVER PRUNES. This is the decision that shapes the rest. The
obvious reading of "retrieve candidate obligations" is to search the corpus
with the scope text and assess what comes back — and it is wrong, because
applicability is not semantic similarity. A clause about captions applies if
you have video, whether or not the word video appears in a paragraph someone
typed into a box. Pruning by similarity would be the same guess the workflow
exists to replace, hidden one layer down and much harder to see.

So the candidate set is EVERY obligation of the source run, and the only
thing that removes one is a human answer. Hybrid retrieval is used for prompt
budget: when the live set is larger than one call can usefully hold, it
decides which obligations the question-proposer looks at FIRST. That changes
what gets asked early, never what applies.

ONE TURN IS ONE REQUEST. The interview does not hold a coroutine open across
the human gate. Each turn reads its state from Postgres, does its work and
parks the run at `awaiting_input` — the one status `runs/liveness.py` never
reaps, because a run waiting for a person has no owner by design. That is
what makes the gate survive a restart, and it is why the durability work had
to come first.
"""

import logging
from typing import Any

from .. import db, retrieval
from ..llm import interview as prompts
from ..llm.client import call_json
from ..runs.tracker import RunTracker

log = logging.getLogger(__name__)

#: Stop asking after this many, however much the set could still be split.
#: An interview nobody finishes narrows nothing.
MAX_TURNS = 12


async def _obligations(source_run: int, ids: list[int] | None = None) -> list[dict]:
    rows = await db.fetch(
        """SELECT o.id, c.ref, o.statement, o.trigger_conditions, o.trigger_logic
             FROM obligation o JOIN clause c ON c.id = o.clause_id
            WHERE o.run_id = $1 AND ($2::bigint[] IS NULL OR o.id = ANY($2))
         ORDER BY string_to_array(c.ref, '.')::int[], o.id""",
        source_run, ids,
    )
    return [dict(row) for row in rows]


async def _state(assessment_id: int) -> dict[str, Any]:
    """Everything a turn needs, derived rather than cached.

    `live` is `candidates` minus everything the answers eliminated. It is not
    a column: two sources of truth for one fact is how a trace ends up
    arguing with the result it is supposed to explain.
    """
    row = await db.fetchrow(
        "SELECT id, run_id, source_run, scope, candidates, completed_at "
        "FROM assessment WHERE id = $1",
        assessment_id,
    )
    if row is None:
        raise ValueError(f"assessment {assessment_id} does not exist")

    asked = await db.fetch(
        """SELECT id, seq, question, rationale, asks_about, governs,
                  answer, eliminated
             FROM assessment_question WHERE assessment_id = $1 ORDER BY seq""",
        assessment_id,
    )
    eliminated: set[int] = set()
    for question in asked:
        eliminated.update(question["eliminated"])

    return {
        **dict(row),
        "asked": [dict(q) for q in asked],
        "live": [o for o in row["candidates"] if o not in eliminated],
    }


def best_question(
    proposed: list[prompts.Question],
    live: set[int],
    already: set[str],
    prunable: set[int],
) -> tuple[prompts.Question, list[int]] | None:
    """The proposal whose NO would prune closest to half the live set.

    Deterministic, and deliberately not the model's choice. Information gain
    over a yes/no split is maximised at half, and `abs(len(governs) - n/2)`
    is that, stated the way 04 states it. A model asked to pick instead would
    give an unexplainable answer that varied between runs for the same state,
    and "why did it ask me that?" is the first thing a sceptical team asks.

    Returns the question and the obligations a NO would remove, or None when
    nothing left to ask would change anything — which is the stopping
    criterion. A proposal that governs nothing still live prunes nothing; one
    that governs everything is kept but scores worst, because ending the
    assessment with nothing applicable is a legitimate outcome and not a
    likely one.
    """
    best: tuple[prompts.Question, list[int]] | None = None
    best_score: float | None = None

    for question in proposed:
        if _normalise(question.question) in already:
            continue
        # Ids the model invented, or that an earlier answer already removed,
        # are not evidence of anything.
        #
        # Neither is a claim over an obligation that states NO conditions.
        # Such a duty applies unconditionally — there is no fact about the
        # system that could rule it out — so a question governing it is the
        # model over-claiming, and honouring that would delete a duty that
        # certainly applies. This is the error the prompt warns about, and a
        # prompt is not where it should be caught.
        governs = sorted(set(question.governs) & live & prunable)
        if not governs:
            continue
        score = abs(len(governs) - len(live) / 2)
        if best_score is None or score < best_score:
            best, best_score = (question, governs), score
    return best


def _normalise(text: str) -> str:
    return " ".join(text.split()).lower().rstrip("?")


async def _ask_next(tracker: RunTracker, state: dict[str, Any]) -> dict | None:
    """Propose, choose and record one question. None when there is nothing
    left worth asking."""
    live = set(state["live"])
    if not live or len(state["asked"]) >= MAX_TURNS:
        return None

    subjects = await _obligations(state["source_run"], sorted(live))

    # Computed over the WHOLE live set, before any truncation below: whether
    # a duty is prunable is a fact about the duty, not about what fitted in
    # this call's prompt.
    prunable = {s["id"] for s in subjects if s["trigger_conditions"]}

    # Prompt budget, not pruning. When the live set does not fit in one call,
    # hybrid retrieval decides which obligations are looked at first — the
    # ones whose clauses are closest to what the team described. Everything
    # else stays in the live set and can still be asked about on a later turn.
    if len(subjects) > prompts.MAX_SUBJECTS:
        async with tracker.step("rank by scope", "deterministic") as step:
            hits = await retrieval.search_clauses(state["scope"], limit=40)
            order = {hit["ref"]: index for index, hit in enumerate(hits)}
            subjects.sort(key=lambda s: order.get(s["ref"], len(order)))
            step.output = {
                "live": len(subjects),
                "shown": prompts.MAX_SUBJECTS,
                "ranked_by_retrieval": len(order),
            }
        subjects = subjects[: prompts.MAX_SUBJECTS]

    answered = [
        {"question": q["question"], "answer": q["answer"]}
        for q in state["asked"] if q["answer"]
    ]
    proposal = await call_json(
        tracker,
        step_name=f"propose questions ({len(live)} live)",
        cached_system=prompts.QUESTION_SYSTEM,
        user_content=prompts.question_prompt(state["scope"], subjects, answered),
        schema=prompts.QUESTION_SCHEMA,
        result_model=prompts.QuestionSet,
        # Low volume — one call per turn — and the judgement is which
        # differently-worded conditions are the same question. Getting that
        # wrong prunes duties that still apply.
        effort="high",
    )

    already = {_normalise(q["question"]) for q in state["asked"]}
    async with tracker.step("select question", "deterministic") as step:
        chosen = best_question(proposal.questions, live, already, prunable)
        step.output = {
            "proposed": len(proposal.questions),
            "live": len(live),
            "unconditional": len(live - prunable),
            "chosen": chosen[0].question if chosen else None,
            "would_eliminate": len(chosen[1]) if chosen else 0,
        }
    if chosen is None:
        return None

    question, governs = chosen
    row = await db.fetchrow(
        """INSERT INTO assessment_question
               (assessment_id, seq, question, rationale, asks_about, governs)
           VALUES ($1, $2, $3, $4, $5, $6)
           RETURNING id, seq, question, rationale, asks_about, governs""",
        state["id"], len(state["asked"]) + 1, question.question,
        question.rationale, question.asks_about, governs,
    )
    return dict(row)


async def _finish(tracker: RunTracker, assessment_id: int) -> dict[str, Any]:
    state = await _state(assessment_id)
    await db.execute(
        "UPDATE assessment SET completed_at = now() WHERE id = $1", assessment_id
    )
    applies = await _obligations(state["source_run"], sorted(state["live"]))
    result = {
        "assessment_id": assessment_id,
        "scope": state["scope"],
        "source_run": state["source_run"],
        "questions_asked": len(state["asked"]),
        "candidates": len(state["candidates"]),
        "applies": len(applies),
        "ruled_out": len(state["candidates"]) - len(applies),
        "obligations": [o["id"] for o in applies],
    }
    await tracker.finish(result)
    return result


async def start_assessment(
    tracker: RunTracker, *, source_run: int, scope: str
) -> dict[str, Any]:
    """Open an interview and ask the first question."""
    async with tracker.step("select obligations", "deterministic") as step:
        candidates = await _obligations(source_run)
        if not candidates:
            raise RuntimeError(f"run {source_run} has no obligations to assess")
        step.output = {
            "source_run": source_run,
            "candidates": len(candidates),
            # Stated because it is the design: nothing is filtered out before
            # a person has answered anything.
            "filtered_by_retrieval": 0,
        }

    row = await db.fetchrow(
        """INSERT INTO assessment (run_id, source_run, scope, candidates)
           VALUES ($1, $2, $3, $4) RETURNING id""",
        tracker.run_id, source_run, scope, [o["id"] for o in candidates],
    )
    assessment_id = row["id"]

    question = await _ask_next(tracker, await _state(assessment_id))
    if question is None:
        return await _finish(tracker, assessment_id)

    await tracker.park({"assessment_id": assessment_id, "question": question})
    return {"assessment_id": assessment_id, "question": question, "status": "awaiting_input"}


async def answer_question(
    assessment_id: int, *, question_id: int, answer: str
) -> dict[str, Any]:
    """Record one answer, prune, and either ask again or finish.

    A separate entry point with its own tracker, because this is a different
    request — possibly a different process, certainly a different moment.
    """
    if answer not in ("yes", "no", "unsure"):
        raise ValueError(f"answer must be yes, no or unsure, not {answer!r}")

    state = await _state(assessment_id)
    if state["completed_at"] is not None:
        raise ValueError(f"assessment {assessment_id} is already complete")

    open_question = next(
        (q for q in state["asked"] if q["id"] == question_id and q["answer"] is None),
        None,
    )
    if open_question is None:
        raise ValueError(f"question {question_id} is not open on this assessment")

    tracker = await RunTracker.resume(state["run_id"])
    async with tracker.step(f"answer {open_question['seq']}", "deterministic") as step:
        # Only a NO removes anything. A condition being met does not rule any
        # duty out, and `unsure` must not silently narrow an audit — it is
        # recorded, prunes nothing, and the question is not asked again.
        eliminated = sorted(open_question["governs"]) if answer == "no" else []
        await db.execute(
            """UPDATE assessment_question
                  SET answer = $2, eliminated = $3, answered_at = now()
                WHERE id = $1""",
            question_id, answer, eliminated,
        )
        step.output = {
            "question": open_question["question"],
            "answer": answer,
            "eliminated": len(eliminated),
            "live": len(state["live"]) - len(eliminated),
        }

    question = await _ask_next(tracker, await _state(assessment_id))
    if question is None:
        return await _finish(tracker, assessment_id)

    await tracker.park({"assessment_id": assessment_id, "question": question})
    return {"assessment_id": assessment_id, "question": question, "status": "awaiting_input"}


async def read(assessment_id: int) -> dict[str, Any]:
    """The interview so far, for a reader rather than for a turn."""
    state = await _state(assessment_id)
    live = await _obligations(state["source_run"], sorted(state["live"]))
    open_question = next(
        (q for q in state["asked"] if q["answer"] is None), None
    )
    return {
        "id": state["id"],
        "run_id": state["run_id"],
        "source_run": state["source_run"],
        "scope": state["scope"],
        "complete": state["completed_at"] is not None,
        "candidates": len(state["candidates"]),
        "live": [
            {k: o[k] for k in ("id", "ref", "statement", "trigger_conditions")}
            for o in live
        ],
        "question": open_question,
        "answered": [q for q in state["asked"] if q["answer"] is not None],
    }
