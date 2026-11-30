#!/usr/bin/env python3
"""Fail on ritz0 modules that production cannot reach (AGAST #1822).

ritz0/ once carried ~15k dead lines: a Phase 3 mixin rewrite never wired in, a
generated parser and its adapter, and a copy of the struct layout code that 13
tests covered while production ran the other copy.  Nothing noticed, because a
dead module still parses, still imports, and can still have passing tests.

The rule: every non-test `.py` under ritz0/ must be reachable from a production
root.  The roots are ENTRY_POINTS plus whatever non-test code outside ritz0/
imports (build.py, cache.py, tools/, scripts/).

This is reachability, not "has an importer": two orphans importing each other
each have one.  Test modules are never roots, so a test cannot keep the code it
tests alive.  Imports are read from the AST, so a commented-out import does not
count and one inside a function does.

Also rejects tracked editor and merge backups (*.orig, *.old) and tracked ELF
binaries anywhere under projects/ritz, which no import graph would see.  The ELF
check covered only ritz0/ until AGAST #3447 found ritz1/ritz1_new tracked.

The same rule covers ritzlib/ (AGAST #3913): every ritzlib module must be
reachable from a non-test .ritz file anywhere in the repo, through `import
ritzlib.x` lines.  #1859 found crt0, entry, meta, async.ritz and lang/* kept
alive only by docs and tests.  RITZLIB_ALLOWLIST names the exceptions.

Runs in `make tools-unit` through test_check_liveness.py::test_real_tree_is_live.
"""

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

RITZ0 = "ritz0"

# ritz0 modules that nothing imports by a name this tool can see, each with the
# reason it stays.  Keep this short: an entry here switches the check off for
# that module and for everything it imports.
ENTRY_POINTS = {
    "ritz0.py": "the compiler CLI; build.py runs it as a script",
    "list_deps.py": "build.py runs it as a script",
    "test_runner.py": "build.py loads it with importlib; not a test despite the name",
    "conftest.py": "pytest loads it",
    "harness/spawn_guard.py": "pytest plugin; conftest.py names it in pytest_plugins",
    "harness/warnings_gate.py": "pytest plugin; conftest.py names it in pytest_plugins (#5011)",
    "cost_meter.py": "pytest plugin; conftest.py names it in pytest_plugins",
    "only_files.py": "pytest plugin; conftest.py names it in pytest_plugins",
    "read_guard.py": "pytest plugin; conftest.py names it in pytest_plugins",
    "harness/shellcheck_tool.py": "test harness: the pinned shellcheck, imported only by tests (#4360)",
    "harness/tracked.py": "test harness: tracked files for the ratchets, imported only by tests (#4672)",
}

# Directories under ritz0/ that are sys.path roots of their own: a module in
# one is imported by its bare name.  harness/ holds the pytest harness, kept
# out of the compiler hash (AGAST #3915); conftest.py puts it on sys.path.
SYS_PATH_SUBDIRS = ("harness",)

# Non-test Python outside ritz0/ that runs with ritz0/ on sys.path.  "" is the
# project root itself, non-recursively.
EXTERNAL_DIRS = ("", "tools", "scripts")

