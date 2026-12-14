"""Tests for tools/check_duplicates.py: what counts as a copy, and the pins."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import check_duplicates as cd
import pytest
from case_table import assert_rows

LIB = "projects/ritz/ritzlib/ascii.ritz"
LIB_TEXT = """\
# True for '0'..'9'.
pub fn ascii_is_digit(c: u8) -> bool
    c >= '0' and c <= '9'

pub fn ascii_lower(c: u8) -> u8
    if c >= 'A' and c <= 'Z'
        return c + 32
    c

pub fn ritz_platform_page_map(a: u64) -> u64
    a

fn private_helper(c: u8) -> bool
    c >= 'a' and c <= 'z'
"""
DIGIT_BODY = "    c >= '0' and c <= '9'\n"

# (name, {path: text}, the (path, kind) findings that result)
FINDING_ROWS = {
    "name-and-body": (
        {"projects/a/src/x.ritz": f"fn is_digit(c: u8) -> bool\n{DIGIT_BODY}"},
        [("projects/a/src/x.ritz", "name-family"), ("projects/a/src/x.ritz", "body-match")]),
    "renamed-param-comment-and-layout": (
        {"projects/a/src/x.ritz":
         "fn digit_p(b: u8) -> bool\n    # a digit\n\n    b   >= '0'   and b <= '9'\n"},
        [("projects/a/src/x.ritz", "body-match")]),
    "name-with-other-types": (
        {"projects/a/src/x.ritz": "fn is_digit(c: i64) -> bool\n    c > 0 and c < 9 and c != 5\n"}, []),
    "full-name-with-prefix": (
        {"projects/a/src/x.ritz": "fn ascii_lower(c: u8) -> u8\n    c\n"},
        [("projects/a/src/x.ritz", "name-family")]),
    "pub-fn-too": (
        {"projects/a/src/x.ritz": "pub fn lower(c: u8) -> u8\n    c\n"},
        [("projects/a/src/x.ritz", "name-family")]),
    "platform-hook-override-is-not-a-copy": (
        {"projects/a/src/x.ritz": "fn ritz_platform_page_map(a: u64) -> u64\n    a\n"}, []),
    "private-lib-fn-is-not-offered": (
        {"projects/a/src/x.ritz": "fn private_helper(c: u8) -> bool\n    c >= 'a' and c <= 'z'\n"}, []),
    "a-short-body-says-nothing": (
        {"projects/a/src/x.ritz": "fn zero() -> i64\n    return 0\n",
         "projects/b/src/y.ritz": "fn zero() -> i64\n    return 0\n"}, []),
    "identical-in-two-projects": (
        {"projects/a/src/x.ritz": "fn sys_result(r: i64) -> i64\n    if r < 0\n        return -1\n    r\n",
         "projects/b/src/y.ritz": "fn other(n: i64) -> i64\n    if n < 0\n        return -1\n    n\n"},
        [("projects/a/src/x.ritz", "cross-project"), ("projects/b/src/y.ritz", "cross-project")]),
    "identical-in-one-project": (
        {"projects/a/src/x.ritz": "fn f(r: i64) -> i64\n    if r < 0\n        return -1\n    r\n",
         "projects/a/src/y.ritz": "fn g(r: i64) -> i64\n    if r < 0\n        return -1\n    r\n"}, []),
    "main-and-tests-are-not-copies": (
        {"projects/a/src/x.ritz": "fn main() -> i64\n    if 1 < 0\n        return -1\n    0\n",
         "projects/b/src/y.ritz": "fn main() -> i64\n    if 1 < 0\n        return -1\n    0\n",
         "projects/a/test/t.ritz": f"fn test_is_digit(c: u8) -> bool\n{DIGIT_BODY}"}, []),
    "ritzlib-itself": ({}, []),
    "raw-syscall": (
        {"projects/a/src/x.ritz": "fn f() -> i64\n    syscall3(1, 2, 3, 4)\n"},
        [("projects/a/src/x.ritz", "raw-syscall")]),
    "asm-block": (
        {"projects/a/src/x.ritz": "fn f()\n    asm x86_64:\n        nop\n"},
        [("projects/a/src/x.ritz", "raw-syscall")]),
    "syscall-in-comment-string-or-method": (
        {"projects/a/src/x.ritz":
         'fn f()\n    # syscall3(1)\n    let s = "syscall3(1)"\n    x.syscall3(1)\n    my_syscall3(1)\n'}, []),
    "syscall-where-allowed": (
        {"projects/harland/kernel/k.ritz": "fn f()\n    syscall3(1, 2, 3, 4)\n",
         "projects/ritz/ritz1/src/c.ritz": "fn f()\n    asm x86_64:\n        nop\n"}, []),
    "raw-where-documented": (
        {"projects/lx/src/lxk.ritz": "fn f()\n    asm x86_64:\n        nop\n",
         "projects/rllvm/corpus-src/hosted/a.ritz": "fn f()\n    asm x86_64:\n        nop\n",
         "projects/harland/tier1/src/cap_child.ritz": "fn f()\n    syscall0(1)\n"}, []),
    "raw-beside-a-documented-file": (
        {"projects/lx/src/other.ritz": "fn f()\n    asm x86_64:\n        nop\n",
         "projects/rllvm/corpus-srcx/a.ritz": "fn f()\n    syscall0(1)\n"},
        [("projects/lx/src/other.ritz", "raw-syscall"), ("projects/rllvm/corpus-srcx/a.ritz", "raw-syscall")]),
    "archive-is-not-counted": (
        {"projects/ritz/docs/archive/x.ritz": "fn f()\n    syscall3(1, 2, 3, 4)\n"}, []),
}


@pytest.mark.integration
def test_findings_rows_pins_and_counts():
    def check(files, want):
        got = cd.findings({LIB: LIB_TEXT, **files})
        flat = sorted((p, k) for p, items in got.items() for _no, k, _t in items)
        assert flat == sorted(want), f"{flat} != {sorted(want)}"

    assert_rows(check, list(FINDING_ROWS.items()))

    got = cd.findings({LIB: LIB_TEXT, "projects/a/src/x.ritz": f"fn is_digit(c: u8) -> bool\n{DIGIT_BODY}"})
    assert got == {"projects/a/src/x.ritz": [(1, "body-match", "is_digit"), (1, "name-family", "is_digit")]}
    assert cd.counts(got)["name-family"] == {"a": 1}

    pins = {"name-family": {"a": 2}, "raw-syscall": {"b": 1}}
    have = {"name-family": {"a": 2}, "raw-syscall": {"b": 1}, "body-match": {}}
    assert cd.breaches(have, pins) == []
    assert cd.breaches({"name-family": {"a": 3}}, pins) == ["a: 3 name-family finding(s), pinned at 2"]
    assert cd.breaches({"cross-project": {"new": 1}}, pins) == ["new: 1 cross-project finding(s), pinned at 0"]
    leads = cd.file_findings("projects/a/x.ritz", f"fn is_digit(c: u8) -> bool\n{DIGIT_BODY}",
                             {LIB: LIB_TEXT})
    assert {k for _n, k, _t in leads} == {"name-family", "body-match"}
    assert cd.slack({"name-family": {"a": 1}, "raw-syscall": {"b": 1}}, pins) == [
        "name-family a: pin 2 can fall to 1"]

    # The raw allowlist: each entry says why, and one with nothing raw left is stale.
    import raw_allowlist

    for entry, reason in {**raw_allowlist.SYSCALL_PROBES, **raw_allowlist.ASM_ALLOWED}.items():
        assert len(reason) >= 20, f"{entry}: say why it needs raw access"
    asm = "fn f()\n    asm x86_64:\n        nop\n"
    stale = cd.stale_allowed({"projects/lx/src/lxk.ritz": asm,
                              "projects/harland/inventory/src/main.ritz": "fn f()\n    0\n"})
    assert "projects/harland/inventory/" in stale, "a directory with no asm left"
    assert "projects/lx/src/lxk.ritz" not in stale, "still holds its asm"

    # The real tree: a copy of a ritzlib fn, or a new raw syscall, turns this red;
    # raw access stands only where raw_allowlist.py says why, so nothing is pinned.
    tree = cd.read_tree(cd.REPO)
    have = cd.counts(cd.findings(tree))
    assert cd.breaches(have, cd.load_pins()) == []
    assert have["raw-syscall"] == {}, "every raw site is in raw_allowlist.py"
    assert cd.stale_allowed(tree) == [], "an allowlist entry that no longer offends goes"
    assert cd.load_pins()["raw-syscall"] == {}, "the raw-syscall kind is at zero"
    assert cd.main(["--check"]) == 0

    # Wired into the gates: a half of tools-ratchets (so every smoke plan has
    # it), and train-precheck runs every half.
    import re

    make = (Path(__file__).resolve().parent.parent / "Makefile").read_text()
    halves = re.search(r"^TOOLS_RATCHETS_HALVES = (.*)$", make, re.M).group(1).split()
    assert "tools-ratchets-dup" in halves
    recipe = re.search(r"^tools-ratchets-dup:\n((?:\t.*\n)+)", make, re.M).group(1)
    assert "tools/check_duplicates.py --check" in recipe
    precheck = re.search(r"^train-precheck:\n((?:\t.*\n)+)", make, re.M).group(1)
    assert "$(TOOLS_RATCHETS_HALVES)" in precheck and "-k" in precheck.split()

