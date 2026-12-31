#!/usr/bin/env python3
"""compiler_closure.py -- did a change reach ritz1's build closure? (AGAST #5903)

The compiler gate (the ritz0 unit suite, ritz1's unit suites, `make
matrix-full`, the three-way differential and the enum-layout differential)
proves the compilers.  A train that leaves every compiler input
byte-identical cannot change what it proves, so it need not pay for it
again.  This module names those inputs and keys them by content, at any
commit:

  * ritz1's build closure: every file under ritz1/, the ritzlib modules
    ritz1/src imports (transitively, resolved as ritz1/mkdeps.py resolves
    them for make), and the shared runtime and grammar;
  * ritz0: every file under ritz0/ (its sources and its test suite) and
    the build system beside it (every projects/ritz/*.py, the Makefile),
    which holds every file ritz0's entry points import outside ritz0/
    (compiler_identity.ritz0_sources: cas.py, build_pipeline.py, ...; a
    test pins it) and which its suite drives;
  * the compiler gate's own corpus and harness: projects/ritz/test (the
    matrix), projects/ritz/examples (the differential corpus),
    scripts/regression.sh and tools/run_regression_matrix.py, and the
    pinned Python dependencies.

The key is a sha256 over each file's path and git blob id.  A ritzlib
module ritz1 does not import, a tool, a doc or a package outside
projects/ritz leaves it alone; anything in the list above moves it.  The
comparison is of the two commits' own closures, so an import that pulls a
new ritzlib module into ritz1 changes the key too.

One function, `decide`, is the whole rule, and every caller asks it: the
gate (tools/ci_local.py skips COMPILER_STEPS on an unchanged closure), a
room's smoke plan (smoke-plan.sh: a package under all three compilers,
`parity:`, only when the closure changed, #5656) and the merge train's
planning (train.sh: a car that changes the closure rides a compiler train).
It fails safe: no base, a base or tip git cannot resolve, or any error
says "changed".  RZ_GATE_COMPILER=1 says "changed" whatever the diff
(a bug hunt, a language-standard change).

Two refinements (AGAST #6776).  ritz0's own key (`ritz0_key`: ritz0/, the
build system, the runtime and grammar) is the slice of the closure the
ritz0 OS image needs a new proof for; a ritz1 or ritzlib change leaves it
alone.  And `decide(..., ledger=...)`, the CLI's `--proven`, counts a tip
whose key tools/compiler_ledger.py has proven (a gate passed every compiler
suite at it) as unchanged: planning then treats a car the gate need not
re-prove as no compiler car.


    compiler_closure.py [--tip <rev>] [--proven] <base>
                                               print the verdict; exit 0 =
                                               unchanged (or proven, with
                                               --proven), 1 = changed,
                                               2 = usage
    compiler_closure.py key [<rev>]            print <rev>'s key (HEAD)
    compiler_closure.py ritz0-outside [<rev>...]
                                               print the files ritz0 imports
                                               from outside ritz0/ at any of
                                               the revs (HEAD), one per line
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compiler_ledger  # noqa: E402

TOOLS_DIR = Path(__file__).resolve().parent
RITZ_DIR = TOOLS_DIR.parent
REPO_ROOT = TOOLS_DIR.parents[2]

RITZ = "projects/ritz"

# Trees whose every file is a compiler input.
WHOLE_ROOTS = (
    f"{RITZ}/ritz0",
    f"{RITZ}/ritz1",
    f"{RITZ}/runtime",
    f"{RITZ}/grammars",
    f"{RITZ}/test",
    f"{RITZ}/examples",
    f"{RITZ}/scripts/regression.sh",
    f"{RITZ}/tools/run_regression_matrix.py",
    f"{RITZ}/requirements.lock",
    f"{RITZ}/Makefile",
)


# ritz0's own inputs, a subset of the above plus the build system: what the
# ritz0 OS image needs a new proof for.  ritzlib is not one: a ritzlib
# module ritz0 cannot compile is userland, proven under ritz1.
RITZ0_ROOTS = (
    f"{RITZ}/ritz0",
    f"{RITZ}/runtime",
    f"{RITZ}/grammars",
    f"{RITZ}/requirements.lock",
    f"{RITZ}/Makefile",
)


def _build_system(path: str) -> bool:
    """projects/ritz/*.py: build.py and the modules it splits into, which
    the ritz0 suite drives, not only those ritz0's entry points import."""
    rest = path.removeprefix(f"{RITZ}/")
    return rest != path and "/" not in rest and rest.endswith(".py")

RITZ1_SRC = f"{RITZ}/ritz1/src"
RITZLIB = f"{RITZ}/ritzlib"

# What the import walk reads at a commit: ritz1's sources and ritzlib.
# The rest is listed from git.
EXTRACT_DIRS = (RITZ1_SRC, RITZLIB)

# The forcing switch: the full compiler gate whatever the diff.
FORCE_ENV = "RZ_GATE_COMPILER"


@dataclass
class Decision:
    """Whether a change moved the compiler closure.

    `changed` False means the tip's closure key equals the base's, so the
    compiler steps would prove nothing new.  `lines[0]` is the verdict and
    names both keys; the rest name the paths that differ."""

    changed: bool
    lines: list[str] = field(default_factory=list)
    # The tip and its keys, when both commits were keyed; None on any doubt.
    tip_sha: str | None = None
    tip_key: str | None = None
    ritz0_key: str | None = None
    # Whether ritz0's own key moved from the base: True on any doubt.
    ritz0_moved: bool = True
    # The closure's paths that differ from the base, when they are known
    # (a changed closure keyed at both commits); None on any doubt.
    moved: list[str] | None = None


@dataclass(frozen=True)
class Keys:
    """A commit and its two keys, for the ledger."""

    sha: str
    closure: str
    ritz0: str


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str, binary: bool = False):
    out = subprocess.run(["git", "-C", str(repo), *args],
                         check=True, capture_output=True).stdout
    return out if binary else out.decode()


def _resolve(repo: Path, rev: str) -> str:
    return _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()


def closure_paths(tree: Path) -> set[str]:
    """Repo-relative paths of ritz1's sources and the ritzlib modules they
    import, in the checkout at `tree`.  `closure_key` adds WHOLE_ROOTS and
    the build system from git."""
    tree = tree.resolve()
    found: set[str] = set()

    def rel(p: Path) -> str:
        return p.resolve().relative_to(tree).as_posix()

    src = tree / RITZ1_SRC
    if src.is_dir():
        # One walk from every source, resolved as make's .d files are.
        mkdeps = _load("mkdeps_5903", RITZ_DIR / "ritz1" / "mkdeps.py")
        search = [tree / RITZ]
        todo = [p.resolve() for p in src.rglob("*.ritz")]
        seen = set(todo)
        while todo:
            cur = todo.pop()
            found.add(rel(cur))
            for name in mkdeps.IMPORT_RE.findall(cur.read_text(errors="replace")):
                dep = mkdeps.resolve(name.split("."), cur, search)
                if dep is not None and dep not in seen:
                    seen.add(dep)
                    todo.append(dep)
    return found


def _extract(repo: Path, commit: str, blobs: dict[str, str], dest: Path) -> None:
    """Unpack what the closure walk reads of `commit` into `dest`.  `git
    archive` refuses a pathspec that matches nothing, so each is passed
    only when `blobs` (the commit's files) has one under it."""
    _unpack(repo, commit, dest,
            [f"{d}/" for d in EXTRACT_DIRS if any(_under(p, d) for p in blobs)])


def _unpack(repo: Path, commit: str, dest: Path, spec: list[str]) -> None:
    """Unpack the files of `commit` that `spec` matches into `dest`."""
    if not spec:
        return
    data = _git(repo, "archive", "--format=tar", commit, "--", *spec, binary=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")


def _blobs(repo: Path, commit: str) -> dict[str, str]:
    """{path: blob id} of every file under projects/ritz at `commit`."""
    out = _git(repo, "ls-tree", "-r", "-z", commit, "--", f"{RITZ}/", binary=True)
    blobs = {}
    for entry in out.split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            blobs[path.decode()] = meta.split()[2].decode()
    return blobs


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def _key(label: bytes, files: dict[str, str]) -> str:
    h = hashlib.sha256(label)
    for p, blob in files.items():
        h.update(f"{p} {blob}\n".encode())
    return h.hexdigest()[:16]


def closure_key(repo: Path, commit: str) -> tuple[str, dict[str, str]]:
    """(key, {path: blob id}) of the compiler closure at `commit`."""
    blobs = _blobs(repo, commit)
    with tempfile.TemporaryDirectory(prefix="compiler-closure-") as tmp:
        _extract(repo, commit, blobs, Path(tmp))
        paths = closure_paths(Path(tmp))
    paths.update(p for p in blobs if any(_under(p, r) for r in WHOLE_ROOTS)
                 or _build_system(p))
    files = {p: blobs[p] for p in sorted(paths) if p in blobs}
    return _key(b"compiler-closure\n", files), files


def ritz0_outside(repo: Path, rev: str) -> set[str]:
    """Repo-relative paths ritz0's entry points import from outside ritz0/ at
    `rev` (cas.py, manifest.py, ...).  With ritz0/ itself they are what
    compiler_identity.hash_ritz0_sources hashes, so an edit to one moves the
    hash projects/rz/test/test_build_closure.ritz pins."""
    commit = _resolve(repo, rev)
    identity = _load("compiler_identity_7582", RITZ_DIR / "ritz0" / "compiler_identity.py")
    has_python = any(p.endswith(".py") for p in _blobs(repo, commit))
    with tempfile.TemporaryDirectory(prefix="ritz0-outside-") as tmp:
        tree = Path(tmp).resolve()
        _unpack(repo, commit, tree, [f":(glob){RITZ}/**/*.py"] if has_python else [])
        found = {p.relative_to(tree).as_posix()
                 for p in identity.ritz0_sources(tree / RITZ / "ritz0")}
    return {p for p in found if not _under(p, f"{RITZ}/ritz0")}


