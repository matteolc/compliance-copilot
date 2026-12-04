"""Layer 1 — reading a repository. Entirely deterministic, no model, no DB.

This is the half of workflow C that decides what is true about a file. Every
assertion here is about code, not prose, which is exactly why the module
contains no model: a line number that cannot be trusted makes every finding
built on it worthless.
"""

import pathlib

import pytest

from app.repo import scan
from app.repo.scan import Citation, Pattern


@pytest.fixture
def repo(tmp_path: pathlib.Path) -> pathlib.Path:
    """A miniature app with the shapes that have actually caused trouble."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "messages").mkdir()
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)

    (tmp_path / "src" / "Page.tsx").write_text(
        'import { Icon, Button } from "@acme/design-system-react";\n'
        'import Spinner from "./Spinner";\n'
        "\n"
        "export function Page() {\n"
        "  const t = useTranslations();\n"
        "  return (\n"
        '    <div lang="en">\n'
        '      <Icon icon="close" />\n'
        "      <img src=\"/logo.png\" />\n"
        "      <h1>{t(\"title\")}</h1>\n"
        "      <Button><Spinner /></Button>\n"
        "    </div>\n"
        "  );\n"
        "}\n"
    )
    (tmp_path / "src" / "Spinner.tsx").write_text(
        "export const Spinner = () => <span aria-hidden='true' />;\n"
    )
    (tmp_path / "src" / "Page.test.tsx").write_text("<img src='x' />\n")
    (tmp_path / "src" / "messages" / "en.json").write_text(
        '{"pages": {"home": {"title": "Acme Portal"}}}'
    )
    (tmp_path / "node_modules" / "pkg" / "index.js").write_text("<img src='vendor' />\n")
    return tmp_path


# ── what gets read at all ────────────────────────────────────────────────────


def test_collect_skips_vendored_and_test_files(repo):
    files = scan.collect(repo)
    assert set(files) == {"src/Page.tsx", "src/Spinner.tsx"}


def test_collect_can_include_tests(repo):
    assert "src/Page.test.tsx" in scan.collect(repo, include_tests=True)


def test_resolve_repo_accepts_a_path_inside_the_root(repo):
    assert scan.resolve_repo("src", repo) == (repo / "src").resolve()


def test_resolve_repo_refuses_to_escape_the_root(repo):
    """The audit endpoint takes a path and this process opens it. Without
    containment that is an arbitrary-file-read primitive on an endpoint with
    no authentication."""
    with pytest.raises(ValueError, match="outside the audit root"):
        scan.resolve_repo("../..", repo)


def test_resolve_repo_refuses_an_absolute_path_elsewhere(repo):
    with pytest.raises(ValueError, match="outside the audit root"):
        scan.resolve_repo("/etc", repo)


def test_resolve_repo_collapses_traversal_before_checking(repo):
    """`src/../../..` is inside the root as a string and outside it as a path.
    Checking the string is the version of this that does not work."""
    with pytest.raises(ValueError, match="outside the audit root"):
        scan.resolve_repo("src/../../..", repo)


def test_resolve_repo_rejects_a_file(repo):
    with pytest.raises(ValueError, match="not a directory"):
        scan.resolve_repo("src/Page.tsx", repo)


# ── vocabulary: what this repository calls things ────────────────────────────


def test_vocabulary_finds_components_and_where_they_come_from(repo):
    text, origin = scan.vocabulary(scan.collect(repo))
    assert "<Icon>" in text
    assert origin["Icon"] == "@acme/design-system-react"
    assert origin["Spinner"] == "./Spinner"


def test_vocabulary_ignores_typescript_generics(repo):
    """`Array<string>` once turned up as an element named `string`, which is
    noise in a prompt whose job is to say what the codebase contains."""
    (repo / "src" / "util.ts").write_text(
        "const xs: Array<string> = [];\nlet y: Map<typeof x, number>;\n"
    )
    text, _ = scan.vocabulary(scan.collect(repo))
    assert "string x" not in text
    assert "typeof" not in text


def test_vocabulary_says_so_when_there_is_no_jsx():
    text, origin = scan.vocabulary({"a.css": "body { color: red }"})
    assert "no JSX found" in text
    assert origin == {}


# ── running the patterns ─────────────────────────────────────────────────────


def test_search_records_file_and_line(repo):
    hits, searched, broken = scan.run_search(
        scan.collect(repo), [Pattern(regex=r"<img", what="images", finds="scope")], []
    )
    assert broken == []
    assert searched == 2
    assert [(h.file, h.line) for h in hits] == [("src/Page.tsx", 9)]


def test_search_honours_globs(repo):
    hits, searched, _ = scan.run_search(
        scan.collect(repo), [Pattern(regex=r"span", what="spans", finds="scope")],
        [".tsx"],
    )
    assert searched == 2
    assert all(h.file.endswith(".tsx") for h in hits)


def test_an_invalid_regex_costs_one_pattern_not_the_audit(repo):
    """A regex is model output. Losing one is recoverable; losing the
    obligation it belongs to is not."""
    hits, _, broken = scan.run_search(
        scan.collect(repo),
        [
            Pattern(regex=r"<img", what="images", finds="scope"),
            Pattern(regex=r"(unclosed", what="broken", finds="breach"),
        ],
        [],
    )
    assert len(broken) == 1
    assert hits, "the valid pattern still ran"


def test_hits_carry_the_lines_around_them(repo):
    """Whether `<Icon icon='close' />` is a problem is a question about the
    button around it, and the matched line alone cannot answer it."""
    hits, _, _ = scan.run_search(
        scan.collect(repo), [Pattern(regex=r"<Icon", what="icons", finds="scope")], []
    )
    assert any("lang=" in line for line in hits[0].context)


# ── choosing what to show, and saying what was hidden ────────────────────────


def _hit(file: str, line: int, finds: str = "breach") -> scan.Hit:
    return scan.Hit(file=file, line=line, text="x", what="w", finds=finds)


def test_select_hits_caps_per_file_and_accounts_for_the_rest():
    """With more documents than budget the cap is the PER_FILE floor."""
    hits = [_hit("a.tsx", n) for n in range(1, 8)]
    hits += [_hit(f"f{i}.tsx", 1) for i in range(scan.MAX_HITS)]
    shown, note = scan.select_hits(hits)
    assert sum(1 for h in shown if h.file == "a.tsx") == scan.PER_FILE
    assert "further matches" in note


def test_the_per_document_cap_is_the_budget_spread_over_the_documents():
    """One route of a DOM capture is one document, and a cap tuned for a
    repository of hundreds showed the judge 4 lines of 86 — then every
    verdict came back `needs_human` citing evidence it had not been shown.
    What the cap guards against is one file hiding the others; with one
    document there are no others.
    """
    hits = [_hit("/", n) for n in range(1, 60)]
    shown, note = scan.select_hits(hits)
    assert len(shown) == 59
    assert note == ""


def test_the_context_windows_go_round_the_files_not_down_the_list():
    """`index < CONTEXT_FOR` spent every window on whatever sorted first.

    On the reference app's 2.4.2 that was a Playwright helper and five type
    definitions — seven windows to one file — and not one of the TWENTY App
    Router page components, whose bodies were the only evidence that could
    settle the duty. Nothing was elided; 105 hits, 105 shown. The budget was
    never the constraint.
    """
    hits = [_hit("busy.ts", n, "compliance") for n in range(1, 40)]
    hits += [_hit(f"page{i}.tsx", 1, "scope") for i in range(20)]
    hits.sort(key=lambda h: (h.file, h.line))

    windowed = scan.context_budget(hits)
    files = {hits[i].file for i in windowed}

    assert len(windowed) == scan.CONTEXT_FOR
    assert sum(1 for i in windowed if hits[i].file == "busy.ts") == 1, \
        "one file must not take the budget while the others go unexplained"
    assert len(files) == scan.CONTEXT_FOR, "one window each, as far as it goes"
    assert sum(1 for f in files if f.startswith("page")) >= 17


def test_a_window_budget_bigger_than_the_hits_explains_all_of_them():
    """Round-robin must not leave a hit unexplained while budget is left."""
    hits = [_hit("a.tsx", 1), _hit("a.tsx", 2), _hit("b.tsx", 1)]
    assert scan.context_budget(hits) == {0, 1, 2}


def test_the_elision_note_states_the_cap_that_actually_ran():
    """The note quoted PER_FILE for as long as PER_FILE was the cap, and kept
    quoting it after PER_FILE became a floor. A five-document capture whose
    real cap was 24 therefore told the judge the cap was 2 — a prompt
    misstating its own evidence budget by an order of magnitude, in the one
    sentence a reader uses to calibrate how much is missing.
    """
    hits = [_hit("/", n) for n in range(1, 400)]
    hits += [_hit(f"/r{i}", n) for i in range(4) for n in range(1, 400)]
    cap = -(-scan.MAX_HITS // 5)
    _, note = scan.select_hits(hits)
    assert f"at most {cap} of them from any one file" in note
    assert f"at most {scan.PER_FILE} per file" not in note


def test_the_floor_still_holds_when_the_spread_would_be_smaller():
    """`max(PER_FILE, ...)`, so a repository with more files than budget
    behaves exactly as it did before this rule existed."""
    hits = [_hit(f"f{i}.tsx", n) for i in range(200) for n in (1, 2, 3)]
    shown, _ = scan.select_hits(hits)
    assert max(sum(1 for h in shown if h.file == f) for f in {h.file for h in shown}) \
        == scan.PER_FILE


def test_select_hits_keeps_scope_when_breach_hits_are_plentiful():
    """Whether the duty applies turns on the scope patterns alone, so they
    must survive the budget even when the breach lines are many.

    This used to assert that a scope hit came FIRST. Position is now a
    reading order — the output is sorted by file and line — and ordering was
    never what the test was protecting. Survival is.
    """
    hits = [_hit(f"f{i}.tsx", n, "breach")
            for i in range(scan.MAX_HITS) for n in range(3)]
    hits.append(_hit("z.tsx", 1, "scope"))
    shown, _ = scan.select_hits(hits)
    assert any(h.finds == "scope" for h in shown)


def test_select_hits_is_sorted_for_reading():
    hits = [_hit("z.tsx", 2, "scope"), _hit("a.tsx", 9, "breach"),
            _hit("a.tsx", 1, "scope")]
    shown, _ = scan.select_hits(hits)
    assert [(h.file, h.line) for h in shown] == [("a.tsx", 1), ("a.tsx", 9), ("z.tsx", 2)]


def test_select_hits_says_nothing_when_nothing_was_elided():
    shown, note = scan.select_hits([_hit("a.tsx", 1)])
    assert note == ""
    assert len(shown) == 1


# ── translations: strings the search can see and cannot read ─────────────────


def test_translations_flatten_to_dotted_keys(repo):
    assert scan.translations(repo)["pages.home.title"] == "Acme Portal"


def test_translations_ignore_json_outside_a_catalogue(repo):
    (repo / "package.json").write_text('{"name": "not-a-catalogue"}')
    assert "name" not in scan.translations(repo)


def test_lookup_offers_every_candidate_namespace(repo):
    """The namespace is set at the call site and not followed here. Guessing
    one would be inventing the evidence."""
    catalogue = scan.translations(repo)
    hit = scan.Hit(
        file="src/Page.tsx", line=10, text='<h1>{t("title")}</h1>',
        what="titles", finds="scope",
    )
    resolved = scan.lookup_keys([hit], catalogue)
    assert any("Acme Portal" in line for line in resolved)
    assert any("pages.home.title" in line for line in resolved)


def test_lookup_says_nothing_about_a_key_it_cannot_find(repo):
    hit = scan.Hit(
        file="x.tsx", line=1, text='t("absent")', what="w", finds="scope",
    )
    assert scan.lookup_keys([hit], scan.translations(repo)) == []


# ── following components to their definitions ────────────────────────────────


def test_symbols_resolve_to_a_definition_in_this_repository(repo):
    files = scan.collect(repo)
    hit = scan.Hit(
        file="src/Page.tsx", line=11, text="<Button><Spinner /></Button>",
        what="w", finds="scope",
    )
    _, origin = scan.vocabulary(files)
    symbols = {s.name: s for s in scan.resolve_symbols(files, [hit], origin)}
    assert symbols["Spinner"].where.startswith("src/Spinner.tsx:")
    assert any("aria-hidden" in line for line in symbols["Spinner"].body)


def test_a_package_component_is_named_and_not_guessed_at(repo):
    """Guessing what a design system renders is how an audit invents a
    verdict. "The answer is inside that package" is a useful thing to say."""
    files = scan.collect(repo)
    hit = scan.Hit(
        file="src/Page.tsx", line=8, text='<Icon icon="close" />',
        what="w", finds="scope",
    )
    _, origin = scan.vocabulary(files)
    symbols = {s.name: s for s in scan.resolve_symbols(files, [hit], origin)}
    assert symbols["Icon"].body == []
    assert "outside this repository" in symbols["Icon"].where


# ── plan agreement ───────────────────────────────────────────────────────────


def test_identical_plans_agree_completely(repo):
    files = scan.collect(repo)
    plan = ([Pattern(regex=r"<img", what="images", finds="scope")], [])
    agreement, sizes = scan.plan_agreement(files, [plan, plan])
    assert agreement == 1.0
    assert sizes == [1, 1]


def test_plans_looking_for_different_things_disagree(repo):
    files = scan.collect(repo)
    agreement, _ = scan.plan_agreement(files, [
        ([Pattern(regex=r"<img", what="a", finds="scope")], []),
        ([Pattern(regex=r"<Icon", what="b", finds="scope")], []),
    ])
    assert agreement == 0.0


def test_agreement_is_measured_on_hits_not_on_pattern_text(repo):
    """Two spellings of the same search are not a disagreement. Counting
    identical regex strings reported '0 of 19' for plans that were in fact
    looking for the same thing."""
    files = scan.collect(repo)
    agreement, _ = scan.plan_agreement(files, [
        ([Pattern(regex=r"<img", what="a", finds="scope")], []),
        ([Pattern(regex=r"<\s*img", what="b", finds="scope")], []),
    ])
    assert agreement == 1.0


# ── grounding ────────────────────────────────────────────────────────────────


def test_a_real_snippet_is_grounded(repo):
    files = scan.collect(repo)
    assert scan.citation_grounded(
        files, Citation(file="src/Page.tsx", snippet='<Icon icon="close" />')
    )


def test_grounding_ignores_whitespace_differences(repo):
    files = scan.collect(repo)
    assert scan.citation_grounded(
        files, Citation(file="src/Page.tsx", snippet='<Icon   icon="close"  />')
    )


def test_an_invented_snippet_is_not_grounded(repo):
    """The failure that matters most: a quote that does not appear in the
    source it names."""
    files = scan.collect(repo)
    assert not scan.citation_grounded(
        files, Citation(file="src/Page.tsx", snippet='<img alt="a logo" />')
    )


def test_an_unambiguous_suffix_path_still_resolves(repo):
    files = scan.collect(repo)
    assert scan.citation_grounded(
        files, Citation(file="Page.tsx", snippet='<Icon icon="close" />')
    )


def test_an_ambiguous_suffix_path_does_not_resolve(repo):
    """Two files could match, so there is no single source to check against —
    and guessing one would make the check meaningless."""
    files = {"a/Page.tsx": "<img />", "b/Page.tsx": "<img />"}
    assert not scan.citation_grounded(files, Citation(file="Page.tsx", snippet="<img />"))


def test_the_decisive_reserve_keeps_a_breach_hit_against_a_flood_of_scope():
    """The fix for `scope-flood`, and the shape of the bug it replaced.

    Scope hits used to take the MAX_HITS budget in order, so a repository
    with enough of them elided every breach hit — including, in the fixture,
    the only line that settled the verdict.
    """
    from app.repo.scan import MAX_HITS, PER_FILE, Hit, select_hits

    scope = [
        Hit(file=f"src/routes/R{i}.tsx", line=n, text="<button onClick={x}>",
            finds="scope", what="controls")
        for i in range(MAX_HITS) for n in range(PER_FILE)
    ]
    breach = Hit(file="src/Workspace.tsx", line=39, text="onMouseDown={close}",
                 finds="breach", what="down-event handler")

    shown, note = select_hits([*scope, breach])

    assert len(shown) == MAX_HITS
    assert breach in shown, "the decisive hit survives the flood"
    assert sum(1 for h in shown if h.finds == "scope") == MAX_HITS - 1
    # Nothing decisive was dropped, so the note must not claim otherwise.
    assert "matched a breach pattern" not in note
    assert "matched a compliance pattern" not in note


def test_the_note_names_every_file_that_lost_a_decisive_hit():
    """Ranking all elisions together by size buried exactly the wrong file.

    A file that loses one breach hit sorted last and fell into "and N more
    files", so the line settling the verdict was the one likeliest to go
    unmentioned. Decisive elisions are now named in full, whatever the count.
    """
    from app.repo.scan import MAX_HITS, PER_FILE, Hit, select_hits

    # Enough decisive hits to exhaust the reserve and the budget.
    decisive = [
        Hit(file=f"src/d{i}.tsx", line=n, text="onMouseDown={x}",
            finds="breach", what="down-event")
        for i in range(MAX_HITS) for n in range(PER_FILE + 1)
    ]
    shown, note = select_hits(decisive)

    assert len(shown) == MAX_HITS
    assert "matched a breach pattern" in note
    assert "src/d0.tsx (+1)" in note


def test_the_note_splits_breach_from_compliance_and_says_when_none_was_lost():
    """"Breach or compliance" throws away the distinction that decides a
    verdict. On five rendered routes it elided 1167 contrast matches of which
    exactly zero breached, and run 95 came back `satisfied` on the judge's
    own words — "I am inferring ... that none of them breach." It was
    inferring something this function had already measured.
    """
    from app.repo.scan import MAX_HITS, Hit, select_hits

    compliance = [
        Hit(file="/", line=n, text=f"contrast=9.1 text={n}",
            finds="compliance", what="passing contrast")
        for n in range(MAX_HITS * 3)
    ]
    _, note = select_hits(compliance)
    assert "matched a compliance pattern" in note
    assert "None of the matches not shown matched a breach pattern" in note

    # One real breach among a flood of compliance. It must be SHOWN — that is
    # `scope-flood` one level in, and it is what makes the sentence above
    # worth printing rather than merely true by luck.
    breach = Hit(file="/", line=99999, text="contrast=2.1 below=4.5",
                 finds="breach", what="failing contrast")
    shown, note = select_hits([*compliance, breach])
    assert breach in shown, "a breach outranks compliance for the budget"
    assert "None of the matches not shown matched a breach pattern" in note, \
        "still true, because the breach was shown rather than elided"


def test_an_unused_reserve_goes_back_to_scope():
    """The reserve is a floor for decisive hits, not a ceiling on scope.

    A repository with few breach matches — which is most of them — must not
    lose scope coverage to a slot nothing claimed.
    """
    from app.repo.scan import MAX_HITS, PER_FILE, Hit, select_hits

    scope = [
        Hit(file=f"src/R{i}.tsx", line=n, text="<button onClick={x}>",
            finds="scope", what="controls")
        for i in range(MAX_HITS) for n in range(PER_FILE)
    ]
    shown, _ = select_hits([*scope, Hit(file="src/One.tsx", line=1,
                                        text="onMouseDown={x}", finds="breach",
                                        what="down-event")])
    assert len(shown) == MAX_HITS
    assert sum(1 for h in shown if h.finds == "scope") == MAX_HITS - 1


# ── redaction ────────────────────────────────────────────────────────────────


KEPT = [
    # The whole 3.3.8 fixture, which cannot be judged if these go.
    '<input id="password" type="password" autoComplete="current-password" />',
    '<label htmlFor="password">Password</label>',
    'const [password, setPassword] = useState("");',
    'placeholder="Enter your password here"',
    'onPaste={(event) => event.preventDefault()}',
    # TypeScript annotations use the same colon as JSON.
    "interface Config { token: AuthToken; apiKey: string }",
    "function signIn(password: string, token: Token): Promise<Session>",
    # Short or non-literal values.
    "secret: true,",
    'token: "x"',
    "const apiKey = process.env.API_KEY;",
    # Ordinary prose that merely says the word.
    "// the user must remember a password, which is a cognitive function test",
]

REDACTED = [
    'const apiKey = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789";',
    'const password = "hunter2hunter2";',
    "client_secret: 'f4e9c1a8b7d6e5f4c3b2a1908172635445362718'",
    'ACCESS_KEY="AKIAIOSFODNN7EXAMPLE"',
    "AWS_ID=AKIAIOSFODNN7EXAMPLE",
    'fetch("https://admin:s3cr3tpw@internal.example.com/api")',
    "-----BEGIN RSA PRIVATE KEY-----",
    'ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789',
    'const jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dBjftJeZ4CVPmB92K27uhbUJU1p1r";',
]


@pytest.mark.parametrize("line", KEPT)
def test_redaction_leaves_evidence_alone(line):
    """The failure that matters here is NOT a missed secret.

    This tool's entire output is quoted lines. A redactor that eats a
    `type="password"` turns a citable finding into an unciteable one, and it
    looks like caution rather than like a bug — so the false-positive set is
    the one worth being strict about.
    """
    text, count = scan.redact(line)
    assert count == 0, f"redacted evidence: {text}"
    assert text == line


@pytest.mark.parametrize("line", REDACTED)
def test_redaction_removes_credentials(line):
    text, count = scan.redact(line)
    assert count >= 1
    assert scan.REDACTION_MARK in text


def test_redaction_keeps_the_shape_of_the_line():
    """The identifier survives; only the value goes.

    A line redacted to nothing tells a reader less than one that says a
    credential was assigned here, and the judge needs the code around it.
    """
    text, _ = scan.redact('  const stripeKey = "sk_live_51H8xKjLmNoPqRsTuVw";')
    assert text == f'  const stripeKey = "{scan.REDACTION_MARK}";'


def test_redaction_never_changes_line_numbers():
    """Every finding cites file:line. A redactor that reflowed a file would
    invalidate every citation in the run."""
    source = (
        'const a = 1;\n'
        'const apiKey = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789";\n'
        '-----BEGIN PRIVATE KEY-----\n'
        'MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQDLx8kQmPp0aaaa\n'
        'const b = 2;\n'
    )
    text, count = scan.redact(source)
    assert text.count("\n") == source.count("\n")
    assert len(text.split("\n")) == len(source.split("\n"))
    assert count >= 3
    assert text.split("\n")[0] == "const a = 1;"
    assert text.split("\n")[4] == "const b = 2;"


def test_a_base64_blob_line_goes(tmp_path):
    text, count = scan.redact("    MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQDL\n")
    assert count == 1
    assert text.strip() == scan.REDACTION_MARK
    # Minified code is not a base64 line: it has punctuation.
    kept, none = scan.redact("const x=function(a,b){return a+b};const y=x(1,2);\n")
    assert none == 0


def test_collect_redacts_and_counts(tmp_path):
    """The door, not the caller. Everything downstream reads this dict."""
    repo = tmp_path / "app"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "config.ts").write_text(
        'export const config = {\n'
        '  apiKey: "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",\n'
        '  endpoint: "https://example.test/api",\n'
        '};\n'
    )
    (repo / "src" / "SignIn.tsx").write_text(
        'export const SignIn = () => <input type="password" />;\n'
    )

    files = scan.collect(repo)
    assert scan.redaction_count(files) == 1
    assert "sk-ant" not in files["src/config.ts"]
    assert scan.REDACTION_MARK in files["src/config.ts"]
    # Untouched: the endpoint is not a credential and the form is evidence.
    assert "https://example.test/api" in files["src/config.ts"]
    assert 'type="password"' in files["src/SignIn.tsx"]


def test_translations_are_redacted_too(tmp_path):
    """`lookup_keys` puts locale values straight into the prompt."""
    repo = tmp_path / "app"
    (repo / "messages").mkdir(parents=True)
    (repo / "messages" / "en.json").write_text(
        '{"header": {"title": "Acme"}, "dev": {"token": "ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"}}'
    )
    catalogue = scan.translations(repo)
    assert catalogue["header.title"] == "Acme"
    assert catalogue["dev.token"] == scan.REDACTION_MARK


def test_a_citation_still_grounds_against_redacted_text(tmp_path):
    """Grounding compares the model's snippet against the same dict it was
    shown, so redaction cannot turn an honest citation into a fabrication."""
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / "a.ts").write_text('const apiKey = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx";\n')
    files = scan.collect(repo)

    shown = files["a.ts"].strip()
    assert scan.citation_grounded(files, scan.Citation(file="a.ts", snippet=shown))
    # And the real secret, quoted by a model that somehow knew it, does not.
    assert not scan.citation_grounded(
        files,
        scan.Citation(file="a.ts", snippet='const apiKey = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx";'),
    )


def test_generated_output_is_not_audited(tmp_path):
    """A finding citing a coverage report is meaningless, and expensive.

    On the reference app `coverage/` was 281 of 598 files and 81% of all the
    text — four fifths of the evidence budget spent on an lcov report ABOUT
    the code rather than the code.
    """
    repo = tmp_path / "app"
    for folder in ("src", "coverage/lcov-report", ".next/static", "storybook-static"):
        (repo / folder).mkdir(parents=True)
        (repo / folder / "Page.tsx").write_text('<img src="/a.png" />\n')

    files = scan.collect(repo)
    assert set(files) == {"src/Page.tsx"}


# ── the definition a match sits inside ───────────────────────────────────────


ENCLOSING_SOURCE = '''import { Stack } from "@acme/design-system-react"

function Panel({
  children,
  label = "Status",
}: {
  children: React.ReactNode
  label?: string
}) {
  return (
    <output aria-label={label}>
      <Stack>{children}</Stack>
    </output>
  )
}
'''


def test_the_enclosing_definition_carries_what_the_window_cut_off(tmp_path):
    """Run 40's wrong violation, as a unit.

    The match is `<output aria-label={label}>`. Its component declares
    `label` twice — a default on one line and an optional type three lines
    later — and a four-line context window catches the second and not the
    first. "Optional" then reads as "undefined".
    """
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / "Panel.tsx").write_text(ENCLOSING_SOURCE)
    files = scan.collect(repo)

    hit = scan.Hit(file="Panel.tsx", line=11, text="<output aria-label={label}>",
                   what="labelled region", finds="compliance")
    # What the context window alone would have shown.
    window = ENCLOSING_SOURCE.splitlines()[11 - 1 - scan.CONTEXT_LINES: 11 + scan.CONTEXT_LINES]
    assert any("label?: string" in line for line in window)
    assert not any('label = "Status"' in line for line in window)

    found = scan.enclosing_definitions(files, [hit])
    assert [s.name for s in found] == ["Panel"]
    assert any('label = "Status"' in line for line in found[0].body)
    assert "encloses the match on line 11" in found[0].where


def test_enclosing_resolution_has_its_own_budget(tmp_path):
    """Spent after the called symbols, so it cannot evict them.

    On run 40 the context named 20 further components against 6 from hits and
    a budget of 8 — resolving all of them would have dropped the components
    the search actually matched in favour of `Stack` and `Paragraph`.
    """
    repo = tmp_path / "app"
    repo.mkdir()
    for i in range(scan.MAX_ENCLOSING + 3):
        (repo / f"C{i}.tsx").write_text(
            f"export function C{i}() {{\n  return <img src='/a{i}.png' />\n}}\n"
        )
    files = scan.collect(repo)
    hits = [scan.Hit(file=f"C{i}.tsx", line=2, text="<img src='/a.png' />",
                     what="img", finds="scope")
            for i in range(scan.MAX_ENCLOSING + 3)]

    assert len(scan.enclosing_definitions(files, hits)) == scan.MAX_ENCLOSING


def test_enclosing_resolution_skips_what_is_already_resolved(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / "Panel.tsx").write_text(ENCLOSING_SOURCE)
    files = scan.collect(repo)
    hit = scan.Hit(file="Panel.tsx", line=11, text="<output aria-label={label}>",
                   what="x", finds="compliance")
    assert scan.enclosing_definitions(files, [hit], skip={"Panel"}) == []


def test_enclosing_resolution_ignores_nested_declarations(tmp_path):
    """A `const x = useRef()` two levels in is not the unit that gives a
    matched line meaning, so only column-zero definitions count."""
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / "A.tsx").write_text(
        "export function Outer() {\n"
        "  const scroller = useRef(null)\n"
        "  const label = 'inner'\n"
        "  return <img src='/a.png' />\n"
        "}\n"
    )
    files = scan.collect(repo)
    hit = scan.Hit(file="A.tsx", line=4, text="<img src='/a.png' />",
                   what="img", finds="scope")
    found = scan.enclosing_definitions(files, [hit])
    assert [s.name for s in found] == ["Outer"]


# ── what a line that matches several patterns is called ──────────────────────
#
# `run_search` used to stop at the first pattern that matched a line, so the
# label depended on the order the planner happened to list its patterns in.
# At the source tier that is untidy. At the DOM tier it is fatal: one
# element's line carries its role, its accessible name, its box and its
# contrast at once, so a scope pattern and a breach pattern match the same
# line as a matter of course — and the breach vanished into the scope group.
# The first real DOM run produced the symptom in the judge's own words: "all
# 47 matched elements are tagged [scope] ... an element that also matched a
# breach pattern may simply have been labelled [scope]."


SCOPE_THEN_BREACH = [
    Pattern(regex="role=img", what="images", finds="scope"),
    Pattern(regex=r'name=""', what="unnamed", finds="breach"),
]

ELEMENT = '[  12] role=img name="" tag=img box=24x24'


def test_a_line_matching_scope_and_breach_is_called_a_breach():
    """The decisive label wins, whatever order the patterns were written in."""
    hits, _, _ = scan.run_search({"/": ELEMENT}, SCOPE_THEN_BREACH, [])
    assert len(hits) == 1
    assert hits[0].finds == "breach"


def test_the_label_does_not_depend_on_the_planner_s_ordering():
    """The bug in one assertion: reversing the plan used to reverse the
    verdict's evidence."""
    forwards, _, _ = scan.run_search({"/": ELEMENT}, SCOPE_THEN_BREACH, [])
    backwards, _, _ = scan.run_search({"/": ELEMENT}, SCOPE_THEN_BREACH[::-1], [])
    assert forwards[0].finds == backwards[0].finds == "breach"


