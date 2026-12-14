"""Inventory and stage LTP's Open POSIX Test Suite for lx boots."""
import re
import shlex
import shutil
from pathlib import Path

import lx_gate


def inventory(root):
    """Use the generated build rules so a failed compilation cannot disappear."""
    cases = []
    for group in ("conformance", "functional", "stress"):
        before = len(cases)
        for makefile in sorted((root / group).rglob("Makefile")):
            for line in makefile.read_text().splitlines():
                if line.startswith("MAKE_TARGETS+="):
                    for name in line.partition("=")[2].split():
                        if not re.fullmatch(r"[a-zA-Z0-9_.+-]+\.(run-test|test|sh)", name):
                            raise ValueError(f"unknown target {name} in {makefile}")
                        cases.append((makefile.parent / name).relative_to(root).as_posix())
        if len(cases) == before:
            raise ValueError(f"missing {group} targets")
    if len(cases) != len(set(cases)):
        raise ValueError("duplicate POSIX targets")
    return cases


def expected(cases, text):
    """The checked-in result of each target: `compiled` for a compile-only
    one, otherwise the exit code lx must give. That is 0 unless Linux gives
    the same other code, which the line's third field explains. The table
    lists exactly the release's targets, in order."""
    table = {}
    for number, line in enumerate(text.splitlines(), 1):
        fields = line.split("\t")
        if len(fields) not in (2, 3) or fields[0] in table:
            raise ValueError(f"bad expected result at line {number}: {line!r}")
        case, result = fields[0], fields[1]
        explained = len(fields) == 3 and fields[2].strip() != ""
        if case.endswith(".test"):
            ok = result == "compiled" and len(fields) == 2
        else:
            ok = result == "0" and len(fields) == 2 or result.isdigit() and result != "0" and explained
        if not ok:
            raise ValueError(f"bad expected result at line {number}: {line!r}")
        table[case] = result if result == "compiled" else int(result)
    if list(table) != cases:
        raise ValueError("Open POSIX targets differ from the pinned release inventory")
    return table


def status(observed, want):
    """A case passes when it exits as the expected-results table says."""
    return "pass" if observed == want else f"exit{observed}"


def partial_results(cases, log):
    """A killed VM may leave a truncated exit code in the serial log."""
    log = log.rpartition("\n")[0]
    observed = {}
    for line in log.splitlines():
        if not line.startswith("posix "):
            continue
        match = re.fullmatch(r"posix (\d+) (\d+)", line)
        if not match or int(match[1]) != len(observed) + 1 or len(observed) >= len(cases):
            raise ValueError(f"unexpected test record {line!r}")
        observed[cases[len(observed)]] = int(match[2])
    return observed


def interrupted_case(cases, log, finished):
    """Attribute a broken boot to a test only after its start marker."""
    index = len(finished)
    if index >= len(cases):
        return None
    marker = f"starting {index + 1} {cases[index]}"
    if marker in log.rpartition("\n")[0].splitlines():
        return cases[index]
    return None


def results(cases, log):
    observed = partial_results(cases, log)
    if len(observed) != len(cases):
        raise ValueError(f"missing result for {cases[len(observed)]}")
    return observed


def stage(root, dest, cases):
    """Stage one batch with the upstream process-group timeout and case arguments.
    Whatever a case leaves running is killed after it (kill(-1) spares only
    the run script and init), so it holds no task slot the next case needs."""
    dest.mkdir(parents=True)
    shutil.copy2(root / "bin/t0", dest / "t0")
    commands = ["export PATH=/bin:/usr/bin"]
    for i, name in enumerate(cases, 1):
        test = root / name
        if not test.is_file():
            raise ValueError(f"failed to build {name}")
        if name.endswith(".test"):
            raise ValueError(f"compile-only target in execution list: {name}")
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(test, target)
        argfile = test.with_suffix(".args")
        args = shlex.split(argfile.read_text()) if argfile.exists() else []
        commands.append(f"cd /suite/{Path(name).parent} || exit 1")
        commands.append(f"echo 'starting {i} {name}'")
        commands.append(shlex.join(["/suite/t0", "300", "./" + test.name, *args]))
        commands.append(f"printf '\\nposix {i} %s\\n' \"$?\"")
        commands.append("kill -KILL -1 2>/dev/null")
    commands.append("echo suite-complete")
    (dest / "run").write_text("\n".join(commands) + "\n")


