#!/usr/bin/env python3
"""Verify every relative markdown link resolves — path and #anchor.

The specification is dense with cross-references, and a dead link in a doc that
exists to be navigated is a real defect. External (http) links are not checked;
that would make the commit tier depend on the network.

    python3 scripts/check_links.py
"""

import pathlib
import re
import sys
import urllib.parse

SKIP_DIRS = {"node_modules", ".venv", "dist", ".git", "fixtures"}
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def heading_slugs(path: pathlib.Path) -> set[str]:
    slugs = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            text = line.lstrip("#").strip()
            slugs.add(re.sub(r"[^\w\s-]", "", text.lower()).replace(" ", "-"))
    return slugs


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    files = [
        p for p in root.rglob("*.md")
        if not any(part in SKIP_DIRS for part in p.parts)
    ]

    broken: list[str] = []
    bad_anchors: list[str] = []
    checked = 0

    for source in sorted(files):
        for target in LINK.findall(source.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            checked += 1
            path_part, _, fragment = target.partition("#")
            dest = (source.parent / urllib.parse.unquote(path_part)).resolve()
            where = source.relative_to(root)
            if not dest.exists():
                broken.append(f"{where} -> {target}")
            elif fragment and dest.suffix == ".md" and fragment not in heading_slugs(dest):
                bad_anchors.append(f"{where} -> {target}")

    print(f"{len(files)} markdown files, {checked} relative links checked")
    for item in broken:
        print(f"  BROKEN PATH   {item}")
    for item in bad_anchors:
        print(f"  MISSING ANCHOR {item}")

    if broken or bad_anchors:
        print(f"\nFAILED: {len(broken)} broken, {len(bad_anchors)} bad anchors")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
