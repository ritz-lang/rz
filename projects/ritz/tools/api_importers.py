#!/usr/bin/env python3
"""api_importers.py -- which packages must still build after this change?
(AGAST #7740)

A room's smoke builds and tests the packages its diff touches
(smoke-plan.sh).  A change to what a package shows its importers can break
any package that imports it: a variant added to rld's `pub enum LinkError`
left a match in ritz-c incomplete, and only a stacked room saw it.  This
module names those packages, and smoke-plan.sh builds each (`build:<pkg>`).

What counts as a change importers can see, for a module: its interface as
ritz0 hashes it for separate compilation (ritz0/module_interface.py: every
declaration, and the bodies an importer compiles itself), without source
positions.  Editing a fn's body or a comment is none.  A module added,
deleted or that does not parse is one.  For a manifest: the tables an
importer's build reads (MANIFEST_TABLES).

Who imports it, directly or through other packages: the packages with a
source, tests and benchmarks aside (`rz build` compiles neither), whose
imports reach the module.  Imports resolve in the compiler's order of
places (ritz0/import_resolver.py), but every place that holds the name
counts, not only the first.  The graph is by module, not by package: over
300 commits it names 250 packages to build (46 commits, 3 at the median)
where whole packages (gate_scope.dependents, which a train gate pays for)
would name about 1,450.

projects/ritz is left out: a compiler or ritzlib change already builds
every package (build-all-ritz1).

    api_importers.py [--repo <dir>] <base> <tip>
                             print the packages, one per line, those the
                             changed files are in left out; exit 1 = could
                             not tell, 2 = usage
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

TOOLS_DIR = Path(__file__).resolve().parent
sys.path[:0] = [str(TOOLS_DIR), str(TOOLS_DIR.parent), str(TOOLS_DIR.parent / "ritz0")]
import builder_matrix  # noqa: E402
import module_interface  # noqa: E402
import resolve  # noqa: E402

REPO_ROOT = TOOLS_DIR.parents[2]
COMPILER = "projects/ritz/"
# What another package's build reads of a ritz.toml: its name and source
# roots, its libraries, and the dependencies it brings along.
MANIFEST_TABLES = ("lib", "dependencies")
# Directories `rz build` compiles no source of, unless an import reaches it.
_UNBUILT = re.compile(r"/(tests?|bench)/")
_IMPORT = re.compile(r"^[ \t]*(?:pub[ \t]+)?import[ \t]+([A-Za-z_][\w.]*)", re.MULTILINE)


def _git(repo: Path, *args: str) -> bytes:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    if r.returncode != 0:
        raise OSError(f"git {' '.join(args[:3])}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def _show(repo: Path, rev: str, path: str) -> str | None:
    """`path` at `rev`, None when it has no such file."""
    if not _git(repo, "ls-tree", rev, "--", path):
        return None
    return _git(repo, "show", f"{rev}:{path}").decode(errors="replace")


def interface(source: str) -> list[str]:
    """What an importer sees of a module, in canonical form, without the
    source positions ritz0 keeps for the debug locations of kept bodies."""
    parsed = module_interface.parse_source(source, "module.ritz")
    out: list[str] = []
    for item in module_interface.strip_module(parsed).items:
        module_interface._canon(item, out, keep_spans=False)
    # A position is the one unquoted token that starts with `@`.
    return ["@" if t.startswith("@") else t for t in out]


def _manifest_interface(text: str) -> dict:
    config = tomllib.loads(text)
    package = config.get("package", {})
    return {"name": package.get("name"), "sources": package.get("sources"),
            **{t: config.get(t) for t in MANIFEST_TABLES}}


def _changed(read, old: str | None, new: str | None) -> bool:
    """Whether `read` of a file's two versions differs; True when it has
    only one, or either does not parse."""
    if old is None or new is None:
        return True
    try:
        return read(old) != read(new)
    except Exception:  # noqa: BLE001 -- what does not parse may break anyone
        return True


def changed_interfaces(repo: Path, base: str, tip: str) -> tuple[set[str], set[str]]:
    """(modules, package dirs) under projects/, the compiler's aside, whose
    interface differs between `base` and `tip`."""
    diff = _git(repo, "diff", "--name-only", "--no-renames", "-z", base, tip, "--", "projects")
    modules, packages = set(), set()
    for path in filter(None, diff.decode().split("\0")):
        is_module = path.endswith(".ritz")
        if path.startswith(COMPILER) or not (is_module or path.endswith("/ritz.toml")):
            continue
        read = interface if is_module else _manifest_interface
        if _changed(read, _show(repo, base, path), _show(repo, tip, path)):
            if is_module:
                modules.add(path)
            else:
                packages.add(path.removesuffix("/ritz.toml"))
    return modules, packages


def packages_at(repo: Path, rev: str) -> list[str]:
    """The packages under projects/ a gate builds at `rev`: every ritz.toml
    rz.toml does not exclude, and the excluded ones with a gating build of
    their own (builder_matrix.gate_packages)."""
    config = tomllib.loads(_show(repo, rev, "rz.toml") or "")
    own_gate = {f"projects/{p}" for p in builder_matrix.gate_packages()}
    excluded = set(config.get("workspace", {}).get("exclude", {})) - own_gate
    found = []
    for path in _git(repo, "ls-tree", "-r", "--name-only", "-z", rev, "--", "projects").decode().split("\0"):
        d = PurePosixPath(path).parent
        if path.endswith("/ritz.toml") and not {str(d), *map(str, d.parents)} & excluded:
            found.append(str(d).removeprefix("projects/"))
    return sorted(found)


@dataclass
class _Roots:
    """Where one package's imports resolve, as repo-relative directories."""

    namespaces: dict[str, list[str]]  # dependency name -> its source roots
    search: list[str]                 # for any other import


