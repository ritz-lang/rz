#!/usr/bin/env python3
"""gate_scope.py -- which packages does a train gate's sweep test? (AGAST #7359)

The train gate's package sweep (main.yml's "Test workspace", `rz test --all`
under ritz1) was its longest userland job: every package's tests, whatever
the train changed.  A change to one package can only break that package and
the packages that read it, so a gate that knows its base runs those and no
others.  This module is the one rule for "what does this path gate", and
every caller asks it: tools/ci_local.py (`--diff-base`) hands the result to
the sweep as `rz test --all --only <packages>` (PACKAGES_ENV).

What a changed path gates, for the sweep (`reach_of`):

  * EVERY package for what may reach the compiler build
    (compiler_scope.py: projects/ritz's compilers, ritzlib, build system,
    runtime and corpora; the producers rllvm/razm/rld; the builder recipe),
    for rz (BUILD_TOOL_PACKAGES: every package's build and tests run
    through it), and for anything not plainly a package or a doc: the
    repository root, .github/, an unknown top-level dir;
  * the packages that read it, measured (`facts_for`), for a known-failures
    file (the packages its `build`/`parity` entries name, old and new) and
    a gate tool outside the compiler closure (the packages whose files name
    it);
  * the workspace packages that hold it (the innermost member and every
    member around it), for any other path under projects/ or bench/;
  * nothing for .claude/, docs/, archive/, the compiler's docs, a path in
    no member, or one of the compiler's test corpora (TEST_READERS).

The sweep is those packages plus every package that reads one of them, to a
fixpoint (`dependents`).  A package reads another when it names it as a
[dependencies] path (resolve.py's walk, transitively), as a [test] needs
path, or when one of its sources imports a module under that package's
top-level projects/ directory: a workspace package can import any other
without declaring it (`import zeus.shm` resolves through projects/), so a
manifest alone would miss a reader.

What a changed path gates, for the compiler jobs (`compiler_jobs_for`,
COMPILER_JOBS: the compiler suites, the self-hosted and both-compiler
builds; run-gate.sh asks `--compiler-jobs`): all of them for what may
reach the compiler build, none for the gate's notes, docs or a boot's or
the sweep's known failures, and for a compiler test corpus only the job of
the suites that read it.  ci_local.py skips, on a closure that moved only
in those corpora, every compiler step that reads none of them
(`compiler_steps_for`).

What a changed path gates, for the harland boots (`boots_needed`), once
their read set (ritz0_scope.BOOTS, which leaves the test corpora out) says
a change reaches them: every boot for a path outside the packages (the
compiler, ritzlib, the workflow, the root); a boot for the packages its
main.yml step declares it consumes (BOOT_PACKAGES, over the workflow's
BOOT_BASE_PACKAGES, whose `@image` is every package the image ships) and
their dependencies; a boot for one of its own driver scripts; a boot whose
script a known-failures `boot` entry names.  A reached package no boot
declares boots them all: a missing declaration costs boots, not coverage.

It fails safe: no base, a base git cannot resolve, an empty diff, an
unreadable manifest or known-failures file, or any error gates every
package, every compiler job and every boot.  A miss
here lands a break on main, where the scheduled full run (main.yml
`schedule:`, its red run filed as an AGAST task by
.github/scripts/report_full_run.py) catches it.  RZ_GATE_COMPILER=1
(`--compiler-gate run`) and a release gate run everything.

    gate_scope.py <base>     print the sweep's plan for the work tree against
                             <base>; exit 0 = scoped, 1 = every package
    gate_scope.py --compiler-jobs <base>
                             print why; exit 0 = no compiler job, 1 = all,
                             3 = compiler-suites alone; 2 = usage
"""

from __future__ import annotations

import functools
import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import manifest
import resolve

import compiler_closure
import compiler_scope
import ritz0_scope

REPO_ROOT = Path(__file__).resolve().parents[3]

