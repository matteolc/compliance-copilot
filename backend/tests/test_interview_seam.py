"""Workflow B with the model stubbed.

Everything here except the wording of a question is deterministic: which
obligations are candidates, which proposal is chosen, what an answer prunes,
when to stop. Stub the wording and the rest is an ordinary test — which is
the whole point of keeping the selection out of the model.
"""

import pytest

from app import db
from app.llm.interview import Question, QuestionSet
from app.runs.tracker import RunTracker
from app.workflows import interview
from tests.stubs import ScriptedModel


async def an_ingest(duties: list[tuple[str, str, list[str]]]) -> int:
    """A finished ingest run with obligations carrying chosen conditions."""
    run = await db.fetchrow(
        "INSERT INTO run (workflow, status) VALUES ('ingest_wcag','succeeded') "
        "RETURNING id"
    )
    document = await db.fetchrow(
        """INSERT INTO source_document (instrument, version, title, url, content_hash)
           VALUES ('WCAG2.2','2.2','T','https://example.test','h') RETURNING id"""
    )
    for ref, statement, conditions in duties:
        clause = await db.fetchrow(
            """INSERT INTO clause (document_id, ref, anchor, title, path, level,
                                   body, url, obsolete, content_hash)
               VALUES ($1,$2,$2,$3,'p','A',$4,'https://example.test/#x',false,'h')
               RETURNING id""",
            document["id"], ref, f"Clause {ref}", statement,
        )
        await db.execute(
            """INSERT INTO obligation (clause_id, run_id, actor, modality, statement,
                                       trigger_conditions, trigger_logic,
                                       evidence_required, trigger_detectable,
                                       evidence_in_code, machine_decidable,
                                       decidable_with, confidence)
               VALUES ($1,$2,'author','must',$3,$4,'all',$5,
                       true,true,true,'source',0.9)""",
            clause["id"], run["id"], statement, conditions, ["evidence"],
        )
    return run["id"]


async def ids_for(source_run: int, *refs: str) -> list[int]:
    rows = await db.fetch(
        """SELECT o.id FROM obligation o JOIN clause c ON c.id=o.clause_id
            WHERE o.run_id=$1 AND c.ref = ANY($2) ORDER BY o.id""",
        source_run, list(refs),
    )
    return [r["id"] for r in rows]


def proposing(*questions: Question) -> ScriptedModel:
    return ScriptedModel({"propose questions": QuestionSet(questions=list(questions))})


@pytest.fixture
async def corpus():
    return await an_ingest([
        ("1.2.2", "Captions for prerecorded audio", ["the content has video"]),
        ("1.2.5", "Audio description", ["the content has video"]),
        ("3.3.8", "Accessible authentication", ["there is an authentication step"]),
        ("2.2.1", "Timing adjustable", ["a time limit is set by the content"]),
        ("4.1.2", "Name role value", []),          # unconditional: never prunable
    ])


async def test_every_obligation_is_a_candidate_before_anyone_answers(
    corpus, monkeypatch
):
    """Retrieval must not prune. Applicability is not semantic similarity: a
    captions clause applies if you have video, whether or not the word video
    appears in the sentence someone typed into a box. Filtering by likeness
    would be the guess this workflow exists to replace, one layer down."""
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["the content has video"], governs=video)),
    )

    tracker = await RunTracker.create("assess_applicability", {})
    await interview.start_assessment(
        tracker, source_run=corpus, scope="a static brochure site, no media"
    )

    state = await interview.read(
        (await db.fetchrow("SELECT id FROM assessment"))["id"]
    )
    assert state["candidates"] == 5, "nothing filtered before an answer"


async def test_no_prunes_exactly_what_the_question_governs(corpus, monkeypatch):
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["the content has video"], governs=video)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(
        tracker, source_run=corpus, scope="a site"
    )

    await interview.answer_question(
        opened["assessment_id"],
        question_id=opened["question"]["id"],
        answer="no",
    )

    state = await interview.read(opened["assessment_id"])
    assert {o["id"] for o in state["live"]}.isdisjoint(video)
    assert len(state["live"]) == 3


