#!/usr/bin/env python3
"""Emit the dependency/namespace/child-env reference for the Ritz rz (AGAST #5104).

The Ritz `rz` (projects/rz) has to resolve a package's `[dependencies]` into
the same import namespaces and the same child-build environment that the
Python does today.  The Python reference is `projects/ritz/resolve.py` (the
one resolver `build.py` and `rz0` share) and `rz0.child_env`:

* `dependency_package_dirs(pkg)` - the depth-first order RITZ_PATH names;
* `package_import_namespaces(config, pkg)` - RFC #109 namespaces: the
  declared dependencies plus the package's own name;
* `child_env(names)` - `RITZ_PATH` (those directories, deduplicated across
  projects, plus `projects/ritz`) and `PYTHONUNBUFFERED=1`.

For every workspace project (the same set `rz --all` sweeps) this writes one
canonical JSON entry.  `projects/rz/test/test_deps_env_corpus.ritz` computes
the same entry with the Ritz modules and compares; `--check` keeps this file
in step with the tree.  Paths are repository-relative POSIX so the reference
is machine-independent.

    python3 tools/deps_env_corpus.py            # print the reference
    python3 tools/deps_env_corpus.py --write    # regenerate the checked-in file
    python3 tools/deps_env_corpus.py --check    # exit 1 if stale

`test.sh` runs `--check`, so the Python side and the Ritz side cannot drift:
a manifest change that alters a dependency, a namespace or RITZ_PATH fails
the check until the reference is regenerated, and then the Ritz corpus test
must agree with it.
"""

import argparse
import importlib.machinery
import importlib.util
import json
import os
import sys
from pathlib import Path

# projects/rz/tools/deps_env_corpus.py -> the repository root.
REPO = Path(__file__).resolve().parents[3]
REFERENCE = REPO / "projects/rz/testdata/deps_env_corpus.json"


def _load(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _rz0():
    """The Python `rz` itself, for its workspace discovery and child_env."""
    return _load(REPO / "rz0", "rz0_deps_env_corpus")


def _resolver():
    """projects/ritz/resolve.py: the resolver build.py and rz0 share."""
    ritz = REPO / "projects/ritz"
    if str(ritz) not in sys.path:
        sys.path.insert(0, str(ritz))
    import resolve
    return resolve


def _rel(path: Path) -> str:
    """`path` relative to the repository root, POSIX, resolved."""
    return os.path.relpath(Path(path).resolve(), REPO).replace(os.sep, "/")


def project_entry(project: str, rz0, resolve) -> dict:
    """The canonical reference entry for one project id."""
    pkg_dir = rz0.PROJECTS_DIR / project

    order = [_rel(p) for p in resolve.dependency_package_dirs(pkg_dir)]

    config = rz0.get_project_config(project) or {}
    namespaces = []
    for name, spec in resolve.package_import_namespaces(config, pkg_dir).items():
        namespaces.append({
            "name": name,
            "path": _rel(spec.path),
            "sources": list(spec.sources),
        })

    # rz0.child_env for one project, minus the inherited environment: the
    # Ritz side computes a delta over its own process environment.
    env = rz0.child_env(project)
    ritz_path = [_rel(Path(p)) for p in env["RITZ_PATH"].split(os.pathsep)]

    return {
        "id": _rel(pkg_dir),
        "deps": order,
        "namespaces": namespaces,
        "ritz_path": ritz_path,
        "python_unbuffered": env["PYTHONUNBUFFERED"] == "1",
    }


def reference() -> dict:
    rz0 = _rz0()
    resolve = _resolver()
    projects = [project_entry(project, rz0, resolve)
                for project in rz0.discover_projects()]
    return {"projects": projects}


def render() -> str:
    return json.dumps(reference(), indent=2, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true",
                       help=f"rewrite {REFERENCE.relative_to(REPO)}")
    group.add_argument("--check", action="store_true",
                       help="exit 1 if the checked-in file is stale")
    args = parser.parse_args(argv)

    text = render()
    if args.write:
        REFERENCE.write_text(text, encoding="utf-8")
        print(f"wrote {REFERENCE.relative_to(REPO)}: "
              f"{len(reference()['projects'])} projects")
        return 0
    if args.check:
        current = REFERENCE.read_text(encoding="utf-8") if REFERENCE.is_file() else ""
        if current != text:
            print(f"{REFERENCE.relative_to(REPO)} is stale; run "
                  "python3 projects/rz/tools/deps_env_corpus.py --write",
                  file=sys.stderr)
            return 1
        print(f"{REFERENCE.relative_to(REPO)}: current")
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
