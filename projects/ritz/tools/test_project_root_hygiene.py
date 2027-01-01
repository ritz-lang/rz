"""No compiled binaries tracked at the projects/ritz/ root (AGAST #3296).

A room debugging `-> [N]T` drops (#3258) compiled a dozen scratch programs at
the project root, `foo.ritz` -> `foo.ritz0` / `foo.ritz1` /
`foo.ritz1`, and `git add -A` committed all ~45 of them. Older ELF
leftovers (hello_test, ritz1_bin, ritzgen_test) had sat there since the import.

Two guards, each with its own test:

1. `projects/ritz/.gitignore` ignores `/*.ritz0`, `/*.ritz1` and
   `/*.ritz1`, anchored to the root, so the same names one directory
   down (a fixture someone means to track) are NOT hidden.
2. No file tracked directly under projects/ritz/ is an ELF, whatever its
   name. This catches extensionless binaries that no ignore pattern could
   name ahead of time, and anything force-added past the ignore.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent
COMPILED_SUFFIXES = (".ritz0", ".ritz1")


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=RITZ_ROOT, capture_output=True, text=True, check=False
    )


def _ignored(rel: str) -> bool:
    """True if `rel` (relative to projects/ritz) would be ignored by git.

    --no-index evaluates the ignore rules even for tracked or absent paths,
    which is what "would a new file here be committed by `git add -A`" means.
    """
    r = _git("check-ignore", "-q", "--no-index", "--", rel)
    assert r.returncode in (0, 1), r.stderr
    return r.returncode == 0


@pytest.mark.integration
@pytest.mark.parametrize("suffix", COMPILED_SUFFIXES)
def test_compiled_output_at_project_root_is_ignored(suffix):
    assert _ignored(f"scratch{suffix}"), (
        f"projects/ritz/scratch{suffix} is not git-ignored; add "
        f"'/*{suffix}' to projects/ritz/.gitignore (#3296)"
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "rel",
    [
        "scratch.ritz",  # the source itself is not ignored
        "examples/scratch.ritz0",  # the rule is anchored to the root only
        "ritz0/test/scratch.ritz1",
        "lib/scratch.ritz1",
    ],
)
def test_root_rule_does_not_hide_other_files(rel):
    assert not _ignored(rel), (
        f"projects/ritz/{rel} is ignored; anchor the rule with '/'"
    )


@pytest.mark.integration
def test_no_elf_tracked_at_project_root():
    r = _git("ls-files", "-z", "--", ".")
    assert r.returncode == 0, r.stderr
    offenders = []
    for rel in filter(None, r.stdout.split("\0")):
        if "/" in rel:
            continue  # only the root itself
        path = RITZ_ROOT / rel
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as f:
                if f.read(4) == b"\x7fELF":
                    offenders.append(rel)
    assert not offenders, (
        "ELF binaries tracked at projects/ritz/ (git rm them; build output "
        f"does not belong at the project root, #3296): {offenders}"
    )


# --- Repo-wide hygiene ----------------------------------------
#
# The same failure one level up: generated output tracked anywhere in the
# repository, not just at the projects/ritz/ root: extensionless
# LLVM IR (out/test_json, examples/tier5_async/test_json_bin,
# ritz0/test_loop), build convenience links committed as symlinks into build/
# (projects/indium/cat, 54_async_fs/async_fs_test), and merge/editor leftovers
# (*.orig, *.old). Each check below walks `git ls-files` for the whole repo.

REPO_ROOT = RITZ_ROOT.parent.parent

# ELF files tracked on purpose (test fixtures). Add a path here, with a
# comment saying which test reads it, rather than weakening the check.
ELF_FIXTURES: frozenset[str] = frozenset({
    # lx's static musl guests (projects/lx/guest/build.sh): hello-musl is read
    # by lx/test/test_load.ritz and test_linux.ritz, busybox-musl by
    # test_linux.ritz, forkstorm (no libc) by
    # harland/tools/test_lx_l9_boot.sh, nettest (no libc) by
    # harland/tools/test_lx_linux_boot.sh, and busybox-job, l4test, captest
    # (no libc), c6test, smptest, ptracetest, gdbtest and avxtest (no libc) by harland's boot
    # suite lx and gdbprog and gdbprog-pie by its suite lx-alpine
    # (harland/tools/suite_machine.sh), iperf3-musl by
    # rperf/tools/iperf3.py, and sysloop (no libc) by
    # indium/tools/ltpbench_boot.sh.
    "projects/lx/guest/avxtest",
    "projects/lx/guest/busybox-job",
    "projects/lx/guest/busybox-musl",
    "projects/lx/guest/c6test",
    "projects/lx/guest/captest",
    "projects/lx/guest/forkstorm",
    "projects/lx/guest/hello-musl",
    "projects/lx/guest/iperf3-musl",
    "projects/lx/guest/l4test",
    "projects/lx/guest/nettest",
    "projects/lx/guest/ptracetest",
    "projects/lx/guest/gdbtest",
    "projects/lx/guest/gdbprog",
    "projects/lx/guest/gdbprog-pie",
    "projects/lx/guest/smptest",
    "projects/lx/guest/speedtest",
    "projects/lx/guest/sysloop",
})

# Compiler-emitted LLVM IR starts with this line (ritz0 and clang both write
# it). The hand-written runtime/*.ll start stubs do not, so they pass.
IR_MARKER = b"; ModuleID"

# ritz1 IR tracked on purpose: rllvm's frozen corpus (razm
# DESIGN.md "Tests"), regenerated by projects/rllvm/tests/corpus/regen.sh and
# read by projects/rllvm/tests/test_parse.py and test_corpus.py. corpus/ritz0/
# is the same corpus in ritz0's typed-pointer dialect.
IR_FIXTURES: frozenset[str] = frozenset({
    "projects/rllvm/tests/corpus/freestanding/kernel.ll",
    "projects/rllvm/tests/corpus/freestanding/large.ll",
    "projects/rllvm/tests/corpus/freestanding/pic.ll",
    "projects/rllvm/tests/corpus/hosted/abi_a.ll",
    "projects/rllvm/tests/corpus/hosted/abi_b.ll",
    "projects/rllvm/tests/corpus/hosted/asm.ll",
    "projects/rllvm/tests/corpus/hosted/asm_run.ll",
    "projects/rllvm/tests/corpus/hosted/comdat_a.ll",
    "projects/rllvm/tests/corpus/hosted/comdat_b.ll",
    "projects/rllvm/tests/corpus/hosted/hello.ll",
    "projects/rllvm/tests/corpus/hosted/intrin.ll",
    "projects/rllvm/tests/corpus/hosted/intrin_run.ll",
    "projects/rllvm/tests/corpus/hosted/simd.ll",
    "projects/rllvm/tests/corpus/hosted/weak_strong.ll",
    "projects/rllvm/tests/corpus/ritz0/hello.ll",
    "projects/rllvm/tests/corpus/ritz0/indium_ping.ll",
    "projects/rllvm/tests/corpus/ritz0/intrin_run.ll",
    "projects/rllvm/tests/corpus/ritz0/netd_e1000e.ll",
    "projects/rllvm/tests/corpus/ritz0/pic.ll",
    # Harland's klog and fmt modules as ritz1 emits them, frozen: read by
    # projects/rllvm/tests/test_frames.py::test_kernel_frames_within_twice_clang,
    # which holds rllvm's kernel-model frames to 2x clang -O0's.
    "projects/rllvm/tests/fixtures/kernel_fmt.ll",
    "projects/rllvm/tests/fixtures/kernel_klog.ll",
})

LEFTOVER_SUFFIXES = (".orig", ".old", ".rej")


def _tracked_by_mode() -> list[tuple[str, str]]:
    """(git mode, repo-relative path) for every tracked entry."""
    r = subprocess.run(
        ["git", "ls-files", "-s", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    out = []
    for entry in filter(None, r.stdout.split("\0")):
        meta, path = entry.split("\t", 1)
        out.append((meta.split()[0], path))
    return out


def _tracked_regular_files() -> list[str]:
    return [p for mode, p in _tracked_by_mode() if mode in ("100644", "100755")]


def _tracked_symlinks() -> list[str]:
    return [p for mode, p in _tracked_by_mode() if mode == "120000"]


def _head(rel: str, n: int) -> bytes:
    path = REPO_ROOT / rel
    if not path.is_file():
        return b""  # deleted in the working tree; git status shows it
    with path.open("rb") as f:
        return f.read(n)


@pytest.mark.integration
def test_no_elf_tracked_in_repo():
    offenders = [
        rel
        for rel in _tracked_regular_files()
        if rel not in ELF_FIXTURES and _head(rel, 4) == b"\x7fELF"
    ]
    assert not offenders, (
        "ELF binaries tracked in the repo (git rm --cached them and ignore "
        f"the output, or list a deliberate fixture in ELF_FIXTURES): {offenders}"
    )


def test_elf_fixtures_exist():
    # A stale allowlist entry would silently re-open the hole for that path.
    missing = [rel for rel in ELF_FIXTURES if _head(rel, 4) != b"\x7fELF"]
    assert not missing, f"ELF_FIXTURES entries that are not tracked ELF: {missing}"


@pytest.mark.integration
def test_no_merge_or_editor_leftovers_tracked():
    offenders = [
        rel for rel in _tracked_regular_files() if rel.endswith(LEFTOVER_SUFFIXES)
    ]
    assert not offenders, f"leftover {LEFTOVER_SUFFIXES} files tracked: {offenders}"


@pytest.mark.integration
def test_no_compiler_output_ir_tracked():
    """Tracked compiler-emitted LLVM IR, whatever its name, is build output."""
    offenders = [
        rel for rel in _tracked_regular_files()
        if rel not in IR_FIXTURES and IR_MARKER in _head(rel, 256)
    ]
    assert not offenders, f"LLVM IR (compiler output) tracked; git rm it: {offenders}"


@pytest.mark.integration
def test_ir_fixtures_exist():
    # A stale allowlist entry would silently re-open the hole for that path.
    tracked = set(_tracked_regular_files())
    missing = [rel for rel in IR_FIXTURES
               if rel not in tracked or IR_MARKER not in _head(rel, 256)]
    assert not missing, f"IR_FIXTURES entries that are not tracked IR: {missing}"


@pytest.mark.integration
def test_walk_reads_tracked_files():
    # Guard the walk: if listing or reading broke, the content checks above
    # would pass vacuously. The sample is the build driver itself: a source
    # file no cleanup can delete.
    sample = "projects/ritz/build.py"
    assert sample in _tracked_regular_files()
    assert _head(sample, 2) == b"#!"


@pytest.mark.integration
def test_no_tracked_symlink_into_a_build_dir():
    """build.py's convenience links point into build/; they dangle on a clone."""
    offenders = []
    for rel in _tracked_symlinks():
        target = os.readlink(REPO_ROOT / rel) if (REPO_ROOT / rel).is_symlink() else ""
        if "build" in Path(target).parts:
            offenders.append(f"{rel} -> {target}")
    assert not offenders, (
        "symlinks into build/ are tracked (git rm --cached them and add the "
        f"link path to .gitignore): {offenders}"
    )