def main():
    import argparse
    import json
    import os
    import subprocess
    import tempfile

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path, help="built testcases/open_posix_testsuite")
    parser.add_argument("output", type=Path, help="new directory for serial logs and results")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--batch", type=int, help="run only this zero-based batch for diagnosis")
    parser.add_argument("--only", nargs="+", metavar="CASE",
                        help="run only cases whose file name (e.g. mmap_6-1) is given, as one "
                             "batch, for diagnosis")
    args = parser.parse_args()
    root = args.suite.resolve()
    tools = Path(__file__).resolve().parent
    cases = inventory(root)
    try:
        want = expected(cases, (tools / "lx_posix_expected.tsv").read_text())
    except ValueError as e:
        raise SystemExit(str(e))
    if args.batch_size < 1:
        parser.error("batch size must be positive")
    run = [n for n in cases if not n.endswith(".test") and (root / n).is_file()]
    if args.only:
        wanted = set(args.only)
        run = [n for n in run if Path(n).name.split(".")[0] in wanted]
        missing = wanted - {Path(n).name.split(".")[0] for n in run}
        if missing:
            parser.error(f"no such case: {' '.join(sorted(missing))}")
    batches = [run[i:i + args.batch_size] for i in range(0, len(run), args.batch_size)]
    if args.batch is not None and not 0 <= args.batch < len(batches):
        parser.error("batch outside suite")
    args.output.mkdir(parents=True)
    summary = {n: "build-failed" if not (root / n).is_file() else
               "compiled" if n.endswith(".test") else "pending" for n in cases}
    report = args.output / "observed.json"
    report.write_text(json.dumps(summary, indent=2) + "\n")
    failed = False
    jobs = [(str(i), batch) for i, batch in enumerate(batches)
            if args.batch is None or i == args.batch]
    for index, batch in jobs:
        work = (args.output / index).resolve()
        work.mkdir()
        (work / "cases").write_text("\n".join(batch) + "\n")
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            subprocess.run(["python3", tools / "alpine_tree.py", "packages", tree, "busybox", "musl"],
                           check=True)
            (tree / "bin/sh").symlink_to("busybox")
            # The suite execs /bin/ls (sem_unlink 2-2) and /bin/sleep
            # (timer_create 9-1).
            for applet in ("ls", "sleep"):
                (tree / "bin" / applet).symlink_to("busybox")
            (tree / "tmp").mkdir(exist_ok=True)
            (tree / "dev/shm").mkdir(parents=True, exist_ok=True)
            # The tests use glibc. Alpine ash keeps its own musl interpreter.
            # pthread_exit loads the GCC unwinder dynamically.
            for lib in ("/lib64/ld-linux-x86-64.so.2", "/lib/x86_64-linux-gnu/libc.so.6",
                        "/lib/x86_64-linux-gnu/libm.so.6", "/lib/x86_64-linux-gnu/libgcc_s.so.1"):
                target = tree / lib.lstrip("/")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lib, target)
            # fork 7-1 builds its message catalog with gencat, a glibc tool
            # Alpine does not ship.
            (tree / "usr/bin").mkdir(parents=True, exist_ok=True)
            shutil.copy2("/usr/bin/gencat", tree / "usr/bin/gencat")
            stage(root, tree / "suite", batch)
            # Many cases need root (clock_settime, realtime policies); the
            # suite runs as the island's root, as upstream expects.
            (tree / "l9-root").touch()
            env = dict(os.environ, KEEP_WORK=str(work), ALPINE_ROOT=str(tree))
            if index != jobs[0][0]:
                env["SKIP_BUILD"] = "1"
            boot = subprocess.run(["bash", tools / "test_lx_l9_boot.sh"], env=env)
            log = (work / "lx_l9_boot.log").read_text(errors="replace")
            if boot.returncode or "suite-complete" not in log.splitlines():
                failed = True
                finished = partial_results(batch, log)
                interrupted = interrupted_case(batch, log, finished)
                if interrupted is not None:
                    summary[interrupted] = "interrupted"
                    remaining = batch[len(finished) + 1:]
                    if remaining:
                        jobs.append((index + "-retry", remaining))
            else:
                finished = results(batch, log)
            summary.update(finished)
            report.write_text(json.dumps(summary, indent=2) + "\n")
    selected = cases if args.batch is None else batches[args.batch]
    statuses = {name: status(summary[name], want[name])
                for name in selected if isinstance(summary[name], int)}
    verdict = lx_gate.check("posix", statuses)
    incomplete = any(name not in statuses and summary[name] != "compiled" for name in selected)
    if failed or incomplete or not verdict.ok:
        raise SystemExit(f"incomplete or failing suite: {report}")


if __name__ == "__main__":
    main()
