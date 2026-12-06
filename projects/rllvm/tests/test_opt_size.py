"""Size pass: drop an unreferenced internal function and fold identical ones.

The pre-change optimizer, measured on fixtures/opt_size_twins.ll at -O2,
emitted 135 instructions (padding excluded). The functions are noinline so
the size pass, not the inliner, is what removes the spare copies. The pass
must beat that count without changing what the program prints, and -O0 must
leave the module alone.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import corpus as c
from conftest import run
from test_code_size import instructions
from test_opt import FORBIDDEN, run_linked

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TWINS = FIXTURES / "opt_size_twins.ll"
HELLO = Path(__file__).resolve().parent / "corpus" / "hosted" / "hello.ll"
# Instruction count of this module from the optimizer before shrink.
OLD_COUNT = 135


def defined(obj: Path) -> set[str]:
    dumped = subprocess.run(["nm", str(obj)], capture_output=True, text=True, check=True)
    names = set()
    for line in dumped.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            names.add(parts[-1])
    return names


def test_shrink_beats_the_old_count_and_matches_clang(rllvm_bin, tmp_path):
    obj = tmp_path / "twins.o"
    compiled = run([rllvm_bin, "-c", "-O2", str(TWINS), "-o", str(obj)])
    assert compiled.returncode == 0, compiled.stderr
    total = sum(instructions(obj).values())
    assert total < OLD_COUNT, f"{total} instructions, old optimizer was {OLD_COUNT}"
    names = defined(obj)
    assert "unused" not in names
    assert "twin_b" not in names
    assert {"twin_a", "near", "kept", "mix", "main"} <= names
    undefined = c.read_elf(obj).undefined()
    assert not any(bad in name for bad in FORBIDDEN for name in undefined), undefined
    clang_obj = tmp_path / "clang.o"
    clang = run(["clang", "-c", "-O2", str(TWINS), "-o", str(clang_obj)])
    assert clang.returncode == 0, clang.stderr
    status, stdout = run_linked(obj, tmp_path / "ours")
    want_status, want_stdout = run_linked(clang_obj, tmp_path / "clangbin")
    assert status == want_status
    assert stdout == want_stdout


ABI = FIXTURES / "opt_size_abi.ll"
# Later twin of each pair. Folding it away is the miscompile.
ABI_KEPT = ("win", "byval_p", "align32", "via32", "sret_fill", "feat_b")
# 55 from the win64 pair, plus the byval, sret and feature results.
ABI_EXIT = 140


def test_abi_twins_match_clang_and_stay(rllvm_bin, tmp_path):
    """noinline twins that differ only by ABI must not be folded.

    @win is @sysv plus win64cc. The 5th SysV argument is 5 and the 5th
    Win64 argument is 50. Folding @win into @sysv turns that pair from
    55 into 35 and moves the exit status by 20. byval, sret, byval align,
    a byval operand and target-features are twins of the same kind.
    """
    obj = tmp_path / "abi.o"
    compiled = run([rllvm_bin, "-c", "-O2", str(ABI), "-o", str(obj)])
    assert compiled.returncode == 0, compiled.stderr
    names = defined(obj)
    missing = [sym for sym in ABI_KEPT if sym not in names]
    assert not missing, (missing, names)
    clang_obj = tmp_path / "clang.o"
    clang = run(["clang", "-c", "-O2", str(ABI), "-o", str(clang_obj)])
    assert clang.returncode == 0, clang.stderr
    status, stdout = run_linked(obj, tmp_path / "ours")
    want_status, want_stdout = run_linked(clang_obj, tmp_path / "clangbin")
    assert status == want_status, (status, want_status)
    assert stdout == want_stdout
    assert status == ABI_EXIT
    o0 = tmp_path / "abi0.o"
    compiled0 = run([rllvm_bin, "-c", "-O0", str(ABI), "-o", str(o0)])
    assert compiled0.returncode == 0, compiled0.stderr
    status0, stdout0 = run_linked(o0, tmp_path / "o0bin")
    assert status0 == want_status
    assert stdout0 == want_stdout


def test_o0_does_not_drop_or_merge(rllvm_bin, tmp_path):
    obj = tmp_path / "twins0.o"
    compiled = run([rllvm_bin, "-c", "-O0", str(TWINS), "-o", str(obj)])
    assert compiled.returncode == 0, compiled.stderr
    names = defined(obj)
    assert "unused" in names
    assert "twin_b" in names


def test_o2_twice_is_byte_identical(rllvm_bin, tmp_path):
    flags = [*c.PROFILE_FLAGS["hosted"]]
    first = tmp_path / "a.o"
    second = tmp_path / "b.o"
    for out in (first, second):
        compiled = run([rllvm_bin, *flags, str(HELLO), "-o", str(out)])
        assert compiled.returncode == 0, compiled.stderr
        assert out.stat().st_size > 0
    assert first.read_bytes() == second.read_bytes()
