"""Inventory and stage LTP's Open POSIX Test Suite for lx boots."""
import hashlib
import io
import re
import shlex
import shutil
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

import alpine_tree
import lx_gate

# The glibc the suite runs on: Debian trixie's, pinned so that a result
# does not move with the host's glibc. Build the suite against this release
# too (see lx_suites.md), or a newer host glibc's symbol versions will not
# resolve.
SNAPSHOT = "https://snapshot.debian.org/archive/debian/"
GLIBC_DEBS = (
    ("libc6", SNAPSHOT + "20261214T144816Z/pool/main/g/glibc/libc6_2.41-12%2Bdeb13u6_amd64.deb",
     "e9bb3497fa0def62266ef6300d07ce830ef52d52922352723417d3719ef87f0e"),
    # gencat: fork 7-1 builds its message catalog with it.
    ("libc-dev-bin", SNAPSHOT + "20261214T144816Z/pool/main/g/glibc/libc-dev-bin_2.41-12%2Bdeb13u6_amd64.deb",
     "6078b0dd67c9a542fef737e8a1ddff540cddceb8d122a71191e1d7f402a1786e"),
    # pthread_exit loads the GCC unwinder dynamically.
    ("libgcc-s1", SNAPSHOT + "20250315T204837Z/pool/main/g/gcc-14/libgcc-s1_14.2.0-19_amd64.deb",
     "3c71917b490d1a17aed43196a2787a256ecf060526cdb20216a74bedc061b150"),
)


def unpack_deb(deb, dest):
    """Extract a .deb's data archive into `dest`, symlinks and all."""
    blob = deb.read_bytes()
    if not blob.startswith(b"!<arch>\n"):
        raise ValueError(f"{deb} is not a Debian package")
    at = 8
    while at + 60 <= len(blob):
        name = blob[at:at + 16].decode().strip().rstrip("/")
        size = int(blob[at + 48:at + 58].decode())
        if name.startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(blob[at + 60:at + 60 + size])) as tar:
                try:
                    tar.extractall(dest, filter="data")
                except tarfile.FilterError as e:
                    raise ValueError(f"{deb}: {e}") from e
            return
        at += 60 + size + size % 2
    raise ValueError(f"{deb} has no data archive")


GLIBC_VERSION = (2, 41)


def newest_glibc(binaries):
    """The newest GLIBC_x.y symbol version any of `binaries` names."""
    newest = (0, 0)
    for path in binaries:
        for major, minor in re.findall(rb"GLIBC_(\d+)\.(\d+)", path.read_bytes()):
            newest = max(newest, (int(major), int(minor)))
    return newest


# What the guest needs of those packages, from the guest's root: the suite's
# ELF interpreter, the libraries its programs name, and gencat.
GLIBC_FILES = {
    "lib64/ld-linux-x86-64.so.2": "usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
    "lib/x86_64-linux-gnu/libc.so.6": "usr/lib/x86_64-linux-gnu/libc.so.6",
    "lib/x86_64-linux-gnu/libm.so.6": "usr/lib/x86_64-linux-gnu/libm.so.6",
    "lib/x86_64-linux-gnu/libgcc_s.so.1": "usr/lib/x86_64-linux-gnu/libgcc_s.so.1",
    "usr/bin/gencat": "usr/bin/gencat",
}


# GNU coreutils of the release the hosted tests' oracle is (Ubuntu 26.04's
# gnu-coreutils), and the libraries its programs name.
GNU_VERSION = "9.7"
GNU_DEBS = (
    ("coreutils", SNAPSHOT + "20261214T144816Z/pool/main/c/coreutils/coreutils_9.7-3_amd64.deb",
     "1299ab6f9389a288eb2f5f3dd222c26cc777b9a2d5ecb6ee4cbd340cebcdada2"),
    ("libacl1", SNAPSHOT + "20261214T144816Z/pool/main/a/acl/libacl1_2.3.2-2%2Bb1_amd64.deb",
     "08074f01e384bc07c0c2d79a58cf4a6523f71cf75d1808101c79617656c9a39d"),
    ("libattr1", SNAPSHOT + "20261214T144816Z/pool/main/a/attr/libattr1_2.5.2-3_amd64.deb",
     "606b5ee12ea2786be607a17f40c1fb5e65c76ceaff66665bdf8f8c6c1b71d1fb"),
    ("libcap2", SNAPSHOT + "20261214T144816Z/pool/main/libc/libcap2/libcap2_2.75-10%2Bdeb13u1%2Bb3_amd64.deb",
     "89fc4d34fc7a28ad6f0fcd0c561ab253b9dedf6f77f5a000b47c276c8295bf67"),
    ("libgmp10", SNAPSHOT + "20261214T144816Z/pool/main/g/gmp/libgmp10_6.3.0%2Bdfsg-3_amd64.deb",
     "d0d0265eb01770f17afd0f7c8c0622f80479dcfbbe13653a0debeec61464e622"),
    ("libselinux1", SNAPSHOT + "20261214T144816Z/pool/main/libs/libselinux/libselinux1_3.8.1-1_amd64.deb",
     "68bb8d32bd8d6d7d2f5952a169db03d1484b46ae1e52abccdec42a19dccea5d5"),
    ("libpcre2-8-0", SNAPSHOT + "20261214T144816Z/pool/main/p/pcre2/libpcre2-8-0_10.46-1~deb13u3_amd64.deb",
     "e226f661d918f04daf38cdbc4806b7ed7d6ef95c7eb0ade692fc350e31970040"),
    ("libssl3t64", SNAPSHOT + "20261214T144816Z/pool/main/o/openssl/libssl3t64_3.5.9-1~deb13u1_amd64.deb",
     "ffefb9af363e0e4592251b2533eb06453c8e470f7772e40263c4b2129251a6d5"),
    ("libzstd1", SNAPSHOT + "20261214T144816Z/pool/main/libz/libzstd/libzstd1_1.5.7%2Bdfsg-1_amd64.deb",
     "2f6a2aeacfc925eba8b00ac9139bc4bfccf8cacb09eb93de067074b26948eef9"),
    ("zlib1g", SNAPSHOT + "20261214T144816Z/pool/main/z/zlib/zlib1g_1.3.dfsg%2Breally1.3.1-1%2Bdeb13u1_amd64.deb",
     "8c27c342230503b73dfde629642c3b352e87b554e06d60cf58772f236a305ceb"),
)


