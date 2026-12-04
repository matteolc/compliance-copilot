"""Reading a repository. Deterministic — no model in this module.

Everything here either reads files or runs regexes over them. The model plans
the search and judges the result; it never decides what is in a file. That
split is [ADR 0003](../../../docs/decisions/0003-deterministic-structure-parsing.md)
applied to the second corpus: clause boundaries cannot be hallucinated, and
neither can line numbers.

The retrieval shape exists because the obvious approach does not survive a real
target. Putting the whole repository in one prompt worked on a 28,862-character
frontend and died on a real 317-file Next.js application:
816,046 characters, measured at 335,990 tokens against a 200k context.

That application is called **the reference app** throughout these comments. It
belongs to somebody else, so it is not named and the few of its symbols quoted
below are renamed — the shape of a signature is what each lesson turns on, and
the shape is what is kept.
"""

import json
import logging
import pathlib
import re
import subprocess
from collections import Counter

from pydantic import BaseModel

log = logging.getLogger(__name__)

SOURCE_SUFFIXES = {".html", ".ts", ".tsx", ".css", ".js", ".jsx", ".mjs", ".cjs"}
# Directories whose contents are GENERATED. A finding that cites one is
# meaningless: `coverage/lcov-report/…/foo.tsx.html` is a report ABOUT the
# code, not the code, and nobody can fix an accessibility defect there.
#
# `coverage` was added after the first real repository. On the reference app it
# was 281 of 598 files and **81% of all the text** — the audit would have
# spent four fifths of its evidence budget on an lcov report, and the elision
# note was already naming those files as the ones losing breach matches. No
# fixture could have produced this; only a real checkout has build output
# lying around in it.
SKIP_DIRS = {
    "node_modules", "dist", ".git", "__pycache__", ".venv", "build",
    ".next", "out", "coverage", ".nyc_output", "storybook-static",
    ".turbo", ".cache", ".svelte-kit",
}

# Per-obligation caps. A pattern that matches half the repository tells you
# nothing and costs a fortune to send, so it is truncated and SAID to be.
# Lines are cheap; the context windows below are what cost — and only the
# first 18 hits get one, so a hit past that is a single line in the prompt.
# Raised from 60 once truncation, not plan variance, turned out to be what
# blocked verdicts.
#
# Raised again, from 120, for the same reason one tier over. A source file is
# a sparse document: the largest finding over 281 files of the reference app
# matched 210 lines, and most matched under 120. A DOM capture is a dense
# one — every element is a line and every line is a candidate — so five
# routes put 1585 contrast-bearing lines in front of a budget tuned for one
# route, and run 77 refused four verdicts it had the evidence for.
#
# 400 because it is where the two tiers meet: the biggest real source finding
# now fits whole, and five DOM documents get 80 lines each. It is NOT where
# elision stops. Replaying run 77 at 1000 still showed 719 of 1585 contrast
# matches, so there is no budget at which a dense duty over several routes
# shows everything, and the elision note — not this number — is what has to
# carry the rest.
MAX_HITS = 400

# The FLOOR on how many hits one document may contribute, not the cap. The cap
# is this budget spread over the documents that actually have hits, because
# what this limit exists to prevent is one file hiding the others — and with
# few documents there are no others to hide.
#
# A fixed 2 was right while every caller was a repository of hundreds of
# files. The DOM tier made it wrong: a capture is ONE document per route, so
# a single-route audit showed the judge 2 scope lines and 2 decisive lines out
# of 86 matches, and every verdict came back `needs_human` citing evidence it
# had not been shown. The rule, not the number, was the bug.
PER_FILE = 2

# How much of MAX_HITS is held back for hits that are not `scope`.
#
# Scope hits establish that a clause governs the repository; 120 of them say
# nothing that 80 do not. Breach and compliance hits ARE the verdict. Letting
# scope take the budget in file order therefore spends it on the cheapest
# evidence and drops the decisive line — measured on `evals/fixtures/
# scope-flood`, where 211 scope hits elided the repository's only breach.
#
# A reserve rather than a reversal: non-scope patterns can be noisy too, and
# "compliance" matches flooding out scope would be the same bug mirrored.
# Unused reserve goes back to scope, so this costs nothing when a repository
# has few non-scope hits — which is almost all of them.
#
# Kept at 30% of the budget when MAX_HITS rose, which makes it exactly the
# whole of the old budget.
DECISIVE_RESERVE = 120
MAX_LINE = 400

# How many component names the planner is shown. Enough to cover a design
# system, short enough to stay a rounding error in the prompt.
MAX_VOCAB = 60

# A matched line alone cannot settle most of WCAG. `<Icon icon='close' />` is
# compliant or not depending on the button around it, and `<LogoWhite />`
# depending on what it renders. So two more deterministic passes: a window
# around each hit, and the definition of the components the hits mention.
CONTEXT_LINES = 4

# How many of the shown hits carry that window. The windows are what a hits
# section actually costs — a bare line is one line, a windowed one is nine —
# so this is a budget of its own and is spent like one, by `context_budget()`.
CONTEXT_FOR = 18
MAX_SYMBOLS = 8
SYMBOL_LINES = 34

# Symbol resolution followed matches to what they CALL. Run 40 showed the
# other direction matters too: a hit inside a component depends on that
# component's own signature, and `CONTEXT_LINES` around the hit is not
# reliably enough to see it. A separate, small budget, spent after the
# called symbols, so low-signal neighbours cannot crowd those out.
MAX_ENCLOSING = 4

