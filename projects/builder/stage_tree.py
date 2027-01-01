#!/usr/bin/env python3
"""Copy the part of an rz checkout the builder image ships (AGAST #4822).

    python3 projects/builder/stage_tree.py <checkout> <dest>

<dest> becomes a workspace root that `./rz0 build|test <pkg> --compiler
ritz1` runs in.  What goes in, and why, is the survey in
projects/builder/README.md; in short:

- rz0, known-failures/*.toml (its build verdicts read them), and an rz.toml
  written from the checkout's (write_workspace);
- the Python modules `rz0 build` and `rz0 test` import under ritz1,
  traced with an audit hook (README, "Python");
- ritzlib and the runtime shims and link script, without their tests;
- every package another package names as a path dependency, plus ritzunit
  (which `rz0 test` links into every test binary) and the harland kernel
  (nothing path-depends on the package itself; the entrypoint builds its
  ELF): its ritz.toml and its sources (.ritz, linker scripts, .s, .ll),
  no tests, docs or examples;
- ritz1, at the path build_pipeline.RITZ1_SELFHOSTED_BIN names.

Nothing else: no .git, no build caches, no ritz0 compiler back end (ritz0
needs llvmlite, which the image does not carry).

The Dockerfile then runs pack_tree.py on <dest>, which replaces the staged
ritzlib and ritzunit with their packed trees (AGAST #4867).
"""

from __future__ import annotations

import os
import posixpath
import shutil
import sys
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

# rz0 and the modules it imports in-process or runs as a child, traced while
# `rz0 build --all` and `rz0 test` ran under ritz1.  build_pipeline
# imports ritz0/module_interface for its interface hashes, and runs
# ritz0/list_deps.py for the import graph, so ritz0's front end ships; its
# back end (emitter_llvmlite and the rest) does not.
PYTHON_FILES = [
    "rz0",
    "projects/ritz/bounded_run.py",
    "projects/ritz/build.py",
    "projects/ritz/build_cli.py",
    "projects/ritz/build_pipeline.py",
    "projects/ritz/build_testrun.py",
    "projects/ritz/cache.py",
    "projects/ritz/cas.py",
    "projects/ritz/compiler_names.py",
    "projects/ritz/manifest.py",
    "projects/ritz/package_link.py",
    "projects/ritz/packages.py",
    "projects/ritz/producers.py",
    "projects/ritz/resolve.py",
    "projects/ritz/tools/known_failures.py",
    "projects/ritz/tools/ticket_refs.py",
    "projects/ritz/ritz0/array_rules.py",
    "projects/ritz/ritz0/bench_runner.py",
    "projects/ritz/ritz0/binder_names.py",
    "projects/ritz/ritz0/builtin_types.py",
    "projects/ritz/ritz0/compiler_identity.py",
    "projects/ritz/ritz0/const_eval.py",
    "projects/ritz/ritz0/decl_names.py",
    "projects/ritz/ritz0/emitter/__init__.py",
    "projects/ritz/ritz0/emitter/fn_cache.py",
    "projects/ritz/ritz0/import_resolver.py",
    "projects/ritz/ritz0/index_rules.py",
    "projects/ritz/ritz0/instance_site.py",
    "projects/ritz/ritz0/interp_spec.py",
    "projects/ritz/ritz0/lexer.py",
    "projects/ritz/ritz0/list_deps.py",
    "projects/ritz/ritz0/metadata.py",
    "projects/ritz/ritz0/module_interface.py",
    "projects/ritz/ritz0/monomorph.py",
    "projects/ritz/ritz0/monomorph_core.py",
    "projects/ritz/ritz0/monomorph_infer.py",
    "projects/ritz/ritz0/monomorph_rewrite.py",
    "projects/ritz/ritz0/name_resolver.py",
    "projects/ritz/ritz0/parser.py",
    "projects/ritz/ritz0/qualified_access.py",
    "projects/ritz/ritz0/ref_rules.py",
    "projects/ritz/ritz0/ritz_ast.py",
    "projects/ritz/ritz0/selective_import.py",
    "projects/ritz/ritz0/test_runner.py",
    "projects/ritz/ritz0/tokens.py",
    "projects/ritz/ritz0/trait_bounds.py",
    "projects/ritz/ritz0/typed.py",
    "projects/ritz/ritz0/unreachable_call.py",
]

# Python files a staged module names but the image leaves out: ritz0's compiler
# needs llvmlite, and only `--compiler ritz0` reaches it.
UNSHIPPED_PYTHON = {"projects/ritz/ritz0/ritz0.py"}

