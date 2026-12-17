#!/usr/bin/env python3
"""Split a boot-suite boot's serial log into one result per test.

A `mode=test suite=A,B` boot runs each suite in turn
(projects/indium/src/boot_suite.ritz), and init frames every test on lines
of their own:

    SUITE <suite> BOOT secs=<kernel entry to the suite's first test>
    TEST <name> START
    ... the test's own output: its log excerpt ...
    TEST <name> PASS|FAIL|TIMEOUT secs=<n>
    SUITE <suite> ERROR <why the manifest was refused>
    SUITE <suite> DONE

tools/boot_suite.sh boots once and hands the log here:

    boot_suite.py split LOG --suites A,B [--expect-fail SUITE/TEST ...] [--out DIR]

prints one line per test and the boot's overhead, writes DIR/<suite>.<test>.log
(each test's excerpt) and DIR/suite-results.tsv, the rows ci_local.py reports
as a step each, and exits 1 when any test or suite did not do what it should.
An --expect-fail test must FAIL: the smoke suite's deliberate failure pins
the splitter.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

RESULTS_NAME = "suite-results.tsv"

_SUITE_BOOT = re.compile(r"^SUITE (\S+) BOOT secs=(\S+)$")
_SUITE_ERROR = re.compile(r"^SUITE (\S+) ERROR (.*)$")
_SUITE_DONE = re.compile(r"^SUITE (\S+) DONE$")
_TEST_START = re.compile(r"^TEST (\S+) START$")
_TEST_END = re.compile(r"^TEST (\S+) (PASS|FAIL|TIMEOUT) secs=(\S+)$")


@dataclass
class TestRun:
    """One test as the log shows it: INCOMPLETE until its verdict line."""
    name: str
    verdict: str = "INCOMPLETE"
    secs: float | None = None
    log: list[str] = field(default_factory=list)


@dataclass
class SuiteRun:
    name: str
    boot_secs: float | None
    tests: list[TestRun] = field(default_factory=list)
    error: str | None = None
    done: bool = False


@dataclass
class Boot:
    suites: list[SuiteRun]

    @property
    def overhead_secs(self) -> float | None:
        """Kernel entry to the boot's first test: the first suite's BOOT."""
        return self.suites[0].boot_secs if self.suites else None


@dataclass
class Result:
    """One row of the verdict: `suite/test`, or `suite` for the suite itself."""
    key: str
    verdict: str
    secs: float | None
    ok: bool


def _secs(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def split(text: str) -> Boot:
    """The suites and tests `text`, a serial log, shows, in order. A line
    belongs to the test it falls inside; lines outside every test are
    dropped."""
    suites: list[SuiteRun] = []
    running: TestRun | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if m := _SUITE_BOOT.match(line):
            suites.append(SuiteRun(m.group(1), _secs(m.group(2))))
            running = None
        elif suites and (m := _TEST_START.match(line)):
            running = TestRun(m.group(1))
            suites[-1].tests.append(running)
        elif running is not None and (m := _TEST_END.match(line)) and m.group(1) == running.name:
            running.verdict = m.group(2)
            running.secs = _secs(m.group(3))
            running = None
        elif suites and (m := _SUITE_ERROR.match(line)) and m.group(1) == suites[-1].name:
            suites[-1].error = m.group(2)
        elif suites and (m := _SUITE_DONE.match(line)) and m.group(1) == suites[-1].name:
            suites[-1].done = True
            running = None
        elif running is not None:
            running.log.append(line)
    return Boot(suites)


def judge(boot: Boot, wanted: list[str], expect_fail: set[str]) -> list[Result]:
    """One Result per test of each suite in `wanted`, in boot order, then
    one per suite that did not run, load or finish. A test passes when it
    PASSes, or FAILs when `expect_fail` names it."""
    results: list[Result] = []
    by_name = {s.name: s for s in boot.suites}
    for name in wanted:
        suite = by_name.get(name)
        if suite is None:
            results.append(Result(name, "NOT RUN", None, False))
            continue
        seen = set()
        for t in suite.tests:
            key = f"{name}/{t.name}"
            seen.add(key)
            want = "FAIL" if key in expect_fail else "PASS"
            results.append(Result(key, t.verdict, t.secs, t.verdict == want))
        for key in sorted(k for k in expect_fail if k.startswith(f"{name}/") and k not in seen):
            results.append(Result(key, "NOT RUN", None, False))
        if suite.error is not None:
            results.append(Result(name, "ERROR", None, False))
        elif not suite.done:
            results.append(Result(name, "NOT DONE", None, False))
    return results


def _fmt_secs(secs: float | None) -> str:
    return "-" if secs is None else f"{secs:.3f}"


def write_results(path: Path, results: list[Result]) -> None:
    path.write_text("".join(
        f"{r.key}\t{r.verdict}\t{_fmt_secs(r.secs)}\t{'ok' if r.ok else 'bad'}\n"
        for r in results))


def read_results(path: Path) -> list[Result]:
    """The rows write_results wrote; ci_local reports each as a step."""
    rows = []
    for line in path.read_text().splitlines():
        key, verdict, secs, ok = line.split("\t")
        rows.append(Result(key, verdict, None if secs == "-" else float(secs), ok == "ok"))
    return rows


def _write_excerpts(out: Path, boot: Boot) -> None:
    for suite in boot.suites:
        for t in suite.tests:
            text = "".join(f"{line}\n" for line in t.log)
            (out / f"{suite.name}.{t.name}.log").write_text(text)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="boot_suite.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("split", help="split a serial log into per-test results")
    sp.add_argument("log", type=Path)
    sp.add_argument("--suites", required=True, help="the suites the boot was asked to run, A,B")
    sp.add_argument("--expect-fail", action="append", default=[], metavar="SUITE/TEST")
    sp.add_argument("--out", type=Path, help="write the excerpts and suite-results.tsv here")
    args = ap.parse_args(argv)

    boot = split(args.log.read_text(errors="replace"))
    results = judge(boot, args.suites.split(","), set(args.expect_fail))
    for suite in boot.suites:
        if suite.error is not None:
            print(f"SUITE {suite.name} ERROR {suite.error}")
    for r in results:
        mark = "ok " if r.ok else "BAD"
        print(f"  {mark} {r.key:<32} {r.verdict:<10} secs={_fmt_secs(r.secs)}")
    print(f"BOOT OVERHEAD secs={_fmt_secs(boot.overhead_secs)}")
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        write_results(args.out / RESULTS_NAME, results)
        _write_excerpts(args.out, boot)
    bad = [r.key for r in results if not r.ok]
    if bad:
        print(f"FAIL: {len(bad)} of {len(results)}: {', '.join(bad)}")
        return 1
    print(f"PASS: {len(results)} test(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