# Top-level definitions only — no leading whitespace. A `const x = useRef()`
# nested two levels in is not the unit that gives a matched line meaning, and
# matching it would spend the budget on noise.
ENCLOSING = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+(?P<fn>[A-Za-z_$][\w$]*)"
    r"|(?:const|let|var|class)\s+(?P<var>[A-Za-z_$][\w$]*)\s*[:=(])"
)

# Translation lookups. `t("title")` is evidence the search can see and cannot
# read, and on the reference app "the value of t(\"title\") is not visible" was
# one of three reasons a verdict was withheld. The value was `"Acme Portal"`,
# sitting in src/messages/en.json.
TRANSLATION_DIRS = {"messages", "locales", "i18n", "lang", "translations"}
TRANSLATION_CALL = re.compile(r"\bt\(\s*[\"']([A-Za-z0-9_.\-]+)[\"']")
MAX_KEYS = 20

# ── redaction ────────────────────────────────────────────────────────────────
#
# A matched line goes into a prompt, a `step.output` row, the `finding.evidence`
# column and the trace UI. A repository may hold a credential in a fixture, a
# committed `.env`, or a snippet someone pasted — and a planner writing patterns
# for an authentication clause will happily search for `token` and `key`.
# docs/spec/07-security-and-trust.md called this the biggest gap in the
# workflow as built.
#
# The hard part is NOT catching secrets. It is not destroying evidence. This
# tool's whole output is quoted lines, and an over-eager redactor silently
# turns a citable finding into an unciteable one — which looks like the
# auditor being cautious rather than like a bug. Two rules follow:
#
#   1. The assignment rule fires only on a STRING LITERAL. `token: AuthToken`
#      is a TypeScript annotation and `const [password, setPassword] =
#      useState("")` is a hook, and neither is a credential. Requiring quotes
#      and 8+ characters excludes both, along with `secret: true`.
#   2. The identifier must be the secret-named one, never the value. So
#      `type="password"`, `autoComplete="current-password"` and
#      `htmlFor="password"` are untouched — which matters, because one of the
#      eval fixtures is a sign-in form and 3.3.8 cannot be judged without them.
#
# Everything is replaced in place and line counts never change, so every
# `file:line` a finding cites still resolves.
REDACTION_MARK = "[redacted secret]"

_SECRET_NAME = (
    r"(?:api[_-]?keys?|apikeys?|secrets?|client[_-]?secret|secret[_-]?key"
    r"|tokens?|auth[_-]?token|access[_-]?token|refresh[_-]?token|id[_-]?token"
    r"|bearer|passwords?|passwd|pwd|credentials?|private[_-]?key"
    r"|access[_-]?key|encryption[_-]?key|session[_-]?secret|signing[_-]?key"
    r"|connection[_-]?string|conn[_-]?str|dsn|sas[_-]?token|webhook[_-]?secret)"
)

# A quoted literal of 8+ characters assigned to one of those names.
SECRET_ASSIGNMENT = re.compile(
    r"\b" + _SECRET_NAME + r"\b\s*[:=]\s*"
    r"(?P<q>[\"'`])(?P<value>(?:\\.|(?!(?P=q))[^\\\r\n]){8,}?)(?P=q)",
    re.IGNORECASE,
)

# Shapes that are credentials wherever they appear, named or not.
SECRET_TOKEN = re.compile("|".join([
    r"AKIA[0-9A-Z]{16}",                                   # AWS access key id
    r"gh[pousr]_[A-Za-z0-9]{30,}",                         # GitHub
    r"sk-ant-[A-Za-z0-9_\-]{20,}",                         # Anthropic
    r"sk-[A-Za-z0-9]{32,}",                                # OpenAI-shaped
    r"xox[abprs]-[A-Za-z0-9-]{10,}",                       # Slack
    r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}",               # Stripe
    r"AIza[0-9A-Za-z_\-]{35}",                             # Google
    r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",  # JWT
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",                 # PEM header
    r"(?<=://)[^/\s:@]{1,64}:[^/\s:@]{1,64}(?=@)",          # basic auth in a URL
]))

# A line that is nothing but base64. The body of a PEM block looks like this,
# and so does an inlined binary; neither is evidence about accessibility, and
# the second is prompt weight nobody is paying for on purpose.
BASE64_LINE = re.compile(r"^(\s*)[A-Za-z0-9+/]{40,}={0,2}(\s*)$")


def redact(text: str) -> tuple[str, int]:
    """Replace credential-shaped values. Returns the text and how many went.

    In place, line for line: a finding cites `file:line`, and a redactor that
    reflowed the file would invalidate every citation in the run.
    """
    count = 0

    def value(match: re.Match) -> str:
        nonlocal count
        count += 1
        start = match.start("value") - match.start(0)
        return match.group(0)[:start] + REDACTION_MARK + match.group("q")

    def whole(match: re.Match) -> str:
        nonlocal count
        count += 1
        return REDACTION_MARK

    text = SECRET_ASSIGNMENT.sub(value, text)
    text = SECRET_TOKEN.sub(whole, text)

    lines = text.split("\n")
    for index, line in enumerate(lines):
        found = BASE64_LINE.match(line)
        if found:
            count += 1
            lines[index] = f"{found.group(1)}{REDACTION_MARK}{found.group(2)}"
    return "\n".join(lines), count