# ritzlib modules (paths under ritzlib/) that no production code imports, each
# with the reason it stays.  An entry that gains a production importer is
# reported, so this list cannot outlive its reasons.
RITZLIB_ALLOWLIST = {
    "fmt/line.ritz": "LineBuf, a public format_into sink for building a line "
                     "piecewise; #5054 made plain print write once, so only its "
                     "test and docs name it now",
    "url.ritz": "the RFC 3986 URL type for grab's HTTP client (epic #5167); "
                "its first production importer lands with grab",
    "base64.ritz": "RFC 4648 base64 for HTTP Basic auth, data: URLs and "
                   "PEM/JSON tooling (AGAST #5246); its first production "
                   "importers are grab and Deckard, and cryptosec after S1",
    "hex.ritz": "hex for byte dumps and wire tooling (AGAST #5246); its first "
                "production importers land with grab and Deckard",
    "confined.ritz": "the ConfinedRoot untrusted-path walk (AGAST #5199); its "
                     "first production importers are the archive and checkout "
                     "writers (squeeze, Deckard), landed after this module",
    "heap.ritz": "BinaryHeap, the H1 priority queue (epic #5191); its "
                 "production importers (Deckard's history walk, timer queues) "
                 "land with those tasks",
    "tty.ritz": "terminal detection and the colour policy for Deckard's "
                "log/diff, rz and ritz-lsp diagnostics (AGAST #5248); its "
                "first production importers land with them",
    "pager.ritz": "the pager for Deckard's log/diff (AGAST #5248); its first "
                  "production importer lands with Deckard",
    "fs/walk.ritz": "the sorted recursive directory walk (AGAST #5241) for "
                    "Deckard's status/add, rz's source walk and Buddhafinger's "
                    "file picker; its first production importer lands with Deckard",
    "shlex.ritz": "POSIX shell word splitting and quoting for Deckard's "
                  "core.editor/core.pager and `!`-alias command lines, and "
                  "Rythoz's shlex (AGAST #5244, epic #5181); its first "
                  "production importer lands with Deckard",
    "rc.ritz": "Rc/Weak shared ownership for Deckard's shared pack mappings, "
               "interpreter host objects and Tempest/iris parent back-links "
               "(AGAST #5247); its first production importer lands with them",
    "intern.ritz": "the string interner for z8 identifiers and Rythoz names "
                   "(AGAST #5206, epic #5183); its first production importer "
                   "lands with z8",
    "indexmap.ritz": "the insertion-ordered map for Deckard's config and "
                     "Buddhafinger's registers (#5207); its first production "
                     "importer lands with them",
    "deque.ritz": "VecDeque, the growable double-ended queue (epic #5183); its "
                  "first production importers are z8's job and microtask queues "
                  "and Deckard's breadth-first history walks",
    "arena.ritz": "the typed generational arena for z8's and Rythoz's syntax "
                  "trees and Deckard's commit graph (#5183); its first "
                  "production importer lands with them",
    "btree.ritz": "the ordered map and set for Deckard's tree entries, "
                  "references in order and index (BT1, AGAST #5228); its first "
                  "production importer lands with Deckard",
    "unicode/grapheme.ritz": "UAX #29 extended grapheme clusters for "
                             "Buddhafinger's cursor and Deckard's columns (#5253, "
                             "epic #5183); their first importers land with them",
    "unicode/width.ritz": "terminal cell widths for Buddhafinger's cursor and "
                          "Deckard's diff/stat alignment (#5253, epic #5183); "
                          "their first importers land with them",
    "bigint.ritz": "general-purpose arbitrary-precision integers for Rythoz "
                   "(epic #5182); its first production importer lands with Rythoz",
    "rand.ritz": "seedable PRNGs for Rythoz's random module, z8's Math.random "
                 "and the fuzzer (AGAST #5237); their first importers land with "
                 "those tasks",
    "utf16.ritz": "UTF-16 units and WTF-8 for z8 and ritz-lsp (epic #5183); "
                  "its first production importer lands with them",
    "datetime.ritz": "civil-time conversion for Deckard and grab (epic #5188); "
                     "its first production importers land with them",
    "math/exp.ritz": "the f64 exp/log API; its first production importer "
                     "lands with the interpreters",
    "math/pow.ritz": "the f64 x^y API; its first production importer "
                     "lands with the interpreters",
    "bitset.ritz": "BitSet, the word-packed set (AGAST #5227); its first "
                   "production importers are Rythoz's cycle collector and z8's "
                   "heap (epics #5182, #5183)",
    "math/trig.ritz": "the f64 trig API; its first production importer "
                      "lands with the interpreters",
    "math/hyperbolic.ritz": "the f64 hyperbolic API; its first production "
                            "importer lands with the interpreters",
    "fs/temp.ritz": "TempDir/TempFile scratch paths (AGAST #5242); its first "
                    "production importers are Deckard's checkout (epic #5181) "
                    "and squeeze, landing with them",
    "crc32.ritz": "the shared CRC-32 and CRC-32C checksums for Deckard's pack "
                  "index v2, gzip and zip (AGAST #5236); the callers migrate "
                  "in follow-up cards, since squeeze and cryptosec have rooms "
                  "running",
    "fs/atomic.ritz": "the LockFile and write_atomic replacement for Deckard's "
                      "refs, index and config (epic #5190); its first production "
                      "importer lands with Deckard",
}

