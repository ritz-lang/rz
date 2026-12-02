#!/usr/bin/env python3
"""The two content keys a build is named by (AGAST #4903, #5072).

Two layers, because two different things change at different rates:

- `toolchain_key()` names the **compiler build** (`toolchain-<key>`): the
  git tree hashes of exactly what `make ritz1-bootstrap` reads -- the seed,
  `ritz1/src`, `ritz1/runtime`, its build recipe, `ritzlib`, the symbol
  anchor `cas.py` (what a private fn's name hashes), the runtime shims,
  rllvm/razm/rld, `requirements.lock`, the top Makefile's
  `ritz1-bootstrap` target, and the builder's compile recipe. The seed is
  either ritz0's tree (the historical bootstrap) or, with `--seed <key>`
  (B5, #5073), the published compiler named by that toolchain key: its key
  replaces ritz0's tree, `cas.py` and `requirements.lock` in the input set,
  so editing ritz0 no longer moves a seeded build's key. A gate or CI
  that has `toolchain-<key>` published fetches it and runs no bootstrap
  (AGAST #5072); a harland or docs edit does not move this key.
- `src_key()` names the **staged tree** (`:src-<key>`, the builder image
  and the B3 tarball): layer 2, the toolchain key *plus* everything
  `stage_tree.py` copies into `/stage`. It is defined in terms of layer 1,
  so it moves whenever the compiler does.

    python3 projects/ritz/tools/builder_src_key.py [-v] [--toolchain] [--seed KEY] [<commit>]

Prints the src key by default, or the toolchain key with `--toolchain`
(sha256, truncated to 16 hex chars: short enough for a Docker tag,
`:src-<key>` / `toolchain-<key>`, long enough that this registry's handful
of images will never collide). `-v` also prints, to stderr, the sorted
"<path> <git-tree-hash>" lines the key was computed from.

`src_key()`'s input list is three parts:

- `TOOLCHAIN_ROOTS` / `TOOLCHAIN_BUILDER_ROOTS` below: what builds the
  compiler (the Dockerfile's `bootstrap` stage: ritz0 compiles ritz1, stage
  1; ritz1 compiles itself, stage 2; `check_fixed_point.sh` re-derives stage
  3 from the same two) and the builder's own recipe for it (the Dockerfile,
  which pins `BASE` and `LLVM_MAJOR`, and the scripts it runs there).
- `staged_roots()`: what `stage_tree.py` copies into `/stage`, read from
  `stage_tree`'s own lists and `library_packages()` rather than copied here
  a second time, so the two cannot drift apart (test_builder_src_key.py's
  `test_staged_roots_tracks_stage_tree_py` is the regression test for that:
  it fails if `stage_tree.py` grows a list this module doesn't consult).
- the rest: any staged root the toolchain inputs do not already name.

Deliberately absent: `projects/buddhafinger` and every other matrix
package (`projects/ritz/tools/builder_matrix.py`'s `MATRIX_PACKAGES`). None
of them is named as a path dependency by any shipped package's `ritz.toml`
(`rz.toml`'s `[workspace.exclude]` entry for buddhafinger says why it isn't
swept at all), so `stage_tree.library_packages()` never returns it and this
module never hashes it. A package that starts being path-depended-on by a
shipped package would start moving this key on its own changes, which is
the bug this ticket exists to keep from reappearing elsewhere
(`test_matrix_packages_are_not_inputs` pins today's list).

A path below that does not exist at `<commit>` (deleted, or one of the
generated/ignored directories — `ritz1/build`, `__pycache__` — that `git
rev-parse` correctly treats as absent from the tree) hashes as 40 zeros, so
a key still comes out instead of a crash; `rev-parse` on a workspace with
nothing checked out there is itself the proof that the tree has no such
path, which is a valid key input, not a tooling error.

Everything is read from `<commit>`'s tree, never the work tree (AGAST
#5035): the globbed lists (known-failures, runtime shims and link script)
and every `ritz.toml` `library_packages()` follows. `rz test` leaves transient
`build/*/ritz.toml` fixtures in a checkout, and a scan that met one raced
its deletion (FileNotFoundError) or let an untracked file move the key.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent          # projects/ritz/tools
RITZ_DIR = TOOLS_DIR.parent                          # projects/ritz
WORKSPACE = TOOLS_DIR.parents[2]                     # repo root
BUILDER_DIR = WORKSPACE / "projects" / "builder"

if str(BUILDER_DIR) not in sys.path:
    sys.path.insert(0, str(BUILDER_DIR))
import stage_tree  # noqa: E402

# Layer 1: what builds the compiler.  The seed is ritz0's tree, or -- when
# `SEED=<toolchain key>` seeds the build (B5, #5073) -- the published
# compiler named by that key, in which case RITZ0_SEED_ROOTS below are not
# inputs at all; ritz1/src and ritz1/runtime are the compiler, its
# Makefile/mkdeps/ritz.toml the recipe that builds it; ritzlib is what ritz1
# imports; the runtime shims are what every hosted binary links;
# rllvm/razm/rld are the producers its objects are packed and linked with;
# requirements.lock pins llvmlite (ritz0); the top Makefile owns the
# `ritz1-bootstrap` target the Dockerfile RUNs.
TOOLCHAIN_ROOTS = (
    "projects/ritz/ritz0",
    # The symbol anchor ritz0 compiles into a private fn's name
    # (symbol_file_key -> cas.file_anchor): a change here renames the
    # symbols of every object the compiler build emits (AGAST #5211).
    "projects/ritz/cas.py",
    "projects/ritz/ritz1/src",
    "projects/ritz/ritz1/runtime",
    "projects/ritz/ritz1/Makefile",
    "projects/ritz/ritz1/mkdeps.py",
    "projects/ritz/ritz1/ritz.toml",
    "projects/ritz/runtime",
    "projects/ritz/ritzlib",
    "projects/rllvm",
    "projects/razm",
    "projects/rld",
    "projects/ritz/requirements.lock",
    "projects/ritz/Makefile",
)

# Inputs the seed replaces.  A published seed is an already-built ritz1: it
# compiles ritz1/src and ritzlib itself, so ritz0's Python tree, cas.py (the
# ritz0 symbol anchor / CAS driver) and the llvmlite lock are never read.
# The seed's own content key stands in for them (see `_seed_line`).
RITZ0_SEED_ROOTS = (
    "projects/ritz/ritz0",
    "projects/ritz/cas.py",
    "projects/ritz/requirements.lock",
)

# `SEED` is `ritz0` (the historical bootstrap) or a toolchain key.  `auto`
# is resolved by the Makefile before it reaches here; hashing it would put a
# non-key in the key, so it is refused.
RITZ0_SEED = "ritz0"
SEED_KEY_RE = re.compile(r"^[0-9a-f]{1,64}$")


def _is_seed_key(seed: str | None) -> bool:
    return seed is not None and seed != RITZ0_SEED


def _check_seed(seed: str | None) -> str | None:
    """Normalise a seed: None/`ritz0` mean the ritz0 bootstrap; anything
    else must be a toolchain key."""
    if not _is_seed_key(seed):
        return None
    if not SEED_KEY_RE.fullmatch(seed):
        raise ValueError(
            f"seed {seed!r} is not 'ritz0' or a toolchain key "
            f"(1-64 lowercase hex characters)")
    return seed


def _seed_line(seed: str) -> str:
    """The one line that replaces ritz0's tree: the seed's own key."""
    return f"seed {seed}"

# The builder's compiler-build recipe: the Dockerfile that pins BASE and
# LLVM_MAJOR, and the scripts its bootstrap stage runs.  Not entrypoint.sh
# or summary.py: those are the runtime image's, never part of the compiler
# build (and so never of `toolchain-<key>`).
TOOLCHAIN_BUILDER_ROOTS = (
    "projects/builder/Dockerfile",
    "projects/builder/stage_tree.py",
    "projects/builder/pack_tree.py",
    "projects/builder/check_fixed_point.sh",
    "projects/builder/collect_toolchain.sh",
)

# Layer 2 only: the runtime image's own files, which the image must rebuild
# for but which never change the compiler.  An entrypoint fix that left the
# image key alone ran the old entrypoint in three gates (AGAST #4865).
IMAGE_RUNTIME_ROOTS = (
    "projects/builder/entrypoint.sh",
    "projects/builder/summary.py",
)


def _tree_files(root: Path, commit: str) -> list[str]:
    """Every file path in <commit>'s tree, root-relative posix."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", commit],
        capture_output=True, check=True).stdout
    return [p.decode() for p in out.split(b"\0") if p]