def _ritz0_files(blobs: dict[str, str]) -> dict[str, str]:
    return {p: b for p, b in sorted(blobs.items())
            if any(_under(p, r) for r in RITZ0_ROOTS) or _build_system(p)}


def ritz0_key(repo: Path, commit: str) -> str:
    """The key of ritz0's own inputs at `commit` (RITZ0_ROOTS)."""
    return _key(b"ritz0\n", _ritz0_files(_blobs(repo, _resolve(repo, commit))))


def keys(repo: Path, rev: str = "HEAD") -> Keys:
    """`rev`'s commit and both its keys."""
    sha = _resolve(repo, rev)
    return Keys(sha, closure_key(repo, sha)[0], ritz0_key(repo, sha))


def decide(repo: Path, base: str | None, tip: str = "HEAD",
           ledger: compiler_ledger.Ledger | None = None) -> Decision:
    """Has the compiler closure changed from `base` to `tip`?  Any doubt
    says it has.  With a `ledger`, a tip whose key a gate has proven
    (compiler_ledger.SUITES at train tier or above) has not."""
    def changed(line: str) -> Decision:
        return Decision(True, [f"compiler closure changed: {line}"])

    if os.environ.get(FORCE_ENV) == "1":
        return changed(f"{FORCE_ENV}=1 forces the full compiler gate")
    if not base:
        return changed("no diff base given")
    try:
        base_sha, tip_sha = _resolve(repo, base), _resolve(repo, tip)
    except (subprocess.CalledProcessError, OSError) as e:
        return changed(f"base {base!r} or tip {tip!r} does not resolve ({e})")
    try:
        base_key, base_files = closure_key(repo, base_sha)
        tip_key, tip_files = closure_key(repo, tip_sha)
        base_r0, tip_r0 = ritz0_key(repo, base_sha), ritz0_key(repo, tip_sha)
    except Exception as e:  # noqa: BLE001 -- any failure must run the gate
        return changed(f"could not key the closure ({type(e).__name__}: {e})")

    known = dict(tip_sha=tip_sha, tip_key=tip_key, ritz0_key=tip_r0,
                 ritz0_moved=tip_r0 != base_r0)
    pair = f"{tip_key} at {tip_sha[:12]}, {base_key} at base {base_sha[:12]}"
    if tip_key == base_key:
        line = f"compiler closure unchanged: {pair} ({len(tip_files)} files)"
        return Decision(False, [line], **known)
    proof = ledger.find(tip_key, [compiler_ledger.SUITES], "train") if ledger else None
    if proof is not None:
        line = f"compiler closure {tip_key} proven at {proof.sha[:7]} ({proof.date[:10]})"
        return Decision(False, [line, f"  ({pair}; tools/compiler_ledger.py)"], **known)
    moved = sorted(p for p in base_files.keys() | tip_files.keys()
                   if base_files.get(p) != tip_files.get(p))
    return Decision(True, [f"compiler closure changed: {pair}",
                           *(f"  in the closure: {p}" for p in moved)], moved=moved, **known)


