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

Before the boot, it plans the boot's share of the suites:

    boot_suite.py plan --suites A,B --shard K/N --out DIR [--expect-fail SUITE/TEST ...]

deals the suites' tests across N boots by their seconds in
projects/ritz/tools/boot_costs.toml's `[tests]` (longest first onto the least
loaded boot; a test the table lacks counts as its longest), writes every
manifest into DIR with only shard K's tests left in the suites it plans,
and prints two lines: the suites shard K boots (empty when it has no test)
and the --expect-fail tests among them. A suite with no manifest (init's
built-in tier1) or no test is dealt whole. 1/1 is the whole of every suite.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

RESULTS_NAME = "suite-results.tsv"
# indium's manifests, the ones mkinitramfs.py ships at /etc/suites.
SUITES_DIR = Path(__file__).resolve().parents[2] / "indium" / "suites"

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ritz" / "tools"))
import boot_costs  # noqa: E402  the per-test seconds and the LPT deal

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


def manifest_test_names(text: str) -> list[str]:
    """The test names manifest `text` lists, in order: the first word of
    each line that has one before its `#`."""
    names = []
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if words:
            names.append(words[0])
    return names


def keep_tests(text: str, keep: set[str]) -> str:
    """Manifest `text` with only the tests `keep` names; comments and blank
    lines stay."""
    out = []
    for line in text.splitlines(keepends=True):
        words = line.split("#", 1)[0].split()
        if not words or words[0] in keep:
            out.append(line)
    return "".join(out)


def manifest_keys(suites_dir: Path = SUITES_DIR) -> list[str]:
    """Every `suite/test` the manifests in `suites_dir` list."""
    return [f"{m.stem}/{t}" for m in sorted(suites_dir.glob("*.suite"))
            for t in manifest_test_names(m.read_text())]


def parse_shard(text: str) -> tuple[int, int]:
    """`K/N` as (K, N), 1 <= K <= N; ValueError otherwise."""
    k, sep, n = text.partition("/")
    if not sep or not k.isdigit() or not n.isdigit() or not 1 <= int(k) <= int(n):
        raise ValueError(f"not a shard K/N with 1 <= K <= N: {text!r}")
    return int(k), int(n)


@dataclass
class Shard:
    """One boot's share of the suites: the suites it boots, in the order
    asked, and the tests of each it runs (None: the whole suite)."""
    suites: list[str]
    tests: dict[str, list[str] | None]
    secs: float

    def keys(self) -> set[str]:
        return {f"{s}/{t}" for s, ts in self.tests.items() for t in ts or []}


def plan_shard(suites: list[str], manifests: dict[str, str],
               k: int, n: int, costs: dict[str, float]) -> Shard:
    """Shard `k` of `n` of `suites`: each test of a suite `manifests` has
    (name -> text) is dealt on its own, keyed `suite/test`, and any other
    suite whole, keyed by its name (boot_costs.partition)."""
    units: list[tuple[str, str | None]] = []
    for suite in dict.fromkeys(suites):
        names = manifest_test_names(manifests[suite]) if suite in manifests else []
        units.extend([(suite, t) for t in names] or [(suite, None)])

    def key(u: tuple[str, str | None]) -> str:
        return u[0] if u[1] is None else f"{u[0]}/{u[1]}"

    mine = boot_costs.partition(units, n, costs, key)[k - 1]
    tests: dict[str, list[str] | None] = {}
    for suite, test in mine:
        if test is None:
            tests[suite] = None
        else:
            tests.setdefault(suite, []).append(test)
    return Shard([s for s in dict.fromkeys(suites) if s in tests], tests,
                 sum(boot_costs.cost_of(key(u), costs) for u in mine))


def write_plan(out: Path, shard: Shard, suites_dir: Path) -> None:
    """Every manifest in `suites_dir` into `out`, each suite `shard` runs
    part of cut to its tests."""
    out.mkdir(parents=True, exist_ok=True)
    for m in sorted(suites_dir.glob("*.suite")):
        tests = shard.tests.get(m.stem)
        text = m.read_text()
        (out / m.name).write_text(text if tests is None else keep_tests(text, set(tests)))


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
    pp = sub.add_parser("plan", help="one boot's share of the suites' tests")
    pp.add_argument("--suites", required=True, help="the suites to deal, A,B")
    pp.add_argument("--shard", default="1/1", metavar="K/N")
    pp.add_argument("--expect-fail", action="append", default=[], metavar="SUITE/TEST")
    pp.add_argument("--out", type=Path, required=True, help="write the manifests here")
    pp.add_argument("--manifests", type=Path, default=SUITES_DIR, help=argparse.SUPPRESS)
    pp.add_argument("--costs", type=Path, default=boot_costs.COSTS, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.cmd == "plan":
        try:
            k, n = parse_shard(args.shard)
        except ValueError as e:
            ap.error(str(e))
        manifests = {m.stem: m.read_text() for m in args.manifests.glob("*.suite")}
        shard = plan_shard(args.suites.split(","), manifests, k, n,
                           boot_costs.load_tests(args.costs))
        write_plan(args.out, shard, args.manifests)
        mine = shard.keys()
        expect = [t for t in args.expect_fail
                  if t in mine or (t.partition("/")[0] in shard.tests
                                   and shard.tests[t.partition("/")[0]] is None)]
        print(",".join(shard.suites))
        print(" ".join(expect))
        count = sum(len(ts) if ts is not None else 1 for ts in shard.tests.values())
        print(f"shard {k}/{n}: {count} test(s), ~{shard.secs:.3f}s by boot_costs.toml",
              file=sys.stderr)
        return 0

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
