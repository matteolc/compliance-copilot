#!/usr/bin/env python3
"""Label the gold set one clause at a time.

    ./.venv/bin/python scripts/label_gold.py --who "Matteo" --split train
    ./.venv/bin/python scripts/label_gold.py --check
    ./.venv/bin/python scripts/label_gold.py --redo 1.2.5 --who "Matteo"
    ./.venv/bin/python scripts/label_gold.py --field machine_decidable \
        --redo 2.5.6 3.1.5 --who "Matteo"
    ./.venv/bin/python scripts/label_gold.py --show 1.2.4

Exists because friction is why gold sets never get written. Hand-editing 30
YAML entries is a chore, and a chore that can be deferred will be.

Every answer is validated before it is accepted and each clause is confirmed
before it is saved. That is not fussiness: a typo here becomes ground truth,
and ground truth is the one thing in this system nothing downstream can
question. An earlier version turned an unparseable answer into 0 without
comment, which is how 1.2.6 acquired a confident wrong label.

It never shows you what the extractor produced. Correcting a model's output is
not the same as reading the clause.
"""

import argparse
import pathlib
import sys
import textwrap

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

GOLD = pathlib.Path(__file__).resolve().parents[1] / "evals" / "gold" / "wcag22.yaml"
MODALITIES = ("must", "should", "may")

BOLD, DIM, GREEN, YELLOW, RED, CYAN, OFF = (
    "\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[0m"
)

GUIDANCE = f"""\
{BOLD}How to decide each field{OFF}

  {CYAN}obligation_count{OFF}
    How many distinct duties does this clause place on someone? Two duties a
    reviewer would check separately are two, even in one sentence. Alternatives
    ("either X or Y") are usually {BOLD}one{OFF} duty with a choice of evidence,
    not two. Graded within +/- 1, so do not agonise.

    An {BOLD}exception{OFF} is not a duty. "unless essential", "except when the
    target is in a sentence" — these narrow a duty you have already counted.
    A reviewer checks the duty, then asks whether this instance is excused.

    An {BOLD}advisory note{OFF} is not a duty either. WCAG clauses carry
    paragraphs that explain, warn or recommend and impose nothing —
    "consultation with privacy professionals and legal counsel is advised". If
    deleting the sentence would not change what anyone has to build, no duty
    went with it.

    {DIM}Both rules added 2026-11-27. They close a gap rather than invent
    anything: the extractor's prompt has always been told to ignore notes and
    editorial matter, and the scope-versus-exception split is already written
    under trigger_detectable below. Neither had ever reached this field.

    Say so plainly: unlike the 2026-11-26 correction, which followed a
    disagreement you had already written down, this one runs in the
    extractor's favour on the two clauses that prompted it. If you think
    either rule is wrong, then the rule is wrong — not your label.{OFF}

  {CYAN}modalities{OFF}
    One of must/should/may per duty. Every WCAG success criterion is a
    conformance requirement, so this is almost always all `must`. A `may` here
    is a strong claim — it usually means an exception has been read as a
    permission.

  {CYAN}trigger_detectable{OFF}
    Could an agent tell, from the code, that this duty {BOLD}applies here{OFF}? This is
    about the trigger, not the duty.

    Ask it about the clause's {BOLD}scope{OFF} only — what puts the content in reach of
    the rule. Its {BOLD}exceptions{OFF} are a different question: an exception you cannot
    judge does not hide the duty, it stops you closing it, and that belongs to
    machine_decidable. A clause with no scope condition always applies:
    detectable.

      "the page contains a video"                  -> detectable
      "a time limit has been set"                  -> detectable: a timer is
                                                      written somewhere
      "except where it is essential"               -> an EXCEPTION. ignore it
                                                      here; count it against
                                                      decidable
      "the text is above lower secondary
       reading level"                              -> not: a judgement about
                                                      the content
      "the user has consented"                     -> not: the repository does
                                                      not record it

    Where the condition lives decides it, not how hard it is to look. Reading
    code is the agent's job, so "you would have to inspect the source" is not a
    reason to say no. If an agent cannot tell it is in the situation the clause
    describes, it can never report the duty breached — however clean the rule
    for the duty is.

    {DIM}Corrected 2026-11-26, twice. This text first gave "a time limit has been
    set" as NOT detectable, because it lives in behaviour rather than markup —
    wrong for a product that reads a repository. Scoring the next run then
    showed both sides treating a clause's EXCEPTIONS as part of its trigger,
    which marks almost every WCAG clause undetectable. The 18 train clauses
    were labelled before both corrections.{OFF}

  {CYAN}evidence_in_code{OFF}
    Could an agent FIND AND QUOTE the artefact bearing on this duty, by reading
    source or the rendered DOM? A caption track, an alt attribute, a contrast
    value, a focus style. {BOLD}Yes even when judging whether it is any good needs
    a person.{OFF} No only when nothing in a repository speaks to the duty at all.

  {CYAN}machine_decidable{OFF}
    Could an agent reach a defensible {BOLD}failure{OFF} verdict alone? Work it out:

      1. Write the failing condition as a rule over things a program can read —
         an element, an attribute, a computed style, a number, a call site.
      2. No such rule can be written -> false.
      3. One can, and two careful reviewers running it would agree -> true.

      "contrast ratio below 4.5:1"                 -> a rule
      "a non-empty <title> exists"                 -> a rule
      "the alt text describes the image"           -> a judgement
      "the captions are accurate"                  -> a judgement

    A word like "appropriate" or "essential" in the clause does not settle this
    on its own; ask what the rule would be. And it does not mean certifying
    compliance — a rule that catches the clear failures is enough.

    Over-claiming is still penalised twice as hard.

  {CYAN}key_duties{OFF}
    One short phrase per duty, in your words. Not graded yet. It records what
    you meant by the count, which is what makes a disagreement reviewable.

{DIM}Nothing is saved until you confirm it, and a bad answer is re-asked rather
than guessed at. Ctrl-C stops; finished clauses are kept.{OFF}
"""


