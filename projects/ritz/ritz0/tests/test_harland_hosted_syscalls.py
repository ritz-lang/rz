"""Hosted Harland code uses the native syscall numbers.

A print's write, fs.sync and the weak platform hooks take Harland's
numbers (group << 8 | index) under --target-os harland. Linux x86_64
keeps write 1, sync 162, mmap 9. The freestanding stop is a different
path and is not what these programs compile as.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("ritz1_bin"),
]

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"

PRINT = """\
pub fn main() -> i32
    print("hi\\n")
    0
"""

# A harness root: ritz1 emits the weak platform hooks only there. ritz0
# emits them for every program.
HARNESS = """\
[[test]]
fn test_hosted() -> i32
    0
"""

PAGES = """\
import ritzlib.hashmap

pub fn main() -> i32
    var m: HashMapI64 = hashmap_i64_new()
    m.insert(1, 2)
    0
"""

# A main that takes args: the adapter mmaps the StrView table.
ARGS = """\
pub fn main(args: Span<StrView>) -> i32
    if args.len == 0
        return 1
    0
"""

FS_SRC = RITZ_ROOT / "ritzlib" / "fs.ritz"

# The first operand of a compiler-emitted syscall asm is the number.
SYSCALL_NR = re.compile(r'asm sideeffect "syscall", "[^"]*"\(i64 (\d+)')


def _compile(compiler: str, tmp_path: Path, program: str, name: str, target_os: str,
            extra: list[str] | None = None) -> str:
    src = tmp_path / f"{name}_{compiler}_{target_os}.ritz"
    src.write_text(program)
    return _compile_path(compiler, tmp_path, src, name, target_os, extra)


def _compile_path(compiler: str, tmp_path: Path, src: Path, name: str, target_os: str,
                  extra: list[str] | None = None) -> str:
    ll = tmp_path / f"{name}_{compiler}_{target_os}.ll"
    args = [str(src), "-o", str(ll), "--target-os", target_os]
    if extra:
        args.extend(extra)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        proc = run_ritz0(args, cwd=tmp_path, env=env, timeout=300)
    else:
        proc = subprocess.run(
            [str(RITZ1_BIN), *args], cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=300,
        )
    assert proc.returncode == 0 and ll.exists(), (
        f"{compiler} --target-os {target_os} failed on {name}:\n"
        f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
    )
    return ll.read_text()


def _fn_body(ir: str, name: str, hashed: bool = False) -> str:
    # ritz1 suffixes a generated fn (`__ritz_views__<hex>`). ritz0 does not.
    suffix = r"(?:__[0-9a-fA-F]+)?" if hashed else ""
    match = re.search(rf'^define [^\n]*@"?{name}{suffix}"?\(.*$', ir, re.M)
    assert match, f"no definition of @{name}"
    line = match.group(0)
    after_sig = match.start() + line.rfind(")")
    start = ir.find("{", after_sig)
    assert start != -1, f"@{name} has no body"
    depth = 0
    for i in range(start, len(ir)):
        if ir[i] == "{":
            depth += 1
        elif ir[i] == "}":
            depth -= 1
            if depth == 0:
                return ir[start:i + 1]
    raise AssertionError(f"@{name} body never closes")


def _syscall_numbers(ir: str) -> set[int]:
    return {int(n) for n in SYSCALL_NR.findall(ir)}


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_print_write_follows_the_target(tmp_path, compiler):
    harland = _syscall_numbers(_compile(compiler, tmp_path, PRINT, "print", "harland"))
    assert 258 in harland, harland
    assert 1 not in harland, harland
    linux = _syscall_numbers(_compile(compiler, tmp_path, PRINT, "print", "linux"))
    assert 1 in linux, linux
    assert 258 not in linux, linux


def _imm(body: str, n: int) -> bool:
    # ritz0 writes `call @syscall0(i64 N)`. ritz1 writes `add i64 0, N` and
    # passes that register. A debug id `!N` is not the immediate.
    return re.search(rf"(?:i64 |, ){n}\b", body) is not None


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_sync_number_follows_the_target(tmp_path, compiler):
    # The body is in fs.ritz. A caller only declares it.
    harland = _fn_body(_compile_path(compiler, tmp_path, FS_SRC, "fs", "harland"), "sync")
    assert _imm(harland, 277), "Harland Sync is 0x115"
    assert not _imm(harland, 162)
    linux = _fn_body(_compile_path(compiler, tmp_path, FS_SRC, "fs", "linux"), "sync")
    assert _imm(linux, 162), "Linux sync(2) stays 162"
    assert not _imm(linux, 277)


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_weak_mmap_follows_the_target(tmp_path, compiler):
    # ritz1 writes the weak copies into a harness root. ritz0 writes them
    # into every program that does not define the hooks itself.
    if compiler == "ritz0":
        harland_ir = _compile(compiler, tmp_path, PAGES, "pages", "harland")
        linux_ir = _compile(compiler, tmp_path, PAGES, "pages", "linux")
    else:
        harland_ir = _compile(compiler, tmp_path, HARNESS, "harness", "harland",
                              ["--test-table"])
        linux_ir = _compile(compiler, tmp_path, HARNESS, "harness", "linux",
                            ["--test-table"])
    harland = _fn_body(harland_ir, "ritz_platform_page_map")
    assert "i64 2817" in harland, "Harland Mmap is 0xB01"
    assert "i64 9," not in harland
    linux = _fn_body(linux_ir, "ritz_platform_page_map")
    assert "i64 9," in linux
    assert "i64 2817" not in linux


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_argv_mmap_follows_the_target(tmp_path, compiler):
    # __ritz_views is the adapter's mmap. A main() with no params has none.
    harland = _fn_body(_compile(compiler, tmp_path, ARGS, "args", "harland"),
                       "__ritz_views", hashed=True)
    assert _imm(harland, 2817), "Harland Mmap is 0xB01"
    assert not _imm(harland, 9)
    linux = _fn_body(_compile(compiler, tmp_path, ARGS, "args", "linux"),
                     "__ritz_views", hashed=True)
    assert _imm(linux, 9), "Linux mmap stays 9"
    assert not _imm(linux, 2817)
