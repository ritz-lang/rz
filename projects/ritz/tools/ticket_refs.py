#!/usr/bin/env python3
"""Ticket references in comments: the census, and its per-project pins.

A comment says what the code cannot (REVIEW.md B5, `.claude/rules/ritz.md`
section 4). A ticket number in one is history, and history lives in the commit
message, with one exception: a line that is deliberately odd because of an open
bug says so in one fixed form, `# open #N: <why>`, so a periodic job can list
the cited tickets (`--open`) and check that each is still open.

This tool counts every other ticket reference in the comments of tracked
`.ritz`, `.py`, `.sh` and Makefile sources: `AGAST #N`, a bare `#NNN` or
`(#NNN)`, and `ritz-task-N`. String literals are not comments, so an xfail
reason or a known-failures entry that cites its ticket is not counted. Each
project's count is pinned in `ticket_ref_pins.toml` beside this file; a pin is
a ceiling that may only fall. Markdown is reported (`--report`), not pinned.

    ticket_refs.py --check [PKG_DIR]   every pin (or PKG_DIR's) holds; exit 1 if not
    ticket_refs.py --report            per-project counts, pins and .md counts
    ticket_refs.py --open              the tickets `# open #N:` markers cite
    ticket_refs.py FILE...             each counted reference, as path:line: text
"""

from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tokenize
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PINS = Path(__file__).with_name("ticket_ref_pins.toml")

# The census regex of the Q1 card, applied to a comment that starts with `#`.
# `(?<![&\w])` keeps HTML entities (`&#123;`) out; `\d{3,5}\b` keeps six-digit
# colour literals (`#336699`) out.
TICKET_REF = re.compile(
    r"#[^\n]*?(\bAGAST[ -]?#?\d+\b|(?<![&\w])\(?#\d{3,5}\b\)?|\britz-task-\d+\b)")
# The same references in prose, for the Markdown report.
PROSE_REF = re.compile(r"\bAGAST[ -]?#?\d+\b|(?<![&\w])\(?#\d{3,5}\b\)?|\britz-task-\d+\b")
# Every reference holds one of these: a file or line without one is skipped.
QUICK = re.compile(r"AGAST|#\d|ritz-task-")
# The one allowed form: the comment opens with it.
OPEN_MARKER = re.compile(r"^#+\s*open #(\d+):")


def _kind(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if name.endswith(".ritz"):
        return "ritz"
    if name.endswith(".py"):
        return "py"
    if name.endswith((".sh", ".mk")) or name == "Makefile":
        return "sh"
    if name.endswith(".md"):
        return "md"
    return None


def _ritz_comment(line: str) -> str | None:
    """The `#` comment of one Ritz line, or None. `"..."` and `'.'` are literals."""
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == "#":
            return line[i:]
        if ch in "\"'":
            j = i + 1
            while j < n and line[j] != ch:
                j += 2 if line[j] == "\\" else 1
            i = j + 1
            continue
        i += 1
    return None


def _sh_comment(line: str) -> str | None:
    """The comment of one shell or Makefile line: a `#` that starts a word."""
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t;|&()"):
            return line[i:]
        if ch == "'":
            end = line.find("'", i + 1)
            i = n if end < 0 else end + 1
            continue
        if ch == '"':
            j = i + 1
            while j < n and line[j] != '"':
                j += 2 if line[j] == "\\" else 1
            i = j + 1
            continue
        i += 1
    return None


def _py_comments(text: str):
    try:
        found = [(tok.start[0], tok.string)
                 for tok in tokenize.generate_tokens(io.StringIO(text).readline)
                 if tok.type == tokenize.COMMENT]
        yield from found
    except (tokenize.TokenError, SyntaxError, IndentationError):
        # Not Python a tokenizer accepts (a fixture, a template): read it as
        # lines, strings and all, so a reference is over-counted, never hidden.
        for no, line in enumerate(text.splitlines(), 1):
            comment = _sh_comment(line)
            if comment is not None:
                yield no, comment


def comments(path: str, text: str):
    """(line number, comment text from its `#`) for each comment in `text`."""
    kind = _kind(path)
    if kind == "py":
        yield from _py_comments(text)
        return
    split = _ritz_comment if kind == "ritz" else _sh_comment
    for no, line in enumerate(text.splitlines(), 1):
        comment = split(line) if "#" in line else None
        if comment is not None:
            yield no, comment


def cites_ticket(comment: str) -> bool:
    """True when `comment` (from its `#`) holds a ticket reference that is not
    the leading `open #N:` marker."""
    marker = OPEN_MARKER.match(comment)
    if marker:
        comment = "#" + comment[marker.end():]
    return QUICK.search(comment) is not None and TICKET_REF.search(comment) is not None


def references(path: str, text: str) -> list:
    """(line number, comment) for each comment line in `text` that cites a ticket.
    Markdown counts every prose line that cites one."""
    if _kind(path) is None or not QUICK.search(text):
        return []
    if _kind(path) == "md":
        return [(no, line) for no, line in enumerate(text.splitlines(), 1) if PROSE_REF.search(line)]
    return [(no, c) for no, c in comments(path, text) if cites_ticket(c)]


def open_tickets(path: str, text: str) -> list:
    """The ticket numbers this file's `# open #N:` markers cite."""
    if _kind(path) in (None, "md"):
        return []
    return [int(m.group(1)) for _no, c in comments(path, text) if (m := OPEN_MARKER.match(c))]


def project_of(path: str) -> str:
    """The pin key of a repo-relative path: the project under projects/, else
    its top-level directory, else `.` for a root file."""
    parts = path.split("/")
    if parts[0] == "projects" and len(parts) > 2:
        return parts[1]
    return parts[0] if len(parts) > 1 else "."


def tracked(root: Path, under: str = "") -> list:
    """The counted files under `root` (those below `under`, when given): git's
    tracked files in a checkout, and in a tree without git (the builder
    image's workspace) every file outside hidden and build directories."""
    if (root / ".git").exists():
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True,
                             capture_output=True).stdout.decode()
        paths = out.split("\0")
    else:
        paths = []
        for d, dirs, files in os.walk(root / under):
            dirs[:] = [n for n in dirs if not n.startswith(".") and n not in ("build", "__pycache__")]
            paths += [Path(d, f).relative_to(root).as_posix() for f in files]
    return [p for p in paths if p and p.startswith(under) and _kind(p)]


