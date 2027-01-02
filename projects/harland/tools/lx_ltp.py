"""Run LTP's syscall programs under lx and compare each with Linux.

lx_ltp.tsv is the subset: the programs for the calls lx implements that
finish clean on Linux, as LTP's runtest/syscalls names them. A row is the
name and the checks that pass on Linux; or the name, `skip` and why the
program has nothing to check in a guest; or the name, the checks that pass
on Linux, the checks that pass in a guest and why the guest's run stops
there, at one TCONF, as when it asks for a protocol lx has not. A program
that ends otherwise needs a known-failures/ entry (lx_gate.py)."""
import argparse
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import lx_gate
import lx_hosted

TOOLS = Path(__file__).resolve().parent
TABLE = TOOLS / "lx_ltp.tsv"
SKIP = "skip"
# A program's exit status when it skips.
TCONF = 32
# Seconds one program may take in a guest: past LTP's own limit, 180 for the
# slowest of them, so that a stuck one says where.
LIMIT = 200
ACCOUNTS = {
    "passwd": "root:x:0:0:root:/root:/bin/sh\ndaemon:x:1:1:daemon:/:/bin/sh\n"
              "bin:x:2:2:bin:/bin:/bin/sh\nnobody:x:65534:65534:nobody:/:/bin/sh\n",
    "group": "root:x:0:\ndaemon:x:1:\nbin:x:2:\nusers:x:100:\nnogroup:x:65534:\nnobody:x:65534:\n",
}
ENVIRONMENT = {"LTP_COLORIZE_OUTPUT": "n", "LTPROOT": "/"}


class Cut(NamedTuple):
    """A program whose guest run passes `lx` of Linux's `linux` checks, then
    skips the rest at one TCONF."""
    linux: int
    lx: int


def cut_row(fields):
    """The Cut that `linux, lx, why` give, or None when they are not one."""
    if len(fields) != 3 or not fields[2] or not all(f.isdigit() for f in fields[:2]):
        return None
    linux, lx = int(fields[0]), int(fields[1])
    return Cut(linux, lx) if 0 < lx < linux else None


def table(text):
    """lx_ltp.tsv's rows: {name: checks passed on Linux, SKIP or a Cut}."""
    rows = {}
    for line in text.splitlines():
        name, result, *why = line.split("\t") if "\t" in line else (line, "")
        counted = result.isdigit() and int(result) > 0 and not why
        skipped = result == SKIP and len(why) == 1 and why[0]
        cut = cut_row([result, *why])
        if name in rows or not (counted or skipped or cut):
            raise ValueError(f"bad row: {line}")
        rows[name] = cut or (SKIP if skipped else int(result))
    return rows


def linux_want(want):
    """How a row's program ends on Linux: a Cut runs every check there."""
    return want.linux if isinstance(want, Cut) else want


def commands(listed, names):
    """The command LTP's runtest file `listed` gives each of `names`."""
    found = {words[0]: words[1:] for words in map(str.split, listed.splitlines())
             if len(words) > 1 and not words[0].startswith("#")}
    missing = sorted(set(names) - found.keys())
    if missing:
        raise ValueError(f"not in runtest/syscalls: {missing}")
    return {name: found[name] for name in names}


def passes(output):
    """The checks a clean run passed; None when any did not pass."""
    counts = re.findall(r"^Summary:\npassed +(\d+)\nfailed +0\nbroken +0\nskipped +0\nwarnings +0$", output, re.M)
    if len(counts) != 1 or re.search(r"\b(TBROK|TFAIL|TWARN|TCONF):", output):
        return None
    return int(counts[0])


def cut_short(output):
    """The checks a run passed before one TCONF skipped the rest; None for
    any other run."""
    counts = re.findall(r"^Summary:\npassed +(\d+)\nfailed +0\nbroken +0\nskipped +1\nwarnings +0$", output, re.M)
    if len(counts) != 1 or re.search(r"\b(TBROK|TFAIL|TWARN):", output):
        return None
    return int(counts[0]) if len(re.findall(r"\bTCONF:", output)) == 1 else None


def ended_as(want, output, code):
    if want == SKIP:
        return code == TCONF
    if isinstance(want, Cut):
        return code == 0 and cut_short(output) == want.lx
    return code == 0 and passes(output) == want


def judge(name, want, log):
    """`pass` when `name` ended in `log` as `want` has it, else `fail`.
    ValueError when it did not run once to its end."""
    mark = re.escape(f"ltp:{name}")
    runs = re.findall(rf"^begin {mark}\n(.*?)^end {mark} (\d+)$", log, re.M | re.S)
    if len(runs) != 1:
        raise ValueError(f"{name} did not finish once")
    output, code = runs[0]
    return "pass" if ended_as(want, output, int(code)) else "fail"


def programs(ltp):
    """Every program in the tree's syscall folders, by name."""
    found = {}
    for path in (ltp / "testcases/kernel/syscalls").rglob("*"):
        if path.is_file() and os.access(path, os.X_OK) and not path.suffix:
            found[path.name] = path
    return found