# Packages every package's build and tests go through.
BUILD_TOOL_PACKAGES = frozenset({"rz"})

# Top-level dirs whose paths are a workspace member's or nothing's.
PACKAGE_TOP_DIRS = frozenset({"projects", "bench"})
DOC_TOP_DIRS = frozenset({"docs", "archive"})

RITZ = compiler_closure.RITZ
# The workspace member projects/ritz itself: the compiler project.
COMPILER_PACKAGE = "ritz"
TOOLS = f"{RITZ}/tools"
KNOWN_FAILURES = "known-failures"
# The compiler's documentation whose ritz blocks the compiler suites compile
# (tools/check_doc_examples.py); no package reads it.
DOC_EXAMPLES = f"{RITZ}/docs"
NO_PACKAGE_DIRS = (DOC_EXAMPLES,)
# The gate's notes and skills: no package build or test reads them (the
# rule book's compiled examples are the tools/ suite's).
NO_PACKAGE_TOP_DIRS = frozenset({".claude"})
# The known-failures gates the package sweep reads (`rz test --all`).
SWEEP_GATES = frozenset({"build", "parity"})

# The compiler's test corpora, each with the compiler steps that read it.
# A change under one runs those steps, not the whole matrix: a corpus file
# is an input of the suite that runs it, never of the compilers it tests.
# Each step's driver is the one compiler-step driver that names the corpus
# (test_gate_scope.py checks it against DRIVERS); the harness and the
# differential corpus are judged by their own measured read sets
# (ritz0_scope.HARNESS, REGRESSION) beside this.  razm's corpus is its own
# package's tests: no compiler step reads it.
TEST_READERS = {
    f"{RITZ}/ritz0/tests": ("ritz0 unit tests",),
    f"{RITZ}/ritz0/test": ("ritz0 unit tests", "Bootstrap chain + regression matrix"),
    f"{RITZ}/ritz1/test": ("ritz1 unit suites",),
    f"{RITZ}/examples": ("ritz0 unit tests",
                         ("Differential corpus regression "
                          "(ritz0 vs ritz1_bootstrap vs self-hosted)")),
    "projects/razm/tests": (),
}
# The job every TEST_READERS step runs in, and the compiler jobs whole.
SUITES_JOB = "compiler-suites"
COMPILER_JOBS = (SUITES_JOB, "selfhosted-build")

# What each harland boot consumes, declared beside it in main.yml (the
# workflow's BOOT_BASE_ENV and each boot step's BOOT_ENV), and the list a
# `@native` entry expands to.
WORKFLOW = ".github/workflows/main.yml"
BOOT_BASE_ENV = "BOOT_BASE_PACKAGES"
BOOT_ENV = "BOOT_PACKAGES"
NATIVE_LIST = "projects/indium/rz_test_native.list"
# A host-side driver script: a change to one runs the boots that run it,
# not every boot that ships the package it lives in.
DRIVER_SUFFIXES = (".sh", ".py")
_SHARD = re.compile(r" \[shard \d+/\d+\]$")

# main.yml's job that files a red scheduled full run as an AGAST task.
SCHEDULE_REPORT_JOB = "full-run-report"

_IMPORT = re.compile(r"^[ \t]*import[ \t]+([A-Za-z_]\w*)", re.MULTILINE)


@dataclass(frozen=True)
class Reach:
    """What one changed path gates: `packages` None is every package."""

    packages: frozenset[str] | None
    why: str


@dataclass
class Workspace:
    """The workspace's members (`rz test --all`'s ids) and, for each, the
    members it reads."""

    members: list[str]
    reads: dict[str, set[str]] = field(default_factory=dict)


@dataclass
class Scope:
    """The sweep a diff needs: `packages` None is every package, [] none.
    `lines[0]` is the verdict; the rest say why, one path each."""

    packages: list[str] | None
    lines: list[str] = field(default_factory=list)