USAGE = ("usage: compiler_closure.py [--repo <dir>] [--tip <rev>] [--proven] <base>"
         " | [--repo <dir>] key [<rev>]"
         " | [--repo <dir>] ritz0-outside [<rev>...]")


def main(argv: list[str], repo: Path | None = None) -> int:
    """The CLI (module docstring).  `--repo` names the checkout to judge,
    by default the one this file lives in."""
    repo = REPO_ROOT if repo is None else repo
    args = argv[1:]
    tip = "HEAD"
    proven = False
    while args[:1] in (["--repo"], ["--tip"], ["--proven"]) and len(args) >= 2:
        if args[0] == "--proven":
            proven, args = True, args[1:]
            continue
        if args[0] == "--repo":
            repo = Path(args[1])
        else:
            tip = args[1]
        args = args[2:]
    if args[:1] == ["key"] and len(args) <= 2:
        rev = args[1] if len(args) == 2 else "HEAD"
        print(closure_key(repo, _resolve(repo, rev))[0])
        return 0
    if args[:1] == ["ritz0-outside"]:
        for p in sorted(set().union(*(ritz0_outside(repo, r) for r in args[1:] or ["HEAD"]))):
            print(p)
        return 0
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    ledger = compiler_ledger.load(repo) if proven else None
    decision = decide(repo, args[0], tip, ledger=ledger)
    if ledger and ledger.lines:
        print("\n".join(ledger.lines), file=sys.stderr)
    print("\n".join(decision.lines))
    return 1 if decision.changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
