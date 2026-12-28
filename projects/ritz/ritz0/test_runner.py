#!/usr/bin/env python3
"""
Ritz Test Runner: builds and runs one test binary per test file.

A test binary (LANGUAGE_SPEC.md §17.1, AGAST #1868) is

    the test file, compiled by `ritz0 --test-table`: its `[[test]]` table and
        a `_start` that calls `main`
  + ritzunit's `main` and runner, linked as ONE object whose only global
        symbol is `main` (so no runner name can collide with the program's)
  + the dependency objects of both, a package's modules as its archive
        (package_link, AGAST #4866: its prebuilt one, or a scratch one of
        objects compiled from its shipped source).

It is compiled and linked once, run once with `--json`, and ritzunit runs each
test in its own forked child. This module turns the JSON report into
`run_test_file`'s (passed, failed, failures) for `ritz0 --test`. The same
object carries `binary_ms` (the report's `summary.duration_ms`) and `slow`
(each test at or over one second), which `run_files` prints for build.py.
"""

import sys
import argparse
import signal
import subprocess
import tempfile
import hashlib
import json
import re
import os
import shutil
import threading
from pathlib import Path
from collections.abc import Callable
from typing import List, Tuple, Optional, Dict, Sequence

from lexer import Lexer
from parser import Parser
from import_resolver import collect_all_source_files, DependencyMapping
from resolve import package_sources  # on sys.path via import_resolver
import ritz_ast as rast

try:
    import tomllib
except ImportError:
    import tomli as tomllib  # Python < 3.11


def project_source_roots(project_root: Optional[Path]) -> List[str]:
    """Absolute, existing `sources` directories from project_root/ritz.toml.

    Passed to every ritz0 compile as `--sources` so a test file resolves
    imports the same way `rz build` resolves the package's own sources.
    Discovery (setup_test_environment) always used these roots; the dependency
    and harness compiles did not, so `import types.color` was found and then
    "Cannot find module" at compile time (AGAST #1686).
    """
    if project_root is None:
        return []
    toml_path = Path(project_root) / "ritz.toml"
    if not toml_path.exists():
        return []
    with open(toml_path, "rb") as f:
        config = tomllib.load(f)
    roots = [Path(project_root) / s for s in package_sources(config, ["src"])]
    return [str(r) for r in roots if r.is_dir()]


# A test binary is built by one compiler, ritz0 by default. With
# a ritz1-family compiler every module is built by it: the test file
# (`ritz1 --test-table`), its dependencies and ritzunit's own sources.
def _ritz1_compile(compiler: str, src: str, out_ll: str, project_root: Optional[Path],
                   dependencies: Optional[Dict[str, DependencyMapping]],
                   *extra: str) -> Optional[str]:
    """Compile `src` to `out_ll` with a ritz1-family compiler; an error or None.

    The command and environment are build.py's (`ritz1_compile_cmd`,
    `ritz1_env`), so a module compiles exactly as `rz build --compiler ritz1_bootstrap`
    compiles it. The project's source roots go as `--source-root`, so
    `import types.color` from a test file resolves as it does under ritz0's
    `--sources`.
    """
    build = _build_module()
    namespaces = {n: d for n, d in (dependencies or {}).items()
                  if isinstance(d.path, Path)}
    cmd = build.ritz1_compile_cmd(compiler, Path(src), Path(out_ll), namespaces,
                                  project_source_roots(project_root))
    if cmd is None:
        return f"{compiler} binary not found"
    env = build.ritz1_env(namespaces)
    result = subprocess.run(cmd + list(extra), capture_output=True, text=True, env=env)
    if result.returncode != 0:
        return f"{compiler} failed for {Path(src).name}: {result.stderr}{result.stdout}"
    return None


def _sources_args(project_root: Optional[Path]) -> List[str]:
    """`--sources <json>` for a ritz0 compile, or nothing if there are none."""
    import json
    roots = project_source_roots(project_root)
    return ["--sources", json.dumps(roots)] if roots else []


def harness_source_roots(source_path: str, project_root: Optional[Path]) -> List[str]:
    """Source roots for a test file's scratch-copy harness.

    ritz0 compiles a copy of the test file in a tmpdir, so its first lookup,
    "relative to the importing file", sees the tmpdir. The test file's own
    directory goes first instead, so `import fixtures` finds the module next
    to the test as `rz build` and ritz1 (which compiles in place) do. Until
    AGAST #1558 two names were copied into the tmpdir instead
    (`test_import_*.ritz`, `helpers.ritz`) and every other sibling failed.
    """
    own_dir = str(Path(source_path).resolve().parent)
    return [own_dir] + [r for r in project_source_roots(project_root) if r != own_dir]


def parse_project_dependencies(project_root: Path) -> dict:
    """Parse dependencies from project's ritz.toml.

    Also adds a self-reference for the current project so tests can import
    from their own package using the package name (e.g., import cryptosec.u128).

    Returns a dict mapping dependency name to DependencyMapping.
    """
    toml_path = project_root / "ritz.toml"
    if not toml_path.exists():
        return {}

    with open(toml_path, "rb") as f:
        config = tomllib.load(f)

    dependencies = {}

    # Add self-reference for current project (Issue #48)
    # This allows tests to import from their own package using the package name
    pkg_name = config.get("package", {}).get("name")
    if pkg_name:
        pkg_sources = package_sources(config, ["src"])
        # Check if sources actually exist, otherwise use root
        if pkg_sources == ["src"] and not (project_root / "src").is_dir():
            if (project_root / "lib").is_dir():
                pkg_sources = ["lib"]
            else:
                pkg_sources = ["."]
        dependencies[pkg_name] = DependencyMapping(
            name=pkg_name,
            path=project_root.resolve(),
            sources=pkg_sources
        )

    deps_config = config.get("dependencies", {})

    for name, spec in deps_config.items():
        if isinstance(spec, dict):
            dep_path = spec.get("path")
            if spec.get("version") is not None:
                # An installed package (docs/PACKAGES.md §2), as
                # resolve.parse_dependencies names it.
                import packages
                try:
                    dep_path = str(packages.install_dir(name, spec["version"]))
                except packages.PackageError:
                    dep_path = None
            if dep_path:
                dep_full_path = (project_root / dep_path).resolve()
                if dep_full_path.exists():
                    # The consumer's own `sources` wins, as in
                    # resolve.parse_dependencies; else the dependency's
                    # ritz.toml says.
                    dep_toml = dep_full_path / "ritz.toml"
                    sources = spec.get("sources")
                    if isinstance(sources, str):
                        sources = [sources]
                    if sources is None and dep_toml.exists():
                        with open(dep_toml, "rb") as f:
                            dep_config = tomllib.load(f)
                        sources = package_sources(dep_config, ["src"])
                        # Check if sources exist, otherwise use root
                        if sources == ["src"] and not (dep_full_path / "src").is_dir():
                            sources = ["."]
                    elif sources is None:
                        # No ritz.toml - check if src/ exists
                        sources = ["src"] if (dep_full_path / "src").is_dir() else ["."]
                    dependencies[name] = DependencyMapping(
                        name=name,
                        path=dep_full_path,
                        sources=sources
                    )
        elif isinstance(spec, str):
            dep_full_path = (project_root / spec).resolve()
            if dep_full_path.exists():
                dependencies[name] = DependencyMapping(
                    name=name,
                    path=dep_full_path,
                    sources=["src"]
                )

    return dependencies