def redaction_count(files: dict[str, str]) -> int:
    """How many credentials were removed from what was collected."""
    return sum(text.count(REDACTION_MARK) for text in files.values())


DEFINITION = (
    r"(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+{name}\b|(?:const|let|var|class)\s+{name}\s*[:=(])"
)

JSX_COMPONENT = re.compile(r"<([A-Z][A-Za-z0-9_.]*)[\s/>\n]")
JSX_ELEMENT = re.compile(r"<([a-z][a-z0-9-]*)[\s/>\n]")
IMPORT_NAMED = re.compile(
    r"import\s+(?:type\s+)?\{([^}]*)\}\s+from\s+[\"\']([^\"\']+)[\"\']"
)
IMPORT_DEFAULT = re.compile(
    r"import\s+(?:type\s+)?([A-Z][A-Za-z0-9_]*)\s+from\s+[\"\']([^\"\']+)[\"\']"
)

# Only real HTML elements. Without this the JSX element regex also collects
# TypeScript generics — `Array<string>` and `<typeof X>` turned up as the
# elements `string` and `typeof`, which is noise in a prompt that exists to
# tell the planner what this codebase contains.
HTML_ELEMENTS = frozenset("""
a abbr address area article aside audio b base bdi bdo blockquote body br
button canvas caption cite code col colgroup data datalist dd del details
dfn dialog div dl dt em embed fieldset figcaption figure footer form h1 h2
h3 h4 h5 h6 head header hgroup hr html i iframe img input ins kbd label
legend li link main map mark menu meta meter nav noscript object ol optgroup
option output p param picture pre progress q rp rt ruby s samp script search
section select slot small source span strong style sub summary sup table
tbody td template textarea tfoot th thead time title tr track u ul var video
wbr svg path circle rect g use symbol defs
""".split())


# ── the shapes the rest of the audit passes around ───────────────────────────


class Pattern(BaseModel):
    regex: str
    what: str
    finds: str  # scope | breach | compliance


# Most decisive first. A line that matches both a scope pattern and a breach
# pattern IS a breach line that also happens to be in scope, and labelling it
# by whichever pattern the planner happened to list first is how a breach
# disappears into the scope group.
DECISIVENESS = ("breach", "compliance", "scope")


class Hit(BaseModel):
    file: str
    line: int
    text: str
    what: str
    # The most decisive kind this line matched. What the selection budget and
    # the judge's label use.
    finds: str
    # EVERY kind it matched. `finds` alone cannot answer "is this line in
    # scope?" once a breach outranks the scope pattern that also matched it,
    # and `applies` turns on exactly that question.
    kinds: list[str] = []
    context: list[str] = []


def scope_hits(hits: list["Hit"]) -> list["Hit"]:
    """The matches that put the clause in reach, however else they are labelled.

    One definition, because `applies` is computed from this in the workflow,
    stated to the judge in the prompt, and stored on the finding — and three
    copies of "what counts as a scope match" is how those three disagree.
    """
    return [h for h in hits if "scope" in (h.kinds or [h.finds])]


class Symbol(BaseModel):
    name: str
    where: str          # "path.tsx:120" or the package it came from
    body: list[str]     # empty when it lives outside this repository


class Citation(BaseModel):
    file: str
    snippet: str


# ── reading the repository ───────────────────────────────────────────────────


def resolve_repo(target: str, root: pathlib.Path) -> pathlib.Path:
    """Resolve an audit target, refusing anything outside `root`.

    `POST /api/audit` takes a path and this process reads it, which on an
    endpoint with no authentication is an arbitrary-file-read primitive —
    `/etc` is a directory too, and its contents would come back inside an
    audit's evidence. Confining the target to a configured root does not
    make the endpoint safe to expose (see
    [07 — Security and trust](../../../docs/spec/07-security-and-trust.md)),
    but it keeps a local misconfiguration from becoming a host-wide one.

    Resolution happens BEFORE the containment check so that `..` and symlinks
    are already collapsed; checking the string first is the version of this
    that does not work.
    """
    path = pathlib.Path(target).expanduser()
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    root = root.resolve()

    if not path.is_relative_to(root):
        raise ValueError(f"{target!r} is outside the audit root {root}")
    if not path.is_dir():
        raise ValueError(f"{target!r} is not a directory")
    return path


def collect(repo: pathlib.Path, *, include_tests: bool = False) -> dict[str, str]:
    """Every source file, keyed by its path relative to the repository root.

    Redacted on the way in. This is one of the two doors repository text
    enters by — `translations()` is the other — and everything downstream
    (hits, context windows, symbol bodies, the grounding check, what is
    stored on the finding) reads this dict. Redacting here means no caller
    can forget to, and the grounding check stays honest because it compares
    the model's snippet against the same redacted text the model was shown.
    """
    files: dict[str, str] = {}
    root = repo.resolve()
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or any(p in SKIP_DIRS for p in path.parts):
            continue
        # A symlink that leaves the repository is not part of the repository.
        #
        # `resolve_repo` confines the TARGET of an audit and was the whole of
        # the containment story; this is the hole underneath it. `is_file()`
        # follows symlinks, so a link committed inside an audited checkout —
        # `config.ts -> /etc/passwd`, or anything under the operator's home —
        # was read, redacted as source, quoted into `finding.evidence` and
        # rendered in the UI. The audited repository is UNTRUSTED input
        # (principle 6), and a file it can name is a file it can exfiltrate.
        #
        # Links that stay inside the checkout are followed, because those are
        # ordinary: a monorepo linking a shared config is not an attack.
        if path.is_symlink() and not path.resolve().is_relative_to(root):
            log.warning("skipping symlink out of the repository: %s", path)
            continue
        if path.suffix not in SOURCE_SUFFIXES:
            continue
        if not include_tests and (".test." in path.name or ".spec." in path.name):
            continue
        try:
            files[str(path.relative_to(repo))] = redact(
                path.read_text(errors="replace")
            )[0]
        except OSError:
            continue
    return files