@contextmanager
def unpacked(debs):
    """A temporary directory holding the pinned `debs`, fetched once."""
    cache = Path(alpine_tree.cache_dir()).parent / "debian"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        for _, url, sha in debs:
            deb = Path(alpine_tree.fetch(url, str(cache / url.rpartition("/")[2])))
            if hashlib.sha256(deb.read_bytes()).hexdigest() != sha:
                deb.unlink()
                raise ValueError(f"{url} does not hash to its pin")
            unpack_deb(deb, Path(temp))
        yield Path(temp)


def stage_glibc(tree):
    """Copy the pinned glibc's GLIBC_FILES into the guest tree."""
    with unpacked(GLIBC_DEBS) as debs:
        for guest, packaged in GLIBC_FILES.items():
            target = tree / guest
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(debs / packaged, target)


def stage_gnu(tree):
    """Put GNU_DEBS' programs in the guest tree's /usr/bin and the libraries
    they load beside the pinned glibc's."""
    stage_glibc(tree)
    with unpacked(GNU_DEBS) as debs:
        shutil.copytree(debs / "usr/bin", tree / "usr/bin", symlinks=True, dirs_exist_ok=True)
        for library in sorted((debs / "usr/lib/x86_64-linux-gnu").glob("lib*.so.*")):
            # A copy under each name: the soname is a link to the file.
            shutil.copy2(library, tree / "lib/x86_64-linux-gnu" / library.name)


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


# t0 stops a case after this many seconds, by SIGALRM.
CASE_LIMIT = 300
STOPPED = 128 + 14
# The address space, in KiB, of a case that takes memory for as long as it
# runs: a fast CPU fills the guest's before it ends.
# pthread_atfork 3-3 registers handlers for a second. Past the limit it gets
# ENOMEM, which POSIX allows; it checks that it never gets EINTR.
MEMORY_KB = {"conformance/interfaces/pthread_atfork/pthread_atfork_3-3.run-test": 200 * 1024}


def boot_cap(batch, want):
    """The seconds a boot of `batch` may take: a boot's usual ten minutes, and
    the whole limit of each case that runs until t0 stops it."""
    return 600 + CASE_LIMIT * sum(want[name] == STOPPED for name in batch)


def case_command(name, args):
    """The shell command that runs `name` from its own directory."""
    command = shlex.join(["/suite/t0", str(CASE_LIMIT), "./" + Path(name).name, *args])
    if name in MEMORY_KB:
        return f"(ulimit -v {MEMORY_KB[name]}; exec {command})"
    return command


def judged(cases, run, batches, batch, only):
    """The cases a run's verdict covers: the whole inventory, unless it ran
    one batch or only the cases named with --only."""
    if batch is not None:
        return batches[batch]
    return run if only else cases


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
        commands.append(case_command(name, args))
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
    needed = newest_glibc(root / n for n in run)
    if needed > GLIBC_VERSION:
        raise SystemExit(f"the suite needs glibc {needed[0]}.{needed[1]}, newer than the pinned "
                         f"{GLIBC_VERSION[0]}.{GLIBC_VERSION[1]}: build it on that release (lx_suites.md)")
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
            # World-writable and sticky, as on Linux: the cases that drop
            # to another user create and unlink in both.
            for shared in ("tmp", "dev/shm"):
                (tree / shared).mkdir(parents=True, exist_ok=True)
                (tree / shared).chmod(0o1777)
            # The tests use glibc. Alpine ash keeps its own musl interpreter.
            stage_glibc(tree)
            stage(root, tree / "suite", batch)
            # Many cases need root (clock_settime, realtime policies); the
            # suite runs as the island's root, as upstream expects.
            (tree / "l9-root").touch()
            env = dict(os.environ, KEEP_WORK=str(work), ALPINE_ROOT=str(tree))
            env.setdefault("BOOT_TIMEOUT", str(boot_cap(batch, want)))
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
    selected = judged(cases, run, batches, args.batch, bool(args.only))
    statuses = {name: status(summary[name], want[name])
                for name in selected if isinstance(summary[name], int)}
    verdict = lx_gate.check("posix", statuses)
    incomplete = any(name not in statuses and summary[name] != "compiled" for name in selected)
    if failed or incomplete or not verdict.ok:
        raise SystemExit(f"incomplete or failing suite: {report}")


if __name__ == "__main__":
    main()
