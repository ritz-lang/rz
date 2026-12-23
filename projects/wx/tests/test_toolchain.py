"""wine/toolchain.sh check, on stand-in tools: it passes a complete toolchain,
names everything that is missing, and refuses a compiler for the wrong machine."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "wine" / "toolchain.sh"
FORMATS = {"x86_64": "pei-x86-64", "i686": "pei-i386"}
PLAIN = ("flex", "bison", "meson", "ninja", "glslangValidator")


def tool(bindir, name, body):
    path = bindir / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def bindir(tmp_path):
    """A PATH of its own, so the host's tools never answer for a missing one."""
    d = tmp_path / "bin"
    d.mkdir()
    for name in ("bash", "sh", "cat", "head", "mktemp", "rm"):
        (d / name).symlink_to(shutil.which(name))
    for name in PLAIN:
        tool(d, name, f"echo {name} 1.0")
    for arch, fmt in FORMATS.items():
        for cc in ("gcc", "g++"):
            tool(d, f"{arch}-w64-mingw32-{cc}", f"echo {arch} {cc} 13")
        tool(d, f"{arch}-w64-mingw32-objdump", f"echo 'x.exe:     file format {fmt}'")
    return d


def check(bindir):
    env = {"PATH": str(bindir), "TMPDIR": str(bindir.parent), "HOME": os.environ.get("HOME", "/")}
    return subprocess.run([str(bindir / "bash"), str(SCRIPT), "check"], env=env,
                          capture_output=True, text=True, timeout=60)


def test_a_complete_toolchain_passes_and_reports_both_compilers(bindir):
    r = check(bindir)
    assert r.returncode == 0, r.stderr
    assert "x86_64 gcc 13" in r.stdout and "i686 gcc 13" in r.stdout


def test_every_missing_tool_is_named_with_the_install_line(bindir):
    for name in ("i686-w64-mingw32-objdump", "i686-w64-mingw32-gcc", "bison"):
        (bindir / name).unlink()
    r = check(bindir)
    assert r.returncode == 1
    for name in ("i686-w64-mingw32-objdump", "i686-w64-mingw32-gcc", "bison"):
        assert f"no {name}\n" in r.stderr
    assert "no flex" not in r.stderr
    assert "apt-get install" in r.stderr


def test_a_compiler_that_cannot_build_is_refused(bindir):
    tool(bindir, "x86_64-w64-mingw32-g++", "[ \"$1\" = --version ] || exit 1")
    r = check(bindir)
    assert r.returncode == 1
    assert "x86_64-w64-mingw32-g++ cannot build" in r.stderr


def test_a_compiler_for_the_wrong_machine_is_refused(bindir):
    tool(bindir, "i686-w64-mingw32-objdump", "echo 'x.exe:     file format pei-x86-64'")
    r = check(bindir)
    assert r.returncode == 1
    assert "i686-w64-mingw32-gcc does not make pei-i386" in r.stderr