# Scratch directories must not be created with
# `tempfile.mkdtemp(dir='.')`, i.e. inside the package under test, populated
# with a `ritzlib` symlink so imports resolve: when the package under test is
# ritzlib itself, a leaked scratch dir leaves `ritzlib/tests/tmpXXXX/ritzlib`
# pointing at its own ancestor -- a cycle. pytest follows directory symlinks
# while collecting, so the ritz0 suite would spend 739 s and collect zero tests.
#
# Putting scratch under the system temp dir makes that cycle unconstructible
# rather than merely unlikely: a directory outside the tree cannot be an
# ancestor of anything inside it.
_SCRATCH_PREFIX = "ritz_test_"

# Registry of live scratch dirs, so a signal handler has something to clean.
# Without it the paths are locals in whichever frame happens to be running.
_SCRATCH_DIRS: set = set()
_SCRATCH_LOCK = threading.Lock()


def make_scratch_dir() -> str:
    """Create a scratch directory outside the tree under test, and register it."""
    path = tempfile.mkdtemp(prefix=_SCRATCH_PREFIX)  # tempdir-ok: registered; cleanup_scratch_dir removes it
    with _SCRATCH_LOCK:
        _SCRATCH_DIRS.add(path)
    return path


def cleanup_scratch_dir(tmpdir: Optional[str]):
    """Remove a scratch directory and deregister it. Safe to call twice."""
    if not tmpdir:
        return
    with _SCRATCH_LOCK:
        _SCRATCH_DIRS.discard(tmpdir)
    if os.path.exists(tmpdir):
        cleanup_tmpdir_with_symlinks(tmpdir)


def _cleanup_all_scratch_dirs():
    with _SCRATCH_LOCK:
        live = list(_SCRATCH_DIRS)
    for path in live:
        cleanup_scratch_dir(path)


def install_signal_handlers():
    """Make SIGTERM/SIGINT unwind so the existing `finally` blocks run.

    A `finally` covers exceptions but not process death: CPython services the
    default SIGTERM by terminating without unwinding, which is why every
    `finally: cleanup...` in this file was silently bypassed whenever a run was
    killed or hit an outer `timeout`. Raising SystemExit from the handler turns
    the signal back into an ordinary unwind.

    Signal handlers can only be installed from the main thread; callers that are
    not on it get a no-op rather than an exception, since cleanup is a
    best-effort tidy-up and must never break a working run.
    """
    if threading.current_thread() is not threading.main_thread():
        return

    def _handler(signum, _frame):
        _cleanup_all_scratch_dirs()
        # 128+n is the conventional shell encoding for "killed by signal n";
        # preserving it keeps `timeout`'s 124/143 exit codes meaningful.
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):
            # Some embedding contexts disallow this. Not fatal.
            pass


def cleanup_tmpdir_with_symlinks(tmpdir: str):
    """Clean up a temp directory that may contain symlinks.

    We must remove symlinks first (without following them) before
    removing the directory, otherwise shutil.rmtree might follow symlinks.
    """
    tmpdir_path = Path(tmpdir)
    # First pass: remove symlinks
    for item in tmpdir_path.iterdir():
        if item.is_symlink():
            item.unlink()
    # Second pass: remove everything else
    for item in tmpdir_path.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
    # Finally remove the directory itself
    tmpdir_path.rmdir()


def find_test_functions(source_path: str) -> List[Tuple[str, rast.FnDef]]:
    """Find all @test functions in a source file."""
    source = Path(source_path).read_text()
    lexer = Lexer(source, source_path)
    tokens = lexer.tokenize()
    parser = Parser(tokens)
    module = parser.parse_module()

    tests = []
    for item in module.items:
        if isinstance(item, rast.FnDef) and item.has_attr('test'):
            tests.append((item.name, item))
    return tests


def strip_main_from_source(source: str) -> str:
    """Blank out any top-level main() function in `source`.

    `main` ends at the next non-blank, non-comment line indented no deeper
    than `fn main` itself, whatever it is (an attribute, `const`, `fn`...).
    Its lines are replaced by empty lines, not deleted, so every line after
    it keeps its number: assert and diagnostic locations stay right (#2181).
    """
    lines = source.split('\n')
    result_lines = []
    in_main = False
    main_indent = 0

    for line in lines:
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if in_main and stripped and not stripped.startswith('#') and indent <= main_indent:
            in_main = False
        header = stripped[4:].lstrip() if stripped.startswith('pub ') else stripped
        if not in_main and (header.startswith('fn main(') or header.startswith('fn main (')):
            in_main = True
            main_indent = indent
        result_lines.append('' if in_main else line)

    return '\n'.join(result_lines)


def setup_test_environment(source_path: str, tmpdir: str) -> Tuple[Optional[Path], Optional[List[Path]], Optional[str], Optional[Dict[str, DependencyMapping]]]:
    """Set up test environment and discover dependencies.

    Returns:
        (project_root, dependency_files, error_message, dependencies)
        dependency_files excludes the test file itself
        dependencies is the parsed DependencyMapping dict from ritz.toml
    """
    # Find project root
    project_root = None
    search_dir = Path(source_path).parent.resolve()
    while search_dir != search_dir.parent:
        if (search_dir / "ritz.toml").exists():
            project_root = search_dir
            break
        search_dir = search_dir.parent

    # Parse dependencies from ritz.toml (Issue #48)
    dependencies = {}
    # The harness is a scratch copy in tmpdir, so the test file's own
    # directory stands in for "relative to the importing file".
    source_roots = harness_source_roots(source_path, project_root)
    if project_root:
        dependencies = parse_project_dependencies(project_root)

        # Add ritzlib to source roots (from ritz project or RITZ_PATH)
        ritz0_dir = Path(__file__).parent.resolve()
        ritzlib_path = ritz0_dir.parent / "ritzlib"
        # DEBUG: print(f"DEBUG: ritz0_dir={ritz0_dir}, ritzlib_path={ritzlib_path}, exists={ritzlib_path.exists()}", file=sys.stderr)
        if ritzlib_path.exists():
            # Add the parent of ritzlib so imports like 'ritzlib.sys' work
            source_roots.append(str(ritz0_dir.parent))

        # Symlink common source directories
        for src_dir in ["lib", "src"]:
            src_path = project_root / src_dir
            if src_path.exists():
                real_path = src_path.resolve()
                link_path = Path(tmpdir) / src_dir
                if not link_path.exists():
                    os.symlink(real_path, link_path)

        # Symlink ritzlib - try project root first, then RITZ_PATH
        ritzlib_link = Path(tmpdir) / "ritzlib"
        if not ritzlib_link.exists():
            ritzlib_path = project_root / "ritzlib"
            if ritzlib_path.exists():
                os.symlink(ritzlib_path.resolve(), ritzlib_link)
            else:
                # Try to find ritzlib from RITZ_PATH or parent directories
                ritz_path_env = os.environ.get("RITZ_PATH", "")
                for p in ritz_path_env.split(":"):
                    if p:
                        ritzlib_candidate = Path(p) / "ritzlib"
                        if ritzlib_candidate.exists():
                            os.symlink(ritzlib_candidate.resolve(), ritzlib_link)
                            break
                else:
                    # Fallback: look for ritzlib relative to this file (test_runner.py)
                    ritz0_dir = Path(__file__).parent
                    ritzlib_candidate = ritz0_dir.parent / "ritzlib"
                    if ritzlib_candidate.exists():
                        os.symlink(ritzlib_candidate.resolve(), ritzlib_link)

    # Discover dependencies using a dummy harness
    original_source = Path(source_path).read_text()
    source_no_main = strip_main_from_source(original_source)
    dummy_harness = source_no_main + "\nfn main() -> i32\n  0\n"
    dummy_path = os.path.join(tmpdir, "dummy_harness.ritz")
    Path(dummy_path).write_text(dummy_harness)

    try:
        source_files = collect_all_source_files(
            dummy_path,
            project_root=str(project_root) if project_root else None,
            dependencies=dependencies if dependencies else None,
            source_roots=source_roots
        )
        # Remove the dummy harness from the list
        source_files = [f for f in source_files if Path(f).name != "dummy_harness.ritz"]
        return project_root, source_files, None, dependencies
    except Exception as e:
        return None, None, f"Import resolution failed: {e}", None


