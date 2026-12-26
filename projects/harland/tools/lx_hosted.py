"""Compare the same hosted Ritz test binaries on Linux and under lx.

Linux's own run is the reference: a case under lx must end as it did there.
lx_hosted_expected.tsv holds the cases that must not, a row each: binary,
case, the status lx gives it, and why. `main` runs every binary by hand;
`stage_gate` puts GATE's in the image of boot suite lx (lx_fixtures.py), and
`gate_problems` reads that boot's log (suite_checks.py).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib

import lx_gate
import lx_posix

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[2]
RITZ = REPO / "projects/ritz"
PACKAGES = {"ritzlib-tests": RITZ / "ritzlib/tests", "coreutils": REPO / "projects/coreutils"}
EXPECTED = TOOLS / "lx_hosted_expected.tsv"

# What suite lx runs of the hosted tests: a file or more for each part of
# Linux they lean on, no case slow and none that needs GNU's tools. Its
# programs (cat, env, sh, sleep) are busybox's.
GATE = (
    "ritzlib-tests/test_command", "ritzlib-tests/test_process_env",
    "ritzlib-tests/test_process_exec", "ritzlib-tests/test_process_pipes",
    "ritzlib-tests/test_process_signals",
    "ritzlib-tests/test_fd", "ritzlib-tests/test_fs", "ritzlib-tests/test_fs_atomic",
    "ritzlib-tests/test_fs_stat", "ritzlib-tests/test_fs_walk", "ritzlib-tests/test_range_lock",
    "ritzlib-tests/test_file_mapping", "ritzlib-tests/test_memory", "ritzlib-tests/test_shm",
    "ritzlib-tests/test_futex", "ritzlib-tests/test_uring", "ritzlib-tests/test_async_server",
    "ritzlib-tests/test_unix", "ritzlib-tests/test_net_v6", "ritzlib-tests/test_happy_eyeballs",
    "ritzlib-tests/test_term", "ritzlib-tests/test_tty", "ritzlib-tests/test_datetime",
    "coreutils/test_cp", "coreutils/test_mv", "coreutils/test_rm",
)
GATE_APPLETS = ("cat", "echo", "env", "false", "head", "kill", "ln", "mkdir", "sh", "sleep",
                "true", "wc")
# A line no test prints before the reports it follows and precedes.
REFERENCE = "linux"


def report(data):
    tests = {case["name"]: case["status"] for case in data["tests"]}
    if not tests or len(tests) != len(data["tests"]) or len(tests) != data["summary"]["total"]:
        raise ValueError("incomplete or duplicate test list")
    return tests


def transcript(log, name):
    start = f"begin {name}\n"
    endings = re.findall(rf"^end {re.escape(name)} (\d+)$", log, re.M)
    if log.count(start) != 1 or endings not in (["0"], ["1"]):
        raise ValueError(f"{name} did not exit cleanly")
    end = f"end {name} {endings[0]}"
    block, found, _ = log.split(start)[1].partition(end)
    if not found:
        raise ValueError(f"{name} ended before it started")
    first = re.search(r"^\{", block, re.M)
    if not first:
        raise ValueError(f"missing report for {name}")
    tests = report(json.loads(block[first.start():]))
    if end.endswith(" 1") and all(status in ("pass", "skip") for status in tests.values()):
        raise ValueError(f"{name} returned failure without a failing test")
    return tests


def discover():
    """Every hosted test file, keyed as the binary it builds: package/stem."""
    sys.path[:0] = [str(RITZ / "ritz0"), str(RITZ), str(REPO)]
    from manifest import discover_test_files
    return {f"{name}/{test.stem}": test
            for name, pkg in PACKAGES.items()
            for test in discover_test_files(pkg, tomllib.loads((pkg / "ritz.toml").read_text()))}


def build(dest, tests):
    """Build each of `tests` (as `discover` gives them) at dest/<its key>
    with ritz1, as `./rz test` does, and leave Linux's report beside it."""
    rz = runpy.run_path(str(REPO / "rz0"))
    import test_runner
    for name, test in tests.items():
        pkg = name.split("/")[0]
        os.environ["RITZ_PATH"] = rz["child_env"](pkg)["RITZ_PATH"]
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as work:
            exe, error = test_runner.build_test_binary(str(test), work, "ritz1")
            if error:
                raise RuntimeError(f"{test}: {error}")
            shutil.copy2(exe, target)
        # The stat comparisons read a symlink more than once. Use
        # the build filesystem, since tmpfs may update atime on every read.
        scratch_root = PACKAGES["coreutils"] / "build"
        scratch_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch_root) as scratch:
            result = subprocess.run([target, *test_runner.runner_args()], cwd=PACKAGES[pkg],
                                    env=dict(os.environ, TMPDIR=scratch), check=True,
                                    stdout=subprocess.PIPE, timeout=test_runner.run_timeout())
        target.with_suffix(".json").write_bytes(result.stdout)