def _enclosing(path: str, members) -> frozenset[str]:
    """The members whose directory holds `path` (repo-relative)."""
    found = set()
    for m in members:
        root = PurePosixPath("projects", m).as_posix()
        root = os.path.normpath(root)
        if path.startswith(root + "/"):
            found.add(m)
    return frozenset(found)


def _content_reached(path: str) -> bool:
    """Whether what `path` reaches depends on its content or its readers,
    not its place: a known-failures file (the packages its entries excuse)
    or a gate tool outside the compiler closure (the packages that name
    it).  plan() measures those as `facts`."""
    if path.startswith(KNOWN_FAILURES + "/") and path.endswith(".toml"):
        return True
    return path.startswith(TOOLS + "/") and not any(
        path == r or path.startswith(r + "/") for r in compiler_closure.WHOLE_ROOTS)


def test_corpus(path: str) -> str | None:
    """The TEST_READERS root `path` is under, or None."""
    for root in TEST_READERS:
        if path.startswith(root + "/"):
            return root
    return None


def compiler_steps_for(moved) -> set[str] | None:
    """The compiler steps a change to the closure paths `moved` needs, when
    every one is a test corpus file (TEST_READERS); None when any is not,
    or nothing is known: then every compiler step runs."""
    if not moved:
        return None
    roots = [test_corpus(p) for p in moved]
    if any(r is None for r in roots):
        return None
    return {s for r in roots for s in TEST_READERS[r]}


def reach_of(path: str, members, facts=None) -> Reach:
    """What a change to repo-relative `path` gates, given the workspace's
    `members` and, for a path `_content_reached` names, `facts[path]`: the
    members it reaches, or None when that could not be measured (module
    docstring)."""
    parts = PurePosixPath(path).parts
    top = parts[0] if parts else ""
    if (top in DOC_TOP_DIRS or top in NO_PACKAGE_TOP_DIRS) and len(parts) >= 2:
        return Reach(frozenset(), f"under {top}/, which no package reads")
    if any(path.startswith(d + "/") for d in NO_PACKAGE_DIRS) or (
            path.endswith(".md") and path.startswith(RITZ + "/")
            and not any(path.startswith(r + "/") for r in compiler_closure.WHOLE_ROOTS)):
        return Reach(frozenset(), "compiler documentation, which no package reads")
    corpus = test_corpus(path)
    if corpus is not None:
        # The compiler's own corpora are its suites' (TEST_READERS), not a
        # test of the `ritz` package around them.
        held = _enclosing(path, members) - {COMPILER_PACKAGE}
        return Reach(held, f"a test corpus file ({corpus}/) "
                     + ("of " + ", ".join(sorted(held)) if held else "no package reads"))
    if _content_reached(path):
        found = (facts or {}).get(path)
        if found is None:
            return Reach(None, "what it reaches could not be measured")
        if not found:
            return Reach(frozenset(), "no package reads it")
        return Reach(frozenset(found), "read by " + ", ".join(sorted(found)))
    if top not in PACKAGE_TOP_DIRS or len(parts) < 2:
        return Reach(None, "not under a package, so it may reach any of them")
    if top == "projects" and compiler_scope.why_userland(path) is None:
        return Reach(None, "it may reach the compiler build (tools/compiler_scope.py)")
    held = _enclosing(path, members)
    tool = held & BUILD_TOOL_PACKAGES
    if tool:
        return Reach(None, f"{min(tool)} builds and tests every package")
    if not held:
        return Reach(frozenset(), "in no workspace package")
    return Reach(held, "in " + ", ".join(sorted(held)))


def _tools_suite_only(path: str) -> bool:
    """Whether `path` is the tools/ suite's own (a test file, its conftest
    or fixtures), which only the tools-tests job reads."""
    rest = path.removeprefix(TOOLS + "/")
    if rest == path:
        return False
    name = PurePosixPath(rest).name
    return (rest.startswith("fixtures/") or name == "conftest.py"
            or (len(PurePosixPath(rest).parts) == 1 and name.startswith("test_")))


