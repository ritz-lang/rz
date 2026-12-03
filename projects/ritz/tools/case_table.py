"""Run a matrix's rows inside one test (AGAST #5629).

A parametrized matrix collects one pytest case per row, and the tools/ suite's
budget (`tools_budget.toml`) caps the collected count.  Rows that differ only
in data and share one body need not be separate cases: run them in a loop.
The collection drops to one test, every row still runs, and a failure names
each row that failed with the message it raised.

    def test_counting_rule():
        def check(text, want):
            assert keys(text) == sorted(want)

        assert_rows(check, [(name, (text, want)) for name, (text, want) in CASES.items()])

A row that fails does not stop the rest: the helper collects every
AssertionError and raises one at the end, so the run reports all failing rows
the way a parametrized matrix would.
"""

from __future__ import annotations


def assert_rows(body, rows):
    """Call ``body(*args)`` for every ``(name, args)`` row in *rows*.

    *name* is the row's old parametrize id.  Every ``AssertionError`` is
    collected rather than ending the test, so one run names all failing rows.
    """
    failures = []
    for name, args in rows:
        try:
            body(*args)
        except AssertionError as exc:
            failures.append(f"{name}: {exc}")
    if failures:
        raise AssertionError(
            f"{len(failures)} row(s) failed:\n" + "\n".join(failures))
