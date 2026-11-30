#!/usr/bin/env python3
"""Reproducible-build check (AGAST #5187, M1.6a).

Build the compiler and a freestanding Harland artifact twice -- in two
checkouts at different absolute paths, with different `HOME`, `TMPDIR`,
locale, `-j` and environment order, each with a private artifact store --
then compare the artifacts the compiler produced, byte for byte:

  * the compiler build (`make ritz1-bootstrap`): ritz0's `.ll`, the objects
    clang made from them and the linked `ritz1_bootstrap` / `ritz1*`
    binaries;
  * a freestanding artifact built the native way the Harland target will be
    (`./rz build projects/harland --compiler ritz1_selfhosted`), whose
    objects come from the .ll producer (rllvm) and whose binary is linked by
    rld: every kept `.ll` and `.o`, `harland.elf`, `BOOTX64.EFI`, `HWINV.EFI`.

Every difference is a reproducibility bug to fix in the compiler, not
something this check skips (the ticket's rule).  Build metadata that
legitimately names its inputs -- `*.d`, `*.manifest.json`, the store's
`*.keymemo` -- is not an artifact and is not compared; keep it out of the
globs below rather than filtering a difference away.

    python3 tools/repro_check.py [--rev REV] [--jobs N] [--only all|compiler|freestanding] [--keep]

Exit 0 only when every artifact is identical.  This is a nightly check: it
builds the whole compiler twice (~minutes), so it is not in `make ci-local`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RITZ = HERE.parent                      # projects/ritz
DEFAULT_REPO = RITZ.parents[1]          # the workspace root


class ReproError(Exception):
    """A build failed, or a required artifact did not appear."""


# Artifact groups: each group is a tuple of alternative globs, and at least
# one alternative must match some file.  A group that matches nothing means
# the check is asserting less than it claims -- a guard that cannot fail --
# so it is an error, not a pass.
COMPILER_GROUPS = (
    ("projects/ritz/ritz1/build/*.ll",),
    ("projects/ritz/ritz1/build/*.o",),
    ("projects/ritz/ritz1/build/ritz1_bootstrap",),
    # #5068 (N1 rename) is renaming ritz1_selfhosted to ritz1; accept either
    # until that lands, and both while the deprecation alias keeps one copy.
    ("projects/ritz/ritz1/build/ritz1", "projects/ritz/ritz1/build/ritz1_selfhosted"),
)
FREESTANDING_GROUPS = (
    ("projects/harland/build/debug/obj/*.ll",),
    ("projects/harland/build/debug/obj/*.o",),
    ("projects/harland/build/debug/harland.elf",),
    ("projects/harland/build/debug/BOOTX64.EFI",),
    ("projects/harland/build/debug/HWINV.EFI",),
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(tree: Path, groups) -> dict[str, str]:
    """{repo-relative path: sha256} for every artifact the groups match.

    Raises ReproError naming a group that matched nothing: an artifact the
    build should have produced is missing, so the comparison would otherwise
    silently cover less.
    """
    found: dict[str, str] = {}
    missing = []
    for alternatives in groups:
        matches = [p for pattern in alternatives
                   for p in sorted(tree.glob(pattern)) if p.is_file()]
        if not matches:
            missing.append(" or ".join(alternatives))
        for p in matches:
            found[p.relative_to(tree).as_posix()] = sha256_file(p)
    if missing:
        raise ReproError(f"{tree}: no artifact matched " + ", ".join(missing))
    return found


def compare(first: dict[str, str], second: dict[str, str]) -> list[str]:
    """Every path that is missing on one side or hashes differently."""
    problems = []
    for rel in sorted(set(first) | set(second)):
        a, b = first.get(rel), second.get(rel)
        if a is None:
            problems.append(f"{rel}: only in the second checkout")
        elif b is None:
            problems.append(f"{rel}: only in the first checkout")
        elif a != b:
            problems.append(f"{rel}: sha256 {a[:12]} != {b[:12]}")
    return problems


def build_env(tree: Path, variant: int, jobs: int, base: dict | None = None) -> dict:
    """The environment for one checkout.

    The isolated roots make both builds start cold (no shared artifact store
    or sig cache), and variant 1 inserts its entries in the opposite order:
    `environ` is observable, and the ticket asks for a different order too.
    """
    base = dict(os.environ if base is None else base)
    overrides = {
        "HOME": str(tree / "home"),
        "TMPDIR": str(tree / "tmp"),
        "XDG_CACHE_HOME": str(tree / "cache"),
        "RITZ_CACHE_DIR": str(tree / "cas"),
        "LC_ALL": "C" if variant == 0 else "C.UTF-8",
        "RITZ1_JOBS": str(jobs),
    }
    for sub in ("home", "tmp", "cache", "cas"):
        (tree / sub).mkdir(parents=True, exist_ok=True)
    if variant == 0:
        env = dict(base)
        env.update(overrides)
    else:
        env = {}
        for key in reversed(list(overrides)):
            env[key] = overrides[key]
        for key, value in reversed(list(base.items())):
            if key not in env:
                env[key] = value
    # A `make -j` around this target would otherwise hand the child make a
    # jobserver whose file descriptors may not reach it; each checkout runs
    # its own `make -j<variant_jobs>`.
    for key in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL"):
        env.pop(key, None)
    return env


def extract(repo: Path, rev: str, dest: Path) -> None:
    """Extract `rev` of `repo` into `dest` with `git archive` (tracked files)."""
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile() as tar_bytes:
        subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", rev],
                       stdout=tar_bytes, check=True)
        tar_bytes.seek(0)
        with tarfile.open(fileobj=tar_bytes, mode="r:") as tar:
            try:
                tar.extractall(dest, filter="data")
            except TypeError:      # Python < 3.12 has no extraction filter
                tar.extractall(dest)


def run_step(cmd: list[str], cwd: Path, env: dict, log_path: Path) -> None:
    """Run one build step, appending its output to `log_path`.

    The log is named and kept in the checkout's parent so a failure can quote
    the real reason instead of 'exit 2'.
    """
    with open(log_path, "ab") as log:
        log.write(f"\n$ (cd {cwd} && {' '.join(cmd)})\n".encode())
        log.flush()
        result = subprocess.run(cmd, cwd=cwd, env=env, stdout=log,
                                stderr=subprocess.STDOUT, check=False)
    if result.returncode != 0:
        tail = "\n".join(log_path.read_text(errors="replace").splitlines()[-25:])
        raise ReproError(f"command failed (exit {result.returncode}): "
                         f"{' '.join(cmd)}\n{tail}")


def build_checkout(root: Path, rev: str, variant: int, jobs: int,
                   only: str, log_path: Path) -> dict[str, str]:
    """Extract, build and collect one checkout's artifacts."""
    extract(DEFAULT_REPO, rev, root)
    env = build_env(root, variant, jobs)
    env["RZ_IMPL"] = "rz0"      # never build the native rz in a throwaway tree
    # Both halves need the self-hosted compiler (the freestanding artifacts
    # are built with it), so it is built for every --only mode; the mode
    # chooses what is compared.
    run_step(["make", "-C", str(root / "projects/ritz"), f"-j{jobs}",
              "ritz1-bootstrap"], root, env, log_path)
    if only in ("all", "freestanding"):
        # The deprecation alias ritz1_selfhosted is accepted for one release
        # (#5068), so this survives the rename to ritz1 either way.
        run_step([str(root / "rz"), "build", "projects/harland",
                  "--compiler", "ritz1_selfhosted", "-g", "--no-cache"],
                 root, env, log_path)
    groups = ()
    if only in ("all", "compiler"):
        groups += COMPILER_GROUPS
    if only in ("all", "freestanding"):
        groups += FREESTANDING_GROUPS
    return collect(root, groups)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rev", default="HEAD",
                        help="commit to check (default HEAD; extracted with git archive)")
    parser.add_argument("--jobs", type=int, default=0,
                        help="parallel jobs (default: min(CPU count, 8))")
    parser.add_argument("--only", choices=("all", "compiler", "freestanding"),
                        default="all",
                        help="which artifacts to compare (the compiler is always built)")
    parser.add_argument("--keep", action="store_true",
                        help="keep both checkouts and their logs")
    args = parser.parse_args(argv)

    jobs = args.jobs or min(os.cpu_count() or 1, 8)
    work = Path(tempfile.mkdtemp(prefix="ritz-repro-"))
    # Two different absolute paths, of different lengths: a path that leaks
    # into an artifact makes the two builds differ, which is the point.
    roots = [work / "a", work / "b" / "some" / "deeper" / "checkout" / "path"]
    manifests = []
    try:
        for variant, root in enumerate(roots):
            # Different -j, always: the second is at least one more than the
            # first even when --jobs 1.
            variant_jobs = max(1, jobs // 4) if variant == 0 else max(jobs, jobs // 4 + 1)
            log = work / f"build-{variant}.log"
            print(f"=== checkout {variant + 1}/{len(roots)}: {root} (-j{variant_jobs}) ===",
                  file=sys.stderr)
            manifests.append(build_checkout(root, args.rev, variant, variant_jobs,
                                            args.only, log))
        problems = compare(*manifests)
    except (ReproError, subprocess.CalledProcessError) as exc:
        print(f"repro-check: FAILED -- {exc}", file=sys.stderr)
        if not args.keep:
            print("  (rerun with --keep to inspect both checkouts and their logs)",
                  file=sys.stderr)
        return 1
    finally:
        if args.keep:
            print(f"repro-check: kept both checkouts under {work}", file=sys.stderr)
        else:
            shutil.rmtree(work, ignore_errors=True)

    if problems:
        print("repro-check: FAILED -- the compiler's output is not reproducible:",
              file=sys.stderr)
        for line in problems:
            print(f"  {line}", file=sys.stderr)
        print(f"  {len(problems)} artifact(s) differ between two checkouts", file=sys.stderr)
        return 1

    count = len(manifests[0])
    print(f"repro-check: OK -- {count} artifacts identical across two checkouts",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
