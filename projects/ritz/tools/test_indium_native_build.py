"""The Indium build runs only the native toolchain after the bootstrap
(projects/indium/tools/native_build_check.py).

The trace reader and the violation rules, on strace lines written here:
clang, ritz0 and a hosted link are violations; the native toolchain is not;
what runs under `make ... ritz1_bootstrap` is the bootstrap and is not
checked; a failed execve (a PATH probe) ran nothing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "indium" / "tools" / "native_build_check.py"
_spec = importlib.util.spec_from_file_location("native_build_check", TOOL)
nbc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = nbc
_spec.loader.exec_module(nbc)

pytestmark = pytest.mark.unit


def ex(pid: int, path: str, *argv: str, result: str = "0") -> str:
    args = ", ".join(f'"{a}"' for a in argv)
    tail = f"= {result}" if result == "0" else f"= {result} ENOENT (No such file or directory)"
    return f'{pid} execve("{path}", [{args}], 0x7ffd0 /* 60 vars */) {tail}'


def spawn(parent: int, child: int) -> str:
    return f"{parent} clone(child_stack=NULL, flags=CLONE_VM|SIGCHLD) = {child}"


def kinds(*lines: str) -> list[str]:
    return [k for k, _ in nbc.violations(nbc.parse_trace("\n".join(lines)))]


# Each program the native build must not run, and what it is.
NOT_NATIVE = [
    (ex(9, "/usr/local/bin/clang", "clang", "-c", "a.ll", "-o", "a.o"), "clang"),
    (ex(9, "/usr/local/bin/clang", "clang", "--version"), "clang"),
    (ex(9, "/usr/bin/clang-20", "clang-20", "a.o", "-o", "a"), "clang"),
    (ex(9, "/v/bin/python3", "python3", "/w/projects/ritz/ritz0/list_deps.py", "a.ritz"), "ritz0"),
    (ex(9, "/v/bin/python3", "python3", "/w/projects/ritz/ritz0/ritz0.py", "a.ritz"), "ritz0"),
    (ex(9, "/v/bin/python3", "python3", "/w/rz0", "build", "rz"), "ritz0"),
    (ex(9, "/v/bin/python3", "python3", "/w/projects/ritz/build.py", "build", "p",
        "--compiler", "ritz0"), "ritz0"),
    (ex(9, "/w/build/producers/x/rld", "rld", "--hosted", "-o", "a", "a.o"), "hosted"),
    (ex(9, "/usr/bin/ld", "ld", "-o", "a", "a.o"), "hosted"),
]


def test_only_non_native_programs_outside_the_bootstrap_are_violations():
    # The native toolchain is clean.
    assert kinds(
        ex(1, "/usr/bin/make", "make", "-C", "projects/indium", "prism-image"),
        spawn(1, 2), ex(2, "/w/projects/ritz/ritz1/build/ritz1_bootstrap", "ritz1_bootstrap", "a.ritz"),
        spawn(1, 3), ex(3, "/w/build/producers/x/rllvm", "rllvm", "-c", "a.ll", "-o", "a.o"),
        spawn(1, 4), ex(4, "/w/build/producers/x/rld", "rld", "--pie", "-o", "a.elf", "a.o"),
        spawn(1, 5), ex(5, "/w/build/producers/x/razm", "razm", "--64", "-o", "b.o", "b.s"),
    ) == []
    for line, kind in NOT_NATIVE:
        assert kinds(line) == [kind], line
    # What runs under `make ... ritz1_bootstrap` is the bootstrap; clang
    # outside it is still caught.
    assert kinds(
        ex(1, "/usr/bin/make", "make", "-C", "projects/indium", "prism-image"),
        spawn(1, 2), ex(2, "/usr/bin/make", "make", "-C", "../ritz", "ritz1_bootstrap"),
        spawn(2, 3), ex(3, "/v/bin/python3", "python3", "/w/projects/ritz/ritz0/ritz0.py", "x"),
        spawn(3, 4), ex(4, "/usr/local/bin/clang", "clang", "-c", "x.ll"),
        spawn(1, 5), ex(5, "/usr/local/bin/clang", "clang", "-c", "y.ll"),
    ) == ["clang"]


def test_the_trace_reader_and_check_command(tmp_path, capsys):
    # A failed execve (a PATH probe) ran nothing.
    assert kinds(ex(9, "/home/u/.local/bin/clang", "clang", "--version", result="-1")) == []
    # An execve strace split is read when it resumes.
    assert kinds(
        '7 execve("/usr/local/bin/clang", ["clang", "-c", "a.ll"], 0x7ffd0 /* 60 vars */ <unfinished ...>',
        "7 <... execve resumed>)            = 0",
    ) == ["clang"]
    # A split vfork still links parent and child.
    trace = nbc.parse_trace("\n".join([
        "1 vfork( <unfinished ...>",
        "1 <... vfork resumed>)            = 2",
    ]))
    assert trace.parent == {2: 1}
    # `check` exits 1 naming each violation, and 0 on a clean trace.
    log = tmp_path / "trace.txt"
    log.write_text(ex(9, "/usr/local/bin/clang", "clang", "-c", "a.ll") + "\n")
    assert nbc.main(["check", str(log)]) == 1
    assert "VIOLATION clang: clang -c a.ll" in capsys.readouterr().out
    log.write_text(ex(9, "/w/rllvm", "rllvm", "-c", "a.ll") + "\n")
    assert nbc.main(["check", str(log)]) == 0