def load() -> dict:
    return yaml.safe_load(GOLD.read_text())


def save(data: dict) -> None:
    header = []
    for line in GOLD.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            header.append(line)
        else:
            break
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=78)
    GOLD.write_text("\n".join(header).rstrip() + "\n\n" + body)


def show(clause: dict) -> None:
    done = (
        f"{GREEN}labelled by {clause['labelled_by']}{OFF}"
        if clause["labelled_by"]
        else f"{YELLOW}unlabelled{OFF}"
    )
    print(
        f"\n{BOLD}{clause['ref']} {clause['title']}{OFF}  "
        f"{DIM}(Level {clause['level']}, {clause['split']}){OFF}  {done}"
    )
    print(f"{DIM}{clause['url']}{OFF}")
    print(f"{DIM}strata: {', '.join(clause['strata'])}{OFF}\n")
    for paragraph in clause["clause_text"].strip().split("\n"):
        print(textwrap.fill(paragraph, 76, initial_indent="  ", subsequent_indent="  "))


# ── asking, with no silent defaults ──────────────────────────────────────────


def ask_text(prompt: str, *, allow_blank: bool = False) -> str:
    while True:
        value = input(f"  {CYAN}{prompt}{OFF} ").strip()
        if value or allow_blank:
            return value
        print(f"  {DIM}something is needed here{OFF}")


def ask_int(prompt: str, *, maximum: int | None = None, words: tuple = ()) -> int | str:
    """Re-ask until the answer is a number in range, or one of `words`.

    Never falls back to a default. A number you did not mean is worse than
    being asked again, because nothing downstream can tell the two apart.
    """
    while True:
        raw = input(f"  {CYAN}{prompt}{OFF} ").strip().lower()
        if raw in words:
            return raw
        try:
            value = int(raw)
        except ValueError:
            hint = f", or {'/'.join(words)}" if words else ""
            print(f"  {RED}'{raw}' is not a number{OFF}{DIM} — give me a number{hint}{OFF}")
            continue
        if value < 0:
            print(f"  {RED}cannot be negative{OFF}")
            continue
        if maximum is not None and value > maximum:
            print(f"  {RED}cannot be more than {maximum}{OFF}{DIM} — there are only {maximum}{OFF}")
            continue
        return value