def compiler_jobs_for(path: str, gates=None) -> tuple[frozenset[str], str | None]:
    """The compiler jobs a change to `path` runs and why: a test corpus
    file runs its readers' job (SUITES_JOB) or none, anything else
    needs_compiler_jobs says runs every compiler job."""
    corpus = test_corpus(path)
    if corpus is not None:
        if TEST_READERS[corpus]:
            return frozenset({SUITES_JOB}), f"a test corpus file, read by {SUITES_JOB}"
        return frozenset(), None
    why = needs_compiler_jobs(path, gates)
    return (frozenset(COMPILER_JOBS), why) if why else (frozenset(), None)


def needs_compiler_jobs(path: str, gates=None) -> str | None:
    """Why a change to `path` runs the compiler jobs (COMPILER_JOBS: the
    compiler suites, the self-hosted and both-compiler builds), or None.
    They run for what may reach the compiler build (compiler_scope.py:
    the compilers, ritzlib, the build system, the producers, the gate's
    tools); not for the gate's notes (.claude/), documentation outside the
    compiler's own doc examples, or a known-failures file whose entries
    (`gates[path]`, old and new; None: unknown) excuse only a boot or the
    package sweep.  rz, which compiler_scope counts as userland, runs its
    parity with rz0 and every package's sweep instead."""
    parts = PurePosixPath(path).parts
    top = parts[0] if parts else ""
    if compiler_scope.why_userland(path) is not None:
        return None
    if top in NO_PACKAGE_TOP_DIRS and len(parts) >= 2:
        return None
    if _tools_suite_only(path):
        return None
    if path.endswith(".md") and not path.startswith(DOC_EXAMPLES + "/") and not any(
            path.startswith(r + "/") for r in compiler_closure.WHOLE_ROOTS):
        return None
    if path.startswith(KNOWN_FAILURES + "/") and path.endswith(".toml"):
        found = (gates or {}).get(path)
        if found is None:
            return "its entries could not be read"
        hit = found - SWEEP_GATES - {"boot"}
        return f"it excuses the {', '.join(sorted(hit))} gate" if hit else None
    return "it may reach the compiler build (tools/compiler_scope.py)"