def test_a_breach_line_is_still_a_scope_line():
    """`applies` turns on whether anything put the clause in reach, and a
    breaching element is the clearest possible evidence that it did. Counting
    only hits LABELLED scope would report that a duty does not apply to the
    page that breaches it."""
    hits, _, _ = scan.run_search({"/": ELEMENT}, SCOPE_THEN_BREACH, [])
    assert hits[0].kinds == ["breach", "scope"]
    assert len(scan.scope_hits(hits)) == 1


def test_a_decisive_line_is_not_hidden_in_the_scope_group():
    """The reserve in `select_hits` protects non-scope hits from a flood of
    scope ones. A breach mislabelled `scope` is not merely mislabelled — it
    is competing for the wrong budget, so the two bugs compound."""
    pages = {"/": "\n".join(
        [f'[{i:4d}] role=img name="alt text" tag=img' for i in range(scan.MAX_HITS * 2)]
        + [ELEMENT]
    )}
    hits, _, _ = scan.run_search(pages, SCOPE_THEN_BREACH, [])
    shown, _ = scan.select_hits(hits)
    assert any(h.finds == "breach" for h in shown)


def test_a_line_matching_nothing_produces_no_hit():
    hits, _, _ = scan.run_search({"/": "[   1] role=heading"}, SCOPE_THEN_BREACH, [])
    assert hits == []


