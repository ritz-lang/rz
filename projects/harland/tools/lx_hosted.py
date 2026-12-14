"""Compare the same hosted Ritz test binaries on Linux and under lx."""
import argparse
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

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[2]
RITZ = REPO / "projects/ritz"
PACKAGES = {"ritzlib-tests": RITZ / "ritzlib/tests", "coreutils": REPO / "projects/coreutils"}
EXPECTED = TOOLS / "lx_hosted_expected.tsv"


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


def build(dest):
    """Use the workspace dependency paths, file discovery and ritzunit linker."""
    subprocess.run(["./rz", "build", "coreutils", "--target-os", "linux", "--compiler", "ritz1"],
                   cwd=REPO, check=True)
    sys.path[:0] = [str(RITZ / "ritz0"), str(RITZ), str(REPO)]
    rz = runpy.run_path(str(REPO / "rz0"))
    from manifest import discover_test_files
    import test_runner
    for name, pkg in PACKAGES.items():
        cfg = tomllib.loads((pkg / "ritz.toml").read_text())
        os.environ["RITZ_PATH"] = rz["child_env"](name)["RITZ_PATH"]
        (dest / name).mkdir(parents=True)
        for test in discover_test_files(pkg, cfg):
            target = dest / name / test.stem
            with tempfile.TemporaryDirectory() as work:
                exe, error = test_runner.build_test_binary(str(test), work, "ritz1")
                if error:
                    raise RuntimeError(f"{test}: {error}")
                shutil.copy2(exe, target)
            # The stat comparisons read a symlink more than once. Use
            # the build filesystem, since tmpfs may update atime on every read.
            with tempfile.TemporaryDirectory(dir=PACKAGES["coreutils"] / "build") as scratch:
                result = subprocess.run([target, *test_runner.runner_args()], cwd=pkg,
                                        env=dict(os.environ, TMPDIR=scratch), check=True,
                                        stdout=subprocess.PIPE, timeout=test_runner.run_timeout())
            target.with_suffix(".json").write_bytes(result.stdout)


def baseline(dest):
    lines = []
    for pkg in PACKAGES:
        files = sorted((dest / pkg).glob("*.json"))
        if not files:
            raise ValueError(f"missing Linux results for {pkg}")
        for path in files:
            for name, status in sorted(report(json.loads(path.read_bytes())).items()):
                if status not in ("pass", "skip"):
                    raise ValueError(f"Linux failed {name}")
                lines.append(f"{pkg}/{path.stem}\t{name}\t{status}\n")
    return "".join(lines)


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


def stage(tree, dest, batch):
    subprocess.run(["python3", TOOLS / "alpine_tree.py", "packages", tree, "busybox", "musl"],
                   check=True)
    (tree / "bin/sh").symlink_to("busybox")
    (tree / "usr/bin").mkdir(parents=True, exist_ok=True)
    for path in ("/bin/cat", "/bin/echo", "/bin/ln", "/bin/sleep", "/bin/true", "/usr/bin/env",
                 "/usr/bin/head", "/usr/bin/wc"):
        helper = Path("/usr/bin/gnu" + Path(path).name)
        dynamic(helper if helper.is_file() else Path(path), tree, path)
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
                gnu = Path("/usr/bin/gnu" + binary.stem)
                if not gnu.is_file():
                    gnu = Path("/usr/bin") / binary.stem
                if gnu.is_file():
                    dynamic(gnu, tree, str(gnu))
            shutil.copytree(PACKAGES[pkg] / "test/fixtures", suite / pkg / "test/fixtures")
        if pkg == "ritzlib-tests":
            # From /suite/ritzlib-tests the pinned Unicode data is two
            # levels up, as it is from projects/ritz/ritzlib/tests.
            for test, data in (("test_grapheme", "GraphemeBreakTest.txt"),
                               ("test_unicode", "UnicodeData.txt"),
                               ("test_unicode_normalization", "NormalizationTest.txt")):
                if f"ritzlib-tests/{test}" in batch:
                    install(RITZ / "ucd/16.0.0" / data, tree, f"ucd/16.0.0/{data}")
            if "ritzlib-tests/test_fs_iter" in batch:
                # The test looks for itself in "." and the library in "..".
                install(PACKAGES[pkg] / "test_fs_iter.ritz", suite, f"{pkg}/test_fs_iter.ritz")
                for module in PACKAGES[pkg].parent.glob("*.ritz"):
                    shutil.copy2(module, suite / module.name)
            if "ritzlib-tests/test_diff" in batch:
                dynamic(Path("/usr/bin/git"), tree, "/usr/bin/git")
            if "ritzlib-tests/test_merge3" in batch:
                shutil.copytree(PACKAGES[pkg] / "merge3", suite / pkg / "merge3")
            if "ritzlib-tests/test_toml_corpus" in batch:
                lib = Path("projects/ritz/ritzlib")
                for path in (lib / "ritz.toml", lib / "tests/toml_corpus.json"):
                    install(REPO / path, tree, str(path))
                shutil.copytree(PACKAGES[pkg] / "toml_fixtures", tree / lib / "tests/toml_fixtures")
            if "ritzlib-tests/test_tz" in batch:
                shutil.copytree("/usr/share/zoneinfo", tree / "usr/share/zoneinfo")
            for folder in ("fixtures", "toml_fixtures"):
                shutil.copytree(PACKAGES[pkg] / folder, suite / pkg / folder)
            install(PACKAGES[pkg] / "toml_corpus.json", suite, f"{pkg}/toml_corpus.json")
    for name in batch:
        pkg, binary = name.split("/")
        if pkg == "ltp":
            dynamic(dest / name, tree, "suite/" + name)
            flags = ""
        else:
            install(dest / name, suite, name)
            # Under nested TCG the concurrent mkdir test forks 480 children.
            # Keep the binary's per-case watchdog inside the outer boot timeout.
            flags = " --json --no-color -t 180000"
        commands.extend([f"cd /suite/{pkg} || exit 1", f"echo 'begin {name}'",
                         f"./{binary}{flags}", f'echo "end {name} $?"'])
    commands.append("echo suite-complete")
    (suite / "run").write_text("\n".join(commands) + "\n")


