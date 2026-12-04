"""A self-hosted compiler links ritzlib built by the compiler that built it.

A method's IR symbol carries its type declaration's key (AGAST #5484), so a
definition in ritzlib and a call in a `_sh` object agree only when one
compiler emitted both.  A published seed predates the key and emits ritzlib
with unkeyed method symbols; stage 1 then compiles the `_sh` half with keyed
calls, and linking stage 1's output against the seed's ritzlib leaves every
method undefined.  That was main's red bootstrap (#5633): the self-hosted
link must take its ritzlib from the same compiler as its `_sh` objects.

These tests drive the real ritz1/Makefile against a scratch copy, with a fake
seed that emits the old unkeyed symbol and a fake stage 1 that emits the keyed
one.  Neither compiler does any real work, so a link that would fail on a real
seed fails here in seconds.

The suite lives in ritz1/tools because `make ritz1-tools-unit` (a prerequisite
of `make ritz1-unit`, which CI's bootstrap job and the room smoke plan run)
builds and runs it; ritz0's `tools/` suite does not exercise the seed path.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # projects/ritz
KEYED = "StrView_eq__1b2dd1980cb5aa26"
UNKEYED = "StrView_eq"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("make", "clang", "ld", "nm")),
    reason="needs make, clang, ld and nm",
)

# The old seed: ritzlib's `StrView` method has no key; a module it does not
# know is empty.
FAKE_SEED = textwrap.dedent(
    f"""\
    import sys
    from pathlib import Path
    args = sys.argv[1:]
    src, out = Path(args[0]), Path(args[args.index("-o") + 1])
    if src.name == "strview.ritz":
        out.write_text("define void @{UNKEYED}() {{\\n  ret void\\n}}\\n")
    else:
        out.write_text("; empty\\n")
    """
)

# Stage 1 (the compiler built from this tree): the keyed symbol, and a main
# that calls it, so the self-hosted link needs a definition from ritzlib.
FAKE_STAGE1 = textwrap.dedent(
    f"""\
    import sys
    from pathlib import Path
    args = sys.argv[1:]
    src, out = Path(args[0]), Path(args[args.index("-o") + 1])
    if src.parent.name == "ritzlib" and src.name == "strview.ritz":
        out.write_text("define void @{KEYED}() {{\\n  ret void\\n}}\\n")
    elif src.name == "main.ritz":
        out.write_text(
            "declare void @{KEYED}()\\n"
            "define i32 @main(i32 %argc, ptr %argv, ptr %envp) {{\\n"
            "  call void @{KEYED}()\\n"
            "  ret i32 0\\n"
            "}}\\n"
        )
    else:
        out.write_text("; empty\\n")
    """
)


def _copy_tree(dst: Path) -> None:
    shutil.copytree(
        ROOT / "ritz1", dst / "ritz1",
        ignore=shutil.ignore_patterns("build", "__pycache__"),
        symlinks=True,
    )
    shutil.copytree(
        ROOT / "ritzlib", dst / "ritzlib",
        ignore=shutil.ignore_patterns("*.o", "*.ll", "build", "__pycache__"),
        symlinks=True,
    )
    (dst / "runtime").mkdir()
    shutil.copy(ROOT / "runtime" / "Makefile", dst / "runtime")
    shutil.copy(ROOT / "runtime" / "ritz_start.x86_64.ll", dst / "runtime")


def _script(path: Path, python_file: str) -> None:
    path.write_text(f'#!/bin/sh\nexec {sys.executable} "$(dirname "$0")/{python_file}" "$@"\n')
    path.chmod(0o755)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "projects_ritz"
    root.mkdir()
    _copy_tree(root)
    (root / "fake_seed.py").write_text(FAKE_SEED)
    (root / "fake_stage1.py").write_text(FAKE_STAGE1)
    _script(root / "fake_seed", "fake_seed.py")
    _script(root / "fake_stage1", "fake_stage1.py")
    resolver = root / "resolver.sh"
    resolver.write_text(f'#!/bin/sh\necho "$(dirname "$0")/fake_seed"\n')
    resolver.chmod(0o755)
    return root


def _make(tree: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "make", "-C", str(tree / "ritz1"), *args,
            "SEED=0123456789abcdef",
            f"SEED_COMPILER_SH={tree / 'resolver.sh'}",
            f"RITZ1={tree / 'fake_stage1'}",
        ],
        capture_output=True,
        text=True,
    )


def test_selfhosted_link_takes_ritzlib_from_the_stage_1_compiler(tree: Path) -> None:
    proc = _make(tree, "build/ritz1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    symbols = {
        line.split()[-1]
        for line in subprocess.run(
            ["nm", str(tree / "ritz1" / "build" / "ritz1")],
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        if line.split()
    }
    assert KEYED in symbols, "the keyed method was not linked in"
    assert UNKEYED not in symbols, "the seed's unkeyed ritzlib was linked in"
