#!/usr/bin/env python3
"""Boot suites on the host: boot, split the serial log into one result per
test, reboot past a test that killed the guest, rerun each failure alone.

A `mode=test suite=A,B` boot runs each suite in turn
(projects/indium/src/boot_suite.ritz), and init frames every test on lines
of their own:

    SUITE <suite> BOOT secs=<kernel entry to the suite's first test>
    TEST <name> START
    ... the test's own output: its log excerpt ...
    TEST <name> PASS|FAIL|TIMEOUT secs=<n>
    SUITE <suite> ERROR <why the manifest was refused>
    SUITE <suite> DONE

tools/boot_suite.sh builds the boot volume and hands QEMU's command line to

    boot_suite.py run --suites A,B --cmdline FILE [--expect-fail S/T ...]
                      [--expect-crash S/T ...] [--out DIR] -- QEMU ARGS...

which runs the suites like this:

1. Order. Tests run in the order the `suite=` list and each manifest give,
   the same order every boot; nothing is shuffled or sorted.
2. Reset between tests (init, projects/indium/src/init_suite.ritz): each
   test starts with an empty /tmp, cwd /, and no process of the test before
   it left running (a test still running at its timeout is killed and
   reaped). Nothing else is reset: a held port, a full disk or a hung
   service outlives its test. Step 4 is how that is caught.
3. Reboot and resume. The serial log is watched (watch_serial). When the
   guest dies mid-test (a kernel panic, a triple fault, the serial going
   silent for --idle-secs), QEMU is killed, the test that was running is
   recorded as CRASH with its log, and the guest boots again with init's
   `skip=<n>`: the first n tests of the boot, counted across the suites in
   order, are not run, so the suite resumes at the next test. Each boot
   starts from the pristine volume (--fresh). A boot that dies outside any
   test is a CRASH row of its own, `boot.<n>`.
4. Isolation. After the suites, each test that did not do what it should
   (FAIL, TIMEOUT, CRASH) runs again alone in a fresh boot (`only=<test>`).
   Both results are reported, and the step still fails: a test that passes
   alone but not in the suite is ISOLATION, a bug in the test or in the
   reset, never a flake to retry away.

An --expect-fail test must FAIL and an --expect-crash test must CRASH: the
smoke suite's deliberate failure and the crash suite's deliberate panic pin
the splitter. `boot_suite.py split LOG --suites A,B` splits one log that is
already on disk, without booting.

The results land in DIR/suite-results.tsv, the rows ci_local.py reports as a
step each, with each test's excerpt beside them (SUITE.TEST.log, and
SUITE.TEST.alone.log for its rerun). Exit 1 when any test, suite or boot did
not do what it should.

Before the boots, it plans the step's share of the suites:

    boot_suite.py plan --suites A,B --shard K/N --out DIR
                       [--expect-fail S/T ...] [--expect-crash S/T ...]

deals the suites' tests across N shards by their seconds in
projects/ritz/tools/boot_costs.toml's `[tests]` (longest first onto the least
loaded shard; a test the table lacks counts as its longest), writes every
manifest into DIR with only shard K's tests left in the suites it plans,
and prints three lines: the suites shard K boots (empty when it has no
test), then the --expect-fail and the --expect-crash tests among them. A
suite with no manifest (init's built-in tier1) or no test is dealt whole.
1/1 is the whole of every suite. A shard is a `run` of its own: since its
boot volume carries only its cut manifests, `skip=` and `only=` count and
name the shard's tests alone, so resume and rerun stay inside the shard.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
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

# What the kernel prints when it stops: the guest is dead from here on.
_DEATH_MARKS = ("KERNEL PANIC", "!!! EXCEPTION !!!")

# The verdicts a test that did not do what it should can have, each of which
# earns it a rerun alone.
_RERUN = ("FAIL", "TIMEOUT", "CRASH")

# How a boot ended (BootLog.end). Only POWER_OFF is the guest's own doing.
POWER_OFF = "off"
PANIC = "panic"
SILENT = "silent"
TIMED_OUT = "timeout"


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

    def tests(self) -> list[TestRun]:
        return [t for s in self.suites for t in s.tests]


@dataclass
class Result:
    """One row of the verdict: `suite/test`, `suite` for the suite itself,
    or `boot.<n>` for a boot that died outside any test."""
    key: str
    verdict: str
    secs: float | None
    ok: bool


@dataclass
class BootLog:
    """One boot's serial log and how the boot ended: POWER_OFF, PANIC,
    SILENT or TIMED_OUT."""
    text: str
    end: str


@dataclass
class Run:
    """What run_suites found: the boots' tests merged in order, one Result a
    row, and each rerun's test by key."""
    boot: Boot
    results: list[Result]
    alone: dict[str, TestRun]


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