# A `.ritz` file with one of these as a directory component, or named test_*,
# is a test: it cannot keep a ritzlib module alive.
RITZ_TEST_DIRS = {"test", "tests"}
# Archived or snapshotted code is not production either.  Matches a path
# component named archive (archive/, docs/archive/) or this prefix.
RITZ_EXCLUDED_PREFIXES = ("projects/larb/review/",)

# `import ritzlib.a.b`, `pub import ...`, with or without `{ items }` / `as x`.
# Anchored at line start, so `# import ritzlib.x` in a comment does not count.
RITZLIB_IMPORT = re.compile(r"^[ \t]*(?:pub[ \t]+)?import[ \t]+ritzlib((?:\.\w+)+)", re.MULTILINE)

BACKUP_SUFFIXES = (".orig", ".old")
ELF_MAGIC = b"\x7fELF"


def project_files(root, untracked=True):
    """Project files as relative POSIX paths, ignored build output excluded.

    With `untracked`, an orphan fails before it is ever `git add`ed.  Strays
    are checked on tracked files only: a local binary is not yet the tree's
    problem, and a test may be writing one.
    """
    extra = ["--others", "--exclude-standard"] if untracked else []
    out = subprocess.run(
        ["git", "ls-files", "--cached", *extra],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout
    return sorted(f for f in out.splitlines() if (Path(root) / f).is_file())


def _is_test(rel):
    name = PurePosixPath(rel).name
    return name.startswith("test_") and name != "test_runner.py"


def _module_name(rel):
    """`ritz0/emitter/fn_cache.py` -> `emitter.fn_cache`; a package's
    `__init__.py` takes the package's name."""
    parts = PurePosixPath(rel).relative_to(RITZ0).with_suffix("").parts
    if len(parts) > 1 and parts[0] in SYS_PATH_SUBDIRS:
        parts = parts[1:]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_external_production(rel):
    path = PurePosixPath(rel)
    if path.suffix != ".py" or _is_test(rel):
        return False
    if len(path.parts) == 1:
        return "" in EXTERNAL_DIRS
    return path.parts[0] != RITZ0 and path.parts[0] in EXTERNAL_DIRS


def _imported_names(root, rel, package):
    """Every dotted name `rel` imports, with each parent package.

    `package` is the importing module's package, for relative imports.  `from
    a import b` yields `a.b` too, since b may be a submodule; a name that isn't
    a module simply matches nothing.
    """
    source = (Path(root) / rel).read_text(encoding="utf-8")
    names = set()
    for node in ast.walk(ast.parse(source, filename=rel)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                keep = len(package) - (node.level - 1)
                base = ".".join(package[:max(keep, 0)] + ([base] if base else []))
            names.add(base)
            names.update(f"{base}.{alias.name}".lstrip(".") for alias in node.names)
    parents = set()
    for name in names:
        parts = name.split(".")
        parents.update(".".join(parts[:i]) for i in range(1, len(parts)))
    return names | parents


def find_orphans(root, files):
    """Paths under ritz0/ that no production root reaches, sorted.

    A listed entry point with no file is reported too: a stale list would
    otherwise keep vouching for a module that has gone.
    """
    modules = {}
    for rel in files:
        if rel.startswith(f"{RITZ0}/") and rel.endswith(".py") and not _is_test(rel):
            parts = PurePosixPath(rel).parts
            if "test" not in parts[1:-1]:
                modules[_module_name(rel)] = rel

    def package_of(rel):
        parts = list(PurePosixPath(rel).relative_to(RITZ0).parent.parts)
        return parts[1:] if parts[:1] and parts[0] in SYS_PATH_SUBDIRS else parts

    entries = [f"{RITZ0}/{entry}" for entry in ENTRY_POINTS]
    missing = [e for e in entries if e not in files]

    pending = [_module_name(e) for e in entries if e not in missing]
    for rel in files:
        if _is_external_production(rel):
            pending.extend(_imported_names(root, rel, []) & modules.keys())

    live = set()
    while pending:
        module = pending.pop()
        if module in live:
            continue
        live.add(module)
        rel = modules[module]
        pending.extend(_imported_names(root, rel, package_of(rel)) & modules.keys())

    orphans = [rel for name, rel in modules.items() if name not in live]
    return sorted(orphans) + [f"{e} (listed entry point is missing)" for e in missing]


def repo_root(root):
    """The git toplevel containing `root` (ritzlib's importers span the repo)."""
    return Path(subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip())


def ritzlib_dir(root, repo):
    """`root`'s ritzlib/ as a POSIX path relative to `repo`."""
    rel = Path(root).resolve().relative_to(Path(repo).resolve())
    return (PurePosixPath(rel.as_posix()) / "ritzlib").as_posix()


def _is_ritz_test(rel):
    path = PurePosixPath(rel)
    return path.name.startswith("test_") or bool(RITZ_TEST_DIRS & set(path.parts[:-1]))


def _is_ritz_excluded(rel):
    return "archive" in PurePosixPath(rel).parts[:-1] or rel.startswith(RITZ_EXCLUDED_PREFIXES)


def _ritzlib_imports(root, rel):
    """Dotted names after `ritzlib.` that `rel` imports: {"sys", "async.tasks"}."""
    text = (Path(root) / rel).read_text(encoding="utf-8", errors="replace")
    return {m.lstrip(".") for m in RITZLIB_IMPORT.findall(text)}


def find_ritzlib_orphans(repo, files, lib, allow=None):
    """Modules under `lib` that no non-test .ritz file in `files` reaches.

    `files` are relative to `repo`; `lib` is ritzlib/'s path in it.  `allow`
    (default RITZLIB_ALLOWLIST) maps lib-relative paths to reasons: those
    modules are roots.  An allowlisted module that is missing, or that
    production reaches anyway, is reported as a stale entry.
    """
    allow = RITZLIB_ALLOWLIST if allow is None else allow
    prefix = f"{lib}/"
    modules = {}
    for rel in files:
        if rel.startswith(prefix) and rel.endswith(".ritz"):
            inner = PurePosixPath(rel[len(prefix):])
            if inner.parts[0] not in RITZ_TEST_DIRS:
                modules[".".join(inner.with_suffix("").parts)] = rel

    pending = []
    for rel in files:
        if (rel.endswith(".ritz") and not rel.startswith(prefix)
                and not _is_ritz_test(rel) and not _is_ritz_excluded(rel)):
            pending.extend(_ritzlib_imports(repo, rel))
    production = set(pending) & modules.keys()

    def reach(start):
        live, todo = set(), list(start)
        while todo:
            module = todo.pop()
            if module in live or module not in modules:
                continue
            live.add(module)
            todo.extend(_ritzlib_imports(repo, modules[module]))
        return live

    live_without_allow = reach(production)
    allowed = {".".join(PurePosixPath(a).with_suffix("").parts) for a in allow}
    live = reach(production | (allowed & modules.keys()))

    report = sorted(rel for name, rel in modules.items() if name not in live)
    for entry in sorted(allow):
        name = ".".join(PurePosixPath(entry).with_suffix("").parts)
        if name not in modules:
            report.append(f"{prefix}{entry} (allowlisted module is missing)")
        elif name in live_without_allow:
            report.append(f"{prefix}{entry} (allowlisted but has a production importer; "
                          "drop the entry)")
    return report


def find_strays(root, files):
    """Backup files and ELF binaries anywhere in `files`."""
    strays = []
    for rel in files:
        if rel.endswith(BACKUP_SUFFIXES):
            strays.append(rel)
        else:
            with open(Path(root) / rel, "rb") as f:
                if f.read(len(ELF_MAGIC)) == ELF_MAGIC:
                    strays.append(rel)
    return strays


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="the projects/ritz directory (default: this checkout's)")
    args = parser.parse_args(argv)

    files = project_files(args.root)
    orphans = find_orphans(args.root, files)
    strays = find_strays(args.root, project_files(args.root, untracked=False))
    repo = repo_root(args.root)
    repo_files = project_files(repo)
    lib_orphans = find_ritzlib_orphans(repo, repo_files, ritzlib_dir(args.root, repo))

    for rel in orphans + lib_orphans:
        print(rel if rel.endswith(")") else f"{rel}: no production importer")
    for rel in strays:
        print(f"{rel}: backup file or binary; delete it")
    if orphans or strays or lib_orphans:
        print("Import it from production code, delete it, or add it to "
              "ENTRY_POINTS / RITZLIB_ALLOWLIST in tools/check_liveness.py with a reason.")
        return 1
    print(f"ritz0 liveness: OK ({sum(f.endswith('.py') for f in files)} Python files read)")
    print(f"ritzlib liveness: OK ({sum(f.endswith('.ritz') for f in repo_files)} .ritz files read)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
