#!/usr/bin/env python3
"""compiler_scope.py -- does a diff touch what the bootstrap builds? (AGAST #5476)

The gate's `bootstrap` job is the language's acceptance criterion: ritz0
builds a seed compiler, the seed builds ritz1_bootstrap, that builds ritz1,
and the differential corpus runs every example under all three.  It is the
gate's most load-sensitive ~875 s (p50, #5056), and a train that only
changes userland (prism, coreutils, ssh, the harland kernel, ...) cannot
change what it proves.  Such a train skips the job and lets build-all /
test-all / tools-tests build against the seed compiler (AGAST #5073) or the
builder image's published ritz1 (AGAST #5074).

The classification is an ALLOWLIST that fails safe, the way #4027's
ritz0-step scope does:

  * a change under projects/<pkg>/ where <pkg> is not one of the compiler's
    own projects (COMPILER_PROJECTS) is userland;
  * a change under an inert top-level dir (INERT_TOP_DIRS -- docs, archive,
    bench) is userland.

Everything else runs the bootstrap: any path under a compiler project, the
repository root, .github/, an unknown top-level dir, a path not clearly
userland, no base, a base git cannot resolve, an empty diff or a git error.
A false positive costs one wasted bootstrap; a false negative would let a
compiler change land without the differential, so the asymmetry is
deliberate.

COMPILER_PROJECTS is pinned to builder_src_key.toolchain_input_roots by
test_compiler_scope.py: projects/ritz/ is the compiler (ritz0, ritz1,
ritzlib, runtime, grammars, its recipe), and rllvm/razm/rld and the builder
recipe are what `make ritz1-bootstrap` builds and links with.  A ritzlib
change is a compiler change: every self-hosted binary links it.

    python3 tools/compiler_scope.py <base>   print the verdict;
                                             exit 0 = skip the bootstrap job,
                                             exit 1 = run it.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ritz0_scope  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]

# Projects the bootstrap reads.  `ritz` covers the whole compiler project
# (ritz0, ritz1/src, runtime, ritzlib, grammars and the Makefiles); the rest
# are the producers a self-hosted compiler is packed and linked with, and
# the builder recipe that builds it.  Conservative by construction: a doc or
# tool under projects/ritz/ still runs the bootstrap.
COMPILER_PROJECTS = frozenset({"ritz", "ritzlib", "rllvm", "razm", "rld", "builder"})

# Top-level dirs no compiler build reads.  `.claude` and `.github` are not
# here on purpose: they can change how the gate runs, so they run it.
INERT_TOP_DIRS = frozenset({"docs", "archive", "bench"})


@dataclass
class Decision:
    """Whether a diff leaves the compiler build untouched.

    `skip` True means no changed path can reach the compiler, so the gate
    may leave the bootstrap job out.  `lines[0]` is the verdict; the rest
    say why, one changed path each."""

    skip: bool
    lines: list[str] = field(default_factory=list)


def why_userland(path: str) -> str | None:
    """Why a change to repo-relative `path` cannot reach the compiler
    build, or None if it may (the default)."""
    parts = PurePosixPath(path).parts
    top = parts[0] if parts else ""
    if top == "projects" and len(parts) >= 3:
        pkg = parts[1]
        if pkg in COMPILER_PROJECTS:
            return None
        return f"a change under projects/{pkg}/, which the compiler build does not read"
    if top in INERT_TOP_DIRS and len(parts) >= 2:
        return f"under {top}/, which the compiler build does not read"
    return None


def inputs_summary() -> str:
    projects = ", ".join(sorted(COMPILER_PROJECTS))
    inert = ", ".join(sorted(t + "/" for t in INERT_TOP_DIRS))
    return f"projects/{{{projects}}}/, {inert}"


def decide(repo: Path, base: str | None) -> Decision:
    """Skip the bootstrap job only if every change since `base` is
    measured userland; any doubt runs it."""
    def run(line: str) -> Decision:
        return Decision(False, [f"running the compiler bootstrap: {line}"])

    if not base:
        return run("no diff base given")
    try:
        sha = ritz0_scope.resolve(repo, base)
    except (subprocess.CalledProcessError, OSError) as e:
        return run(f"base {base!r} does not resolve ({e})")
    try:
        diff = ritz0_scope.changes(repo, sha)
    except (subprocess.CalledProcessError, OSError) as e:
        return run(f"could not diff against base {sha[:7]} ({e})")
    if not diff:
        return run(f"nothing differs from base {sha[:7]} (a skip would prove nothing)")

    why = [(status, path, why_userland(path)) for status, path in diff]
    reach = [(status, path) for status, path, reason in why if reason is None]
    if reach:
        status, path = reach[0]
        more = f" (and {len(reach) - 1} more)" if len(reach) > 1 else ""
        head = (f"running the compiler bootstrap: {path} ({status}) may reach it"
                f"{more} (base {sha[:7]})")
        return Decision(False, [head, *(f"  may reach it: {p} ({s})" for s, p in reach)])
    head = (f"SKIPPED the compiler bootstrap: no change under {inputs_summary()} "
            f"(base {sha[:7]})")
    return Decision(True, [head, *(f"  cannot reach it: {p} ({s}): {r}"
                                    for s, p, r in why)])


def main(argv: list[str], repo: Path | None = None) -> int:
    """`<base>`: print the verdict; exit 0 = skip the bootstrap job,
    1 = run it, 2 = no base was given."""
    if len(argv) != 2:
        print("usage: compiler_scope.py <base>", file=sys.stderr)
        return 2
    repo = REPO_ROOT if repo is None else repo
    decision = decide(repo, argv[1])
    print("\n".join(decision.lines))
    return 0 if decision.skip else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