@dataclass
class Graph:
    """Who imports each module of a commit."""

    owner: dict[str, str]  # module -> its package
    importers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    depends: dict[str, set[str]] = field(default_factory=dict)  # package -> dependency dirs

    @classmethod
    def at(cls, repo: Path, tip: str, base: str | None = None,
           gone: frozenset[str] = frozenset()) -> Graph:
        """The graph at `tip`.  `gone` are modules and package dirs changed
        since `base`: a deleted one is still what its importers name."""
        packages = packages_at(repo, tip)
        with tempfile.TemporaryDirectory(prefix="api-importers-") as tmp:
            tree = Path(tmp).resolve()
            sources = _unpack(repo, tip, tree)
            for path in gone:
                manifest = f"{path}/ritz.toml"
                if path.endswith(".ritz"):
                    sources.setdefault(path, "")
                elif not (tree / manifest).exists():
                    _write(tree / manifest, _show(repo, base, manifest) or "")
            dirs = sorted(packages, key=lambda p: p.count("/"), reverse=True)
            graph = cls({s: p for s in sources for p in [_owner(s, dirs)] if p})
            roots = {}
            for p in packages:
                roots[p], graph.depends[p] = _roots(tree, p)
        for module, package in graph.owner.items():
            for name in set(_IMPORT.findall(sources[module])):
                for path in _candidates(name, module, roots[package]):
                    if path in sources:
                        graph.importers[path].add(module)
        return graph

    def readers(self, modules, packages=frozenset()) -> set[str]:
        """The packages whose build reads any of `modules`, or depends on
        any of `packages`; their own packages are left out."""
        seen, todo = set(modules), list(modules)
        while todo:
            for m in self.importers.get(todo.pop(), ()):
                if m not in seen:
                    seen.add(m)
                    todo.append(m)
        found = {self.owner[m] for m in seen if m in self.owner and not _UNBUILT.search(m)}
        found |= {p for p, deps in self.depends.items() if deps & set(packages)}
        own = {self.owner.get(m) for m in modules} | {p.removeprefix("projects/") for p in packages}
        return found - own


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _unpack(repo: Path, rev: str, tree: Path) -> dict[str, str]:
    """The .ritz files under projects/ at `rev`, {path: text}; its manifests
    are written under `tree`, where resolve.py reads them."""
    sources = {}
    # `git archive` refuses a pathspec that matches nothing.
    names = _git(repo, "ls-tree", "-r", "--name-only", "-z", rev, "--", "projects").split(b"\0")
    specs = [f":(glob)projects/**/{glob}" for glob, end in
             (("*.ritz", b".ritz"), ("ritz.toml", b"/ritz.toml")) if any(n.endswith(end) for n in names)]
    if not specs:
        return sources
    data = _git(repo, "archive", "--format=tar", rev, "--", *specs)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar:
            if not member.isfile():
                continue
            text = tar.extractfile(member).read().decode(errors="replace")
            if member.name.endswith(".ritz"):
                sources[member.name] = text
            else:
                _write(tree / member.name, text)
    return sources


