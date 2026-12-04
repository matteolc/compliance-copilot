"""Regenerate the screenshots in docs/images.

Checked-in screenshots rot: the UI moves, nobody notices, and a reader is
shown a product that no longer exists. These are generated from a running
app, so refreshing them is one command rather than a morning with a cropping
tool.

    cd backend && ./.venv/bin/python scripts/screenshots.py

Needs the frontend dev server and the backend running, and a database with
something in it — a screenshot of an empty app is a screenshot of nothing.

A NOTE ON WHAT ENDS UP IN THEM. These go in a repository, so two kinds of
thing have to stay out.

The first is whoever ran it: the audit form carries a filesystem path and
citations carry editor links. The capture rewrites the home directory to `~`
in the DOM before shooting and prints what it found.

The second is **somebody else's compliance findings**, and it is the one that
needs a person rather than a regex. The obvious screenshot of this product is
its best real result — and a real result is a named breach in somebody's
shipped code, with the routes it affects listed. A screenshot is publication.

`real-finding.png` is that screenshot, and it is here because the application
it audits belongs to the person who owns this repository. No third party's
permission is in play, which is the only reason it needed no asking. The rule
it makes room for is the general one: anyone adding a capture of somebody
else's code should get their answer first, because the default is the other
way and a later reader cannot tell a decision from an oversight.
"""

import argparse
import asyncio
import pathlib
import re
import sys

from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "images"

#: (file, url, what it shows, optional CSS selector to clip to)
SHOTS = [
    ("guided-flow.png", "/?view=guided",
     "the three numbered steps a first reader lands on", ".app > .guide"),
    ("run-trace.png", "/?view=expert&run=160",
     "every model call, its effort, its tokens and its cost", None),
    ("finding.png", "/?view=expert&run=155&verdict=violated",
     "a result: verdict, reasoning, and a quote checked against the file", None),
    # An OPEN assessment: the guide only unfolds the step it is waiting on,
    # so pointing this at a finished one screenshots the collapsed steps and
    # produces a byte-identical copy of guided-flow.png.
    ("interview.png", "/?view=guided&assess=3",
     "the applicability interview, mid-question", ".app > .guide"),
    ("diff.png", "/?view=expert&run=76&compare=75",
     "two checks compared, with what the movement can be blamed on", None),
    # A REAL result against shipped code rather than a fixture. See the note
    # above for why this one may be published and most could not be.
    ("real-finding.png", "/?view=expert&run=164&verdict=needs_human",
     "a live site audited, and the two verdicts it would not reach", None),
]

# Anything that would name whoever generated these.
REDACT = re.compile(r"/Users/[^/\s\"']+")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://localhost:5199")
    parser.add_argument("--width", type=int, default=1280)
    # Regenerating all six means re-shooting five that did not change, and
    # every one of them is a file in a commit. Naming one keeps the diff to
    # the thing that actually moved.
    parser.add_argument("--only", action="append", dest="only", metavar="NAME",
                        help="only this file (repeatable), e.g. --only real-finding.png")
    args = parser.parse_args()

    shots = [s for s in SHOTS if not args.only or s[0] in set(args.only)]
    if not shots:
        print(f"no shot matches {args.only}; known: {[s[0] for s in SHOTS]}",
              file=sys.stderr)
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as play:
        browser = await play.chromium.launch()
        page = await browser.new_page(
            viewport={"width": args.width, "height": 1000},
            device_scale_factor=2,  # legible when a README scales it down
        )
        for name, path, caption, selector in shots:
            await page.goto(args.base + path, wait_until="networkidle")
            # Let the SSE replay settle; the trace is the point of two of these.
            await page.wait_for_timeout(1200)

            found = REDACT.findall(await page.content())
            if found:
                print(f"  {name}: redacting {len(set(found))} home path(s)")
            await page.evaluate(
                """() => {
                    const walk = document.createTreeWalker(
                        document.body, NodeFilter.SHOW_TEXT);
                    const re = /\\/Users\\/[^/\\s"']+/g;
                    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
                        if (re.test(n.nodeValue)) {
                            n.nodeValue = n.nodeValue.replace(re, "~");
                        }
                    }
                    for (const el of document.querySelectorAll("input")) {
                        el.setAttribute("value", el.value.replace(re, "~"));
                    }
                }"""
            )

            target = page.locator(selector) if selector else page
            try:
                await target.screenshot(path=str(OUT / name))
            except Exception as exc:
                print(f"  {name}: FAILED — {exc}", file=sys.stderr)
                continue
            print(f"  {name:18} {caption}")
        await browser.close()
    print(f"\nwrote {len(shots)} file(s) to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