def _load_rz0(root: Path):
    """A fresh copy of rz0 whose workspace is `root`: its discover_projects
    is the workspace's one member rule."""
    loader = importlib.machinery.SourceFileLoader("rz0_gate_scope", str(REPO_ROOT / "rz0"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.WORKSPACE_ROOT = root
    mod.PROJECTS_DIR = root / "projects"
    return mod


def _owner(rel: str, dirs: list[tuple[str, str]]) -> str | None:
    """The innermost member whose directory (`dirs`, deepest first) holds
    repo-relative `rel`."""
    for d, m in dirs:
        if rel.startswith(d):
            return m
    return None


def load_workspace(root: Path = REPO_ROOT) -> Workspace:
    """Every member of the workspace at `root` and what each reads."""
    root = root.resolve()
    projects = root / "projects"
    members = list(_load_rz0(root).discover_projects())
    by_dir = {(projects / m).resolve(): m for m in members}
    reads: dict[str, set[str]] = {m: set() for m in members}
    for d, m in by_dir.items():
        for dep in resolve.dependency_package_dirs(d)[1:]:
            if dep.resolve() in by_dir:
                reads[m].add(by_dir[dep.resolve()])
        config = resolve.read_manifest(d) or {}
        for need in manifest.test_needs(d, config):
            if need in by_dir:
                reads[m].add(by_dir[need])

    # Imports: each source counts for its innermost member, and a top-level
    # name under projects/ reaches every member under that directory.
    dirs = sorted(((d.relative_to(root).as_posix() + "/", m) for d, m in by_dir.items()),
                  key=lambda x: x[0].count("/"), reverse=True)
    under: dict[str, set[str]] = {}
    for m in members:
        under.setdefault(PurePosixPath(m).parts[0], set()).add(m)
    for src in _sources(root):
        m = _owner(src.relative_to(root).as_posix(), dirs)
        if m is None:
            continue
        for name in set(_IMPORT.findall(src.read_text(errors="replace"))):
            reads[m] |= under.get(name, set()) - {m}
    return Workspace(sorted(members), reads)


def _sources(root: Path):
    """Every .ritz file under projects/ and bench/, build output and
    dot-directories left out."""
    for top in PACKAGE_TOP_DIRS:
        for d, subdirs, files in os.walk(root / top):
            subdirs[:] = [s for s in subdirs if s != "build" and not s.startswith(".")]
            for f in files:
                if f.endswith(".ritz"):
                    yield Path(d) / f


def dependents(ws: Workspace, touched) -> set[str]:
    """`touched` and every member that reads one of them, to a fixpoint."""
    out = set(touched)
    grew = True
    while grew:
        more = {m for m in ws.members if m not in out and ws.reads.get(m, set()) & out}
        out |= more
        grew = bool(more)
    return out


def scope_of(paths: list[str], ws: Workspace, facts=None) -> Scope:
    """The sweep a diff of `paths` needs, given the workspace `ws` and the
    measured `facts` (reach_of)."""
    if not paths:
        return Scope(None, [("gate scope: every package (nothing differs from "
                             "the base, so a scoped sweep would prove nothing)")])
    reaches = [(p, reach_of(p, ws.members, facts)) for p in paths]
    every = [(p, r) for p, r in reaches if r.packages is None]
    if every:
        p, r = every[0]
        more = f" (and {len(every) - 1} more)" if len(every) > 1 else ""
        return Scope(None, [f"gate scope: every package: {p}: {r.why}{more}"])
    touched = set().union(*(r.packages for _, r in reaches))
    swept = dependents(ws, touched)
    readers = sorted(swept - touched)
    head = (f"gate scope: {len(swept)} of {len(ws.members)} packages: "
            + (", ".join(sorted(swept)) or "none"))
    lines = [head, *(f"  {p}: {r.why}" for p, r in reaches)]
    if readers:
        lines.append("  and what reads them: " + ", ".join(readers))
    return Scope(sorted(swept), lines)


def compiler_jobs(paths: list[str], gates=None) -> tuple[frozenset[str], list[str]]:
    """The compiler jobs a diff of `paths` runs, and why: the first line is
    the verdict.  No change at all runs them all (a skip would prove
    nothing)."""
    if not paths:
        return frozenset(COMPILER_JOBS), ["compiler jobs: run (nothing differs from the base)"]
    why = [(p, *compiler_jobs_for(p, gates)) for p in paths]
    jobs = frozenset().union(*(j for _, j, _ in why))
    hits = [(p, w) for p, j, w in why if w is not None and j == jobs]
    if jobs:
        p, w = hits[0] if hits else next((p, w) for p, _, w in why if w)
        more = f" (and {len(hits) - 1} more)" if len(hits) > 1 else ""
        names = ", ".join(c for c in COMPILER_JOBS if c in jobs)
        return jobs, [f"compiler jobs: {names}: {p}: {w}{more}"]
    return jobs, [("compiler jobs: left out: no change reaches the compiler, "
                   "ritzlib or the build tool (tools/gate_scope.py)"),
                  *(f"  {p}" for p, _, _ in why)]


def boot_key(name: str) -> str:
    """A boot step's name without its shard suffix: its key in main.yml's declarations."""
    return _SHARD.sub("", name)


@dataclass
class BootPackages:
    """What every boot consumes and each boot's own packages, as main.yml
    declares them (top-level names under projects/; `@native`, `@image`)."""

    base: set[str]
    boots: dict[str, list[str]]

    def consumes(self, name: str, repo: Path = REPO_ROOT) -> set[str]:
        """The packages boot `name` consumes, base included."""
        out = set()
        for item in [*self.base, *self.boots.get(boot_key(name), [])]:
            out |= _expand(item, repo)
        return out


def _expand(item: str, repo: Path) -> set[str]:
    """A declaration's packages: `@native`, `@image` or one package."""
    if item == "@native":
        return _native_packages(repo)
    if item == "@image":
        return _image_packages(repo)
    return {item}


def _image_packages(repo: Path) -> set[str]:
    """The top-level packages the image ships, by indium_build's plan."""
    return set(_image_packages_at(repo.resolve()))


@functools.cache
def _image_packages_at(repo: Path) -> frozenset[str]:
    """_image_packages, planned once per tree."""
    sys.path.insert(0, str(repo / "projects/indium/tools"))
    import indium_build

    return frozenset({p.name.split("/")[0] for p in indium_build.make_plan(repo).packages}
                     - {COMPILER_PACKAGE})


def _native_packages(repo: Path) -> set[str]:
    """The top-level packages of the native-passing set."""
    out = set()
    for line in (repo / NATIVE_LIST).read_text().splitlines():
        parts = line.split("#", 1)[0].split()
        if parts and parts[0].startswith("projects/"):
            out.add(PurePosixPath(parts[0]).parts[1])
    return out


def load_boot_packages(repo: Path = REPO_ROOT) -> BootPackages:
    """main.yml's boot declarations; a boot step without BOOT_ENV has no
    entry (test_gate_scope.py refuses one)."""
    import yaml

    spec = yaml.safe_load((repo / WORKFLOW).read_text())
    boots = {}
    for job in spec["jobs"].values():
        for step in job.get("steps") or []:
            env = step.get("env") or {}
            if str(step.get("name", "")).startswith("Boot ") and BOOT_ENV in env:
                boots[boot_key(step["name"])] = str(env[BOOT_ENV]).split()
    return BootPackages(set(str(spec["env"][BOOT_BASE_ENV]).split()), boots)


def _reaches_every_boot(path: str) -> bool:
    """A reached path outside the packages: the compiler, ritzlib, the
    workflow, the root.  Every boot builds or runs through it."""
    parts = PurePosixPath(path).parts
    return not (len(parts) >= 3 and parts[0] == "projects" and parts[1] != COMPILER_PACKAGE)


def boots_needed(reach, names, decl: BootPackages, closure, drivers,
                 excused=None) -> dict[str, str | None]:
    """Why each boot step in `names` runs, or None, given the paths `reach`
    that may reach the boots (ritz0_scope.BOOTS), `closure(packages)` (the
    packages with their dependencies), `drivers[boot key]` (the files its
    driver scripts read) and `excused[known-failures path]`: the boot
    scripts its entries name, old and new (None: unread).  A known-failures
    entry for a boot reaches the boots that run its script; one for another
    gate reaches none."""
    excused = excused or {}
    kf = {p for p in reach if p.startswith(KNOWN_FAILURES + "/") and p.endswith(".toml")}
    every = [p for p in reach if _reaches_every_boot(p)
             and not (p in kf and excused.get(p) is not None)]
    consumed_by = {name: closure(decl.consumes(name)) for name in names}
    declared = set().union(*consumed_by.values()) if consumed_by else set()
    all_drivers = set().union(*drivers.values()) if drivers else set()
    # A reached package no boot declares: the declarations are wrong, so
    # every boot runs rather than none (test_gate_scope.py keeps the boots'
    # read set declared).
    every += [p for p in reach if p not in kf and p not in every and p not in all_drivers
              and PurePosixPath(p).parts[1] not in declared]
    out: dict[str, str | None] = {}
    for name in names:
        if every:
            why = "no boot declares it" if every[0] not in kf and not _reaches_every_boot(every[0]) \
                else "reaches every boot"
            out[name] = f"{every[0]} {why}"
            continue
        own = drivers.get(boot_key(name), set())
        consumed = consumed_by[name]
        why = None
        for p in reach:
            if p in kf:
                hit = excused[p] & own
                if hit:
                    why = f"{p} excuses a check of {min(hit)}"
                    break
                continue
            if p.endswith(DRIVER_SUFFIXES) and any(p in d for d in drivers.values()):
                if p in own:
                    why = f"{p} is one of its drivers"
                    break
                continue
            pkg = PurePosixPath(p).parts[1]
            if pkg in consumed:
                why = f"{p}: it consumes {pkg}"
                break
        out[name] = why
    return out


def _boot_scripts(repo: Path, base: str | None, path: str) -> set[str] | None:
    """The boot scripts a known-failures file's `boot` entries name, at
    `base` and in the work tree; None if either does not parse."""
    now = repo / path
    texts = [_show(repo, base, path) if base else None,
             now.read_text() if now.is_file() else None]
    entries = [_entries(x) for x in texts]
    if any(e is None for e in entries):
        return None
    return {str(e.get("unit", "")).split()[0] for es in entries for e in es
            if isinstance(e, dict) and e.get("gate") == "boot" and str(e.get("unit", "")).strip()}


def plan_boots(repo: Path, reach, names, base: str | None = None) -> dict[str, str | None]:
    """boots_needed for the work tree at `repo` against `base`; any doubt
    runs every boot."""
    try:
        excused = {p: _boot_scripts(repo, base, p) for p in reach
                   if p.startswith(KNOWN_FAILURES + "/") and p.endswith(".toml")}
        decl = load_boot_packages(repo)
        keys = {boot_key(n) for n in names}
        drivers = ritz0_scope.drivers_each(repo, sorted(keys))
        memo: dict[str, set[str]] = {}

        def closure(pkgs) -> set[str]:
            for p in pkgs:
                if p not in memo:
                    memo[p] = ritz0_scope.packages_closure(repo, (p,))
            return set().union(*(memo[p] for p in pkgs))
        return boots_needed(reach, names, decl, closure, drivers, excused)
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- any doubt runs every boot
        return {n: f"could not plan the boots ({e})" for n in names}


def _entries(text: str | None) -> list[dict] | None:
    """A known-failures file's entries, [] for no file, None if it does
    not parse."""
    if text is None:
        return []
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    entries = doc.get("entry", [])
    return entries if isinstance(entries, list) else None


def _show(repo: Path, rev: str, path: str) -> str | None:
    r = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"],
                       capture_output=True, text=True, check=False)
    return r.stdout if r.returncode == 0 else None


def _known_failure_facts(repo: Path, base: str, path: str):
    """(gates, sweep members) a known-failures file's entries name, at
    `base` and in the work tree; (None, None) if either does not parse."""
    now = repo / path
    entries = [_entries(_show(repo, base, path)),
               _entries(now.read_text() if now.is_file() else None)]
    if any(e is None for e in entries):
        return None, None
    flat = [e for es in entries for e in es if isinstance(e, dict)]
    gates = frozenset(str(e.get("gate")) for e in flat)
    units = frozenset(str(e.get("unit")) for e in flat if e.get("gate") in SWEEP_GATES)
    return gates, units


def _readers_of(repo: Path, ws: Workspace, path: str) -> frozenset[str]:
    """The members whose files name the gate tool `path`, by its path
    under projects/ or, for a Python module, by its import name."""
    rest = path.removeprefix("projects/")
    pats = ["-e", rest]
    stem = PurePosixPath(path).stem
    if path.endswith(".py") and len(stem) >= 6:
        pats += ["-e", stem]
    r = subprocess.run(["git", "-C", str(repo), "grep", "-l", "-F", *pats, "--",
                        *sorted(PACKAGE_TOP_DIRS)],
                       capture_output=True, text=True, check=False)
    if r.returncode not in (0, 1):
        raise OSError(f"git grep failed: {r.stderr.strip()}")
    dirs = sorted(((os.path.normpath(f"projects/{m}") + "/", m) for m in ws.members),
                  key=lambda x: x[0].count("/"), reverse=True)
    found = {_owner(f, dirs) for f in r.stdout.split() if not f.startswith(TOOLS + "/")}
    # A tool is not a test of the compiler project around it; a nested
    # package under tools/ (crc32-gen, ritzgen) holds its own files.
    held = _enclosing(path, ws.members) - {COMPILER_PACKAGE}
    return frozenset(m for m in found if m is not None) | held


def facts_for(repo: Path, base: str, paths: list[str], ws: Workspace):
    """(facts, gates) for the paths whose reach depends on content: the
    members each reaches (reach_of) and a known-failures file's gates
    (needs_compiler_jobs)."""
    facts: dict[str, frozenset[str] | None] = {}
    gates: dict[str, frozenset[str] | None] = {}
    for p in paths:
        if not _content_reached(p):
            continue
        if p.startswith(KNOWN_FAILURES + "/"):
            gates[p], units = _known_failure_facts(repo, base, p)
            facts[p] = None if units is None else units & set(ws.members)
        else:
            facts[p] = _readers_of(repo, ws, p)
    return facts, gates


def _diff(repo: Path, base: str) -> list[str]:
    return [p for _, p in ritz0_scope.changes(repo, ritz0_scope.resolve(repo, base))]


def plan(repo: Path, base: str | None) -> Scope:
    """The sweep the work tree at `repo` needs against `base`; any doubt
    is every package."""
    if not base:
        return Scope(None, ["gate scope: every package (no diff base)"])
    try:
        paths = _diff(repo, base)
        ws = load_workspace(repo)
        facts, _ = facts_for(repo, base, paths, ws)
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- any doubt sweeps everything
        return Scope(None, [f"gate scope: every package (could not plan: {e})"])
    return scope_of(paths, ws, facts)


def plan_compiler_jobs(repo: Path, base: str | None) -> tuple[frozenset[str], list[str]]:
    """The compiler jobs the work tree at `repo` runs against `base`; any
    doubt runs them all."""
    every = frozenset(COMPILER_JOBS)
    if not base:
        return every, ["compiler jobs: run (no diff base)"]
    try:
        paths = _diff(repo, base)
        gates = {p: _known_failure_facts(repo, base, p)[0] for p in paths
                 if p.startswith(KNOWN_FAILURES + "/") and p.endswith(".toml")}
    except (Exception, SystemExit) as e:  # noqa: BLE001 -- any doubt runs them
        return every, [f"compiler jobs: run (could not plan: {e})"]
    return compiler_jobs(paths, gates)


USAGE = "usage: gate_scope.py [--compiler-jobs] <base>"

# `--compiler-jobs`' exit status: none of COMPILER_JOBS, all of them, or
# SUITES_JOB alone (2 is usage).
EXIT_NO_JOBS, EXIT_ALL_JOBS, EXIT_SUITES_ONLY = 0, 1, 3


def main(argv: list[str]) -> int:
    """`<base>`: print the sweep's plan; exit 0 = scoped, 1 = every
    package.  `--compiler-jobs <base>`: print why, and exit EXIT_NO_JOBS,
    EXIT_ALL_JOBS or EXIT_SUITES_ONLY.  2 = usage."""
    args = argv[1:]
    jobs = args[:1] == ["--compiler-jobs"]
    args = args[1:] if jobs else args
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    if jobs:
        jobs, lines = plan_compiler_jobs(REPO_ROOT, args[0])
        print("\n".join(lines))
        if not jobs:
            return EXIT_NO_JOBS
        return EXIT_SUITES_ONLY if jobs == {SUITES_JOB} else EXIT_ALL_JOBS
    scope = plan(REPO_ROOT, args[0])
    print("\n".join(scope.lines))
    return 1 if scope.packages is None else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