def stage(tree, batch, words, built):
    """The root of an island that runs `batch`: the programs, and those of
    their folders that they start. They run in /ltp, where a program looks
    for the file it starts a copy of."""
    lx_hosted.helpers(tree)
    for folder in ("tmp", "dev", "etc", "ltp", "suite"):
        (tree / folder).mkdir(exist_ok=True)
    for name, text in ACCOUNTS.items():
        (tree / "etc" / name).write_text(text)
    lines = ["export PATH=/ltp:/bin:/usr/bin TMPDIR=/tmp",
             "export " + " ".join(f"{key}={value}" for key, value in ENVIRONMENT.items()),
             "cd /ltp"]
    for name in batch:
        program, *args = words[name]
        source = built[program]
        started = [path for kind in ("child", "helper", "errno") for path in source.parent.glob(f"*{kind}*")
                   if path.name in built]
        for path in (source, *started):
            subprocess.run(["strip", "-o", tree / "ltp" / path.name, path], check=True)
        lines += [f"echo 'begin ltp:{name}'",
                  " ".join(["busybox timeout -s KILL", str(LIMIT), f"/ltp/{program}", *args]),
                  f'echo "end ltp:{name} $?"']
    lines.append("echo suite-complete")
    (tree / "suite/run").write_text("\n".join(lines) + "\n")


def boot(work, batch, words, built, skip_build):
    """Boot `batch`, its logs in `work`: the serial log."""
    work.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tree, open(work / "boot.out", "wb") as out:
        stage(Path(tree), batch, words, built)
        env = dict(os.environ, KEEP_WORK=str(work), ALPINE_ROOT=tree, ISLAND="1")
        if skip_build:
            env["SKIP_BUILD"] = "1"
        ran = subprocess.run(["bash", TOOLS / "test_lx_l9_boot.sh"], env=env, stdout=out, stderr=out)
    log = work / "lx_l9_boot.log"
    if ran.returncode or not log.exists():
        raise SystemExit(f"the guest did not end cleanly: {work}/boot.out")
    return log.read_text(errors="replace")


def linux(rows, words, built):
    """The rows this Linux does not agree with, a line each."""
    wrong = []
    for name, want in rows.items():
        if want == SKIP:
            continue
        program, *args = words[name]
        path = built[program]
        with tempfile.TemporaryDirectory() as scratch:
            env = dict(os.environ, **ENVIRONMENT, TMPDIR=scratch, PATH=f"{path.parent}:{os.environ['PATH']}")
            ran = subprocess.run([path, *args], cwd=path.parent, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=LIMIT)
        if not ended_as(linux_want(want), ran.stdout.decode(errors="replace"), ran.returncode):
            wrong.append(f"{name}: not {linux_want(want)} passes, exit {ran.returncode}")
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ltp", type=Path, help="LTP tree build_lx_ltp.sh built")
    parser.add_argument("output", type=Path, nargs="?", help="new directory for the boots' logs")
    parser.add_argument("--linux", action="store_true", help="check the table against this Linux, as root")
    parser.add_argument("--only", nargs="+", metavar="NAME", help="run only these programs")
    parser.add_argument("--jobs", type=int, default=1, help="boots at once (2 GiB each)")
    parser.add_argument("--batch-size", type=int, default=36)
    args = parser.parse_args()
    rows = table(TABLE.read_text())
    if args.only:
        rows = {name: rows[name] for name in args.only}
    ltp = args.ltp.resolve()
    words = commands((ltp / "runtest/syscalls").read_text(), rows)
    built = programs(ltp)
    if args.linux:
        wrong = linux(rows, words, built)
        print("\n".join(wrong) or f"PASS: {len(rows)} rows are what this Linux gives")
        raise SystemExit(1 if wrong else 0)
    if args.output is None:
        parser.error("name a directory for the logs")
    names = list(rows)
    batches = [names[i:i + args.batch_size] for i in range(0, len(names), args.batch_size)]
    out = args.output.resolve()
    # The first boot builds the image the others share.
    skip = "SKIP_BUILD" in os.environ
    logs = [boot(out / "0", batches[0], words, built, skip)]
    with ThreadPoolExecutor(args.jobs) as pool:
        logs += pool.map(lambda i: boot(out / str(i), batches[i], words, built, True), range(1, len(batches)))
    statuses = {}
    unfinished = []
    for batch, log in zip(batches, logs):
        for name in batch:
            try:
                statuses[name] = judge(name, rows[name], log)
            except ValueError as error:
                unfinished.append(str(error))
    verdict = lx_gate.check("ltp", statuses)
    if unfinished or not verdict.ok:
        raise SystemExit("\n".join(unfinished) or f"lx differs from Linux: {out}")
    passed = sum(status == "pass" for status in statuses.values())
    print(f"PASS: {passed} of {len(rows)} LTP programs end as on Linux, {len(verdict.known)} tracked")


if __name__ == "__main__":
    main()
