"""The text of a GitHub release: RELEASE_NOTES.md with only the «What is new»
section of one version.

    python tools/release_notes.py VERSION [RELEASE_NOTES.md] > notes.md
    python tools/release_notes.py --check VERSION [RELEASE_NOTES.md]

RELEASE_NOTES.md keeps the notes of each version (the history). The text
of a release has the lines before the first «What is new» section, the
section of its own version, and the other sections (Download, First start,
...). Thus a release does not repeat the notes of the older versions. A
link to the history ends the section of the version, when CI gives the
repository and the tag (GITHUB_REPOSITORY, GITHUB_REF_NAME).

--check: exit code 1 when RELEASE_NOTES.md has no section for VERSION. The
first job of CI runs it for a tag, before the long jobs.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# «## What is new in 0.4.9» (and «What was new in» of the oldest versions).
NEW = re.compile(r"^##\s+What\s+(?:is|was)\s+new\s+in\s+v?(\S+)\s*$")


def sections(text: str) -> list:
    """[(version or None, lines)]: the lines before the first «## »
    heading, then one item for each «## » section. version: the version of
    a «What is new» section, None for the other sections."""
    out = [(None, [])]
    for line in text.splitlines():
        if line.startswith("## "):
            m = NEW.match(line)
            out.append((m.group(1) if m else None, []))
        out[-1][1].append(line)
    return out


def notes(text: str, version: str, history_url: str = "") -> str:
    """The text of the release of `version`. ValueError when the notes
    have no section for it."""
    version = version.lstrip("v")
    parts = sections(text)
    if not any(v == version for v, _lines in parts):
        raise ValueError(f"RELEASE_NOTES.md has no section "
                         f"'## What is new in {version}'")
    out = []
    for v, lines in parts:
        if v is not None and v != version:
            continue
        lines = list(lines)
        if v == version and history_url:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ["", f"The changes of the older versions: "
                          f"[RELEASE_NOTES.md]({history_url}).", ""]
        if out and out[-1].strip() and lines and lines[0].startswith("## "):
            out.append("")                     # a blank line before a heading
        out += lines
    return "\n".join(out).rstrip() + "\n"


def main(argv: list) -> int:
    check = "--check" in argv
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    version = args[0]
    path = Path(args[1]) if len(args) > 1 else ROOT / "RELEASE_NOTES.md"
    text = path.read_text(encoding="utf-8")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    tag = os.environ.get("GITHUB_REF_NAME", "")
    url = (f"https://github.com/{repo}/blob/{tag}/RELEASE_NOTES.md"
           if repo and tag else "")
    try:
        body = notes(text, version, url)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not check:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