def revision(repo: pathlib.Path) -> str | None:
    """The commit being audited, if the target is a checkout.

    Without it a finding cannot be re-checked: it cites `file:line`, and both
    move. Absence is normal and not an error — a directory need not be a
    repository — so this returns None rather than raising.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def vocabulary(files: dict[str, str]) -> tuple[str, dict[str, str]]:
    """What this repository calls things. Deterministic — no model.

    The planner writes patterns from the obligation and never sees the code,
    so it guesses the generic spellings: `<img`, `<svg`, `role="img"`. On
    the reference app that found 3 of 23 pieces of non-text content and reported
    1.1.1 satisfied, because the other twenty are `<Icon>` from a design
    system and nothing was looking for that name.

    A component name is not guessable from a clause. It is trivially readable
    from the imports, so it is read rather than guessed.
    """
    components: Counter[str] = Counter()
    elements: Counter[str] = Counter()
    origin: dict[str, str] = {}

    for body in files.values():
        for match in IMPORT_NAMED.finditer(body):
            for raw in match.group(1).split(","):
                name = raw.strip().split(" as ")[-1].strip()
                if name[:1].isupper():
                    origin.setdefault(name, match.group(2))
        for match in IMPORT_DEFAULT.finditer(body):
            origin.setdefault(match.group(1), match.group(2))
        components.update(JSX_COMPONENT.findall(body))
        elements.update(t for t in JSX_ELEMENT.findall(body) if t in HTML_ELEMENTS)

    if not components and not elements:
        return "  (no JSX found — this may not be a component-based UI)", origin

    lines = ["Components in use, most-used first:"]
    for name, count in components.most_common(MAX_VOCAB):
        lines.append(f"  <{name}>  x{count}  from {origin.get(name, '(local)')}")
    if elements:
        lines.append("")
        lines.append(
            "HTML elements in use: "
            + ", ".join(f"{tag} x{n}" for tag, n in elements.most_common(30))
        )
    return "\n".join(lines), origin


def translations(repo: pathlib.Path) -> dict[str, str]:
    """Flatten the locale files to dotted keys. Deterministic, no model.

    Only JSON under a directory named like a message catalogue, so this never
    wanders into a lockfile or a test fixture. One locale is enough — the
    question is what the string SAYS, and a title that is the bare site name
    in English is the bare site name in every language.
    """
    flat: dict[str, str] = {}

    def walk(node, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{prefix}.{key}" if prefix else key)
        elif isinstance(node, str):
            # Door two. A locale file is an unlikely place for a credential
            # and `lookup_keys` puts its values straight into the prompt, so
            # it gets the same treatment rather than an argument about odds.
            flat.setdefault(prefix, redact(node)[0])

    for path in sorted(repo.rglob("*.json")):
        if any(p in SKIP_DIRS for p in path.parts):
            continue
        if not TRANSLATION_DIRS & set(path.parts):
            continue
        try:
            walk(json.loads(path.read_text(errors="replace")), "")
        except (OSError, ValueError):
            continue
    return flat


# ── running a search plan ────────────────────────────────────────────────────


def run_search(
    files: dict[str, str], patterns: list[Pattern], globs: list[str]
) -> tuple[list[Hit], int, list[str]]:
    """Run the plan's patterns. No model, and no exceptions escaping.

    A regex from a model can be invalid or pathological. An invalid one is
    reported and skipped rather than failing the obligation, because losing one
    pattern is recoverable and losing the audit is not.
    """
    wanted = {g if g.startswith(".") else f".{g.lstrip('*.')}" for g in globs}
    scope = {
        name: body for name, body in files.items()
        if not wanted or pathlib.PurePath(name).suffix in wanted
    }

    compiled, broken = [], []
    for pattern in patterns:
        try:
            compiled.append(
                (re.compile(pattern.regex, re.IGNORECASE), pattern.what, pattern.finds)
            )
        except re.error as err:
            broken.append(f"{pattern.regex!r}: {err}")

    hits: list[Hit] = []
    for name, body in scope.items():
        lines = body.splitlines()
        for index, raw in enumerate(lines):
            line = raw[:2000]
            # EVERY pattern, not the first. Stopping at the first match made
            # the label depend on the planner's ordering, and at the DOM tier
            # that is fatal rather than untidy: one element's line carries its
            # role, its accessible name, its box and its contrast at once, so
            # a scope pattern (`role=img`) and a breach pattern (`name=""`)
            # match the SAME line constantly. The judge noticed by itself on
            # the first real DOM run — "all 47 matched elements are tagged
            # [scope] ... an element that also matched a breach pattern may
            # simply have been labelled [scope]" — and correctly refused to
            # call the page compliant on evidence it could not trust.
            matched = [(what, finds) for regex, what, finds in compiled
                       if regex.search(line)]
            if not matched:
                continue
            kinds = {finds for _, finds in matched}
            best = min(DECISIVENESS.index(f) for f in kinds)
            what = next(w for w, f in matched if f == DECISIVENESS[best])
            lo = max(0, index - CONTEXT_LINES)
            hi = min(len(lines), index + CONTEXT_LINES + 1)
            hits.append(Hit(
                file=name, line=index + 1,
                text=line.strip()[:MAX_LINE], what=what,
                finds=DECISIVENESS[best], kinds=sorted(kinds),
                context=[ln[:MAX_LINE] for ln in lines[lo:hi]],
            ))
    return hits, len(scope), broken


def select_hits(hits: list[Hit]) -> tuple[list[Hit], str]:
    """Choose which matches to show, and say exactly what was left out.

    Taking the first N in file order hides whole files — and on the reference app
    that is what stopped a verdict. The judge was told "20 further matches are
    hidden", correctly refused to call a breach on four fifths of the evidence,
    and the finding regressed to needs-human. Worse, unioning sampled plans
    found MORE matches, so the fix for plan variance made this strictly worse.

    So: at most PER_FILE matches from each file, a reserve for the hits that
    settle the verdict, and an explicit account of every file that had more.
    A reader can tell the difference between "one route is affected" and
    "nineteen are" — which is the whole question for a duty like Page Titled —
    and that shape survives the budget even when the individual lines do not.

    The selection order is decisive-first, then scope, then decisive again for
    any budget scope did not use. The output is sorted by file and line, so
    the judge reads the repository the way a person would; what survived is
    decided before that, and the sort never changes it.

    WHY THE RESERVE EXISTS. Until `evals/fixtures/scope-flood`, this took
    scope hits first and gave the rest whatever was left. On 74 files that
    was nothing:

        total hits 212  scope 211  breach 1
        shown 120  of which breach: 0

    The repository's only breach line never reached the judge. Worse, the note
    below ranked elided files by how many hits each lost, so the breach file —
    which lost exactly one — sorted last and fell into "and N more files". The
    line that settled the verdict was the one the summary was likeliest not to
    name.

    Two things kept that from being a disaster, and both are worth knowing
    because they bound how much this fix buys:

    - The +/-CONTEXT_LINES window masks it most of the time. A breach ON a
      control sits within four lines of that control's own scope match, so an
      earlier version of the fixture was judged correctly from context alone.
      It bites only when a breach is elided AND more than CONTEXT_LINES from
      every shown hit in its file.
    - Even then the judge did not report clean. It subtracted scope_hits from
      hit_count, inferred that exactly one non-scope pattern had matched
      somewhere unshown, named the likely file from the elision note and
      referred it to a person. A referral, not a laundered pass.

    So this was a bug about wasted evidence rather than false verdicts, and
    the fix is correspondingly modest: show the decisive line instead of
    deducing that it must exist.

    THE PER-DOCUMENT CAP IS RELATIVE, for a failure found the same way. It
    guards against one file eating the budget and hiding the rest, so it is
    the budget spread over the documents that actually have hits, floored at
    PER_FILE. On a repository with more files than budget this is PER_FILE and
    nothing changes. On a DOM capture of one route it is the whole budget,
    which is correct: there is no second document for that route to crowd out.
    The fixed version showed 4 lines of 86 and the judge, correctly, refused
    to call the page compliant on evidence it had not seen.
    """
    files_with_hits = len({h.file for h in hits}) or 1
    cap = max(PER_FILE, -(-MAX_HITS // files_with_hits))
    scope = [h for h in hits if h.finds == "scope"]
    decisive = [h for h in hits if h.finds != "scope"]

    chosen: list[Hit] = []
    elided_scope: list[Hit] = []
    elided_decisive: list[Hit] = []

    def take(
        group: list[Hit], budget: int, per_file: Counter[str], elided: list[Hit]
    ) -> None:
        """Fill `chosen` from `group` up to `budget`, recording what did not fit.

        `per_file` is the caller's, so the two decisive passes share one cap.
        Giving the second pass a fresh counter let a file contribute `cap`
        hits twice, which is how the per-file cap this function exists to
        enforce got quietly doubled.
        """
        for hit in group:
            if hit in chosen:
                continue
            if per_file[hit.file] < cap and len(chosen) < budget:
                per_file[hit.file] += 1
                chosen.append(hit)
            else:
                elided.append(hit)

    # Per group, not per file overall: a file is allowed to show its scope
    # context AND the line that breaches, which is the pairing a reader needs.
    scope_per_file: Counter[str] = Counter()
    decisive_per_file: Counter[str] = Counter()

    # Breach before compliance, which is `scope-flood` one level in. That
    # fixture proved that spending the budget on the cheapest evidence drops
    # the line that settles the verdict; inside the decisive group compliance
    # IS the cheap evidence, and until now a flood of it could elide the one
    # breach exactly as scope once did. `DECISIVENESS` already ranks them —
    # the selection just was not reading it.
    decisive.sort(key=lambda h: DECISIVENESS.index(h.finds))

    # Decisive hits first, inside the reserve. Then scope for the rest of the
    # budget. Then decisive again, in case scope did not use its share — the
    # reserve is a floor, not a ceiling.
    take(decisive, min(DECISIVE_RESERVE, MAX_HITS), decisive_per_file, elided_decisive)
    take(scope, MAX_HITS, scope_per_file, elided_scope)
    if len(chosen) < MAX_HITS:
        elided_decisive.clear()
        take(decisive, MAX_HITS, decisive_per_file, elided_decisive)

    # Order for reading, not for selection: the judge sees the repository
    # file by file, as a person would. Which hits survived is decided above.
    chosen.sort(key=lambda h: (h.file, h.line))

    if not elided_scope and not elided_decisive:
        return chosen, ""

    total = len(elided_scope) + len(elided_decisive)
    by_file = {
        kind: Counter(h.file for h in elided_decisive if h.finds == kind)
        for kind in ("breach", "compliance")
    }
    scope_by_file = Counter(h.file for h in elided_scope)
    # The note must describe the budget that actually ran. It said "at most
    # PER_FILE per file" for as long as PER_FILE was the cap — and went on
    # saying it after PER_FILE became a floor, so a five-route capture whose
    # real cap was 24 told the judge the cap was 2. A prompt that misstates
    # its own evidence budget is worse than one that stays silent: the reader
    # cannot calibrate how much it is missing, and here it was told it was
    # missing twelve times more than it was.
    note = (
        f"{total} further matches in "
        f"{len({h.file for h in elided_scope + elided_decisive})} files, not shown: "
        f"at most {MAX_HITS} matches are listed, and at most {cap} of them "
        f"from any one file"
    )

    # Files that lost a BREACH or COMPLIANCE match are named first and in
    # full, whatever the count. Ranking every elision together by size buried
    # exactly the wrong one: a file that loses its single breach hit sorts
    # last and falls into "and N more files", so the one line that settles
    # the verdict is the one the summary is likeliest not to mention.
    for kind in ("breach", "compliance"):
        counts = by_file[kind]
        if not counts:
            continue
        named = ", ".join(f"{name} (+{n})" for name, n in sorted(counts.items()))
        note += f". {sum(counts.values())} of them matched a {kind} pattern, in: {named}"

    # The sentence this whole split exists for. Saying "breach or compliance"
    # throws away a distinction the search has already drawn: every pattern
    # runs over every line, so a line that matched a breach pattern is
    # LABELLED breach and taken before any compliance line. When no breach
    # line was elided, the judge is entitled to know it, and run 95 shows
    # what it costs not to say so — 1504 contrast matches, 1167 of them
    # described as "breach or compliance", and a `satisfied` verdict resting
    # on the judge's own words: "I am inferring ... that none of them
    # breach." It was inferring something this function had measured.
    #
    # It is a statement about the PATTERNS, not about the page: a breach the
    # patterns do not describe is still invisible, and the sentence is
    # worded so that it cannot be read as "nothing here breaches".
    if elided_decisive and not by_file["breach"]:
        note += (
            ". None of the matches not shown matched a breach pattern — every "
            "pattern was run over every line, and a breach match is listed "
            "ahead of a compliance one, so the breach patterns in this plan "
            "found nothing beyond what is above"
        )

    if elided_scope:
        worst = ", ".join(f"{name} (+{n})" for name, n in scope_by_file.most_common(25))
        note += f". Scope matches not shown: {worst}"
        if len(scope_by_file) > 25:
            note += f", and {len(scope_by_file) - 25} more files"
    return chosen, note


def context_budget(shown: list[Hit]) -> set[int]:
    """Which of the shown hits get their surrounding lines, by index.

    `PER_FILE`'s bug, one level in, and found the same way. This was
    `index < CONTEXT_FOR` — the first 18 hits in display order, which is
    alphabetical by file. On the reference app's 2.4.2 that spent every window
    on type definitions and a Playwright helper, seven of them on one file,
    and gave none to any of the TWENTY App Router page components whose
    bodies were the only thing that could settle the duty. The judge said so
    and referred the clause: "I have not seen those page bodies. Some may
    only redirect."

    Nothing was elided — 105 hits, 105 shown. The budget was never the
    constraint; this was. So the windows go round the files rather than down
    the list: every file's first hit before any file's second. A repository
    with more files than budget shows one line of context from each of the
    first `CONTEXT_FOR` files instead of nine from the first two, and a DOM
    capture of a few routes spreads them evenly over the routes.

    The returned indices are into `shown` and the display order is untouched:
    which hits are explained is decided here, how they are read is not.
    """
    by_file: dict[str, list[int]] = {}
    for index, hit in enumerate(shown):
        by_file.setdefault(hit.file, []).append(index)

    chosen: set[int] = set()
    rank = 0
    while len(chosen) < CONTEXT_FOR:
        this_round = [queue[rank] for queue in by_file.values() if len(queue) > rank]
        if not this_round:
            break
        for index in sorted(this_round):
            if len(chosen) >= CONTEXT_FOR:
                break
            chosen.add(index)
        rank += 1
    return chosen


def lookup_keys(hits: list[Hit], catalogue: dict[str, str]) -> list[str]:
    """Resolve the `t("…")` keys the matches mention.

    The namespace is set at the call site (`getTranslations({namespace: …})`),
    which this does not follow — so every candidate whose dotted key ends with
    the requested one is offered, with its full path. The judge has the
    surrounding lines and can pick the right namespace from them; guessing one
    here would be inventing the evidence.
    """
    wanted: list[str] = []
    for hit in hits:
        wanted.extend(TRANSLATION_CALL.findall(hit.text))
        for line in hit.context:
            wanted.extend(TRANSLATION_CALL.findall(line))

    out: list[str] = []
    for key in dict.fromkeys(wanted):
        matches = [
            f'    {full} = "{value}"'
            for full, value in catalogue.items()
            if full == key or full.endswith(f".{key}")
        ][:4]
        if matches:
            out.append(f'  t("{key}") resolves to:\n' + "\n".join(matches))
        if len(out) >= MAX_KEYS:
            break
    return out


def resolve_symbols(
    files: dict[str, str], hits: list[Hit], origin: dict[str, str]
) -> list[Symbol]:
    """Follow the components named in the matches to where they are defined.

    A match is a line, and a line is rarely enough. `<CssSpinner size='sm' />`
    inside a button is compliant or not depending entirely on what CssSpinner
    renders — in that case `<span aria-hidden='true'>`, which is why the button
    loses its name. Nothing short of reading the definition settles it.

    A component imported from a package is NOT resolved and says so. Guessing
    what a design system renders is how an audit invents a verdict, and "the
    answer is in @acme/design-system-react" is a useful thing for a reader to
    be told.

    KNOWN GAP: components are named from HIT TEXT ONLY, so the component that
    ENCLOSES a hit is usually invisible. Run 40 produced a wrong violation
    because of it. The hit was `<output aria-label={label}>` at
    status/page.tsx:60, inside `StatusPanel`, whose signature is:

        52  function StatusPanel({
        53    children,
        54    label = "Status",      <- the default
        55  }: {
        56    children: React.ReactNode
        57    label?: string             <- the optional TYPE
        58  }) {

    CONTEXT_LINES=4 around line 60 shows lines 56-64. The judge saw
    `label?: string` and not `label = "Status"`, and concluded the label
    was undefined — a correct inference from a destructuring signature cut in
    half at exactly the wrong line. `StatusPanel` appears in context text
    but in no hit, so it was never resolved; its body window (52-85) would
    have carried the default.

    Naively adding context-named components does not fix this: on that run
    they added 20 candidates to 6 from hits, against MAX_SYMBOLS=8, so
    low-signal neighbours would crowd out the components the search actually
    matched. Resolving the ENCLOSING definition of each shown hit is the
    narrower change — at most one per hit, and it is exactly the contract a
    matched line is missing.
    """
    mentioned: Counter[str] = Counter()
    for hit in hits:
        mentioned.update(JSX_COMPONENT.findall(hit.text))

    symbols: list[Symbol] = []
    for name, _ in mentioned.most_common():
        if len(symbols) >= MAX_SYMBOLS:
            break
        source = origin.get(name)
        if source and not source.startswith((".", "@/", "~/", "/")):
            symbols.append(Symbol(name=name, where=f"{source} (outside this repository)",
                                  body=[]))
            continue
        pattern = re.compile(DEFINITION.format(name=re.escape(name)))
        for path, body in files.items():
            lines = body.splitlines()
            for index, line in enumerate(lines):
                if pattern.search(line):
                    symbols.append(Symbol(
                        name=name,
                        where=f"{path}:{index + 1}",
                        body=[ln[:MAX_LINE] for ln in lines[index: index + SYMBOL_LINES]],
                    ))
                    break
            if symbols and symbols[-1].name == name:
                break
        else:
            symbols.append(Symbol(name=name, where="definition not found", body=[]))
    return symbols


def enclosing_definitions(
    files: dict[str, str], hits: list[Hit], *, skip: set[str] | None = None
) -> list[Symbol]:
    """The top-level definition each match sits inside.

    `resolve_symbols` follows a match to what it CALLS. This follows it to
    what CONTAINS it, which run 40 showed is a different question with a
    different failure.

    There, the hit was `<output aria-label={label}>` on line 60 of
    status/page.tsx. Its enclosing component declares `label` twice —
    `label = "Status"` on line 54 and `label?: string` on line 57 — and
    the context window (56-64) caught the second and not the first. The judge
    read "optional" as "undefined" and reported a violation that is not
    there. Nothing was hallucinated; a destructuring signature was cut in
    half at exactly the wrong line.

    Deliberately NOT "resolve everything named in the context": on that run
    context named 20 further components against 6 from hits and a budget of
    8, so `Stack` and `Paragraph` would have evicted the components the
    search actually matched. This is at most one per hit, and it is the
    contract the matched line depends on.

    MEASURED. Re-auditing the reference app with this in place moved 1.1.1 from
    a wrong `violated` to `needs_human`. The false claim about StatusPanel
    is gone — the budget's last slot landed on it — and the second, hedged
    part of that finding (task-list.tsx:193, a button whose only text
    is swapped for an aria-hidden spinner) became a referral.

    That second change READS like a lost true positive and is not one. The
    `<Button>` there is imported from `@acme/design-system-react`, so what
    it renders, and whether it supplies its own accessible name, is outside
    this repository. `resolve_symbols` refuses to guess at a design system
    for exactly this reason, and a referral is the correct verdict. Run 40
    over-claimed it; run 54 did not. The fix improved both halves.

    The budget is still thin at scale — 4 slots against 100 shown hits — but
    that is not what is operating here, and raising it cannot move this case:
    the missing fact is in a package, not in the repository. Note also that
    the hit DID carry a context window showing its `<Button …>` line, so
    context was never the limit either. Before spending on MAX_ENCLOSING,
    find a case whose answer is actually in the checkout.
    """
    skip = skip or set()
    found: list[Symbol] = []
    seen: set[tuple[str, int]] = set()

    for hit in hits:
        if len(found) >= MAX_ENCLOSING:
            break
        lines = files.get(hit.file, "").splitlines()
        # Walk back from the line above the match to the nearest definition.
        for index in range(min(hit.line - 2, len(lines) - 1), -1, -1):
            match = ENCLOSING.match(lines[index])
            if not match:
                continue
            name = match.group("fn") or match.group("var")
            if name in skip or (hit.file, index) in seen:
                break
            seen.add((hit.file, index))
            found.append(Symbol(
                name=name,
                # Said in `where` rather than in the prompt, so this adds no
                # vocabulary to a prompt whose wording is load-bearing.
                where=f"{hit.file}:{index + 1}, which encloses the match on "
                      f"line {hit.line}",
                body=[ln[:MAX_LINE] for ln in lines[index: index + SYMBOL_LINES]],
            ))
            break
    return found


def plan_agreement(
    files: dict[str, str], samples: list[tuple[list[Pattern], list[str]]]
) -> tuple[float, list[int]]:
    """How much do independently drawn plans find the SAME lines?

    Deterministic and free — it is regex over files already in memory. Mean
    pairwise Jaccard over each sample's hit set, keyed by file and line, which
    is the thing a finding actually rests on. 1.0 means the samples are
    interchangeable; a low number means the obligation's verdict was depending
    on which draw you got, and the union is doing real work.

    Comparing the regexes themselves does not work. Counting identical pattern
    strings makes two spellings of the same search — a word boundary in one, a
    character class in the other — look like a disagreement, and the first
    version of this reported "0 of 19 patterns proposed by every sample" for
    plans that were in fact looking for the same thing. A misleading stability
    number is worse than none.
    """
    if not samples:
        return 1.0, []
    if len(samples) == 1:
        return 1.0, [len(run_search(files, *samples[0])[0])]

    sets, sizes = [], []
    for patterns, globs in samples:
        hits, _, _ = run_search(files, patterns, globs)
        sets.append({f"{h.file}:{h.line}" for h in hits})
        sizes.append(len(hits))

    pairs = [
        len(a & b) / len(a | b) if (a | b) else 1.0
        for i, a in enumerate(sets)
        for b in sets[i + 1:]
    ]
    return (sum(pairs) / len(pairs) if pairs else 1.0), sizes


# ── grounding ────────────────────────────────────────────────────────────────


def _normalise(text: str) -> str:
    return " ".join(text.split()).lower()


def citation_grounded(files: dict[str, str], citation: Citation) -> bool:
    """Is that snippet really in that file? Code, not a model.

    The rule that cannot be compromised, and it is as true of a line of
    TypeScript as of a clause quote: a citation is checked by code, never by
    the model that produced it.
    """
    body = _cited_body(files, citation)
    if body is None:
        return False
    return _normalise(citation.snippet) in _normalise(body)


def _cited_body(files: dict[str, str], citation: Citation) -> str | None:
    """The text of the file a citation names, or None if that is ambiguous."""
    body = files.get(citation.file)
    if body is not None:
        return body
    matches = [v for k, v in files.items() if k.endswith(citation.file)]
    return matches[0] if len(matches) == 1 else None


def citation_line(files: dict[str, str], citation: Citation) -> int | None:
    """Which line the cited snippet starts on, 1-based. Best effort.

    Success criterion 1 is that a person can verify a finding in under a
    minute — open the clause, open the code, agree or disagree. The clause
    half worked; the code half was a path rendered as text, so "open the
    code" meant reading a filename and going to find it by hand.

    The line was already being computed and thrown away: `citation_grounded`
    has to locate the snippet in the file to decide whether it is there. This
    returns where.

    Deliberately NOT part of the grounding verdict. `grounded` is a
    correctness invariant that other things key on — `evidence_changed` in
    the precedence join, two eval dimensions — and a citation that is really
    in the file but whose line this cannot pin down must stay grounded. So
    the substring rule above is untouched and this is allowed to return None.

    The mismatch that makes that possible: `_normalise` collapses whitespace
    across newlines, so a snippet the model reflowed still grounds, while
    line matching needs the breaks to line up. Reflowed snippets ground and
    get no line, which is the right way round.
    """
    body = _cited_body(files, citation)
    if body is None:
        return None

    wanted = [_normalise(ln) for ln in citation.snippet.splitlines()]
    wanted = [ln for ln in wanted if ln]
    if not wanted:
        return None

    lines = [_normalise(ln) for ln in body.splitlines()]
    for start in range(len(lines) - len(wanted) + 1):
        if lines[start:start + len(wanted)] == wanted:
            return start + 1

    # One line cited as a fragment of a longer one — "containing" rather than
    # "equal to" — which is how a model usually quotes an attribute.
    if len(wanted) == 1:
        for index, line in enumerate(lines):
            if wanted[0] in line:
                return index + 1
    return None