def differences(text):
    """lx_hosted_expected.tsv's rows: {(binary, case): lx's status}."""
    rows = {}
    for line in text.splitlines():
        binary, case, status, reason = line.split("\t")
        if status not in ("fail", "skip") or not reason or (binary, case) in rows:
            raise ValueError(f"bad row: {line}")
        rows[binary, case] = status
    return rows


def expected_report(name, linux, rows):
    """What each case of binary `name` must give under lx: Linux's status,
    or the one its row in `rows` names. Linux passes or skips every case."""
    for case, status in linux.items():
        if status not in ("pass", "skip"):
            raise ValueError(f"Linux: {name} {case}: {status}")
    ours = {case: status for (binary, case), status in rows.items() if binary == name}
    gone = sorted(ours.keys() - linux.keys())
    if gone:
        raise ValueError(f"{EXPECTED.name} names cases {name} has not: {gone}")
    return linux | ours


LTP = ("getpid", "pipe", "read", "write", "fork", "open", "close", "lseek")


def install(source, tree, path):
    target = tree / path.lstrip("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def dynamic(source, tree, path):
    install(source, tree, path)
    deps = subprocess.check_output(["ldd", source], text=True)
    for line in deps.splitlines():
        lib = line.split("=>")[-1].strip().split()[0]
        if lib.startswith("/"):
            install(lib, tree, lib)


def link(tree, path, to):
    target = tree / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    target.symlink_to(to)


def helpers(tree, *packages):
    """The programs the tests run, none the host's own, which may use
    instructions the guest's CPU has not: Alpine's `packages`, GNU coreutils
    of the oracle's release, and busybox's sh and kill. Each is at /bin and
    at /usr/bin."""
    subprocess.run(["python3", TOOLS / "alpine_tree.py", "packages", tree, "busybox", "musl",
                    *packages], check=True)
    lx_posix.stage_gnu(tree)
    link(tree, "bin/sh", "busybox")
    link(tree, "bin/kill", "busybox")
    for one, other in (("bin", "usr/bin"), ("usr/bin", "bin")):
        for tool in sorted((tree / one).iterdir()):
            if not (tree / other / tool.name).is_symlink() and not (tree / other / tool.name).exists():
                link(tree, f"{other}/{tool.name}", f"/{one}/{tool.name}")


# The Alpine packages a test's own programs and data come from.
NEEDS = {"ritzlib-tests/test_diff": "git", "ritzlib-tests/test_tz": "tzdata",
         "ritzlib-tests/test_process_files": "python3"}


def commands_for(name):
    """The guest's shell lines that run binary `name` between its marks."""
    pkg, binary = name.split("/")
    # Under nested TCG the concurrent mkdir test forks 480 children.
    # Keep the binary's per-case watchdog inside the outer boot timeout.
    flags = "" if pkg == "ltp" else " --json --no-color -t 180000"
    return [f"cd /suite/{pkg} || exit 1", f"echo 'begin {name}'",
            f"./{binary}{flags}", f'echo "end {name} $?"']


def stage(tree, dest, batch):
    helpers(tree, *(NEEDS[name] for name in batch if name in NEEDS))
    (tree / "tmp").mkdir(exist_ok=True)
    suite = tree / "suite"
    suite.mkdir()
    commands = ["export PATH=/bin:/usr/bin"]
    for pkg in {name.split("/")[0] for name in batch}:
        if pkg == "coreutils":
            built = sorted((PACKAGES[pkg] / "build/debug").glob("*.linux"))
            if not built:
                raise SystemExit("no coreutils/build/debug/*.linux to stage: "
                                 "build coreutils for Linux first (--reuse does not)")
            for binary in built:
                install(binary, suite, f"{pkg}/{binary.name}")
            shutil.copytree(PACKAGES[pkg] / "test/fixtures", suite / pkg / "test/fixtures")
        if pkg == "ritzlib-tests":
            stage_ritzlib(tree, suite, batch)
    for name in batch:
        if name.startswith("ltp/"):
            dynamic(dest / name, tree, "suite/" + name)
        else:
            install(dest / name, suite, name)
        commands.extend(commands_for(name))
    commands.append("echo suite-complete")
    (suite / "run").write_text("\n".join(commands) + "\n")


def stage_ritzlib(tree, suite, batch):
    """The files ritzlib's tests of `batch` read."""
    pkg = PACKAGES["ritzlib-tests"]
    into = "ritzlib-tests"
    # From /suite/ritzlib-tests the pinned Unicode data is two
    # levels up, as it is from projects/ritz/ritzlib/tests.
    for test, data in (("test_grapheme", "GraphemeBreakTest.txt"),
                       ("test_unicode", "UnicodeData.txt"),
                       ("test_unicode_normalization", "NormalizationTest.txt")):
        if f"ritzlib-tests/{test}" in batch:
            install(RITZ / "ucd/16.0.0" / data, tree, f"ucd/16.0.0/{data}")
    if "ritzlib-tests/test_fs_iter" in batch:
        # The test looks for itself in "." and the library in "..".
        install(pkg / "test_fs_iter.ritz", suite, f"{into}/test_fs_iter.ritz")
        for module in pkg.parent.glob("*.ritz"):
            shutil.copy2(module, suite / module.name)
    if "ritzlib-tests/test_merge3" in batch:
        shutil.copytree(pkg / "merge3", suite / into / "merge3")
    if "ritzlib-tests/test_toml_corpus" in batch:
        lib = Path("projects/ritz/ritzlib")
        for path in (lib / "ritz.toml", lib / "tests/toml_corpus.json"):
            install(REPO / path, tree, str(path))
        shutil.copytree(pkg / "toml_fixtures", tree / lib / "tests/toml_fixtures")
    for folder in ("fixtures", "toml_fixtures"):
        shutil.copytree(pkg / folder, suite / into / folder)
    install(pkg / "toml_corpus.json", suite, f"{into}/toml_corpus.json")


def stage_gate(busybox, tree):
    """An island's root at `tree` that runs GATE: static Ritz binaries,
    `busybox` as the programs they run, and /suite/run, which prints each
    one's report from Linux before the guest's own."""
    tests = discover()
    build(tree / "suite", {name: tests[name] for name in GATE})
    install(busybox, tree, "bin/busybox")
    for applet in GATE_APPLETS:
        link(tree, f"bin/{applet}", "busybox")
        # An absolute link would name the host's file, not the island's.
        link(tree, f"usr/bin/{applet}", "../../bin/busybox")
    (tree / "tmp").mkdir()
    (tree / "etc").mkdir()
    commands = ["export PATH=/bin:/usr/bin"]
    for name in GATE:
        commands += [f"echo 'begin {REFERENCE}:{name}'", f"cat /suite/{name}.json",
                     f"echo 'end {REFERENCE}:{name} 0'", *commands_for(name)]
    commands.append("echo suite-complete")
    (tree / "suite/run").write_text("\n".join(commands) + "\n")


def compare(name, want, got):
    """Binary `name`'s cases as lx_gate names their results: {case: status},
    `pass` for one that ended as `want` has it."""
    statuses = {}
    for case in want.keys() & got.keys():
        result = got[case]
        if result == want[case]:
            result = "pass"
        elif result == "pass":
            result = "unexpectedpass"
        statuses[f"{name}::{case}"] = result
    return statuses


def gate_problems(log):
    """What is wrong with suite lx's run of GATE in `log`, a line each: a
    case that ended otherwise than on Linux and has no known-failures entry,
    or that has one and passed."""
    rows = differences(EXPECTED.read_text())
    problems = [] if log.splitlines().count("suite-complete") == 1 else ["the hosted tests did not finish"]
    statuses = {}
    for name in GATE:
        try:
            linux = transcript(log, f"{REFERENCE}:{name}")
            want = expected_report(name, linux, rows)
            got = transcript(log, name)
        except ValueError as error:
            problems.append(f"{name}: {error}")
            continue
        problems += [f"{name}: {case} ran on one side only" for case in sorted(want.keys() ^ got.keys())]
        statuses |= compare(name, want, got)
    verdict = lx_gate.classify("hosted", statuses, lx_gate.known_failures.known("boot", "ritz1"))
    hard = set(verdict.hard)
    problems += [f"{case}: {status}" for case, status in sorted(statuses.items())
                 if lx_gate.key("hosted", case) in hard]
    return problems + [f"known-failures/ excuses {entry}, which passed" for entry in verdict.xpass]


def ltp_passes(output):
    summary = re.findall(r"^Summary:\npassed +(\d+)\nfailed +0\nbroken +0\nskipped +0\nwarnings +0$", output, re.M)
    if len(summary) != 1 or int(summary[0]) == 0 or re.search(r"\b(TBROK|TFAIL|TWARN|TCONF):", output):
        raise ValueError("missing or unsuccessful LTP summary")
    return int(summary[0])


def judge(name, dest, log, rows):
    """How binary `name` went in `log`: ({case: status as lx_gate names it},
    what differs, whether every case reported)."""
    if name.startswith("ltp/"):
        if log.splitlines().count(f"end {name} 0") != 1:
            raise ValueError("LTP failure")
        start = f"begin {name}\n"
        if log.count(start) != 1:
            raise ValueError("missing or duplicate LTP start")
        block = log.split(start)[1].split(f"end {name} 0")[0]
        if ltp_passes(block) != ltp_passes((dest / (name + ".log")).read_text()):
            raise ValueError("LTP pass count differs from Linux")
        return {}, [], True
    want = expected_report(name, report(json.loads((dest / (name + ".json")).read_bytes())), rows)
    got = transcript(log, name)
    return compare(name, want, got), sorted(set(want.items()) ^ set(got.items())), got.keys() == want.keys()


def boot_batch(index, batch, dest, skip_build):
    """Boot `batch` as boot `index` of `dest`: whether it ended cleanly, and
    its serial log."""
    work = dest / f"boot-{index}"
    work.mkdir(exist_ok=True)
    (work / "cases").write_text("\n".join(batch) + "\n")
    serial = work / "lx_l9_boot.log"
    serial.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage(Path(tmp), dest, batch)
        env = dict(os.environ, KEEP_WORK=str(work), ALPINE_ROOT=tmp)
        if skip_build:
            env["SKIP_BUILD"] = "1"
        boot = subprocess.run(["bash", TOOLS / "test_lx_l9_boot.sh"], env=env)
    if not serial.exists():
        raise SystemExit(f"no serial output for batch {index}")
    log = serial.read_text(errors="replace")
    return boot.returncode == 0 and log.splitlines().count("suite-complete") == 1, log


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    parser.add_argument("ltp", type=Path, help="configured LTP source with libltp built")
    parser.add_argument("--reuse", action="store_true", help="reuse Linux binaries and reports")
    parser.add_argument("--batch", type=int, help="diagnose only one batch")
    parser.add_argument("--jobs", type=int, default=1, help="boots at once (2 GiB each)")
    args = parser.parse_args()
    dest = args.output.resolve()
    if not args.reuse:
        subprocess.run(["./rz", "build", "coreutils", "--target-os", "linux", "--compiler", "ritz1"],
                       cwd=REPO, check=True)
        build(dest, discover())
    rows = differences(EXPECTED.read_text())
    names = [f"{pkg}/{p.stem}" for pkg in PACKAGES for p in sorted((dest / pkg).glob("*.json"))]
    unknown = {binary for binary, _ in rows} - set(names)
    if unknown:
        raise SystemExit(f"{EXPECTED.name} names binaries that did not run: {sorted(unknown)}")
    batches = [names[i:i + 8] for i in range(0, len(names), 8)]
    batches.append([])
    if args.batch is not None and args.batch not in range(len(batches)):
        parser.error("invalid batch")
    for syscall in LTP if args.batch in (None, len(batches) - 1) else ():
        folder = args.ltp.resolve() / "testcases/kernel/syscalls" / syscall
        binary = syscall + "01"
        subprocess.run(["make", "-C", folder, binary], check=True)
        name = "ltp/" + binary
        install(folder / binary, dest, name)
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([dest / name], cwd=tmp, check=True, timeout=300,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        ltp_passes(result.stdout.decode())
        (dest / (name + ".log")).write_bytes(result.stdout)
        batches[-1].append(name)
    chosen = range(len(batches)) if args.batch is None else [args.batch]
    # The first boot builds the image the others share.
    boots = {chosen[0]: boot_batch(chosen[0], batches[chosen[0]], dest, False)}
    with ThreadPoolExecutor(args.jobs) as pool:
        rest = {i: pool.submit(boot_batch, i, batches[i], dest, True) for i in chosen[1:]}
        boots |= {i: future.result() for i, future in rest.items()}
    failures = {}
    statuses = {}
    incomplete = False
    for index, (clean, log) in boots.items():
        local = {}
        if not clean:
            incomplete = True
            local[f"boot-{index}"] = "guest did not complete cleanly"
        for name in batches[index]:
            try:
                cases, wrong, whole = judge(name, dest, log, rows)
            except ValueError as error:
                incomplete = True
                local[name] = str(error)
                continue
            statuses |= cases
            incomplete = incomplete or not whole
            if wrong:
                local[name] = wrong
        (dest / f"boot-{index}/differences.json").write_text(json.dumps(local, indent=2) + "\n")
        failures |= local
    if args.batch is None:
        (dest / "differences.json").write_text(json.dumps(failures, indent=2) + "\n")
    verdict = lx_gate.check("hosted", statuses)
    if incomplete or not verdict.ok:
        raise SystemExit(f"guest differences: {failures}")
    if args.batch is not None:
        print(f"PASS: diagnostic batch {args.batch} only")
    else:
        print(f"PASS: {len(names)} hosted binaries and {len(LTP)} LTP programs, "
              f"{len(rows)} cases lx answers its own way, {len(verdict.known)} tracked differences")


if __name__ == "__main__":
    main()