# Dependency objects come from the shared content-addressed
# store (projects/ritz/cas.py) that build.py writes, keyed exactly as build.py
# keys them. Before this every test file started from an empty in-memory
# cache and ran ritz0 once per module of its ritzlib closure: thousands of
# ritzlib compiles per `rz test --all`. Set RITZ_NO_CAS=1 to bypass it.
NO_CAS_ENV = "RITZ_NO_CAS"
_BUILD_MODULE = None


def _build_module():
    """build.py, imported once. It owns the store key and the object flags."""
    global _BUILD_MODULE
    if _BUILD_MODULE is None:
        import importlib.util
        pkg_dir = Path(__file__).resolve().parent.parent
        # Appended, not prepended: projects/ritz modules must not shadow
        # PyPI packages of the same name. build.py itself is loaded by path,
        # because a bare `import build` finds whichever `build` comes first on
        # sys.path (the `ritz0/build/` output directory, PyPA's `build`).
        if str(pkg_dir) not in sys.path:
            sys.path.append(str(pkg_dir))
        spec = importlib.util.spec_from_file_location("ritz_build_py", pkg_dir / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        _BUILD_MODULE = build
    return _BUILD_MODULE


def _cas_context(project_root, dependencies, compiler="ritz0"):
    """(build module, BuildCache, ArtifactStore) set up to resolve imports the
    way ritz0 is invoked below, or None if the store is disabled."""
    if os.environ.get(NO_CAS_ENV, "") not in ("", "0"):
        return None
    build = _build_module()
    cache = build.get_build_cache(compiler)
    cache.set_import_context(
        project_root=project_root,
        dependencies={n: (Path(d.path), list(d.sources)) for n, d in (dependencies or {}).items()},
        source_roots=project_source_roots(project_root),
    )
    return build, cache, build.cas.ArtifactStore()


def _ritz0_compile_dependency(ritz0_py: Path, src: str, ll_path: str,
                              project_root: Optional[Path],
                              dependencies: Optional[Dict[str, DependencyMapping]],
                              extra_flags: Sequence[str] = ()
                              ) -> Optional[str]:
    """`ritz0 <src> --no-runtime` to `ll_path`; an error message or None."""
    import json
    compile_cmd = [sys.executable, str(ritz0_py), src, "-o", ll_path, "--no-runtime"]
    compile_cmd.extend(extra_flags)

    # Pass dependencies to ritz0 if provided (Issue #48)
    if dependencies:
        deps_json = {
            name: {"path": str(spec.path), "sources": spec.sources}
            for name, spec in dependencies.items()
        }
        compile_cmd.extend(["--deps", json.dumps(deps_json)])

    # Pass project root if provided
    if project_root:
        compile_cmd.extend(["--project-root", str(project_root)])
    compile_cmd.extend(_sources_args(project_root))

    result = subprocess.run(compile_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return f"ritz0 failed for {Path(src).name}: {result.stderr}"
    _build_module().relay_compiler_warnings(result.stderr)
    return None


def compile_dependencies(
    source_files: List[Path],
    tmpdir: str,
    ll_cache: dict,
    dependencies: Dict[str, DependencyMapping] = None,
    project_root: Path = None,
    compiler: str = "ritz0",
    extra_flags: Sequence[str] = (),
) -> Tuple[List[str], Optional[str]]:
    """Compile dependencies to LLVM IR with `compiler`, using cache when possible.

    Args:
        source_files: List of source files to compile
        tmpdir: Temp directory for .ll files
        ll_cache: Dict mapping source path -> compiled .ll path (shared across tests)
        dependencies: ritz.toml dependency mappings for import resolution
        project_root: Project root directory

    Returns:
        (ll_files, error_message)
    """
    ritz0_dir = Path(__file__).parent
    ritz0_py = ritz0_dir / "ritz0.py"
    ll_files = []
    # A variant flag (the fuzz binary's --fuzz-counters) changes the IR, so
    # the CAS, which keys on source and compiler alone, must not answer it.
    ctx = (_cas_context(project_root, dependencies, compiler)
           if source_files and not extra_flags else None)

    for src in source_files:
        src_key = str(Path(src).resolve())

        # Check cache first
        if src_key in ll_cache:
            ll_files.append(ll_cache[src_key])
            continue

        path_hash = hashlib.md5(src_key.encode()).hexdigest()[:8]
        src_name = f"{Path(src).stem}_{path_hash}"
        ll_path = os.path.join(tmpdir, f"{src_name}.ll")
        obj_path = os.path.join(tmpdir, f"{src_name}.o")

        cas_key = None
        cas_material = None
        if ctx is not None:
            build, cache, store = ctx
            cas_key = build.cas_module_key(Path(src_key), cache, compiler)
            if cas_key is not None:
                cas_material = build.cas_module_material(Path(src_key), cache, compiler)

        def emit_ll(src=src, ll_path=ll_path) -> Optional[str]:
            """`compiler` --no-runtime of `src` into ll_path; an error, or None."""
            if compiler != "ritz0":
                return _ritz1_compile(compiler, str(src), ll_path, project_root,
                                      dependencies, *extra_flags)
            return _ritz0_compile_dependency(ritz0_py, str(src), ll_path, project_root,
                                             dependencies, extra_flags)

        if cas_key is None:
            error = emit_ll()
            if error:
                return None, error
        else:
            def build_fn(emit_ll=emit_ll, ll_path=ll_path, obj_path=obj_path):
                # Same pipeline as build.py: compile, verify (if asked), clang -c.
                error = (emit_ll()
                         or build.verify_ir(Path(ll_path), Path(src_key))
                         or build.compile_ll_to_obj(Path(ll_path), Path(obj_path), Path(src_key)))
                if error:
                    raise build.cas.BuildFailed(error)
                return {"ll": Path(ll_path), "o": Path(obj_path)}
            # single-flight. Parallel test_runner processes that
            # miss on one key together compile it once; the rest wait and hit.
            ident = build.cas.module_identity(Path(src_key))
            # fetch, not get_or_build + copy: gc may remove a hit before it
            # is copied out.
            try:
                meta = {"module": ident, "compiler": compiler}
                if cas_material is not None:
                    meta["material"] = cas_material
                store.fetch(cas_key, "o", build_fn, Path(obj_path), identity=ident,
                            meta=meta)
            except build.cas.BuildFailed as e:
                return None, str(e)
            ll_path = obj_path

        ll_cache[src_key] = ll_path
        ll_files.append(ll_path)

    return ll_files, None


def _compile_harness(
    harness_path: str,
    harness_ll: str,
    project_root: Optional[Path],
    dependencies: Optional[Dict[str, DependencyMapping]],
    compiler: str = "ritz0",
    source_path: Optional[str] = None,
) -> Optional[str]:
    """Compile a test file in test mode (`--test-table`) to LLVM IR.

    Compiled *with* the runtime: its `_start` calls ritzunit's `main`. Returns an
    error message, or None on success.
    """
    if compiler != "ritz0":
        return _ritz1_compile(compiler, harness_path, harness_ll, project_root,
                              dependencies, "--test-table")
    import json
    ritz0_py = Path(__file__).parent / "ritz0.py"
    compile_cmd = [sys.executable, str(ritz0_py), harness_path, "-o", harness_ll, "--test-table"]

    # Pass dependencies to ritz0 for harness compilation (Issue #48)
    if dependencies:
        deps_json = {
            name: {"path": str(spec.path), "sources": spec.sources}
            for name, spec in dependencies.items()
        }
        compile_cmd.extend(["--deps", json.dumps(deps_json)])

    # Pass project root for import resolution
    if project_root:
        compile_cmd.extend(["--project-root", str(project_root)])
    roots = harness_source_roots(source_path or harness_path, project_root)
    compile_cmd.extend(["--sources", json.dumps(roots)])

    result = subprocess.run(compile_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return f"ritz0 failed for harness: {result.stderr}"
    # A test file's call to its package's private fn: shown
    # by build.py's run_test_file, which relays this run's warning lines.
    _build_module().relay_compiler_warnings(result.stderr)
    return None


PREBUILT_OBJECTS_ENV = "RZ_PREBUILT_OBJECTS"


def _prebuilt_objects() -> dict:
    """Objects `rz test` already compiled for this file's modules: the
    manifest named by RZ_PREBUILT_OBJECTS, one `<source>\t<object>` per line.
    A module listed here is linked from its object, not compiled again."""
    manifest = os.environ.get(PREBUILT_OBJECTS_ENV, "")
    if not manifest or not Path(manifest).is_file():
        return {}
    objects = {}
    for line in Path(manifest).read_text().splitlines():
        src, sep, obj = line.partition("\t")
        if sep and Path(obj).is_file():
            objects[str(Path(src).resolve())] = obj
    return objects


def _cas_enabled() -> bool:
    return os.environ.get(NO_CAS_ENV, "") in ("", "0")


def _forced_source_dirs(project_root: Optional[Path]) -> set:
    """The dependency directories `project_root`'s ritz.toml says
    `prebuilt = false` for: their packages compile from source."""
    if project_root is None or not (Path(project_root) / "ritz.toml").is_file():
        return set()
    with open(Path(project_root) / "ritz.toml", "rb") as f:
        deps = tomllib.load(f).get("dependencies", {})
    mapped = parse_project_dependencies(Path(project_root))
    return {Path(mapped[n].path).resolve() for n, spec in deps.items()
            if isinstance(spec, dict) and spec.get("prebuilt") is False and n in mapped}


def _package_plan(sources, dependencies, project_root, compiler: str, decided=None):
    """package_link.plan (AGAST #4866) for a closure that resolves under
    `project_root` and `dependencies`: which packages' archives the test
    binary links, and which it compiles. With the store off (RITZ_NO_CAS)
    every package compiles from source."""
    build = _build_module()
    import package_link
    ctx = _cas_context(project_root, dependencies, compiler)
    cache = ctx[1] if ctx is not None else build.get_build_cache(compiler)
    return package_link.plan(
        [Path(s) for s in sources],
        key_of=lambda p: build.cas_module_key(p, cache, compiler),
        compiler=compiler, compiler_fp=cache._get_current_compiler_hash(),
        use_cache=ctx is not None, forced=_forced_source_dirs(project_root),
        decided=decided)


def _write_scratch_archives(swaps, tmpdir: str, ll_cache: dict) -> Optional[str]:
    """Each refused package's scratch `lib<name>.a` (package_link), from
    the objects `ll_cache` holds for its modules. An error, or None."""
    for swap in swaps:
        if swap.prebuilt or swap.scratch is not None:
            continue
        objects = {}
        for m in swap.modules:
            obj, error = _as_object(ll_cache[str(Path(m).resolve())], tmpdir)
            if error:
                return f"lib{swap.info.name}: {error}"
            objects[m] = Path(obj)
        out = Path(tmpdir) / f"pkg-{swap.info.name}" / f"lib{swap.info.name}.a"
        out.parent.mkdir(parents=True, exist_ok=True)
        error = _build_module().write_archive(out, swap.scratch_order(objects))
        if error:
            return f"lib{swap.info.name}: {error}"
        swap.scratch = out
    return None


def _harness_obj(source_path: str, harness_path: str, harness_ll: str,
                 project_root: Optional[Path],
                 dependencies: Optional[Dict[str, DependencyMapping]],
                 closure: List[Path],
                 compiler: str = "ritz0") -> Tuple[Optional[str], Optional[str]]:
    """The test file's `--test-table` harness as an -O2 object: (obj, error).

    AGAST #1917: compiled by build.compile_ll_to_obj (-O2) like every other
    object and every shipped program; linked as .ll it was -O0, and tests
    that pass only unoptimised hid real bugs.

    AGAST #1915: from the artifact store when it has it, keyed on the harness
    source and its closure's interfaces (build.cas_harness_key). Before this
    every file of every warm `rz test --all` recompiled IR it had produced
    before: ~0.75 s x 180 files. The object is stored, not the IR, so a warm
    run pays for no clang -O2 either.
    """
    harness_obj = os.path.join(os.path.dirname(harness_ll), Path(harness_ll).stem + ".rzu.o")

    def compile_it() -> Optional[str]:
        return (_compile_harness(harness_path, harness_ll, project_root, dependencies, compiler,
                                 source_path)
                or _build_module().compile_ll_to_obj(
                    Path(harness_ll), Path(harness_obj), Path(source_path)))

    if not _cas_enabled():
        error = compile_it()
        return (None, error) if error else (harness_obj, None)
    build = _build_module()
    key = build.cas_harness_key(Path(harness_path), closure, compiler)
    if key is None:
        error = compile_it()
        return (None, error) if error else (harness_obj, None)

    def build_fn():
        error = compile_it()
        if error:
            raise build.cas.BuildFailed(error)
        return {"ll": Path(harness_ll), "o": Path(harness_obj)}

    ident = build.cas.module_identity(Path(source_path)) + "#test-table"
    try:  # fetch: gc may remove a hit before it is copied out
        build.cas.ArtifactStore().fetch(key, "o", build_fn, Path(harness_obj), identity=ident,
                                        meta={"module": ident, "compiler": compiler})
    except build.cas.BuildFailed as e:
        return None, str(e)
    return harness_obj, None


def _link(objects: List[str], exe_path: str,
          archives=()) -> Tuple[Optional[str], Optional[str]]:
    """Link objects / .ll files, then the packages' `archives` in one group
    (build.link_hosted's rule), into an executable. Returns (exe_path, error)."""
    # -march=native enables host CPU features (AES-NI, AVX2, etc.).  -msha is
    # added unconditionally because code such as cryptosec's test_sha_ni.ritz
    # emits SHA-NI intrinsics (sha256rnds2/msg1/msg2).  Even when nothing
    # calls such a function, LLVM's instruction selector still has to lower
    # its body and aborts with "Cannot select intrinsic" without +sha.
    # On a host without SHA-NI silicon the binary will SIGILL only if the
    # function is actually called.  This mirrors
    # the flag set used by build.py's link path.
    clang_cmd = (["clang"] + objects + _build_module().archive_group(archives, "-Wl,")
                 + ["-o", exe_path, "-nostdlib", "-no-pie", "-g", "-march=native", "-msha"])
    result = subprocess.run(clang_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return None, f"clang failed: {result.stderr}"
    return exe_path, None


# ---------------------------------------------------------------------------
# ritzunit: the `main` of every test binary
# ---------------------------------------------------------------------------

RITZUNIT_ROOT = Path(__file__).resolve().parent.parent.parent / "ritzunit"
RITZUNIT_MAIN = RITZUNIT_ROOT / "src" / "bin_main.ritz"

# Per-test CPU-time budget handed to ritzunit (-t): a loaded host cannot
# stretch it, and a test that blocks is stopped by ritzunit's wall-clock
# guard at ten times it. `RITZ_TEST_CASE_TIMEOUT_MS` raises it; unset keeps
# the 10 s default.
TEST_TIMEOUT_MS = int(os.environ.get("RITZ_TEST_CASE_TIMEOUT_MS", "10000"))

# A test this long is named on the `rz test` file line. ritzunit already
# records it; the listing was the only place it was dropped.
SLOW_TEST_MS = 1000


class FileResult(tuple):
    """`(passed, failed, failures)` plus the binary's own timings.

    A 3-tuple, so `passed, failed, failures = run_test_file(...)` and
    `run_test_file(...)[:2]` keep working. `binary_ms` is ritzunit's
    `summary.duration_ms`, or None when the binary did not report one.
    `slow` is `(name, duration_ms)` for every test at or over `SLOW_TEST_MS`.
    `skipped` is `summary.skipped`: tests that could not run (a missing
    reference program), neither passed nor failed. `timed_out_s` is the run
    budget the binary was killed at, or None when it finished.
    """

    def __new__(cls, passed, failed, failures, binary_ms=None, slow=(), skipped=0,
                timed_out_s=None):
        self = super().__new__(cls, (passed, failed, list(failures)))
        self.binary_ms = binary_ms
        self.slow = tuple(slow)
        self.skipped = int(skipped)
        self.timed_out_s = timed_out_s
        return self


def _report_timings(report: dict):
    """`(binary_ms, slow)` from a ritzunit JSON report.

    `binary_ms` is None when the summary has no duration. `slow` keeps tests
    whose own `duration_ms` is at least one second, in report order.
    """
    summary = report.get("summary") or {}
    try:
        binary_ms = int(summary["duration_ms"])
    except (KeyError, TypeError, ValueError):
        binary_ms = None
    slow = []
    for t in report.get("tests") or []:
        name = t.get("name")
        try:
            ms = int(t.get("duration_ms"))
        except (TypeError, ValueError):
            continue
        if isinstance(name, str) and name and ms >= SLOW_TEST_MS:
            slow.append((name, ms))
    return binary_ms, slow


def runner_args(update_snapshots: bool = False,
                snapshot_state: Optional[str] = None,
                name_filter: Optional[str] = None) -> List[str]:
    """ritzunit's flags: the JSON report is what passes or fails the file.

    `name_filter` is ritzunit's `-f` expression (`rz test PKG -k EXPR`): the
    binary runs only the tests it selects. None or empty runs them all.

    `--snapshot-state` is a scratch file the binary appends the snapshots it
    used and wrote to; report_snapshots reads it after the run.
    """
    args = ["--json", "--no-color", "-t", str(TEST_TIMEOUT_MS)]
    if name_filter:
        args += ["-f", name_filter]
    if update_snapshots:
        args.append("--update-snapshots")
    if snapshot_state:
        args += ["--snapshot-state", str(snapshot_state)]
    return args


def report_snapshots(state_path: str, pkg_dir: str,
                     test_names) -> List[str]:
    """The `./rz test` lines a run's snapshot state file calls for.

    `U\\t<test>\\t<name>` records a compared snapshot, `W\\t...` one written.
    Every written file is listed. A `test/snapshots/<test>/*.snap` whose test
    is in `test_names` but which no `U` line names is stale: nothing in the
    run used it, so it is reported rather than deleted.

    The file is the binary's, so a malformed or missing one yields no lines.
    """
    try:
        text = Path(state_path).read_text()
    except (OSError, UnicodeDecodeError):
        return []
    used = set()
    written: List[str] = []
    seen_written = set()
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 3 or not parts[1] or not parts[2]:
            continue
        kind, test, name = parts
        if kind in ("U", "W"):
            used.add((test, name))
        if kind == "W" and (test, name) not in seen_written:
            seen_written.add((test, name))
            written.append(f"snapshot updated: test/snapshots/{test}/{name}.snap")
    stale = []
    for test in test_names:
        snapdir = Path(pkg_dir) / "test" / "snapshots" / test
        if not snapdir.is_dir():
            continue
        for snap in sorted(snapdir.glob("*.snap")):
            if (test, snap.stem) not in used:
                stale.append(f"stale snapshot: test/snapshots/{test}/{snap.stem}.snap")
    return written + stale


def _ritzunit_import_context():
    """(dependencies, source_roots) that ritzunit's own sources resolve under."""
    deps = parse_project_dependencies(RITZUNIT_ROOT)
    roots = project_source_roots(RITZUNIT_ROOT) + [str(Path(__file__).resolve().parent.parent)]
    return deps, roots


def _ritzunit_sources() -> List[str]:
    """ritzunit's source closure, as collect_all_source_files orders it.

    AGAST #1920: every file unit is its own process and resolved the same
    closure again (~900 Path.resolve calls, ~0.07 s); it is kept in the
    build.py closure memo, reused while every file has the same content.
    Raises what resolution raises.
    """
    deps, roots = _ritzunit_import_context()
    build = _build_module() if _cas_enabled() else None
    memo = None
    if build is not None:
        memo = {"kind": "ritzunit_sources", "main": str(RITZUNIT_MAIN),
                "root": str(RITZUNIT_ROOT), "roots": roots,
                "deps": sorted((n, str(d.path), list(d.sources)) for n, d in deps.items()),
                "ritz_path": os.environ.get("RITZ_PATH", "")}
        hit = build.closure_memo_get(memo)
        if hit is not None:
            return list(hit["sources"])
    sources = collect_all_source_files(
        str(RITZUNIT_MAIN), project_root=str(RITZUNIT_ROOT),
        dependencies=deps, source_roots=roots)
    if memo is not None:
        build.closure_memo_put(memo, {"sources": sources}, sources)
    return sources


def _as_object(path: str, tmpdir: str) -> Tuple[Optional[str], Optional[str]]:
    """An object file for `path`: itself if already one, else `clang -c` of the .ll."""
    if path.endswith(".o"):
        return path, None
    obj = os.path.join(tmpdir, Path(path).stem + ".rzu.o")
    error = _build_module().compile_ll_to_obj(Path(path), Path(obj), Path(path))
    return (None, error) if error else (obj, None)


def _runner_main_object(swap, tmpdir: str, ll_cache: dict,
                        driver: Path) -> Tuple[Optional[str], Optional[str]]:
    """The object defining the runner's own `main` for `swap`: `driver`.

    A packaged ritzunit [[lib]] holds `src/bin_main.ritz` and also
    `src/bench_main.ritz` and `src/fuzz_main.ritz`, each defining `main`.
    Pulling the archive with `ld -r -u main` takes whichever member `ar`
    lists first, so a packed archive could make the wrong driver the binary's
    main (bench_main's `__ritz_bench_table` undefined, say). The archive's
    stamp names the driver's member, so select that one. A package compiled
    from source has the object in `ll_cache` already; both return a path, or
    an error.

    Returns (object, error).
    """
    main = Path(driver).resolve()
    if not swap.prebuilt:
        out = ll_cache.get(str(main))
        if out is None:
            return None, f"{main.name} was not compiled"
        return _as_object(out, tmpdir)
    rel = main.relative_to(swap.info.dir.resolve()).as_posix()
    stamp = swap.archive.modules.get(rel)
    if stamp is None:
        return None, f"{swap.info.name}: {rel} is not in {swap.path().name}"
    archiver = _build_module().find_archiver()
    if archiver is None:
        return None, "Neither llvm-ar nor ar found in PATH"
    result = subprocess.run([archiver, "p", str(swap.path()), stamp.member],
                            capture_output=True)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        return None, f"{archiver} p {swap.path().name} {stamp.member}: {detail}"
    out = os.path.join(tmpdir, f"ritzunit_{stamp.member}")
    Path(out).write_bytes(result.stdout)
    return out, None


def build_runner_objects(tmpdir: str, ll_cache: dict, test_modules=(),
                         compiler: str = "ritz0", plan=None,
                         sources=None, driver=None) -> Tuple[List[str], Optional[str]]:
    """Objects that make ritzunit the test binary's `main`.

    Every module the runner needs and the test does not (`test_modules`:
    the test's own dependency sources) is combined with `ld -r`, and every
    entity but `main` and the COMDAT members is made local (`objcopy -G`,
    see `_weak_defined_symbols`). Dependency objects are compiled with
    external linkage throughout, and the runner brings names the program may
    define too: its own `run_tests`, `parse_args`, `json_record_pass`,
    `g_verbose` (spire, http), and the ritzlib modules only it imports
    (ritzlib.string's `string_contains`; mausoleum defines one). Localized,
    none of them can clash with the program.

    Weak definitions stay global because they are COMDAT groups
    (`weak_odr`: a generated `E.from`; a generic's instance was
    `linkonce_odr` until AGAST #4609 made it internal), and two objects may hold the same group: the runner's
    copy and the shared dependency's. The final link keeps one and discards
    the other, but a reference from the runner's merged `.text` can only
    reach the survivor if the name is global. Localized, the reference points
    at a discarded group and the link fails ("`vec_push$u8' referenced in
    section `.text' ... defined in discarded section"). Localizing a COMDAT
    member is never needed: duplicates are supposed to collapse, and a weak
    name that also exists in the program resolves the same way.

    A module the test imports as well stays an ordinary global object, linked
    once and shared: `ll_cache` is shared with the test's dependencies, so it
    is not compiled twice either.

    Package modules (AGAST #4866, `plan`: package_link's, which
    build_test_binary makes with the test's packages decided) are not
    objects here. A package the test reaches too is linked from its
    archive by the final link, globally, like a shared module. One only
    the runner reaches is pulled from its archive into the merged object
    (`ld -r`, the archives in a group) and localized with it. The runner's
    `main` is named, not taken by first match: a packaged ritzunit archive
    also holds the bench and fuzz drivers' `main`s. `driver` is the entry
    file whose `main` this runner is (`RITZUNIT_MAIN` when omitted); the
    bench and fuzz runners pass theirs.

    Returns (objects, error).
    """
    deps, _roots = _ritzunit_import_context()
    try:
        sources = sources if sources is not None else _ritzunit_sources()
    except Exception as e:  # noqa: BLE001 -- reported as the file's failure
        return [], f"ritzunit import resolution failed: {e}"
    if plan is None:
        plan = _package_plan(sources, deps, RITZUNIT_ROOT, compiler)
    _compiled, error = compile_dependencies(
        [Path(f) for f in plan.compiled(sources)], tmpdir, ll_cache,
        dependencies=deps, project_root=RITZUNIT_ROOT, compiler=compiler)
    if error:
        return [], f"ritzunit: {error}"

    shared_with_test = {Path(m).resolve() for m in test_modules}
    runner_only = [s for s in plan.swaps
                   if not any(Path(m).resolve() in shared_with_test for m in s.modules)]
    error = _write_scratch_archives(runner_only, tmpdir, ll_cache)
    if error:
        return [], f"ritzunit: {error}"
    own, shared = [], []
    for src in plan.own:
        out = ll_cache[str(Path(src).resolve())]
        if Path(src).resolve() not in shared_with_test:
            obj, error = _as_object(out, tmpdir)
            if error:
                return [], f"ritzunit: {error}"
            own.append(obj)
        else:
            shared.append(out)

    runner = os.path.join(tmpdir, "ritzunit_runner.o")
    main_path = Path(driver or RITZUNIT_MAIN).resolve()
    main_swap = next((s for s in plan.swaps
                      if main_path in {Path(m).resolve() for m in s.modules}), None)
    main_object = None
    if main_swap is not None:
        main_object, error = _runner_main_object(main_swap, tmpdir, ll_cache,
                                                 main_path)
        if error:
            return [], f"ritzunit: {error}"
        if not any(s is main_swap for s in runner_only):
            # A module of this package is the test's too, so the final link
            # takes the archive: link its main there, don't merge it here.
            shared.append(main_object)
            main_object = None
    pulled = []
    if runner_only:
        pulled = _build_module().archive_group([s.path() for s in runner_only])
    merge = [*own, *([main_object] if main_object else []), *pulled]
    if not merge:
        # Every module the runner needs is the test's too: the final link
        # takes the archives, and there is nothing to merge or localize.
        return shared, None
    result = subprocess.run(["ld", "-r", "-o", runner, *merge],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return [], f"ritzunit: ld failed: {result.stderr}"

    keep, error = _keep_global_symbols(runner)
    if error:
        return [], f"ritzunit: {error}"
    hooks, error = _platform_hooks_defined(runner)
    if error:
        return [], f"ritzunit: {error}"
    keep_file = os.path.join(tmpdir, "ritzunit_keep_global.txt")
    Path(keep_file).write_text("\n".join(keep + hooks) + "\n")
    result = subprocess.run(
        ["objcopy", f"--keep-global-symbols={keep_file}",
         *[f"--weaken-symbol={h}" for h in hooks], runner],
        capture_output=True, text=True)
    if result.returncode != 0:
        return [], f"ritzunit: objcopy failed: {result.stderr}"
    return shared + [runner], None


# The core's platform hooks (ritzlib.memory, ritzlib.hashmap): ritzlib.sys
# defines them for a hosted program, and the module holding `_start` (the test
# module) emits weak raw-syscall stand-ins for a program that links no sys.
PLATFORM_HOOKS = ("ritz_platform_page_map", "ritz_platform_page_unmap",
                  "ritz_platform_fatal", "ritz_platform_random_key")


def _platform_hooks_defined(obj: str) -> Tuple[List[str], Optional[str]]:
    """The platform hooks `obj` defines strongly: ritzlib.sys's, in the runner.

    build_runner_objects keeps these global but weakens them, instead of
    localizing them with the rest. Localized, a test that does not import
    ritzlib.sys itself would call the test module's stand-ins and never sys's
    hooks. Weak, a test module's own strong hook (a kernel's, a stub) still
    wins, and otherwise the runner's copy does: the final link takes the
    runner before the test module (build_test_binary), and the linker keeps
    the first weak definition it meets. A hook `obj` only references is left
    alone: weakening an undefined reference would let it resolve to nothing.
    """
    result = subprocess.run(["readelf", "-sW", obj],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return [], f"readelf failed: {result.stderr}"
    hooks = []
    for line in result.stdout.splitlines():
        parts = line.split()
        # Num: Value Size Type Bind Vis Ndx Name
        if len(parts) == 8 and parts[4] == "GLOBAL" and parts[6] != "UND" \
                and parts[7] in PLATFORM_HOOKS:
            hooks.append(parts[7])
    return list(dict.fromkeys(hooks)), None


def _keep_global_symbols(obj: str) -> Tuple[List[str], Optional[str]]:
    """`main` plus every weak symbol `obj` defines: the names objcopy keeps
    global in the merged runner (see build_runner_objects).

    An ODR (`weak_odr`) definition is WEAK in its object; one that LLVM
    inlines away leaves no symbol at all. Reading the list from the merged
    object rather than naming the generic functions keeps this independent
    of which ones the optimiser decided to keep.
    """
    result = subprocess.run(["readelf", "-sW", obj],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return [], f"readelf failed: {result.stderr}"
    keep = ["main"]
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 8 or not parts[0].endswith(":"):
            continue
        try:
            int(parts[0][:-1])
        except ValueError:
            continue
        # Num: Value Size Type Bind Vis Ndx Name
        typ, bind, ndx, name = parts[3], parts[4], parts[6], " ".join(parts[7:])
        if bind == "WEAK" and ndx != "UND" and typ != "SECTION" and name:
            keep.append(name)
    return list(dict.fromkeys(keep)), None


def build_test_binary(source_path: str, tmpdir: str,
                      compiler: str = "ritz0") -> Tuple[Optional[str], Optional[str]]:
    """Compile and link `source_path`'s test binary in `tmpdir` with `compiler`.

    Every object in it, ritzunit's included, is built by `compiler`.

    Returns (exe_path, error).
    """
    project_root, dep_files, error, dependencies = setup_test_environment(source_path, tmpdir)
    if error:
        return None, error
    dep_files = dep_files or []

    # Each package's archive, or why not, decided for the
    # test's closure and then for ritzunit's, before anything compiles.
    try:
        runner_sources = _ritzunit_sources()
    except Exception as e:  # noqa: BLE001 -- reported as the file's failure
        return None, f"ritzunit import resolution failed: {e}"
    test_plan = _package_plan(dep_files, dependencies, project_root, compiler)
    runner_deps, _roots = _ritzunit_import_context()
    runner_plan = _package_plan(runner_sources, runner_deps, RITZUNIT_ROOT, compiler,
                                decided=test_plan.swaps)

    ll_cache = _prebuilt_objects()
    _compiled, error = compile_dependencies(
        test_plan.compiled(dep_files), tmpdir, ll_cache,
        dependencies=dependencies, project_root=project_root, compiler=compiler)
    if error:
        return None, error

    runner_objects, error = build_runner_objects(tmpdir, ll_cache, dep_files, compiler,
                                                 plan=runner_plan, sources=runner_sources)
    if error:
        return None, error
    # The test's packages, ritzunit's modules of them included.
    error = _write_scratch_archives(test_plan.swaps, tmpdir, ll_cache)
    if error:
        return None, error
    dep_objects = [ll_cache[str(Path(f).resolve())] for f in test_plan.own]

    # The file's own `main` is dropped by test mode; for ritz0 it is stripped
    # here too because it is not part of what is being tested and need not
    # compile. ritz1 resolves imports from the file's own directory first, so
    # it compiles the file in place; it drops `main` before emitting anything.
    harness_ll = os.path.join(tmpdir, "test_main.ll")
    if compiler == "ritz0":
        # Named after the test file: an assert reports its file's basename
        # and a diagnostic names the file it came from.
        harness_path = os.path.join(tmpdir, Path(source_path).name)
        Path(harness_path).write_text(strip_main_from_source(Path(source_path).read_text()))
    else:
        harness_path = str(Path(source_path).resolve())
    harness_obj, error = _harness_obj(source_path, harness_path, harness_ll, project_root,
                                      dependencies, [Path(f) for f in dep_files or []],
                                      compiler)
    if error:
        # ritz0 compiled a scratch copy: name the file the user can open.
        return None, error.replace(harness_path, str(source_path))

    # A module both the test and ritzunit import is in both lists once. The
    # harness goes last: its weak platform hook stand-ins must come after the
    # runner's weak ritzlib.sys hooks (_platform_hooks_defined).
    objects = list(dict.fromkeys(dep_objects + runner_objects))
    return _link(objects + [harness_obj], os.path.join(tmpdir, "test"),
                 [str(s.path()) for s in test_plan.swaps])


def _indent(text: str) -> str:
    return text.rstrip("\n").replace("\n", "\n      ")


def failures_from_report(report: dict) -> List[str]:
    """One message per test that did not pass, as `ritz0 --test` prints them."""
    failures = []
    for t in report.get("tests", []):
        status = t.get("status")
        if status in ("pass", "skip"):
            continue
        name = t.get("name", "?")
        if status == "crash":
            msg = f"{name}: crashed with signal {t.get('signal', '?')}"
        elif status == "timeout":
            msg = f"{name}: timeout"
        else:
            msg = f"{name}: exited with code {t.get('exit_code', '?')}"
        output = t.get("output", "")
        if output.strip():
            msg += "\n      " + _indent(output)
        failures.append(msg)
    return failures


# The test binary's run, not its build: a cold build compiles the file's whole
# import closure and is bounded separately (build.py's RITZ_TEST_BUILD_TIMEOUT).
RUN_TIMEOUT_ENV = "RITZ_TEST_TIMEOUT"
RUN_TIMEOUT_DEFAULT = 180


def run_timeout() -> int:
    """Seconds the test binary may run: RUN_TIMEOUT_ENV, else the default."""
    return int(os.environ.get(RUN_TIMEOUT_ENV, str(RUN_TIMEOUT_DEFAULT)))


def run_as_group(cmd, *, timeout: int, cwd: str | None = None) -> subprocess.CompletedProcess:
    """subprocess.run(cmd, capture_output=True, timeout=timeout), with the
    child leading a process group of its own that is SIGKILLed as a whole on
    a timeout or an exception here (Ctrl-C): subprocess.run would kill the
    child alone and leave what it started running.

    Raises subprocess.TimeoutExpired, as subprocess.run does.
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=cwd, process_group=0)
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException:
        # The leader is not reaped yet, so its pid still names this group
        # and no other.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def run_test_binary(exe_path: str, cwd: Optional[str] = None,
                    update_snapshots: bool = False,
                    snapshot_state: Optional[str] = None,
                    test_names=(),
                    name_filter: Optional[str] = None) -> FileResult:
    """Run a test binary once; return (passed, failed, failure_messages).

    ritzunit exits 0 when every test passed and 1 otherwise; anything else, or
    a report that does not parse, means the runner itself failed. The result
    also carries the report's binary duration and any test at or over one
    second (`FileResult`).

    With `snapshot_state`, snapshot lines (updated files, stale files) are
    reported on stderr after the run.
    """
    timeout = run_timeout()
    try:
        result = run_as_group(
            [exe_path] + runner_args(update_snapshots, snapshot_state, name_filter),
            timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired:
        return FileResult(0, 1, [f"test binary timed out after {timeout}s"],
                          binary_ms=timeout * 1000, timed_out_s=timeout)
    if snapshot_state:
        for line in report_snapshots(snapshot_state, cwd or os.getcwd(), test_names):
            print(line, file=sys.stderr)
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    try:
        report = json.loads(result.stdout.decode("utf-8", errors="replace"))
        summary = report["summary"]
    except (ValueError, KeyError, TypeError):
        report = None
    if report is None or result.returncode not in (0, 1):
        msg = f"test runner exited with code {result.returncode} without a report"
        if stderr:
            msg += "\n      " + _indent(stderr)
        return FileResult(0, 1, [msg])
    passed = summary["passed"]
    failed = summary["failed"] + summary["crashed"] + summary["timeout"]
    skipped = int(summary.get("skipped", 0) or 0)
    failures = failures_from_report(report)
    if (failed > 0) != (result.returncode == 1):
        failures.append(f"test runner exit code {result.returncode} disagrees with "
                        f"its report ({failed} failed)")
        failed = max(failed, 1)
    binary_ms, slow = _report_timings(report)
    return FileResult(passed, failed, failures, binary_ms=binary_ms, slow=slow,
                      skipped=skipped)


class BuildFailedError(Exception):
    """A test file's binary could not be built, so none of its tests ran.

    Not a test failure (AGAST #3795): charging the compile error to each
    [[test]] fn printed "0 passed, 7 failed" for a file that did not parse,
    and build.py read that as assertion failures (the #1345 misreport).

    Named `TestBuildError` until AGAST #5011: this module matches pytest's
    `test_*.py`, so pytest tried to collect the class as tests and warned on
    every run (harness/warnings_gate.py now makes that an error).
    """


def first_diagnostic(error: str) -> str:
    """The compiler's first diagnostic in a build error: the line to show.

    The first line that says "error" (ritz1's `file:l:c: error: ...`,
    ritz0's `Compiler error: file:l:c: ...`), without the "<compiler> failed
    for <file>: " prefix this module puts on it; else the first line.
    """
    lines = [ln.strip() for ln in error.splitlines() if ln.strip()]
    if not lines:
        return "(no output)"
    lines[0] = re.sub(r"^\S+ failed for [^:]+: ", "", lines[0])
    for line in lines:
        if re.search(r"error", line, re.IGNORECASE):
            return line
    return lines[0]


def run_test_file(source_path: str, verbose: bool = False,
                  compiler: str = "ritz0", update_snapshots: bool = False,
                  on_built: Callable[[], None] | None = None,
                  name_filter: Optional[str] = None) -> FileResult:
    """Build `source_path`'s test binary with `compiler` and run it.

    Returns (passed, failed, failure_messages), with `binary_ms` and `slow`
    when the binary reported them (`FileResult`). Raises BuildFailedError, with
    the build error, if the binary cannot be built.

    `update_snapshots` lets the binary rewrite its snapshots; the scratch
    state file in the build directory is what report_snapshots reads.
    `on_built` is called between the build and the run, so a caller can give
    each its own time budget. `name_filter` is runner_args'.
    """
    tests = find_test_functions(source_path)
    if not tests:
        return FileResult(0, 0, [])

    tmpdir = None
    try:
        tmpdir = make_scratch_dir()
        if verbose:
            print(f"  Building test binary for {len(tests)} tests...", flush=True)
        exe_path, error = build_test_binary(source_path, tmpdir, compiler)
        if error:
            raise BuildFailedError(error)
        if on_built is not None:
            on_built()
        result = run_test_binary(exe_path, update_snapshots=update_snapshots,
                                 snapshot_state=os.path.join(tmpdir, "snapshot-state"),
                                 test_names=[name for name, _ in tests],
                                 name_filter=name_filter)
        if verbose:
            for f in result[2]:
                print(f"  FAIL {f}")
        return result
    finally:
        if tmpdir and os.path.exists(tmpdir):
            cleanup_scratch_dir(tmpdir)


def _print_error(file_path: str, error: str) -> None:
    """`Error in <file>: <first diagnostic>`, the line build.py shows.

    build.py shows 200 characters of it: the file's directory, spelled out
    in front of each name, would use most of them.
    """
    where = str(Path(file_path).resolve().parent) + os.sep
    diag = first_diagnostic(error).replace(where, "")
    print(f"Error in {Path(file_path).name}: {diag}", file=sys.stderr)


def _print_timings(result) -> None:
    """Lines build.py reads back out of this report.

    `binary_ms N` is the test binary's own duration. `binary_timeout N` says
    it was killed at its N-second run budget, which build.py reports as a
    TIMEOUT. `slow <name> N` is one test that ran at least a second. All sit
    above the harness summary, so classify_test_file's "N passed, M failed"
    scan is unchanged.
    """
    binary_ms = getattr(result, "binary_ms", None)
    if binary_ms is not None:
        print(f"binary_ms {int(binary_ms)}")
    timed_out_s = getattr(result, "timed_out_s", None)
    if timed_out_s is not None:
        print(f"binary_timeout {int(timed_out_s)}")
    for name, ms in getattr(result, "slow", ()):
        print(f"slow {name} {int(ms)}")


def run_files(files: List[str], verbose: bool = False, compiler: str = "ritz0",
              update_snapshots: bool = False,
              on_built: Callable[[], None] | None = None,
              name_filter: Optional[str] = None) -> int:
    """Run test files; print the report `ritz0 --test` prints; its exit code.

    The report ends with "N passed, M failed[, K errored]", which build.py's
    classify_test_file reads, so `ritz0 --test` and build.py's in-process
    unit (AGAST #1915) must share this one printer. A file that did not
    build, or whose run raised, is one errored file, not failed tests
    (AGAST #3795); its first diagnostic goes to stderr as "Error in ...",
    the line build.py shows for a compile-failed file.
    """
    total_passed = 0
    total_failed = 0
    total_skipped = 0
    errored = 0
    all_failures = []

    for file_path in files:
        if verbose:
            print(f"\n{file_path}:")
        try:
            result = run_test_file(file_path, verbose, compiler, update_snapshots,
                                   on_built=on_built, name_filter=name_filter)
            passed, failed, failures = result
            _print_timings(result)
            total_passed += passed
            total_failed += failed
            total_skipped += getattr(result, "skipped", 0)
            all_failures.extend(failures)
        except BuildFailedError as e:
            _print_error(file_path, str(e))
            errored += 1
            all_failures.append(f"{file_path}: did not build: {e}")
        except Exception as e:  # noqa: BLE001 -- the file's verdict, not a crash
            _print_error(file_path, str(e))
            errored += 1
            all_failures.append(f"{file_path}: error")

    summary = f"\n{total_passed} passed, {total_failed} failed"
    if errored:
        summary += f", {errored} errored"
    # After errored so build_testrun's _HARNESS_SUMMARY still reads its group.
    if total_skipped:
        summary += f", {total_skipped} skipped"
    print(summary)

    if all_failures:
        print("\nFailures:")
        for f in all_failures:
            print(f"  - {f}")

    return 0 if total_failed == 0 and errored == 0 else 1


def main():
    parser = argparse.ArgumentParser(description='Ritz Test Runner')
    parser.add_argument('files', nargs='+', help='Test files to run')
    parser.add_argument('-v', '--verbose', action='store_true', help='Verbose output')
    parser.add_argument('--update-snapshots', action='store_true',
                        help='Rewrite changed snapshot files instead of failing')
    parser.add_argument('--test-filter', metavar='EXPR',
                        help="Run only the tests ritzunit's -f EXPR selects")
    args = parser.parse_args()

    # Turn SIGTERM/SIGINT into an unwind so the `finally` blocks
    # below actually run. Installed after argument parsing so `--help` and a
    # usage error still behave like an ordinary CLI.
    install_signal_handlers()
    sys.exit(run_files(args.files, args.verbose, update_snapshots=args.update_snapshots,
                       name_filter=args.test_filter))


if __name__ == '__main__':
    main()