def merge(boots: list[Boot]) -> Boot:
    """The tests of `boots`, a first boot and the boots that resumed it, as
    one boot: each suite's tests in the order they ran, done when any boot
    finished it. A test the guest died in is CRASH."""
    by_name: dict[str, SuiteRun] = {}
    for boot in boots:
        for s in boot.suites:
            into = by_name.setdefault(s.name, SuiteRun(s.name, s.boot_secs))
            into.tests.extend(s.tests)
            into.error = into.error or s.error
            into.done = into.done or s.done
    merged = Boot(list(by_name.values()))
    for t in merged.tests():
        if t.verdict == "INCOMPLETE":
            t.verdict = "CRASH"
    return merged


def judge(boot: Boot, wanted: list[str], expect: Mapping[str, str]) -> list[Result]:
    """One Result per test of each suite in `wanted`, in boot order, then
    one per suite that did not run, load or finish. A test passes when its
    verdict is the one `expect` names for its key, PASS when it names none."""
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
            results.append(Result(key, t.verdict, t.secs, t.verdict == expect.get(key, "PASS")))
        for key in sorted(k for k in expect if k.startswith(f"{name}/") and k not in seen):
            results.append(Result(key, "NOT RUN", None, False))
        if suite.error is not None:
            results.append(Result(name, "ERROR", None, False))
        elif not suite.done:
            results.append(Result(name, "NOT DONE", None, False))
    return results


def init_words(suites: list[str], skip: int = 0, only: str | None = None) -> str:
    """init's words for a boot that runs `suites`, past the first `skip`
    tests, or only the tests named `only`."""
    words = f"mode=test suite={','.join(suites)}"
    if skip:
        words += f" skip={skip}"
    if only is not None:
        words += f" only={only}"
    return words


def _all_done(boot: Boot, wanted: list[str]) -> bool:
    done = {s.name for s in boot.suites if s.done}
    return all(name in done for name in wanted)


def run_suites(boot: Callable[[str], BootLog], wanted: list[str],
               expect: Mapping[str, str], max_boots: int = 100) -> Run:
    """Run the suites `wanted` through `boot`, which boots the guest with
    init's words and returns its serial log: resume past each test the guest
    died in, then rerun alone each test that did not do what it should
    (the module's header, steps 3 and 4)."""
    boots: list[Boot] = []
    died: list[tuple[int, str]] = []
    skip = 0
    while len(boots) < max_boots:
        log = boot(init_words(wanted, skip))
        one = split(log.text)
        boots.append(one)
        ran = one.tests()
        if log.end != POWER_OFF and all(t.verdict != "INCOMPLETE" for t in ran):
            died.append((len(boots), log.end))
        if _all_done(one, wanted) or not ran:
            break
        skip += len(ran)

    merged = merge(boots)
    results = judge(merged, wanted, expect)
    alone: dict[str, TestRun] = {}
    for i, r in enumerate(results):
        if r.ok or r.verdict not in _RERUN:
            continue
        suite, test = r.key.split("/", 1)
        rerun = merge([split(boot(init_words([suite], only=test)).text)])
        found = [t for t in rerun.tests() if t.name == test]
        alone[r.key] = found[0] if found else TestRun(test, "NOT RUN")
        verdict = alone[r.key].verdict
        if verdict == expect.get(r.key, "PASS"):
            results[i].verdict = f"ISOLATION: {r.verdict} in the suite, {verdict} alone"
        else:
            results[i].verdict = f"{r.verdict}, alone {verdict}"
    results += [Result(f"boot.{n}", f"CRASH ({end})", None, False) for n, end in died]
    return Run(merged, results, alone)