# Single files outside any package.  projects/ritz/ritz.toml makes `ritz` a
# package, which tempest names as a dependency (`ritz = { path = "../ritz" }`).
# buddhafinger's tests read ritz1's keyword table (test_lexer.ritz) and
# rzsh's builtin list (test_lang_bash.ritz), so they pass in the image and
# not only against a mounted checkout. angelo's, prism's and
# buddhafinger's tests rasterize the terminal face from angelo/fonts. `rz test`
# checks each package's ticket references against ticket_ref_pins.toml.
DATA_FILES = ["projects/ritz/ritz.toml", "projects/ritz/tools/ticket_ref_pins.toml",
              "projects/ritz/ritz1/src/lexer_scan_gen.ritz",
              "projects/rzsh/src/stage.ritz",
              "projects/angelo/fonts/JetBrainsMonoNL-Regular.ttf",
              "projects/angelo/fonts/OFL.txt"]

SELFHOSTED = "projects/ritz/ritz1/build/ritz1"

# What a package's build reads: sources, linker scripts, assembly, IR shims.
SOURCE_SUFFIXES = {".ritz", ".ld", ".s", ".S", ".ll"}

# The runtime's build inputs: the .ll shims every hosted binary links _start
# from, the version script a hosted link passes to the linker, and the
# linker scripts under harland/ that each Harland bin's manifest names.
RUNTIME_SUFFIXES = {".ll", ".ver", ".ld"}

# Directories that are not a build input unless the package's manifest names
# them in a `sources` list: zeus builds bins from examples/, mausoleum lists
# test/ and tools/ as sources, so those names are not on this list and a
# listed test/ ships (declared_roots). fuzz/ targets are built only by
# `rz test`, and may import test/support, which the image drops.
SKIP_DIRS = {"test", "tests", "docs", "doc", "bench", "benchmarks", "build",
             "archive", "fixtures", "testdata", "fuzz"}

# Packages that ship even though no ritz.toml names them as a path
# dependency. `rz test` links ritzunit's runner into every test binary.
# The harland kernel is the in-tree `--build-only` package; other
# manifests name harland's ABI subdirectories, not this package.
# rllvm and razm write every object a build links (ritz/producers.py)
# and rld links them: pack_tree.py builds all
# three from these sources for the image, and a mounted checkout builds its
# own (entrypoint.sh).
ALWAYS = ["projects/ritzunit", "projects/harland", "projects/rllvm", "projects/razm",
          "projects/rld"]

# Directories the checkout's .gitignore names as build output, anywhere in
# the tree. Tests build temporary packages under them (build/linked/...)
# and delete them while another test scans, so the scan never enters one.
BUILD_OUTPUT_DIRS = {"build", "out", "dist"}


def checkout_manifests(root: Path) -> list[str]:
    """Every ritz.toml under root/projects as a root-relative posix path,
    not descending into build output or hidden directories (.git,
    .ritz-cache*), which hold no package a checkout ships."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root / "projects"):
        dirnames[:] = [d for d in dirnames
                       if d not in BUILD_OUTPUT_DIRS and not d.startswith(".")]
        if "ritz.toml" in filenames:
            found.append((Path(dirpath) / "ritz.toml").relative_to(root).as_posix())
    return found


def library_packages(
    root: Path,
    manifests: Iterable[str] | None = None,
    read: Callable[[str], str] | None = None,
) -> list[Path]:
    """Every package dir named as a path dependency by some ritz.toml under
    projects/ (archive and examples excluded), plus ALWAYS, sorted.

    `manifests` is every ritz.toml under projects/ (checkout_manifests:
    none from build output) as a root-relative posix
    path and `read` returns one's text; both default to the files on disk.
    builder_src_key.py passes a commit's tree (AGAST #5035), so a key never
    reads the work tree."""
    if manifests is None:
        manifests = checkout_manifests(root)

        def read(rel: str) -> str:
            return (root / rel).read_text()

    present = set(manifests)
    found = {(root / p).resolve() for p in ALWAYS}
    for rel in sorted(present):
        parts = rel.split("/")
        if "archive" in parts or "examples" in parts:
            continue
        deps = tomllib.loads(read(rel)).get("dependencies", {})
        for spec in deps.values():
            if not isinstance(spec, dict) or "path" not in spec:
                continue
            dep = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec["path"]))
            if f"{dep}/ritz.toml" in present:
                found.add((root / dep).resolve())
    return sorted(found)


def copy_file(root: Path, dest: Path, rel: Path) -> None:
    out = dest / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / rel, out)


def declared_roots(pkg: Path) -> set[str]:
    """The first path component of every `sources` entry in pkg's ritz.toml:
    [package], each [[bin]] and each [[lib]].  A `!path` exclusion names no
    root: ritzlib's `!tests` (AGAST #4864) must not keep tests/ in the image."""
    cfg = tomllib.loads((pkg / "ritz.toml").read_text())
    lists = [cfg.get("package", {}).get("sources")]
    lists += [t.get("sources") for kind in ("bin", "lib") for t in cfg.get(kind, [])]
    roots = set()
    for srcs in lists:
        for s in [srcs] if isinstance(srcs, str) else (srcs or []):
            if not s.startswith("!"):
                roots.add(Path(s).parts[0] if Path(s).parts else ".")
    return roots