async def test_yes_prunes_nothing(corpus, monkeypatch):
    """A condition being met does not rule any duty out. The asymmetry is the
    whole logic of the interview and is easy to get backwards."""
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["x"], governs=video)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")

    await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="yes"
    )

    state = await interview.read(opened["assessment_id"])
    assert len(state["live"]) == 5


async def test_unsure_prunes_nothing_and_is_not_asked_again(corpus, monkeypatch):
    """`unsure` must never silently narrow an audit. It is recorded, it
    removes nothing, and the same question does not come back."""
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    auth = await ids_for(corpus, "3.3.8")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(
            Question(question="Is there video?", rationale="r",
                     asks_about=["x"], governs=video),
            Question(question="Is there a login?", rationale="r",
                     asks_about=["y"], governs=auth),
        ),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")

    second = await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="unsure"
    )

    state = await interview.read(opened["assessment_id"])
    assert len(state["live"]) == 5, "unsure removed something"
    assert second["question"]["question"] != opened["question"]["question"]


async def test_an_unconditional_obligation_survives_every_answer(corpus, monkeypatch):
    """4.1.2 states no conditions, so nothing can rule it out. A question
    that claimed to govern it would be the model over-claiming, and the
    selector only ever eliminates what the question actually governs."""
    everything = await ids_for(corpus, "1.2.2", "1.2.5", "3.3.8", "2.2.1", "4.1.2")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Does it have a user interface?", rationale="r",
                           asks_about=["x"], governs=everything)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")
    result = await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="no"
    )

    # The model claimed to govern all five, including the one that states no
    # conditions. That claim is refused rather than honoured.
    assert result["applies"] == 1
    unconditional = await ids_for(corpus, "4.1.2")
    assert result["obligations"] == unconditional

    answered = (await interview.read(opened["assessment_id"]))["answered"]
    assert len(answered[0]["eliminated"]) == 4, "and the trace records only four"


async def test_the_interview_ends_when_nothing_left_would_change_anything(
    corpus, monkeypatch
):
    """The stopping criterion: a proposal that governs nothing still live
    prunes nothing, so there is no question worth asking."""
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["x"], governs=[999_999])),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    result = await interview.start_assessment(
        tracker, source_run=corpus, scope="a site"
    )

    assert result["applies"] == 5
    assert result["questions_asked"] == 0
    row = await db.fetchrow("SELECT status FROM run WHERE id=$1", tracker.run_id)
    assert row["status"] == "succeeded"


# ── choosing, which is code and not the model ────────────────────────────────


def q(name: str, governs: list[int]) -> Question:
    return Question(question=name, rationale="r", asks_about=["x"], governs=governs)


def test_the_question_chosen_is_the_one_that_splits_closest_to_half():
    """Information gain over a yes/no split is maximised at half, and this is
    that, stated the way 04 states it. The model proposes; it never picks —
    so the choice is explainable and identical for identical state."""
    live = set(range(1, 11))
    chosen = interview.best_question(
        [q("governs one", [1]), q("governs five", list(range(1, 6))),
         q("governs nine", list(range(1, 10)))],
        live, set(), live,
    )
    assert chosen is not None
    assert chosen[0].question == "governs five"


def test_a_question_that_would_prune_nothing_is_not_asked():
    live = {1, 2, 3}
    assert interview.best_question([q("stale", [99])], live, set(), live) is None


def test_a_question_already_asked_is_not_asked_again():
    live = {1, 2, 3, 4}
    assert interview.best_question(
        [q("Is there video?", [1, 2])], live, {"is there video"}, live
    ) is None


def test_an_unconditional_obligation_is_never_in_the_eliminated_set():
    """The guard, at the unit level: 4 is prunable, 5 is not."""
    live = {1, 2, 3, 4, 5}
    chosen = interview.best_question(
        [q("everything", [1, 2, 3, 4, 5])], live, set(), {1, 2, 3, 4}
    )
    assert chosen is not None and 5 not in chosen[1]