def watch_serial(argv: list[str], log: Path, idle_secs: float, timeout_secs: float,
                 panic_grace_secs: float = 3.0, poll_secs: float = 0.1) -> BootLog:
    """Run QEMU, `argv` with its serial port sent to the file `log`, until
    the guest powers off, and return the log. A guest that prints a kernel
    panic is killed once its dump has been quiet for `panic_grace_secs`; one
    silent for `idle_secs`, or still running at `timeout_secs`, is killed
    too."""
    log.write_bytes(b"")
    proc = subprocess.Popen([*argv, "-serial", f"file:{log}"],
                            stdin=subprocess.DEVNULL)
    start = last_growth = time.monotonic()
    size = 0
    end = POWER_OFF
    dead_since: float | None = None
    try:
        while proc.poll() is None:
            time.sleep(poll_secs)
            now = time.monotonic()
            grown = log.stat().st_size
            if grown != size:
                size, last_growth = grown, now
            if dead_since is None and any(
                    mark in log.read_text(errors="replace") for mark in _DEATH_MARKS):
                dead_since = now
            if dead_since is not None and now - last_growth >= panic_grace_secs:
                end = PANIC
            elif now - last_growth >= idle_secs:
                end = SILENT
            elif now - start >= timeout_secs:
                end = TIMED_OUT
            else:
                continue
            break
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    return BootLog(log.read_text(errors="replace"), end)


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


def _excerpt(path: Path, t: TestRun) -> None:
    path.write_text("".join(f"{line}\n" for line in t.log))


def report(boot: Boot, results: list[Result], out: Path | None,
           alone: Mapping[str, TestRun]) -> int:
    """Print the results and the boot's overhead, write them and each test's
    excerpt under `out`, and return the exit status: 1 when any row is bad."""
    for suite in boot.suites:
        if suite.error is not None:
            print(f"SUITE {suite.name} ERROR {suite.error}")
    for r in results:
        mark = "ok " if r.ok else "BAD"
        print(f"  {mark} {r.key:<32} {r.verdict:<10} secs={_fmt_secs(r.secs)}")
    print(f"BOOT OVERHEAD secs={_fmt_secs(boot.overhead_secs)}")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        write_results(out / RESULTS_NAME, results)
        for suite in boot.suites:
            for t in suite.tests:
                _excerpt(out / f"{suite.name}.{t.name}.log", t)
        for key, t in alone.items():
            _excerpt(out / f"{key.replace('/', '.')}.alone.log", t)
    bad = [r.key for r in results if not r.ok]
    if bad:
        print(f"FAIL: {len(bad)} of {len(results)}: {', '.join(bad)}")
        return 1
    print(f"PASS: {len(results)} test(s)")
    return 0


def _expectations(args: argparse.Namespace) -> dict[str, str]:
    expect = {key: "FAIL" for key in args.expect_fail}
    expect.update({key: "CRASH" for key in getattr(args, "expect_crash", [])})
    return expect


