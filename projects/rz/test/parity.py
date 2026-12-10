#!/usr/bin/env python3
"""rz parity harness (AGAST #5100, epic #5095 R2).

Run one command through two implementations of `rz` -- today the Python
`./rz` and the Ritz binary -- each in a *fresh copy of a fixture workspace*,
and compare what they did:

    * exit status,
    * stdout and stderr, after a small documented normalisation,
    * the files each produced (relative path -> SHA-256 of its contents;
      both runs start from identical copies, so any tree difference is
      something a run produced, changed or removed).

This is the gate a later slice uses to move a command from `rz0`, the
Python bootstrap, to `rz`: `rz` must behave like the
reference on every case before its route changes.

    parity.py IMPL_A IMPL_B [--cases FILE] [--fixtures DIR] [--filter RE] [-j N]

IMPL_A / IMPL_B are command lines (split with shlex), e.g. `./rz` and
`./projects/rz/build/debug/rz`. A relative executable is resolved from
the directory parity.py was invoked in, before each run chdirs into its
fixture copy. The two commands are arguments so this car survives the R3
rename (`./rz` -> `rz0`, `rzrz` -> `rz`): point it at whatever two
implementations exist.

CASES

A cases file has one case per line; blank lines and `#` comments are
ignored. Fields are whitespace-separated (shell quoting applies to the
command), in this order:

    <name> <fixture> <mode> <argv...>

`<fixture>` names a directory under --fixtures; a copy of its *contents*
becomes the workspace root of each run (both implementations get an
identical copy). `<argv...>` is the rz command line, without the program
name: `list`, `--help`, `--version`, `build app`, ...

`<mode>` says how the two runs are compared:

    exact     (default; use it wherever you can) exit status, stdout,
              stderr and the whole file tree must be identical.
    build     a `build` command, run in the *same* workspace path for both
              implementations so absolute paths inside produced files (the
              binary manifest, an archive member name) are comparable. The
              fixture is copied into one directory, run, snapshotted, then
              deleted and copied again to the same path for the second run.
              Before each run the harness adds `projects/ritz` as a symlink
              to this checkout's compiler tree (so ritzlib resolves inside a
              copied workspace) and copies the packages `parity-sources.txt`
              names. Producer-provisioning lines on stderr are dropped:
              whether rllvm/rld needed building is shared state outside the
              package under test.
    rebuild   as `build`, but each implementation runs the command twice in
              its copy and the *second* run is compared: the up-to-date
              check, which must reuse every binary the first run made and
              say so exactly as rz0 does.
    projects  transitional `list` comparison, for an `rz` with no TOML
              model: it prints a plain project list while rz0 prints
              its metadata table. Compare exit status,
              stderr and the *set of project names* (non-empty), not the
              table; byte parity of the table belongs to R5 (#5103).
    help      transitional `--help` comparison. Both must exit 0, write
              nothing to stderr, and advertise all five shared commands
              (build, test, run, list, clean). The two help texts are laid
              out differently by design until R3 makes the native one
              canonical.
    summary   `test` comparison. Compare exit status and the summary lines CI
              and the gate tools parse -- the per-file verdicts, the Σ line,
              `PKG ...`, the known-failures advisories and the final
              passed/failed line -- after the normalisation above. Build
              chatter and per-file timings are left out: both implementations
              must reach the same verdicts, not the same compiler log.

NORMALISATION (only this, and it is the whole list): each fixture copy's
absolute path becomes `<ROOT>`, the repository root becomes `<REPO>`, an
implementation's own absolute path becomes `<IMPL>`, and a duration such as
`1.2s`, `30ms` or `4 seconds` becomes `<TIME>`. Everything else is byte
for byte. A difference in a path inside a message is therefore still a
failure -- only the fixture's random temp-dir name is folded away.

EXIT: 0 if every selected case passed, 1 if any differed or outlived
--timeout, 2 on a usage or I/O error (a missing case file or fixture, or a
case that will not parse).

-j N runs N cases at once. Each case has its own temporary directories, so
the cases do not share a workspace; each report prints whole, with the
case's wall time, as the case finishes.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent

# The commands both implementations serve today. `help` mode requires both
# help texts to advertise every one of these.
SHARED_COMMANDS = ("build", "test", "run", "list", "clean")

# A duration such as `1.2s`, `30ms` or `4 seconds` becomes `<TIME>`.
TIME_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:ns|us|µs|ms|s|sec|secs|second|seconds)\b")

# The native build's timing (src/clock.ritz), which rz0 does not print: the
# `[+S.mmms] ` stamp wherever a line or a link note starts, the duration a
# ✓ line ends with, and the `⏱` summary lines.
STAMP_RE = re.compile(r"\[\+\d+\.\d{3}s\] ")
TOOK_RE = re.compile(r"^(\s*✓ .*) \(\d+\.\d{3}s\)$", re.M)
SUMMARY_TIME_RE = re.compile(r"^⏱ .*\n?", re.M)


def strip_timing(text: str) -> str:
    text = STAMP_RE.sub("", text)
    text = TOOK_RE.sub(r"\1", text)
    return SUMMARY_TIME_RE.sub("", text)


# The lines a `test` run's verdict is read from: discovery, each file's
# verdict, the Σ line, the known-failures `PKG` lines and advisories, and the
# final passed/failed line. Build chatter and timings are deliberately left
# out of the comparison; the verdicts are what must match.
SUMMARY_RE = re.compile(
    r"^(?:  Σ |  🧪 |    [✓✗⏱] |PKG |📦 |⚠ |🎉 |✓ All |✗ Some tests failed|"
    r"✗ Failed test: )")


# `Workspace: name version`, then `Projects (N):` (Python) or `Projects:`
# (Ritz). Both listings put two spaces before each project name.
PROJECTS_HEADER_RE = re.compile(r"^Projects(?: \(\d+\))?:$")
PROJECT_LINE_RE = re.compile(r"^  (\S+)(?:\s|$)")
PROJECT_COUNT_RE = re.compile(r"^\d+ projects? found$")


class UsageError(Exception):
    """Bad arguments or case data: exit 2, not a parity failure."""


class CaseTimeout(Exception):
    """A run outlived --timeout: that case fails, the others still run."""


@dataclass
class Case:
    name: str
    fixture: str
    mode: str
    argv: list[str]
    line: int


@dataclass
class Run:
    rc: int
    out: str
    err: str
    tree: dict[str, str]


def resolve_impl(spec: str) -> list[str]:
    """Split an implementation command line; absolutise a relative path.

    Done before any run chdirs into a fixture copy, so `./rz` means the one
    next to the caller, not the fixture's (there is normally none).
    """
    parts = shlex.split(spec)
    if not parts:
        raise UsageError(f"empty implementation command: {spec!r}")
    exe = parts[0]
    if "/" in exe and not os.path.isabs(exe):
        exe = str(Path(exe).resolve())
    return [exe, *parts[1:]]


def parse_cases(path: Path) -> list[Case]:
    cases: list[Case] = []
    try:
        text = path.read_text()
    except OSError as e:
        raise UsageError(f"cannot read cases file {path}: {e}") from e
    for lineno, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            parts = shlex.split(raw, comments=True)
        except ValueError as e:
            raise UsageError(f"{path}:{lineno}: {e}") from e
        if len(parts) < 4:
            raise UsageError(
                f"{path}:{lineno}: want '<name> <fixture> <mode> <argv...>', "
                f"got {raw!r}")
        name, fixture, mode = parts[0], parts[1], parts[2]
        if mode not in ("exact", "build", "rebuild", "projects", "help", "summary"):
            raise UsageError(
                f"{path}:{lineno}: unknown mode {mode!r} "
                f"(want exact, build, projects, help or summary)")
        cases.append(Case(name, fixture, mode, parts[3:], lineno))
    if not cases:
        raise UsageError(f"{path}: no cases")
    return cases


# A producer-provisioning line (producers.py's "building rllvm ...") and any
# failure tail that followed it. Shared state: whichever implementation runs
# first on a cold tree prints it.
PRODUCER_BUILD_RE = re.compile(r"^\s+🔨 building (?:rllvm|razm|rld) .*\n", re.M)

# The line markers a build fixture uses to name real packages to copy in.
PARITY_SOURCES = "parity-sources.txt"


def prepare_build_root(fixture_dir: Path, root: Path, repo: Path) -> None:
    """Copy `fixture_dir` to `root` and make it a buildable workspace.

    `projects/ritz` is a directory holding `ritzlib` and `ritz0` links into
    this checkout: `RITZ_PATH` reaches the compiler's modules and a path
    dependency (`../ritz/ritzlib`) resolves. It deliberately has no
    `ritz.toml`, so workspace discovery does not count it as a package and
    both implementations build exactly the fixture's packages. Each package
    named by `parity-sources.txt` is copied from the checkout. Every path is
    the same for both implementations, which is what makes produced bytes
    comparable.
    """
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(fixture_dir, root)
    (root / ".git").mkdir()
    ritz = root / "projects" / "ritz"
    if not ritz.exists():
        ritz.mkdir(parents=True)
        for name in ("ritzlib", "ritz0"):
            target = repo / "projects" / "ritz" / name
            if target.is_dir():
                (ritz / name).symlink_to(target)
    listing = fixture_dir / PARITY_SOURCES
    if listing.is_file():
        for line in listing.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            src = repo / line
            if not src.is_dir():
                raise UsageError(f"{listing}: no package directory {src}")
            for rel in package_sources(repo, line):
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo / rel, dest, follow_symlinks=False)


def package_sources(repo: Path, package: str) -> list[str]:
    """The repo-relative paths of the files git would track under `package`.

    That is committed files plus untracked ones that are not ignored, so an
    uncommitted new source is included. Build outputs are ignored files, so a
    build that another test runs in the checkout at the same time (the
    package's `build/` tree, its top-level binary link) never reaches the
    copy. If it did, side A and side B could get different trees.
    """
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard", "--", package],
            check=True, capture_output=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        raise UsageError(f"cannot list the sources of {package}: {e}") from e
    return [p for p in out.decode().split("\0")
            if p and os.path.lexists(repo / p)]


def copy_fixture(fixture_dir: Path, base: Path) -> Path:
    """Copy the fixture's contents to <base>/ws and return that root.

    Both implementations get the same leaf name (`ws`), so nothing in their
    output depends on which copy it is.
    """
    root = base / "ws"
    try:
        shutil.copytree(fixture_dir, root)
    except OSError as e:
        raise UsageError(f"cannot copy fixture {fixture_dir}: {e}") from e
    return root


def snapshot(root: Path) -> dict[str, str]:
    """Relative path -> content hash, for every file under `root`.

    Symlinks record their target rather than being followed, so a produced
    link is compared as a link. Directories are structure, not content, and
    are implied by their files' paths.
    """
    tree: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                tree[rel] = "symlink:" + os.readlink(p)
            else:
                try:
                    tree[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError as e:
                    raise UsageError(f"cannot read produced file {p}: {e}") from e
    return tree


def normalise(text: str, root: Path, repo: Path, impls: list[Path]) -> str:
    # Longest first: the resolved path can contain the other as a prefix.
    root_paths = {str(root), os.path.realpath(root)}
    for p in sorted(root_paths, key=len, reverse=True):
        text = text.replace(p, "<ROOT>")
    repo_paths = {str(repo), os.path.realpath(repo)}
    for p in sorted(repo_paths, key=len, reverse=True):
        text = text.replace(p, "<REPO>")
    for p in sorted(
            {str(i) for i in impls} | {os.path.realpath(i) for i in impls},
            key=len, reverse=True):
        text = text.replace(p, "<IMPL>")
    return TIME_RE.sub("<TIME>", strip_timing(text))


def run_impl(cmd: list[str], root: Path, timeout: float,
             summary: bool = False) -> tuple[int, str, str]:
    env = os.environ.copy()
    # RZ_ROOT names the workspace root for rz0 (the parity harness
    # runs it against a fixture copy). Fixed formatting variables make the
    # comparison independent of the caller's terminal and locale. Both
    # implementations get the same environment.
    env.update({
        "RZ_ROOT": str(root),
        "COLUMNS": "80",
        "LINES": "24",
        "LC_ALL": "C",
        "LANG": "C",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
    })
    # A `test` sweep reads known-failures from the workspace copy; rz0
    # otherwise resolves it against the repository it runs from. Point both
    # at the fixture's list so a `test --all` case compares the same excuses.
    # The `build` cases must not: the native `build --all` carries no
    # known-failures gate (AGAST #5106), so a build excuse would xpass on one
    # side only.
    if summary:
        env["RITZ_KNOWN_FAILURES"] = str(root / "known-failures")
    # Each run gets its own empty object store. The native rz reports the
    # modules it takes from the shared store (`♻ N of M module object(s)
    # from the shared cache`) and rz0 has no such store, so a store shared
    # across runs makes B's output depend on which case ran before it (and,
    # under -j, on scheduling). A cold store per run compares the same work.
    with tempfile.TemporaryDirectory(prefix="parity-cas-") as cas:
        env["RITZ_CACHE_DIR"] = cas
        try:
            cp = subprocess.run(cmd, cwd=root, env=env, timeout=timeout,
                                capture_output=True, text=True,
                                errors="surrogateescape")
        except FileNotFoundError as e:
            raise UsageError(f"cannot run {cmd[0]}: {e}") from e
        except subprocess.TimeoutExpired as e:
            raise CaseTimeout(
                f"{' '.join(cmd)} timed out after {timeout:g}s") from e
    return cp.returncode, cp.stdout, cp.stderr


def project_names(out: str) -> list[str]:
    """The project names in a `list` listing, sorted and de-duplicated.

    Handles both layouts: the Python table (`Projects (N):`, then
    `  name  version  description`) and the Ritz plain list (`Projects:`,
    then `  name`, then `N projects found`).
    """
    names: set[str] = set()
    in_section = False
    started = False
    for line in out.splitlines():
        if not in_section:
            if PROJECTS_HEADER_RE.match(line):
                in_section = True
            continue
        if not started and not line.strip():
            continue          # blank line after the header
        started = True
        if not line.strip():
            break             # blank line ends the listing
        if PROJECT_COUNT_RE.match(line.strip()):
            break
        m = PROJECT_LINE_RE.match(line)
        if not m:
            break
        names.add(m.group(1))
    return sorted(names)


def advertised_commands(out: str) -> set[str]:
    return {c for c in SHARED_COMMANDS
            if re.search(rf"(?<![\w-]){re.escape(c)}(?![\w-])", out)}


def summary_lines(out: str) -> list[str]:
    """The lines of a `test` run a verdict is read from (see SUMMARY_RE)."""
    return [line for line in out.splitlines() if SUMMARY_RE.match(line)]


def unified(label: str, a: str, b: str) -> list[str]:
    return list(difflib.unified_diff(
        a.splitlines(keepends=True), b.splitlines(keepends=True),
        fromfile=f"A {label}", tofile=f"B {label}"))


def compare(case: Case, a: Run, b: Run) -> list[str]:
    """Return the failure report lines for one case; empty means it passed."""
    problems: list[str] = []

    if case.mode == "exact":
        if a.rc != b.rc:
            problems.append(f"  exit: A={a.rc} B={b.rc}")
        if a.out != b.out:
            problems.append("  stdout differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stdout", a.out, b.out))
        if a.err != b.err:
            problems.append("  stderr differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stderr", a.err, b.err))
        tree_a, tree_b = a.tree, b.tree
        if tree_a != tree_b:
            problems.append("  file tree differs:")
            for path in sorted(set(tree_a) - set(tree_b)):
                problems.append(f"    only in A: {path}")
            for path in sorted(set(tree_b) - set(tree_a)):
                problems.append(f"    only in B: {path}")
            for path in sorted(set(tree_a) & set(tree_b)):
                if tree_a[path] != tree_b[path]:
                    problems.append(
                        f"    content differs: {path} "
                        f"({tree_a[path][:12]} vs {tree_b[path][:12]})")

    elif case.mode == "projects":
        if a.rc != b.rc:
            problems.append(f"  exit: A={a.rc} B={b.rc}")
        if a.err != b.err:
            problems.append("  stderr differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stderr", a.err, b.err))
        names_a, names_b = project_names(a.out), project_names(b.out)
        if not names_a or not names_b:
            problems.append(
                f"  empty project listing: A={names_a!r} B={names_b!r}")
        elif names_a != names_b:
            problems.append(f"  project set: A={names_a} B={names_b}")

    elif case.mode in ("build", "rebuild"):
        if a.rc != b.rc:
            problems.append(f"  exit: A={a.rc} B={b.rc}")
        out_a = PRODUCER_BUILD_RE.sub("", a.out)
        out_b = PRODUCER_BUILD_RE.sub("", b.out)
        err_a = PRODUCER_BUILD_RE.sub("", a.err)
        err_b = PRODUCER_BUILD_RE.sub("", b.err)
        if out_a != out_b:
            problems.append("  stdout differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stdout", out_a, out_b))
        if err_a != err_b:
            problems.append("  stderr differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stderr", err_a, err_b))
        tree_a, tree_b = a.tree, b.tree
        if tree_a != tree_b:
            problems.append("  file tree differs:")
            for path in sorted(set(tree_a) - set(tree_b)):
                problems.append(f"    only in A: {path}")
            for path in sorted(set(tree_b) - set(tree_a)):
                problems.append(f"    only in B: {path}")
            for path in sorted(set(tree_a) & set(tree_b)):
                if tree_a[path] != tree_b[path]:
                    problems.append(
                        f"    content differs: {path} "
                        f"({tree_a[path][:12]} vs {tree_b[path][:12]})")

    elif case.mode == "help":
        if a.rc != b.rc:
            problems.append(f"  exit: A={a.rc} B={b.rc}")
        if a.err != b.err:
            problems.append("  stderr differs:")
            problems.extend("    " + l.rstrip("\n")
                            for l in unified("stderr", a.err, b.err))
        want = set(SHARED_COMMANDS)
        seen_a, seen_b = advertised_commands(a.out), advertised_commands(b.out)
        if seen_a != want:
            problems.append(
                f"  A help does not advertise {sorted(want - seen_a)}")
        if seen_b != want:
            problems.append(
                f"  B help does not advertise {sorted(want - seen_b)}")

    elif case.mode == "summary":
        if a.rc != b.rc:
            problems.append(f"  exit: A={a.rc} B={b.rc}")
        lines_a, lines_b = summary_lines(a.out), summary_lines(b.out)
        if lines_a != lines_b:
            problems.append("  summary lines differ:")
            problems.extend(
                "    " + line.rstrip("\n")
                for line in unified("summary",
                                    "".join(l + "\n" for l in lines_a),
                                    "".join(l + "\n" for l in lines_b)))

    return problems


def run_build_case(cmd: list[str], argv: list[str], fixture_dir: Path,
                   root: Path, repo: Path, timeout: float,
                   again: bool = False) -> Run:
    """One build run in `root`, which is recreated at the same path each time.
    With `again` the command runs twice and the second run is the result."""
    prepare_build_root(fixture_dir, root, repo)
    rc, out, err = run_impl(cmd + argv, root, timeout)
    if again:
        rc, out, err = run_impl(cmd + argv, root, timeout)
    return Run(rc, normalise(out, root, repo, [Path(cmd[0])]),
               normalise(err, root, repo, [Path(cmd[0])]),
               snapshot(root))


def run_case(case: Case, cmd_a: list[str], cmd_b: list[str], fixtures: Path,
             repo: Path, impls: list[Path],
             timeout: float) -> tuple[Case, list[str], float]:
    """Run one case through both implementations and compare them.

    Returns the case, its failure report (empty when it passed) and its wall
    time in seconds."""
    t0 = time.monotonic()
    try:
        problems = compare_case(case, cmd_a, cmd_b, fixtures, repo, impls,
                                timeout)
    except CaseTimeout as e:
        problems = [f"  {e}"]
    return case, problems, time.monotonic() - t0


def compare_case(case: Case, cmd_a: list[str], cmd_b: list[str],
                 fixtures: Path, repo: Path, impls: list[Path],
                 timeout: float) -> list[str]:
    """The failure report of one case; empty when the runs agree."""
    fixture_dir = fixtures / case.fixture
    if case.mode in ("build", "rebuild"):
        again = case.mode == "rebuild"
        base = Path(tempfile.mkdtemp(prefix=f"parity-{case.name}-"))
        try:
            root = base / "ws"
            run_a = run_build_case(cmd_a, case.argv, fixture_dir, root,
                                   repo, timeout, again)
            run_b = run_build_case(cmd_b, case.argv, fixture_dir, root,
                                   repo, timeout, again)
            problems = compare(case, run_a, run_b)
        finally:
            shutil.rmtree(base, ignore_errors=True)
    else:
        base_a = Path(tempfile.mkdtemp(prefix=f"parity-{case.name}-a-"))
        base_b = Path(tempfile.mkdtemp(prefix=f"parity-{case.name}-b-"))
        try:
            root_a = copy_fixture(fixture_dir, base_a)
            root_b = copy_fixture(fixture_dir, base_b)
            summary = case.mode == "summary"
            rc_a, out_a, err_a = run_impl(cmd_a + case.argv, root_a,
                                          timeout, summary)
            rc_b, out_b, err_b = run_impl(cmd_b + case.argv, root_b,
                                          timeout, summary)
            run_a = Run(rc_a,
                        normalise(out_a, root_a, repo, impls),
                        normalise(err_a, root_a, repo, impls),
                        snapshot(root_a))
            run_b = Run(rc_b,
                        normalise(out_b, root_b, repo, impls),
                        normalise(err_b, root_b, repo, impls),
                        snapshot(root_b))
            problems = compare(case, run_a, run_b)
        finally:
            shutil.rmtree(base_a, ignore_errors=True)
            shutil.rmtree(base_b, ignore_errors=True)
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="run one rz command through two implementations and diff them")
    ap.add_argument("impl_a", metavar="IMPL_A",
                    help="reference implementation command line, e.g. ./rz")
    ap.add_argument("impl_b", metavar="IMPL_B",
                    help="candidate implementation command line, e.g. rz")
    ap.add_argument("--cases", type=Path, default=HERE / "parity-cases.txt")
    # Fixtures live beside test/, not inside it: build_testrun discovers
    # every *.ritz under a package's test/ directory, and the fixture has a
    # deliberately failing test.
    ap.add_argument("--fixtures", type=Path,
                    default=HERE.parent / "testdata" / "fixtures")
    ap.add_argument("--filter", default=None,
                    help="only run cases whose name contains this")
    ap.add_argument("--timeout", type=float, default=300.0,
                    help="seconds per run (default 300)")
    ap.add_argument("-j", "--jobs", type=int, default=1,
                    help="cases to run at once (default 1)")
    ap.add_argument("--list", action="store_true", help="list cases and exit")
    args = ap.parse_args(argv)

    try:
        cmd_a = resolve_impl(args.impl_a)
        cmd_b = resolve_impl(args.impl_b)
        cases = parse_cases(args.cases)
    except UsageError as e:
        print(f"parity: {e}", file=sys.stderr)
        return 2

    if args.jobs < 1:
        print("parity: -j must be at least 1", file=sys.stderr)
        return 2
    if args.filter:
        cases = [c for c in cases if args.filter in c.name]
    if args.list:
        for c in cases:
            print(f"{c.name} {c.fixture} {c.mode} {' '.join(c.argv)}")
        return 0
    if not cases:
        print(f"parity: no cases match filter {args.filter!r}", file=sys.stderr)
        return 2

    repo = args.cases.resolve().parents[3]
    impls = [Path(cmd_a[0]), Path(cmd_b[0])]

    for case in cases:
        if not (args.fixtures / case.fixture).is_dir():
            print(f"parity: {case.name}: no fixture "
                  f"{args.fixtures / case.fixture}", file=sys.stderr)
            return 2

    # Every case runs in its own temporary directories, so cases can run at
    # once. The slow ones (builds, real packages first) start first; each
    # report prints whole, with its time, as its case finishes.
    order = sorted(cases, key=lambda c: (c.mode not in ("build", "rebuild"),
                                         c.fixture != "build-real"))
    failures = 0
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        running = [pool.submit(run_case, case, cmd_a, cmd_b, args.fixtures,
                               repo, impls, args.timeout) for case in order]
        try:
            for done in as_completed(running):
                case, problems, secs = done.result()
                if problems:
                    failures += 1
                    print(f"FAIL: {case.name} ({case.mode}) "
                          f"{' '.join(case.argv)} [{secs:.1f}s]")
                    for line in problems:
                        print(line)
                else:
                    print(f"ok: {case.name} ({case.mode}) [{secs:.1f}s]")
                sys.stdout.flush()
        except UsageError as e:
            for f in running:
                f.cancel()
            print(f"parity: {e}", file=sys.stderr)
            return 2

    print(f"parity: {len(cases) - failures}/{len(cases)} passed in "
          f"{time.monotonic() - t0:.1f}s, {args.jobs} at once")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
