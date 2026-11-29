"""rllvm's argv contract, triples and exit codes (DESIGN.md "What rllvm
replaces", "Triples", "Routing unsupported input").

Exit 0 is an object, 2 is input outside the subset (stderr names the file,
line and construct; the pipeline then uses clang), 1 is any other failure.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import run

BODY = "define i32 @f() {\nentry:\n  ret i32 0\n}\n"
# x86_64-unknown-none-elf is x86_64-none-elf as clang spells it, which the
# pipeline passes and ritz0/ritz1 declare for harland's kernel (AGAST #4978).
ELF_TRIPLES = ["x86_64-unknown-linux-gnu", "x86_64-pc-linux-gnu",
               "x86_64-none-elf", "x86_64-unknown-none-elf", "x86_64-unknown-none"]
# COFF, the Win64 ABI (DESIGN.md "UEFI").
COFF_TRIPLES = ["x86_64-unknown-windows-gnu", "x86_64-unknown-uefi",
                "x86_64-pc-windows-msvc"]
FOREIGN_TRIPLES = ["aarch64-unknown-linux-gnu", "i686-unknown-windows-gnu",
                   "riscv64-unknown-none"]
# freestanding_target's object flags for a `*-uefi` bin.
UEFI_FLAGS = ["--target=x86_64-unknown-windows-gnu", "-fshort-wchar",
              "-mno-red-zone", "-fno-stack-protector", "-ffreestanding"]
COFF_DATALAYOUT = ("e-m:w-p270:32:32-p271:32:32-p272:64:64-i64:64-i128:128"
                   "-f80:128-n8:16:32:64-S128")


def module(tmp_path: Path, text: str, name: str = "m.ll") -> Path:
    p = tmp_path / name
    p.write_text(text)
    return p


def rllvm(rllvm_bin, *argv, cwd=None):
    return run([rllvm_bin, *map(str, argv)], cwd=cwd)


def compiled(p, obj: Path) -> bool:
    """Exit 0 and a relocatable ELF64 object at `obj`."""
    return p.returncode == 0 and obj.read_bytes()[:5] == b"\x7fELF\x02"


def compiled_coff(p, obj: Path) -> bool:
    """Exit 0 and an x86-64 COFF object (IMAGE_FILE_MACHINE_AMD64) at `obj`."""
    return p.returncode == 0 and obj.read_bytes()[:2] == b"\x64\x86"


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_prints_usage_to_stdout_and_exits_0(rllvm_bin, flag):
    p = rllvm(rllvm_bin, flag)
    assert p.returncode == 0, p
    assert "Usage: rllvm -c" in p.stdout
    assert p.stderr == ""


@pytest.mark.parametrize("argv, message", [
    ([], "-c is required"),
    (["m.ll"], "-c is required"),
    (["-c"], "no input file"),
    (["-c", "m.ll", "-o"], "-o needs a path"),
    (["-c", "m.ll", "m.ll"], "more than one input file"),
    (["-c", "-fno-pic", "m.ll"], "unknown option '-fno-pic'"),
    (["-c", "-mcmodel=medium", "m.ll"], "unknown code model 'medium'"),
    (["-c", "-O4", "m.ll"], "unknown option '-O4'"),
    (["-c", "-S", "m.ll"], "unknown option '-S'"),
    (["-c", "-march=x86-64-v3", "m.ll"], "unknown option '-march=x86-64-v3'"),
    (["-c", "-mavx", "m.ll"], "unknown option '-mavx'"),
    (["-c", "-mcmodel=large", "-fPIC", "m.ll"], "-mcmodel=large with -fPIC"),
    (["-c", "-fPIC", "-mcmodel=large", "m.ll"], "-mcmodel=large with -fPIC"),
    (["-c", "no/such.ll"], "no/such.ll: cannot read file"),
])
def test_cli_errors_exit_1(rllvm_bin, tmp_path, argv, message):
    module(tmp_path, BODY)
    p = rllvm(rllvm_bin, *argv, cwd=tmp_path)
    assert p.returncode == 1, p
    assert message in p.stderr


def test_every_accepted_flag_compiles(rllvm_bin, tmp_path):
    # Accepted-and-ignored flags change nothing; the file still compiles.
    m = module(tmp_path, BODY)
    flags = ["-c", "-fPIC", "-mcmodel=small", "-O0", "-O1", "-O2", "-O3",
             "-Os", "-Oz", "-ffreestanding", "-fno-builtin", "-mno-red-zone",
             "-march=native", "-msha", "-maes", "-mpclmul", "-g"]
    p = rllvm(rllvm_bin, *flags, m, "-o", tmp_path / "out.o")
    assert compiled(p, tmp_path / "out.o"), p


@pytest.mark.parametrize("march", ["x86-64", "x86-64-v2"])
def test_baseline_march_is_accepted(rllvm_bin, tmp_path, march):
    # Harland builds at -march=x86-64-v2 (build_pipeline.HARLAND_MARCH).
    # rllvm emits baseline x86-64 only, which both levels include.
    p = rllvm(rllvm_bin, "-c", "-mcmodel=kernel", f"-march={march}",
              module(tmp_path, BODY))
    assert compiled(p, tmp_path / "m.o"), p


def test_harland_argv_is_accepted(rllvm_bin, tmp_path):
    # build_pipeline's argv for a target_os = "harland" binary (AGAST #4965):
    # -mno-avx is a no-op because rllvm emits no VEX instruction at all.
    m = module(tmp_path, BODY)
    p = rllvm(rllvm_bin, "-c", "--target=x86_64-unknown-none", "-ffreestanding",
              "-fno-builtin", "-march=x86-64-v2", "-msha", "-mno-avx", "-fPIC",
              "-mno-red-zone", m, "-o", tmp_path / "out.o")
    assert compiled(p, tmp_path / "out.o"), p


@pytest.mark.parametrize("model", ["small", "kernel", "large"])
def test_code_models_without_fpic(rllvm_bin, tmp_path, model):
    # No -o: the object is the input's name with .o.
    p = rllvm(rllvm_bin, "-c", f"-mcmodel={model}", module(tmp_path, BODY))
    assert compiled(p, tmp_path / "m.o"), p


@pytest.mark.parametrize("triple", ELF_TRIPLES)
def test_elf_target_flag_is_accepted(rllvm_bin, tmp_path, triple):
    m = module(tmp_path, BODY)
    p = rllvm(rllvm_bin, "-c", f"--target={triple}", m)
    assert compiled(p, tmp_path / "m.o"), p


@pytest.mark.parametrize("triple", ELF_TRIPLES)
def test_elf_module_triple_is_accepted(rllvm_bin, tmp_path, triple):
    m = module(tmp_path, f'target triple = "{triple}"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", m)
    assert compiled(p, tmp_path / "m.o"), p


@pytest.mark.parametrize("triple", FOREIGN_TRIPLES)
def test_foreign_target_flag_exits_2(rllvm_bin, tmp_path, triple):
    m = module(tmp_path, BODY)
    p = rllvm(rllvm_bin, "-c", f"--target={triple}", m)
    assert p.returncode == 2, p
    assert f"{m}: unsupported: target triple '{triple}'" in p.stderr


@pytest.mark.parametrize("triple", FOREIGN_TRIPLES)
def test_foreign_module_triple_exits_2_naming_the_line(rllvm_bin, tmp_path, triple):
    m = module(tmp_path, f'; first\ntarget triple = "{triple}"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", m)
    assert p.returncode == 2, p
    assert f"{m}:2: unsupported: target triple '{triple}'" in p.stderr


def test_target_flag_overrides_the_module_triple(rllvm_bin, tmp_path):
    m = module(tmp_path, 'target triple = "x86_64-unknown-windows-gnu"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", "--target=x86_64-none-elf", m)
    assert compiled(p, tmp_path / "m.o"), p


def test_coff_target_flag_overrides_an_elf_module_triple(rllvm_bin, tmp_path):
    m = module(tmp_path, 'target triple = "x86_64-unknown-linux-gnu"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", "--target=x86_64-unknown-windows-gnu", m)
    assert compiled_coff(p, tmp_path / "m.o"), p


@pytest.mark.parametrize("triple", COFF_TRIPLES)
def test_coff_target_flag_writes_coff(rllvm_bin, tmp_path, triple):
    p = rllvm(rllvm_bin, "-c", f"--target={triple}", module(tmp_path, BODY))
    assert compiled_coff(p, tmp_path / "m.o"), p


@pytest.mark.parametrize("triple", COFF_TRIPLES)
def test_coff_module_triple_writes_coff(rllvm_bin, tmp_path, triple):
    p = rllvm(rllvm_bin, "-c", module(tmp_path, f'target triple = "{triple}"\n' + BODY))
    assert compiled_coff(p, tmp_path / "m.o"), p


def test_uefi_flags_are_accepted(rllvm_bin, tmp_path):
    # The argv freestanding_target gives a `*-uefi` bin, verbatim.
    p = rllvm(rllvm_bin, "-c", *UEFI_FLAGS, module(tmp_path, BODY), "-o", tmp_path / "u.o")
    assert compiled_coff(p, tmp_path / "u.o"), p


@pytest.mark.parametrize("model", ["kernel", "large"])
def test_coff_outside_the_small_model_exits_2(rllvm_bin, tmp_path, model):
    m = module(tmp_path, BODY)
    p = rllvm(rllvm_bin, "-c", "--target=x86_64-unknown-windows-gnu", f"-mcmodel={model}", m)
    assert p.returncode == 2, p
    assert "code model" in p.stderr


def test_coff_datalayout_is_accepted(rllvm_bin, tmp_path):
    text = (f'target datalayout = "{COFF_DATALAYOUT}"\n'
            'target triple = "x86_64-unknown-windows-gnu"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", module(tmp_path, text))
    assert compiled_coff(p, tmp_path / "m.o"), p


def test_no_triple_defaults_to_linux(rllvm_bin, tmp_path):
    p = rllvm(rllvm_bin, "-c", module(tmp_path, BODY))
    assert compiled(p, tmp_path / "m.o"), p


def test_empty_datalayout_is_accepted(rllvm_bin, tmp_path):
    p = rllvm(rllvm_bin, "-c", module(tmp_path, 'target datalayout = ""\n' + BODY))
    assert compiled(p, tmp_path / "m.o"), p


def test_any_other_datalayout_exits_2(rllvm_bin, tmp_path):
    m = module(tmp_path, 'target datalayout = "e-m:e-i64:64"\n' + BODY)
    p = rllvm(rllvm_bin, "-c", m)
    assert p.returncode == 2, p
    assert f"{m}:1: unsupported: target datalayout 'e-m:e-i64:64'" in p.stderr