def _owner(path: str, dirs: list[str]) -> str | None:
    """The innermost of the packages `dirs` (deepest first) that holds `path`."""
    return next((d for d in dirs if path.startswith(f"projects/{d}/")), None)


def _roots(tree: Path, package: str) -> tuple[_Roots, set[str]]:
    """Where `package`'s imports resolve, and the directories of it and all
    it depends on."""
    def rel(p: Path) -> str:
        return os.path.relpath(os.path.normpath(p), tree)

    home = tree / "projects" / package
    config = resolve.read_manifest(home) or {}
    walk = resolve.dependency_package_dirs(home)
    specs = {}
    for d in reversed(walk):
        specs |= resolve.parse_dependencies(resolve.read_manifest(d) or {}, d, warn=False)
    specs |= resolve.package_import_namespaces(config, home)
    own = resolve.package_sources(config, ["src"])
    targets = [t for kind in ("bin", "lib") for t in config.get(kind, []) if isinstance(t, dict)]
    for target in targets:
        extra = target.get("sources", [])
        own += [extra] if isinstance(extra, str) else extra
    search = [home / s for s in dict.fromkeys(own) if not s.startswith("!")]
    search += [*walk, tree / "projects", tree / COMPILER, tree]
    return (_Roots({n: [rel(s.path / r) for r in s.sources] for n, s in specs.items()},
                   [rel(p) for p in search]),
            {rel(d) for d in walk})


def _candidates(name: str, module: str, roots: _Roots):
    """Every path `import <name>` in `module` may mean."""
    first, _, rest = name.partition(".")
    if rest and first in roots.namespaces:
        for r in roots.namespaces[first]:
            yield os.path.normpath(f"{r}/{rest.replace('.', '/')}.ritz")
        return
    for r in [str(PurePosixPath(module).parent), *roots.search]:
        yield os.path.normpath(f"{r}/{name.replace('.', '/')}.ritz")
        yield os.path.normpath(f"{r}/{name}.ritz")


def importers(repo: Path, base: str, tip: str) -> list[str]:
    """The packages that import what `base`..`tip` changed of a package's
    interface, those packages left out, sorted."""
    modules, packages = changed_interfaces(repo, base, tip)
    if not modules and not packages:
        return []
    graph = Graph.at(repo, tip, base, frozenset(modules | packages))
    return sorted(graph.readers(modules, packages))


USAGE = "usage: api_importers.py [--repo <dir>] <base> <tip>"


def main(argv: list[str]) -> int:
    """The CLI (module docstring)."""
    args, repo = argv[1:], REPO_ROOT
    if args[:1] == ["--repo"] and len(args) > 1:
        repo, args = Path(args[1]), args[2:]
    if len(args) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        found = importers(repo, *args)
    except Exception as e:  # noqa: BLE001 -- the caller builds every package
        print(f"api_importers: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print("\n".join(found), end="\n" if found else "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