def ask_modalities(count: int) -> list[str]:
    while True:
        raw = ask_text(
            f"modality for each of the {count}? (blank = all 'must')", allow_blank=True
        )
        parsed = raw.split() if raw else ["must"] * count
        unknown = [m for m in parsed if m not in MODALITIES]
        if unknown:
            print(f"  {RED}not a modality: {', '.join(unknown)}{OFF}{DIM} — use {'/'.join(MODALITIES)}{OFF}")
            continue
        if len(parsed) != count:
            print(f"  {RED}{len(parsed)} given for {count} duties{OFF}{DIM} — one each, or blank{OFF}")
            continue
        return parsed


def summarise(clause: dict) -> None:
    expected = clause["expected"]
    print(f"\n  {DIM}── to be recorded for {clause['ref']} ──{OFF}")
    print(f"    duties            {expected['obligation_count']}")
    print(f"    modalities        {' '.join(expected['modalities'])}")
    print(f"    trigger detectable {expected['trigger_detectable']}")
    print(f"    evidence in code  {expected['evidence_in_code']}")
    print(f"    machine decidable {expected['machine_decidable']}")
    for index, rule in enumerate(expected.get("decision_rules") or [], 1):
        print(f"    rule {index}            {rule}")
    for index, duty in enumerate(expected["key_duties"], 1):
        print(f"    duty {index}            {duty}")
    if clause["notes"]:
        print(f"    notes             {clause['notes']}")


def ask_rules(decidable: int) -> list[str]:
    """For each duty called decidable, the check that settles it. Optional.

    Asked AFTER the count, and skippable, on purpose. Making it required would
    change what `machine_decidable` means between the two splits, and the
    train clauses were labelled without it. Answered, it turns a claim into
    something another person can disagree with: "contrast below 4.5:1 computed
    from the rendered styles" can be argued with, "yes, decidable" cannot.

    Nothing grades these. They are here because the open question in this eval
    is whether 70% of WCAG really is machine-decidable, and the cheapest way to
    find out is to ask for the rules and read them.
    """
    if decidable < 1:
        return []
    print(f"  {DIM}optional: the check that settles each one. Enter skips.{OFF}")
    rules = [
        ask_text(f"  rule {index + 1} of {decidable}", allow_blank=True)
        for index in range(decidable)
    ]
    return [r for r in rules if r]


def label_one(clause: dict, who: str) -> bool:
    """Returns False if the user asked to stop. Saves nothing until confirmed."""
    show(clause)
    print()
    while True:
        count = ask_int(
            "how many duties? (number, 's' to skip, 'q' to stop)", words=("s", "q")
        )
        if count == "q":
            return False
        if count == "s":
            return True

        modalities = ask_modalities(count)
        # Asked in prerequisite order, each capped by what it depends on.
        # Capping is not a nudge: an agent that cannot tell a duty applies, or
        # cannot find what bears on it, cannot report it breached. The database
        # enforces the same thing.
        detectable = ask_int(
            f"how many of the {count} could an agent tell APPLY here?",
            maximum=count,
        )
        evidence = ask_int(
            f"how many of the {count} have evidence an agent could find?",
            maximum=count,
        )
        decidable = ask_int(
            f"and how many could it decide alone? (needs both of the above)",
            maximum=min(detectable, evidence),
        )
        rules = ask_rules(decidable)
        duties = [
            ask_text(f"duty {index + 1} in a few words", allow_blank=True)
            for index in range(count)
        ]
        notes = ask_text("notes? (blank for none)", allow_blank=True)

        clause["expected"] = {
            "obligation_count": count,
            "modalities": modalities,
            "trigger_detectable": detectable,
            "evidence_in_code": evidence,
            "machine_decidable": decidable,
            "decision_rules": rules,
            "key_duties": [d for d in duties if d],
        }
        clause["notes"] = notes
        summarise(clause)

        answer = ask_text("keep it? (enter = yes, 'r' = redo this clause)", allow_blank=True)
        if answer.lower() != "r":
            clause["labelled_by"] = who
            print(f"  {GREEN}recorded{OFF}")
            return True
        print(f"  {DIM}starting this clause again{OFF}\n")