async def test_an_answer_cannot_be_rewritten(corpus, monkeypatch):
    """Write-once, enforced in the database like `decision`. A question whose
    answer can be quietly changed is not evidence of anything."""
    import asyncpg

    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["x"], governs=video)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")
    question_id = opened["question"]["id"]
    await interview.answer_question(
        opened["assessment_id"], question_id=question_id, answer="no"
    )

    with pytest.raises(asyncpg.exceptions.RaiseError, match="write-once"):
        await db.execute(
            "UPDATE assessment_question SET answer='yes' WHERE id=$1", question_id
        )


async def test_answering_a_question_that_is_not_open_is_refused(corpus, monkeypatch):
    """Two proposals, so the interview is still open after the first answer —
    otherwise the refusal would be "already complete", which is a different
    guard."""
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    auth = await ids_for(corpus, "3.3.8")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(
            Question(question="Is there video?", rationale="r",
                     asks_about=["x"], governs=video),
            Question(question="Is there a login?", rationale="r",
                     asks_about=["y"], governs=auth),
        ),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")
    await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="no"
    )

    with pytest.raises(ValueError, match="not open"):
        await interview.answer_question(
            opened["assessment_id"],
            question_id=opened["question"]["id"],
            answer="yes",
        )


async def test_answering_a_finished_assessment_is_refused(corpus, monkeypatch):
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["x"], governs=video)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")
    done = await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="no"
    )
    assert done["applies"] == 3

    with pytest.raises(ValueError, match="already complete"):
        await interview.answer_question(
            opened["assessment_id"], question_id=opened["question"]["id"], answer="yes"
        )


async def test_the_run_parks_rather_than_dying_while_it_waits(corpus, monkeypatch):
    """The gate `runs/liveness.py` was built for. A parked run releases its
    claim — nothing is pretending to work on it — and the reaper leaves it
    alone, so an interview survives a restart and a lunch break."""
    from app.runs import liveness

    video = await ids_for(corpus, "1.2.2", "1.2.5")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(Question(question="Is there video?", rationale="r",
                           asks_about=["x"], governs=video)),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    await interview.start_assessment(tracker, source_run=corpus, scope="a site")

    row = await db.fetchrow(
        "SELECT status, owner FROM run WHERE id=$1", tracker.run_id
    )
    assert row["status"] == "awaiting_input"
    assert row["owner"] is None, "nothing is pretending to work on it"

    await db.execute(
        "UPDATE run SET heartbeat_at = now() - interval '1 day' WHERE id=$1",
        tracker.run_id,
    )
    assert tracker.run_id not in await liveness.reap(stale_after=60)
    assert (await db.fetchrow(
        "SELECT status FROM run WHERE id=$1", tracker.run_id
    ))["status"] == "awaiting_input"


async def test_a_second_turn_continues_the_trace_rather_than_restarting_it(
    corpus, monkeypatch
):
    """`RunTracker.resume`. A fresh tracker would restart seq at 1 and
    interleave the second turn's steps with the first turn's in the one view
    this product sells."""
    video = await ids_for(corpus, "1.2.2", "1.2.5")
    auth = await ids_for(corpus, "3.3.8")
    monkeypatch.setattr(
        interview, "call_json",
        proposing(
            Question(question="Is there video?", rationale="r",
                     asks_about=["x"], governs=video),
            Question(question="Is there a login?", rationale="r",
                     asks_about=["y"], governs=auth),
        ),
    )
    tracker = await RunTracker.create("assess_applicability", {})
    opened = await interview.start_assessment(tracker, source_run=corpus, scope="a site")
    await interview.answer_question(
        opened["assessment_id"], question_id=opened["question"]["id"], answer="no"
    )

    seqs = [r["seq"] for r in await db.fetch(
        "SELECT seq FROM step WHERE run_id=$1 ORDER BY seq", tracker.run_id
    )]
    assert seqs == sorted(set(seqs)), f"steps collided or went backwards: {seqs}"
    assert len(seqs) >= 5