def _blob_reader(root: Path, commit: str, paths: list[str]):
    """A `read(rel) -> text` over <commit>'s blobs at paths, fetched in one
    `git cat-file --batch`."""
    query = "".join(f"{commit}:{p}\n" for p in paths).encode()
    out = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"],
                         input=query, capture_output=True, check=True).stdout
    texts, pos = {}, 0
    for p in paths:
        header_end = out.index(b"\n", pos)
        size = int(out[pos:header_end].split()[2])
        texts[p] = out[header_end + 1:header_end + 1 + size].decode()
        pos = header_end + 1 + size + 1
    return texts.__getitem__


def staged_roots(root: Path, commit: str = "HEAD") -> list[str]:
    """What stage_tree.py copies into /stage, as root-relative posix paths,
    for <commit>'s tree.

    Reads stage_tree's own lists and library_packages() rather than
    repeating them, so this module cannot drift from what the image
    actually stages (AGAST #4903's build note)."""
    files = _tree_files(root, commit)
    roots = [*stage_tree.PYTHON_FILES, *stage_tree.DATA_FILES, *stage_tree.ALWAYS,
             "projects/ritz/ritzlib"]
    roots += sorted(f for f in files
                    if f.startswith("known-failures/") and f.count("/") == 1
                    and f.endswith(".toml"))
    roots += sorted(f for f in files
                    if f.startswith("projects/ritz/runtime/") and f.count("/") == 3
                    and Path(f).suffix in stage_tree.RUNTIME_SUFFIXES)
    manifests = [f for f in files
                 if f.startswith("projects/") and f.rsplit("/", 1)[-1] == "ritz.toml"]
    read = _blob_reader(root, commit, manifests)
    ritz = (root / "projects/ritz").resolve()
    for pkg in stage_tree.library_packages(root, manifests, read):
        if pkg == ritz or pkg.is_relative_to(ritz):
            continue
        roots.append(pkg.relative_to(root.resolve()).as_posix())
    return roots