# ── checking what is already in the file ─────────────────────────────────────


def check(data: dict) -> int:
    """Find labels that cannot be right, whatever anyone meant by them."""
    problems: list[str] = []
    for clause in data["clauses"]:
        if not clause["labelled_by"]:
            continue
        expected, ref = clause["expected"], clause["ref"]
        count = expected["obligation_count"]
        if not isinstance(count, int) or count < 0:
            problems.append(f"{ref}: obligation_count is {count!r}")
            continue
        detectable = expected.get("trigger_detectable")
        evidence = expected.get("evidence_in_code")
        decidable = expected.get("machine_decidable")
        for name, value in (
            ("trigger_detectable", detectable),
            ("evidence_in_code", evidence),
            ("machine_decidable", decidable),
        ):
            if value is None:
                problems.append(f"{ref}: {name} unanswered")
            elif value > count:
                problems.append(f"{ref}: {name} {value} of {count} duties — more than exist")
        if None not in (detectable, evidence, decidable):
            if decidable > min(detectable, evidence):
                problems.append(
                    f"{ref}: {decidable} decidable but only {detectable} detectable"
                    f" and {evidence} with evidence — a duty cannot be settled"
                    " unless an agent can tell it applies and find what bears on it"
                )
        if len(expected["modalities"]) != count:
            problems.append(
                f"{ref}: {len(expected['modalities'])} modalities for {count} duties"
            )
        unknown = [m for m in expected["modalities"] if m not in MODALITIES]
        if unknown:
            problems.append(f"{ref}: not a modality: {', '.join(unknown)}")
        if len(expected["key_duties"]) != count:
            problems.append(
                f"{ref}: {len(expected['key_duties'])} duties described, {count} counted"
                f" {DIM}(not fatal — the count is what is graded){OFF}"
            )

    labelled = sum(1 for c in data["clauses"] if c["labelled_by"])
    print(f"\n{BOLD}Gold set check{OFF}  {labelled}/{len(data['clauses'])} labelled")
    if not problems:
        print(f"  {GREEN}nothing impossible found{OFF}")
        return 0
    for problem in problems:
        print(f"  {RED}x{OFF} {problem}")
    print(
        f"\n{DIM}fix one answer:  --field <name> --redo <refs> --who \"your name\""
        f"\nfix a whole clause: --redo <refs> --who \"your name\"{OFF}"
    )
    return 1


def restore_chain(expected: dict) -> None:
    """Re-ask decidability when a lowered prerequisite leaves it impossible.

    `check` finds this afterwards, and afterwards is too late in the only
    way that matters: the file sat on disk in a state that cannot be true,
    and the one person who could resolve it had moved on to another clause.
    Ask here, capped, while they are still looking at it.
    """
    ceiling = min(
        expected.get("trigger_detectable") or 0,
        expected.get("evidence_in_code") or 0,
    )
    current = expected.get("machine_decidable")
    if current is None or current <= ceiling:
        return
    print(
        f"  {YELLOW}that leaves machine_decidable at {current}, above the "
        f"{ceiling} this clause can now support{OFF}"
    )
    expected["machine_decidable"] = ask_int(
        f"so how many of the {ceiling} could an agent decide alone?",
        maximum=ceiling,
    )


