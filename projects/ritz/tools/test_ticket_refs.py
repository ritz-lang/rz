"""Tests for tools/ticket_refs.py: the census rule, the open marker, the pins."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ticket_refs
from case_table import assert_rows
from ticket_refs import breaches, open_tickets, project_of, references, slack

# (path, text, the line numbers that cite a ticket)
REFERENCE_ROWS = {
    "agast": ("a.ritz", "# fixed by AGAST #4119\n", [1]),
    "agast-no-hash": ("a.ritz", "# AGAST 4119 again\n", [1]),
    "agast-dash": ("a.ritz", "# AGAST-4119\n", [1]),
    "bare-paren": ("a.ritz", "let x = 1  # trailing (#5016)\n", [1]),
    "bare-hash": ("a.ritz", "# see #4913 for why\n", [1]),
    "continuation": ("a.ritz", "# the reason\n#      #4835): saved\n", [2]),
    "ritz-task": ("a.ritz", "# landed by ritz-task-6227\n", [1]),
    "no-comment": ("a.ritz", "let n = 4119\n", []),
    "plain-comment": ("a.ritz", "# a comment that says why\n", []),
    "short-number": ("a.ritz", "# step #12 of the loop\n", []),
    "html-entity": ("a.ritz", "# writes &#1234; for the glyph\n# by ritz-task-1\n", [2]),
    "colour-6": ("a.ritz", "# the frame is #336699\n", []),
    "colour-hex": ("a.ritz", "# the frame is #12ab34\n", []),
    "ritz-string": ("a.ritz", 'let s = "AGAST #4119 # (#5016)"\n', []),
    "ritz-string-then-comment": ("a.ritz", 'let s = "#"  # AGAST #4119\n', [1]),
    "ritz-char": ("a.ritz", "let c = '#'  # plain\n", []),
    "open-marker": ("a.ritz", "# open #4119: the emitter drops the alignment\n", []),
    "open-marker-trailing": ("a.ritz", "f()  # open #4119: why\n", []),
    "open-marker-and-trail": ("a.ritz", "# open #4119: as in AGAST #5016\n", [1]),
    "open-not-leading": ("a.ritz", "# still open #4119: why\n", [1]),
    "py-comment": ("t.py", "x = 1  # AGAST #4119\n", [1]),
    "py-string": ("t.py", 'pytest.mark.xfail(reason="AGAST #4119 # (#5016)")\n', []),
    "py-docstring": ("t.py", '"""Doc.\n# AGAST #4119\n"""\n', []),
    "py-untokenizable": ("t.py", "def (:\n  # AGAST #4119\n", [2]),
    "sh-comment": ("t.sh", "echo hi  # AGAST #4119\n", [1]),
    "sh-dollar-hash": ("t.sh", 'echo "$#" ${#arr} AGAST-4119\n', []),
    "sh-quoted": ("t.sh", "echo '# AGAST #4119' \"# #5016\"\n", []),
    "makefile": ("Makefile", "# AGAST #98 guard: the s-strings (#1234)\n", [1]),
    "md-prose": ("README.md", "Fixed in AGAST #4119.\nNo ticket.\n", [1]),
    "other-kind": ("a.toml", "# AGAST #4119\n", []),
}


def test_census_rows_markers_and_pins():
    def check(path, text, want):
        got = [no for no, _c in references(path, text)]
        assert got == want, f"{path}: {got} != {want}"

    assert_rows(check, list(REFERENCE_ROWS.items()))

    text = "# open #4119: a\nf()  # open #5016: b\n# AGAST #77\n"
    assert open_tickets("a.ritz", text) == [4119, 5016]
    assert open_tickets("a.md", "# open #1: x\n") == []
    assert [project_of(p) for p in ("projects/harland/kernel/a.ritz", ".claude/x.sh", "Makefile")] \
        == ["harland", ".claude", "."]

    pins = {"ritz": 10, "harland": 3}
    assert breaches({"ritz": 10, "harland": 3}, pins) == []
    assert breaches({"ritz": 11}, pins) == ["ritz: 11 ticket reference(s) in comments, pinned at 10"]
    assert breaches({"newproj": 1}, pins) == ["newproj: 1 ticket reference(s) in comments, pinned at 0"]
    assert slack({"ritz": 9, "harland": 3}, pins) == ["ritz: pin 10 can fall to 9"]


@pytest.mark.integration
def test_real_tree_within_pins():
    """Every project's count is at or under its pin; `--check` prints a pin
    that can fall."""
    counts, _docs = ticket_refs.census(ticket_refs.REPO)
    pins = ticket_refs.load_pins()
    assert breaches(counts, pins) == []
    assert ticket_refs.main(["--check", str(ticket_refs.REPO / "projects" / "rz")]) == 0
    assert ticket_refs.main(["--check", "/nonexistent/pkg"]) == 0