def ltp_passes(output):
    summary = re.findall(r"^Summary:\npassed +(\d+)\nfailed +0\nbroken +0\nskipped +0\nwarnings +0$", output, re.M)
    if len(summary) != 1 or int(summary[0]) == 0 or re.search(r"\b(TBROK|TFAIL|TWARN|TCONF):", output):
        raise ValueError("missing or unsuccessful LTP summary")
    return int(summary[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("ltp", type=Path, help="configured LTP source with libltp built")
    parser.add_argument("--reuse", action="store_true", help="reuse Linux binaries and reports")
    parser.add_argument("--batch", type=int, help="diagnose only one batch")
    args = parser.parse_args()
    dest = args.output.resolve()
    if not args.reuse:
        build(dest)
    if baseline(dest) != EXPECTED.read_text():
        raise SystemExit("Linux test inventory or results differ from the checked-in baseline")
    names = [f"{pkg}/{p.stem}" for pkg in PACKAGES for p in sorted((dest / pkg).glob("*.json"))]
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
    failures = {}
    statuses = {}
    incomplete = False
    for index, batch in enumerate(batches):
        if args.batch is not None and args.batch != index:
            continue
        work = dest / f"boot-{index}"
        work.mkdir(exist_ok=True)
        (work / "cases").write_text("\n".join(batch) + "\n")
        serial = work / "lx_l9_boot.log"
        serial.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            stage(Path(tmp), dest, batch)
            env = dict(os.environ, KEEP_WORK=str(work), ALPINE_ROOT=tmp)
            if index and args.batch is None:
                env["SKIP_BUILD"] = "1"
            boot = subprocess.run(["bash", TOOLS / "test_lx_l9_boot.sh"], env=env)
        if not serial.exists():
            raise SystemExit(f"no serial output for batch {index}")
        log = serial.read_text(errors="replace")
        if boot.returncode or log.splitlines().count("suite-complete") != 1:
            incomplete = True
            failures[f"boot-{index}"] = "guest did not complete cleanly"
        for name in batch:
            try:
                if name.startswith("ltp/"):
                    if log.splitlines().count(f"end {name} 0") != 1:
                        raise ValueError("LTP failure")
                    start = f"begin {name}\n"
                    if log.count(start) != 1:
                        raise ValueError("missing or duplicate LTP start")
                    block = log.split(start)[1].split(f"end {name} 0")[0]
                    if ltp_passes(block) != ltp_passes((dest / (name + ".log")).read_text()):
                        raise ValueError("LTP pass count differs from Linux")
                    continue
                expected = report(json.loads((dest / (name + ".json")).read_bytes()))
                actual = transcript(log, name)
                if actual.keys() != expected.keys():
                    incomplete = True
                for case in expected.keys() & actual.keys():
                    result = actual[case]
                    if result == expected[case]:
                        result = "pass"
                    elif result == "pass":
                        result = "unexpectedpass"
                    statuses[f"{name}::{case}"] = result
                if actual != expected:
                    failures[name] = sorted(set(expected.items()) ^ set(actual.items()))
            except ValueError as error:
                incomplete = True
                failures[name] = str(error)
        local = {k: v for k, v in failures.items() if k in batch or k == work.name}
        (work / "differences.json").write_text(json.dumps(local, indent=2) + "\n")
    if args.batch is None:
        (dest / "differences.json").write_text(json.dumps(failures, indent=2) + "\n")
    verdict = lx_gate.check("hosted", statuses)
    if incomplete or not verdict.ok:
        raise SystemExit(f"guest differences: {failures}")
    if args.batch is not None:
        print(f"PASS: diagnostic batch {args.batch} only")
    else:
        print(f"PASS: {len(names)} hosted binaries and {len(LTP)} LTP programs, "
              f"{len(verdict.known)} tracked differences")


if __name__ == "__main__":
    main()