def revisit(
    data: dict,
    field: str,
    who: str,
    split: str | None,
    refs: list[str] | None = None,
) -> int:
    """Re-ask one field on clauses already labelled.

    A sharpened definition invalidates one answer, not a whole clause: the
    duty count and the modalities were decided against wording that did not
    change. Re-asking everything would be a tax on having labelled early, and
    a tax people pay by not re-labelling at all.
    """
    pending = [
        c for c in data["clauses"]
        if c["labelled_by"]
        and (not split or c["split"] == split)
        and (not refs or c["ref"] in refs)
    ]
    print(GUIDANCE)
    print(f"Revisiting {field} on {len(pending)} clauses. Everything else is kept.\n")

    for clause in pending:
        try:
            show(clause)
            expected = clause["expected"]
            count = expected["obligation_count"]
            print(f"\n  {DIM}you recorded {count} duties: "
                  f"{'; '.join(expected['key_duties'])}{OFF}")
            current = expected.get(field)
            if field == "machine_decidable":
                ceiling = min(
                    expected.get("trigger_detectable") or 0,
                    expected.get("evidence_in_code") or 0,
                )
            else:
                ceiling = count
            question = {
                "trigger_detectable": "an agent could tell APPLY here",
                "evidence_in_code": "have evidence an agent could find",
                "machine_decidable": "an agent could decide alone",
            }[field]
            print(f"  {DIM}trigger_detectable {expected.get('trigger_detectable')}, "
                  f"evidence_in_code {expected.get('evidence_in_code')}, "
                  f"machine_decidable {expected.get('machine_decidable')}{OFF}\n")
            keeps = f"keeps {current}" if current is not None else "no answer yet"
            answer = ask_int(
                f"how many of the {ceiling} {question}? ('k' {keeps}, 'q' stops)",
                maximum=ceiling,
                words=("k", "q"),
            )
            if answer == "q":
                break
            if answer == "k":
                print(f"  {DIM}kept{OFF}")
                continue
            if answer != current:
                print(f"  {GREEN}changed {current} -> {answer}{OFF}")
            expected[field] = answer
            restore_chain(expected)
            clause["labelled_by"] = who
        except (KeyboardInterrupt, EOFError):
            print("\nstopping — changes so far are kept")
            break
        finally:
            save(data)

    return check(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--who", help="your name, recorded on each clause")
    parser.add_argument("--show", metavar="REF", help="print one clause and exit")
    parser.add_argument(
        "--redo",
        metavar="REF",
        nargs="+",
        help="re-label these refs from scratch, or scope --field to them",
    )
    parser.add_argument(
        "--field",
        choices=["trigger_detectable", "evidence_in_code", "machine_decidable"],
        help="revisit one answer on labelled clauses, leaving the rest alone; "
        "narrow it to particular clauses with --redo",
    )
    parser.add_argument("--check", action="store_true", help="validate existing labels")
    parser.add_argument("--split", choices=["train", "test"])
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args()

    data = load()
    clauses = data["clauses"]

    if args.show:
        match = next((c for c in clauses if c["ref"] == args.show), None)
        if not match:
            print(f"no clause {args.show} in the gold set", file=sys.stderr)
            return 1
        show(match)
        return 0

    if args.check:
        return check(data)

    if args.field:
        if not args.who:
            print("--field needs --who", file=sys.stderr)
            return 1
        return revisit(data, args.field, args.who, args.split, args.redo)

    if args.redo:
        unknown = [r for r in args.redo if not any(c["ref"] == r for c in clauses)]
        if unknown:
            print(f"not in the gold set: {', '.join(unknown)}", file=sys.stderr)
            return 1
        if not args.who:
            print("--redo needs --who", file=sys.stderr)
            return 1
        pending = [c for c in clauses if c["ref"] in args.redo]
        for clause in pending:
            clause["labelled_by"] = None
    else:
        if args.progress or not args.who:
            done = sum(1 for c in clauses if c["labelled_by"])
            print(f"\n{BOLD}Gold set{OFF}  {done}/{len(clauses)} labelled")
            for clause in clauses:
                mark = f"{GREEN}done{OFF}" if clause["labelled_by"] else f"{DIM}....{OFF}"
                print(f"  {mark}  {clause['split']:5} {clause['ref']:7} {clause['title']}")
            if not args.who:
                print(f"\n{DIM}pass --who \"your name\" to start labelling{OFF}")
            return 0

        print(GUIDANCE)
        pending = [
            c for c in clauses
            if not c["labelled_by"] and (not args.split or c["split"] == args.split)
        ]
        print(f"{len(pending)} clauses to go.\n")

    for clause in pending:
        try:
            if not label_one(clause, args.who):
                break
        except (KeyboardInterrupt, EOFError):
            print("\nstopping — finished clauses are kept")
            break
        finally:
            save(data)

    remaining = sum(1 for c in clauses if not c["labelled_by"])
    print(f"\n{BOLD}{len(clauses) - remaining}/{len(clauses)} labelled{OFF}")
    if remaining:
        print(f"{DIM}run again to continue{OFF}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