# ── where a citation lands ───────────────────────────────────────────────────


FILE = {
    "src/SignIn.tsx": (
        'import { useState } from "react";\n'
        "\n"
        "export function SignIn() {\n"
        '  const [password, setPassword] = useState("");\n'
        '  return <input type="password" autoComplete="off" />;\n'
        "}\n"
    )
}


def test_a_citation_resolves_to_the_line_it_quotes():
    """Criterion 1's missing half: the code link had no line to land on."""
    cite = scan.Citation(file="src/SignIn.tsx", snippet='autoComplete="off"')
    assert scan.citation_line(FILE, cite) == 5


def test_a_multi_line_citation_lands_on_its_first_line():
    cite = scan.Citation(
        file="src/SignIn.tsx",
        snippet='export function SignIn() {\n  const [password, setPassword] = useState("");',
    )
    assert scan.citation_line(FILE, cite) == 3


def test_a_line_is_never_required_for_a_citation_to_be_grounded():
    """`grounded` is a correctness invariant that the precedence join and two
    eval dimensions key on. A snippet the model reflowed still IS in the file
    — `_normalise` collapses across newlines — so it must stay grounded even
    though the line cannot be pinned down. Grounded without a line is the
    right way round; the reverse would be a lie.
    """
    # Two source lines quoted as one, which is how a model reflows.
    reflowed = scan.Citation(
        file="src/SignIn.tsx",
        snippet='const [password, setPassword] = useState(""); '
                'return <input type="password" autoComplete="off" />;',
    )
    assert scan.citation_grounded(FILE, reflowed)
    assert scan.citation_line(FILE, reflowed) is None