def _repo_ignored(rel: str) -> bool:
    r = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", "--", rel],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode in (0, 1), r.stderr
    return r.returncode == 0


@pytest.mark.integration
def test_build_output_is_ignored():
    rels = [
        "projects/iris/build/debug/main_0123abcd.ll",
        "projects/spire/build/release/spire",
        "projects/ritz/examples/tier1_basics/01_hello/build/debug/hello",
        ".claude/worktrees/rz-task-1/README.md",
        ".ritz-cache-ritz1_bootstrap/obj",
        "projects/ritz/.ritz-cache-ritz1_bootstrap/obj",
        "projects/sage/.ritz-cache/obj",
        "tmpabc123/out",
        "projects/coreutils/cat",
        "projects/ritz/examples/tier5_async/54_async_fs/async_fs_test",
    ]
    tracked = [rel for rel in rels if not _repo_ignored(rel)]
    assert not tracked, f"not git-ignored (#1268): {tracked}"


# A boot test's serial capture is run output, not a fixture: tracked, every
# run rewrites it and dirties the tree of whoever ran the boot. The lx boot
# scripts keep theirs in a SAVED= path, which must be ignored.
_SAVED_LINE = re.compile(r'^\s*SAVED="\$ROOT_DIR/([^"$]+)"', re.MULTILINE)


def _boot_script_saved_logs() -> list[tuple[str, str]]:
    """(script, repo-relative path) for each boot script's SAVED= log."""
    out = []
    for script in sorted((REPO_ROOT / "projects/harland/tools").glob("test_*.sh")):
        for m in _SAVED_LINE.finditer(script.read_text(errors="replace")):
            out.append((script.name, m.group(1)))
    return out


@pytest.mark.integration
def test_serial_logs_are_neither_tracked_nor_saved_where_git_tracks():
    tracked = [
        rel
        for rel in _tracked_regular_files()
        if rel.endswith(".log") and "serial" in rel.rsplit("/", 1)[-1]
    ]
    assert not tracked, (
        f"serial logs tracked: {tracked}; boot tests write them under build/"
    )
    unignored = [(s, rel) for s, rel in _boot_script_saved_logs() if not _repo_ignored(rel)]
    assert not unignored, (
        f"boot scripts save their serial log to a path git would track: "
        f"{unignored}; save it under the package's build/"
    )
