#!/usr/bin/env python3
"""Stage steven's share directory: what Indium installs at /usr/share/steven.

The tree is projects/steven/share (system.md and the hand-written skills),
plus one skill per page of the Ritz rule book, so the model can fetch a page
by name with steven's `skill` tool instead of carrying the whole book in
every request:

    skills/ritz-core/SKILL.md     .claude/rules/ritz.md, the core card
    skills/ritz-tests/SKILL.md    .claude/rules/ritz-tests.md
    skills/ritz-<topic>/SKILL.md  .claude/skills/ritz/<topic>.md

A page's description is its row of the rule book's index
(.claude/skills/ritz/SKILL.md), so the index stays the one place a page is
described. A page with no row is an error: the image would otherwise ship a
skill the model cannot tell when to fetch.

Usage: stage_share.py --out DIR     (DIR is replaced)
Exit: 0 staged; 1 a page has no index row or a source is missing.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

STEVEN_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = STEVEN_DIR.parent.parent
SHARE_SRC = STEVEN_DIR / "share"
RULE_BOOK = REPO_ROOT / ".claude" / "skills" / "ritz"
INDEX = RULE_BOOK / "SKILL.md"

# The rules files that are pages of the book but live outside its directory.
RULES = {
    "ritz-core": (
        REPO_ROOT / ".claude" / "rules" / "ritz.md",
        "The Ritz core card: the syntax habits from Rust and C that do not "
        "compile, the six decisions (text, failure, parameters, behaviour, "
        "ownership, branching) and the shape of a module. Fetch it before "
        "you write Ritz.",
    ),
    "ritz-tests": (
        REPO_ROOT / ".claude" / "rules" / "ritz-tests.md",
        "Ritz tests: the shape of a [[test]] function, assert, test helpers "
        "and where tests live. Fetch it before you write a test.",
    ),
}

# A row of the index: | `topic` | `.claude/skills/ritz/topic.md` | when |
ROW = re.compile(r"^\|\s*`([a-z]+)`\s*\|\s*`\.claude/skills/ritz/([a-z]+)\.md`\s*\|\s*(.+?)\s*\|\s*$")


def index_rows(text: str) -> dict[str, str]:
    """Each page file stem in the index, with its "read it before you" text."""
    rows = {}
    for line in text.splitlines():
        m = ROW.match(line)
        if m:
            rows[m.group(2)] = m.group(3)
    return rows


def skill_text(name: str, description: str, body: str) -> str:
    one_line = " ".join(description.split())
    return f"---\nname: {name}\ndescription: {one_line}\n---\n{body}"


def stage(out: Path) -> list[str]:
    """Write the share tree under `out`; return the problems found."""
    problems = []
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SHARE_SRC, out)
    skills = out / "skills"
    skills.mkdir(exist_ok=True)

    def put(name: str, description: str, source: Path) -> None:
        if not source.is_file():
            problems.append(f"missing page: {source}")
            return
        target = skills / name / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(skill_text(name, description, source.read_text()))

    for name, (source, description) in RULES.items():
        put(name, description, source)

    rows = index_rows(INDEX.read_text())
    for page in sorted(RULE_BOOK.glob("*.md")):
        if page.name == "SKILL.md":
            continue
        when = rows.get(page.stem)
        if when is None:
            problems.append(f"{page.relative_to(REPO_ROOT)} has no row in {INDEX.relative_to(REPO_ROOT)}")
            continue
        topic = page.stem
        put(f"ritz-{topic}", f"The Ritz rule book's {topic} page. Fetch it before you {when}.", page)
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path, help="the directory to stage (replaced)")
    args = parser.parse_args()
    problems = stage(args.out)
    for problem in problems:
        print(f"stage_share: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