def test_whitespace_inside_a_line_does_not_lose_the_line():
    """Normalisation is per line, so a respaced quote still lands. Only a
    quote that crosses a line break loses it."""
    respaced = scan.Citation(
        file="src/SignIn.tsx",
        snippet='return <input type="password"    autoComplete="off" />;',
    )
    assert scan.citation_line(FILE, respaced) == 5


def test_a_fabricated_citation_has_neither():
    cite = scan.Citation(file="src/SignIn.tsx", snippet="aria-label=\"Password\"")
    assert not scan.citation_grounded(FILE, cite)
    assert scan.citation_line(FILE, cite) is None


# ── what a repository may make this process read ─────────────────────────────


def test_a_symlink_out_of_the_repository_is_not_collected(tmp_path):
    """The hole underneath `resolve_repo`.

    That function confines the TARGET of an audit, and was the whole of the
    containment story. `collect()` walks with `is_file()`, which follows
    symlinks — so a link committed inside an audited checkout was read,
    redacted as if it were source, quoted into `finding.evidence` and
    rendered in the UI. The audited repository is untrusted input
    (principle 6); a file it can name is a file it can exfiltrate.
    """
    secret = tmp_path / "outside" / "id_rsa"
    secret.parent.mkdir()
    secret.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nhunter2\n")

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "App.tsx").write_text("export const App = () => null;\n")
    (repo / "src" / "stolen.ts").symlink_to(secret)

    files = scan.collect(repo)

    assert "src/App.tsx" in files
    assert "src/stolen.ts" not in files
    assert not any("hunter2" in body for body in files.values())


def test_a_symlink_inside_the_repository_is_still_collected(tmp_path):
    """A monorepo linking a shared config is not an attack, so links that
    stay inside the checkout are followed as before."""
    repo = tmp_path / "repo"
    (repo / "packages" / "a").mkdir(parents=True)
    (repo / "shared").mkdir()
    (repo / "shared" / "config.ts").write_text("export const mode = 'strict';\n")
    (repo / "packages" / "a" / "config.ts").symlink_to(repo / "shared" / "config.ts")

    files = scan.collect(repo)

    assert "shared/config.ts" in files
    assert "packages/a/config.ts" in files