def toolchain_input_roots(root: Path, commit: str = "HEAD",
                          seed: str | None = None) -> list[str]:
    """Every path the toolchain key hashes, sorted and de-duplicated.

    With a seed key (B5, #5073) the build is seeded by an already-built
    compiler, so RITZ0_SEED_ROOTS are not read and drop out; the seed's own
    key is folded in by `toolchain_key_lines` instead.  `root`/`commit`
    remain part of the signature because the input set is a function of the
    commit's tree (staged roots); the path list here is static."""
    roots = set(TOOLCHAIN_ROOTS) | set(TOOLCHAIN_BUILDER_ROOTS)
    if _check_seed(seed) is not None:
        roots -= set(RITZ0_SEED_ROOTS)
    return sorted(roots)


def input_roots(root: Path, commit: str = "HEAD",
                seed: str | None = None) -> list[str]:
    """Every path the src (layer-2) key hashes, sorted and de-duplicated."""
    return sorted(set(toolchain_input_roots(root, commit, seed))
                  | set(IMAGE_RUNTIME_ROOTS) | set(staged_roots(root, commit)))


def _git_tree_hash(root: Path, commit: str, relpath: str) -> str:
    """<commit>'s git object hash of relpath (blob or tree); 40 zeros if
    <commit> has no tree there (deleted, or generated/untracked)."""
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "-q", "--verify", f"{commit}:{relpath}"],
        capture_output=True, text=True)
    if result.returncode != 0:
        return "0" * 40
    return result.stdout.strip()


def toolchain_key_lines(root: Path, commit: str = "HEAD",
                        seed: str | None = None) -> list[str]:
    """Sorted "<path> <git-tree-hash>" lines: the toolchain key's input.

    A seed key contributes one `seed <key>` line in place of ritz0's tree."""
    seed = _check_seed(seed)
    lines = [f"{p} {_git_tree_hash(root, commit, p)}"
             for p in toolchain_input_roots(root, commit, seed)]
    if seed is not None:
        lines.append(_seed_line(seed))
    return sorted(lines)


def toolchain_key(root: Path, commit: str = "HEAD",
                  seed: str | None = None) -> str:
    """The compiler build's key (`toolchain-<key>`): sha256 of its inputs."""
    text = "\n".join(toolchain_key_lines(root, commit, seed))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def key_lines(root: Path, commit: str = "HEAD",
              seed: str | None = None) -> list[str]:
    """Sorted "<path> <git-tree-hash>" lines: every path src_key consults.

    The key itself folds the toolchain key in as one line; this path-level
    view is what `-v` prints, and every path it names is one the key covers
    (through the toolchain key or directly)."""
    return [f"{p} {_git_tree_hash(root, commit, p)}"
            for p in input_roots(root, commit, seed)]


def src_key(root: Path, commit: str = "HEAD", seed: str | None = None) -> str:
    """The staged tree's key (`:src-<key>`, layer 2).

    Defined in terms of layer 1: the toolchain key, plus the git tree hash
    of every staged root it does not already name.  A toolchain input that
    is not staged (the builder recipe) still moves this key, so the two can
    never drift apart."""
    seed = _check_seed(seed)
    toolchain_roots = set(toolchain_input_roots(root, commit, seed))
    layer2 = set(IMAGE_RUNTIME_ROOTS) | set(staged_roots(root, commit))
    rest = sorted(p for p in layer2 if p not in toolchain_roots)
    lines = [f"toolchain {toolchain_key(root, commit, seed)}"]
    lines += [f"{p} {_git_tree_hash(root, commit, p)}" for p in rest]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def _split_seed(args: list[str]) -> tuple[list[str], str | None]:
    """Pull `--seed K` / `--seed=K` out of the argument list."""
    rest, seed = [], None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--seed":
            if i + 1 >= len(args):
                raise SystemExit("builder_src_key: --seed needs a toolchain key")
            seed = args[i + 1]
            i += 2
        elif arg.startswith("--seed="):
            seed = arg.split("=", 1)[1]
            i += 1
        else:
            rest.append(arg)
            i += 1
    return rest, seed


def main(argv: list[str]) -> int:
    args = argv[1:]
    verbose = "-v" in args
    args = [a for a in args if a != "-v"]
    toolchain = "--toolchain" in args
    args = [a for a in args if a != "--toolchain"]
    args, seed = _split_seed(args)
    commit = args[0] if args else "HEAD"
    try:
        lines = (toolchain_key_lines if toolchain else key_lines)(
            WORKSPACE, commit, seed)
        if verbose:
            for line in lines:
                print(line, file=sys.stderr)
        print((toolchain_key if toolchain else src_key)(WORKSPACE, commit, seed))
    except ValueError as exc:
        print(f"builder_src_key: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