def staged_sources(pkg: Path) -> list[Path]:
    """pkg's ritz.toml and the source files the image ships of it, sorted."""
    keep = declared_roots(pkg) if (pkg / "ritz.toml").is_file() else set()
    files = []
    for path in sorted(pkg.rglob("*")):
        dirs = path.relative_to(pkg).parts[:-1]
        if any(p.startswith(".") for p in dirs):
            continue
        # A skipped name anywhere drops the file, except as the package's
        # top-level directory when the manifest declares it a source root.
        if any(p in SKIP_DIRS and not (i == 0 and p in keep) for i, p in enumerate(dirs)):
            continue
        if path.is_file() and (path.suffix in SOURCE_SUFFIXES or path.name == "ritz.toml"):
            files.append(path)
    return files


def copy_sources(root: Path, dest: Path, pkg: Path) -> int:
    """Copy pkg's ritz.toml and its source files; return the file count."""
    files = staged_sources(pkg)
    for path in files:
        copy_file(root, dest, path.relative_to(root))
    return len(files)


def toml_value(v: object) -> str:
    """The TOML for the scalar and string-list values rz.toml uses."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    raise TypeError(f"rz.toml value {v!r}: stage_tree.py cannot write {type(v).__name__}")


def write_workspace(root: Path, dest: Path) -> None:
    """dest/rz.toml: the checkout's, less what names a path the image lacks.

    rz refuses a member glob that matches no package and an exclusion that
    matches none (test_nested_packages.py), and the image ships neither the
    benchmarks nor examples/ritz1/harland's boot, so those entries go."""
    cfg = tomllib.loads((root / "rz.toml").read_text())
    ws = dict(cfg["workspace"])
    ws["members"] = [m for m in ws.get("members", [])
                     if any(dest.glob(f"{m}/ritz.toml"))]
    exclude = {p: why for p, why in ws.pop("exclude", {}).items()
               if any((dest / p).rglob("ritz.toml"))}
    lines = ["# Written by projects/builder/stage_tree.py from the checkout's rz.toml,",
             "# less the members and exclusions that name paths this image does not ship.",
             "", "[workspace]"]
    lines += [f"{k} = {toml_value(v)}" for k, v in ws.items()]
    if exclude:
        lines += ["", "[workspace.exclude]"]
        lines += [f"{toml_value(p)} = {toml_value(why)}" for p, why in exclude.items()]
    for table, body in cfg.items():
        if table == "workspace":
            continue
        if not all(isinstance(v, (bool, int, str, list)) for v in body.values()):
            raise TypeError(f"rz.toml [{table}]: stage_tree.py writes flat tables only")
        lines += ["", f"[{table}]"] + [f"{k} = {toml_value(v)}" for k, v in body.items()]
    (dest / "rz.toml").write_text("\n".join(lines) + "\n")


def stage(root: Path, dest: Path) -> None:
    root = root.resolve()
    for rel in [*PYTHON_FILES, *DATA_FILES]:
        copy_file(root, dest, Path(rel))
    for toml in sorted((root / "known-failures").glob("*.toml")):
        copy_file(root, dest, toml.relative_to(root))
    copy_file(root, dest, Path(SELFHOSTED))

    # ritz itself is a dependency (tempest), but only ritzlib and the runtime
    # shims and link script are build inputs: its compilers' sources are not.
    # hosted_hide.ver is the version script a hosted link passes to the linker
    # (build_pipeline's ROOT/runtime/hosted_hide.ver), so the image needs it.
    ritz = root / "projects/ritz"
    copy_sources(root, dest, ritz / "ritzlib")
    runtime = ritz / "runtime"
    for support in sorted(p for p in runtime.rglob("*") if p.suffix in RUNTIME_SUFFIXES):
        copy_file(root, dest, support.relative_to(root))

    for pkg in library_packages(root):
        if pkg == ritz or pkg.is_relative_to(ritz):
            continue
        n = copy_sources(root, dest, pkg)
        print(f"  {pkg.relative_to(root)}: {n} files")
    write_workspace(root, dest)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    stage(Path(argv[1]), Path(argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
