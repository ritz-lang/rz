"""No Python harness tool reads a name nothing binds (ruff F821).

Train 6 went red eight minutes into a Prism boot: prism_session.py still
called decode_login, login_clean and login_denied after another car on the
train had removed them, so each boot died on a NameError and the step timed
out.  This ratchet runs in `make tools-ratchets` (every room's smoke and the
train precheck) and finds such a name in under a second, before any boot.
"""

from __future__ import annotations

import pathlib
import textwrap

import pytest

import undefined_names
from case_table import assert_rows

pytestmark = pytest.mark.unit

REPO = pathlib.Path(__file__).resolve().parents[3]


def _undefined(source: str) -> list[tuple[int, int, str]]:
    found = undefined_names.check_source(textwrap.dedent(source), "fixture.py")
    return [(u.line, u.column, u.name) for u in found]


# Each case's verdict matches `ruff check --select F821` on the same source.
_CASES = {
    "a call to a removed function": (
        """\
        def login_frame():
            return 1

        def logout():
            frame = login_frame()
            return decode_login(frame)

        logout(LOGIN_TIMEOUT)
        """,
        [(6, 12, "decode_login"), (8, 8, "LOGIN_TIMEOUT")]),
    "every way a module binds a name": (
        """\
        import os
        from sys import argv as args
        try:
            import yaml
        except ImportError:
            yaml = None
        COUNT = 0

        def bump():
            global COUNT, LATE
            COUNT += 1
            LATE = len(args)

        class Box:
            size = 2
            area = size * size

        def use():
            squares = [n * n for n in range(COUNT)]
            def inner():
                return squares, yaml, os, LATE, Box, __file__
            return inner
        """,
        []),
    "class attributes are not in a method's scope": (
        """\
        class Box:
            size = 2
            def area(self):
                return size * size
        """,
        [(4, 16, "size"), (4, 23, "size")]),
    "a star import is skipped": (
        """\
        from os.path import *
        print(join("a", undefined_here))
        """,
        []),
}


def test_check_source():
    def check(source, want):
        assert _undefined(source) == want

    assert_rows(check, list(_CASES.items()))


def test_cli_exit_code(tmp_path, capsys):
    bad = tmp_path / "bad.py"
    bad.write_text("def f():\n    return gone()\n", encoding="utf-8")
    good = tmp_path / "good.py"
    good.write_text("def f():\n    return len([])\n", encoding="utf-8")
    assert undefined_names.main([str(good)]) == 0
    assert undefined_names.main([str(good), str(bad)]) == 1
    assert capsys.readouterr().out == f"{bad}:2:12: undefined name 'gone'\n"


@pytest.mark.integration
def test_no_harness_tool_reads_an_undefined_name():
    tools = undefined_names.tracked_tools(REPO)
    projects = {path.split("/")[1] for path in tools}
    assert {"indium", "harland", "ritz", "prism"} <= projects, projects
    found = [str(u) for path in tools
             for u in undefined_names.check_file(REPO / path, path)]
    assert found == [], "\n".join(found)