def _qemu_booter(args: argparse.Namespace) -> Callable[[str], BootLog]:
    """A boot for run_suites: write the boot volume's command line, reset
    the --fresh files, and watch QEMU's serial log, each boot's its own
    file under --logs."""
    qemu = args.qemu[1:] if args.qemu[:1] == ["--"] else args.qemu
    count = 0

    def boot(words: str) -> BootLog:
        nonlocal count
        count += 1
        args.cmdline.write_text(" ".join(w for w in (args.kernel_words, "--", words) if w) + "\n")
        for src, dst in args.fresh:
            shutil.copyfile(src, dst)
        name = "boot-suite.log" if count == 1 else f"boot-suite.{count}.log"
        print(f"--- boot {count}: {words}", flush=True)
        log = watch_serial(qemu, args.logs / name, args.idle_secs, args.boot_timeout)
        print(f"--- boot {count} ended: {log.end}", flush=True)
        return log

    return boot


def in_shard(shard: Shard, key: str) -> bool:
    """Whether test `key`, `suite/test`, runs in `shard`: dealt to it, or
    in a suite it runs whole."""
    suite = key.partition("/")[0]
    return key in shard.keys() or (suite in shard.tests and shard.tests[suite] is None)


def _plan(ap: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """`plan`: write shard K's manifests and print its suites and the
    expected failures and crashes among its tests."""
    try:
        k, n = parse_shard(args.shard)
    except ValueError as e:
        ap.error(str(e))
    manifests = {m.stem: m.read_text() for m in args.manifests.glob("*.suite")}
    shard = plan_shard(args.suites.split(","), manifests, k, n,
                       boot_costs.load_tests(args.costs))
    write_plan(args.out, shard, args.manifests)
    print(",".join(shard.suites))
    print(" ".join(t for t in args.expect_fail if in_shard(shard, t)))
    print(" ".join(t for t in args.expect_crash if in_shard(shard, t)))
    count = sum(len(ts) if ts is not None else 1 for ts in shard.tests.values())
    print(f"shard {k}/{n}: {count} test(s), ~{shard.secs:.3f}s by boot_costs.toml",
          file=sys.stderr)
    return 0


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
    pp.add_argument("--expect-crash", action="append", default=[], metavar="SUITE/TEST")
    pp.add_argument("--out", type=Path, required=True, help="write the manifests here")
    pp.add_argument("--manifests", type=Path, default=SUITES_DIR, help=argparse.SUPPRESS)
    pp.add_argument("--costs", type=Path, default=boot_costs.COSTS, help=argparse.SUPPRESS)

    rp = sub.add_parser("run", help="boot QEMU, resume past crashes, rerun failures alone")
    rp.add_argument("--suites", required=True, help="the suites to run, A,B")
    rp.add_argument("--cmdline", type=Path, required=True,
                    help="the boot volume's command line file, rewritten each boot")
    rp.add_argument("--kernel-words", default="", help="the kernel's words, before `--`")
    rp.add_argument("--expect-fail", action="append", default=[], metavar="SUITE/TEST")
    rp.add_argument("--expect-crash", action="append", default=[], metavar="SUITE/TEST")
    rp.add_argument("--fresh", nargs=2, action="append", default=[], type=Path,
                    metavar=("PRISTINE", "WORKING"), help="copy PRISTINE over WORKING each boot")
    rp.add_argument("--logs", type=Path, required=True, help="each boot's serial log goes here")
    rp.add_argument("--idle-secs", type=float, default=60.0,
                    help="a serial log quiet this long is a dead guest")
    rp.add_argument("--boot-timeout", type=float, default=300.0)
    rp.add_argument("--out", type=Path, help="write the excerpts and suite-results.tsv here")
    rp.add_argument("qemu", nargs=argparse.REMAINDER, help="-- QEMU's argv, without -serial")
    args = ap.parse_args(argv)

    if args.cmd == "plan":
        return _plan(ap, args)

    wanted = args.suites.split(",")
    if args.cmd == "split":
        boot = split(args.log.read_text(errors="replace"))
        return report(boot, judge(boot, wanted, _expectations(args)), args.out, {})
    run = run_suites(_qemu_booter(args), wanted, _expectations(args))
    return report(run.boot, run.results, args.out, run.alone)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
