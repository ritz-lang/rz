"""`--target-os windows`: a module that makes no system call of its own.

Windows has no syscall instruction a program may make. Everything the
compiler writes for itself on Linux and Harland with one (a `print`, the
report of a trap, the memory for `main`'s argument views) has to reach the
platform through the `ritz_platform_*` hooks, which the runtime's entry
object defines over kernel32 and ritzlib.sys overrides.

These tests compile one program that does all three with both ritz1
binaries and read the IR. The same program for Linux is the control: it
does carry `syscall`, so the Windows assertion is not vacuous.

The suite lives in ritz1/tools because it drives the built compiler, which
`make ritz1-tools-unit` builds first.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parents[1]
COMPILERS = (
    RITZ / "ritz1" / "build" / "ritz1_bootstrap",
    RITZ / "ritz1" / "build" / "ritz1",
)
WINDOWS_TRIPLE = "x86_64-unknown-windows-gnu"

# Argument views (memory at entry), a slice (a trap and its report) and a
# `print` (the stdout path).
SOURCE = """import ritzlib.span { Span }
import ritzlib.strview { StrView }

pub fn main(args: Span<StrView>) -> i32
    let rest: Span<StrView> = args[1..args.len()]
    let sum: i64 = rest.len() + args.len()
    print("{sum} arguments\\n")
    0
"""


def compiler_names() -> list[str]:
    return [p.name for p in COMPILERS]


def compile_ir(compiler: Path, tmp_path: Path, target_os: str) -> str:
    if not compiler.exists():
        pytest.fail(f"no {compiler.name} at {compiler}; "
                    f"run `make -C {RITZ} ritz1-bootstrap`")
    src = tmp_path / "program.ritz"
    src.write_text(SOURCE)
    ll = tmp_path / f"{compiler.name}.{target_os}.ll"
    cmd = [str(compiler), str(src), "-o", str(ll), "--target-os", target_os]
    if target_os == "windows":
        cmd += ["--target", WINDOWS_TRIPLE]
    env = {"RITZ_PATH": str(RITZ), "PATH": "/usr/bin:/bin"}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr
    return ll.read_text()


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_a_windows_module_makes_no_syscall(compiler, tmp_path):
    ir = compile_ir(compiler, tmp_path, "windows")
    assert "syscall" not in ir


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_the_same_program_for_linux_does(compiler, tmp_path):
    ir = compile_ir(compiler, tmp_path, "linux")
    assert "syscall" in ir


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_a_windows_module_names_its_triple(compiler, tmp_path):
    ir = compile_ir(compiler, tmp_path, "windows")
    assert f'target triple = "{WINDOWS_TRIPLE}"' in ir


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
@pytest.mark.parametrize("hook", [
    "ritz_platform_page_map",       # main's argument views
    "ritz_platform_stdout_write",   # print
    "ritz_platform_fd_write",       # a trap's report, to stderr
    "ritz_platform_fatal",          # the trap itself
])
def test_a_windows_module_reaches_the_platform_through_hooks(compiler, hook, tmp_path):
    ir = compile_ir(compiler, tmp_path, "windows")
    assert f"@{hook}(" in ir