def _read(root: Path, path: str) -> str | None:
    try:
        return (root / path).read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, IsADirectoryError):
        return None                         # deleted in the work tree, or a submodule


def census(root: Path, under: str = "") -> tuple:
    """({project: pinned-kind count}, {project: .md count}) over tracked files."""
    code, docs = {}, {}
    for path in tracked(root, under):
        text = _read(root, path)
        if text is None:
            continue
        n = len(references(path, text))
        if not n:
            continue
        into = docs if _kind(path) == "md" else code
        key = project_of(path)
        into[key] = into.get(key, 0) + n
    return code, docs


def load_pins(path: Path = PINS) -> dict:
    with open(path, "rb") as f:
        return dict(tomllib.load(f).get("pins", {}))


def breaches(counts: dict, pins: dict) -> list:
    """One line per project whose count is above its pin (an unpinned project's
    pin is 0)."""
    return [f"{p}: {n} ticket reference(s) in comments, pinned at {pins.get(p, 0)}"
            for p, n in sorted(counts.items()) if n > pins.get(p, 0)]


def slack(counts: dict, pins: dict) -> list:
    """One line per pin above its project's count: lower it."""
    return [f"{p}: pin {pin} can fall to {counts.get(p, 0)}"
            for p, pin in sorted(pins.items()) if counts.get(p, 0) < pin]


def package_counts(pkg_dir) -> tuple:
    """({key: count}, {key: pin}) for the one package at `pkg_dir`, or two
    empty dicts when it lies outside this tree (a fixture has no pin)."""
    try:
        rel = Path(pkg_dir).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return {}, {}
    key = project_of(rel + "/")
    counts, _docs = census(REPO, rel.rstrip("/") + "/")
    return {key: counts.get(key, 0)}, {key: load_pins().get(key, 0)}


def check(counts: dict, pins: dict) -> bool:
    """Print each breach and each pin that can fall; True when no pin is broken."""
    bad = breaches(counts, pins)
    for line in bad:
        print(f"ticket_refs: {line}", file=sys.stderr)
    if bad:
        print("ticket_refs: the commit message carries the ticket; a deliberate oddity "
              "behind an open bug says `# open #N: <why>` (REVIEW.md B5). "
              "List them: projects/ritz/tools/ticket_refs.py <file>", file=sys.stderr)
        return False
    for line in slack(counts, pins):
        print(f"ticket_refs: {line} (projects/ritz/tools/ticket_ref_pins.toml)", file=sys.stderr)
    return True


def _check(pkg_dir: str | None) -> int:
    if pkg_dir:
        counts, pins = package_counts(pkg_dir)
    else:
        counts, pins = census(REPO)[0], load_pins()
    return 0 if check(counts, pins) else 1


def _report() -> int:
    counts, docs = census(REPO)
    pins = load_pins()
    print(f"{'project':<24} {'count':>6} {'pin':>6} {'.md':>6}")
    for p in sorted(set(counts) | set(pins) | set(docs)):
        print(f"{p:<24} {counts.get(p, 0):>6} {pins.get(p, 0):>6} {docs.get(p, 0):>6}")
    return 0


def _open() -> int:
    for n in sorted({t for p in tracked(REPO) if (text := _read(REPO, p)) is not None
                     for t in open_tickets(p, text)}):
        print(n)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", nargs="?", const="", metavar="PKG_DIR")
    mode.add_argument("--report", action="store_true")
    mode.add_argument("--open", action="store_true")
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)
    if args.check is not None:
        return _check(args.check or None)
    if args.report:
        return _report()
    if args.open:
        return _open()
    found = 0
    for f in args.files:
        text = Path(f).read_text(encoding="utf-8", errors="replace")
        for no, c in references(f, text):
            print(f"{f}:{no}: {c.strip()}")
            found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
