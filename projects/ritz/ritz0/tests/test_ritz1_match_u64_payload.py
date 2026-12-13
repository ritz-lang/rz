"""A `u64` bound by a match payload keeps its unsignedness under ritz1.

ritz1 bound every wide integer payload (`Some(v)` over `Option<u64>`,
`Ok(v)` over `Result<u64, E>`, a user variant `Big(u64)`) as an `i64` local,
so everything that reads the local's type to choose signed or unsigned
treated `v` as signed: `print("{v}")` printed `u64::MAX` as `-1`, `v > 1`
was false and `v / 2` was 0.  ritz0 is the oracle.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

# u64::MAX in each program; each prints one line per use of the binding.
EXPECTED = (
    "18446744073709551615\n"
    "above\n"
    "9223372036854775807\n"
    "1\n"
)

PROGRAMS = {
    # The binding read in place, inside the arm, for each use.
    "option_in_arm": """\
import ritzlib.option { Option }

fn report(o: Option<u64>) -> i32
    match o
        Some(v) =>
            print("{v}\\n")
            if v > 1
                print("above\\n")
            let half: u64 = v / 2
            print("{half}\\n")
            let rem: u64 = v % 2
            print("{rem}\\n")
            0
        None => 1

pub fn main() -> i32
    let m: u64 = 0xFFFFFFFFFFFFFFFF
    report(Some(m))
""",
    "result_ok_payload": """\
import ritzlib.result { Result }

fn report(r: Result<u64, i64>) -> i32
    match r
        Ok(v) =>
            print("{v}\\n")
            if v > 1
                print("above\\n")
            let half: u64 = v / 2
            print("{half}\\n")
            let rem: u64 = v % 2
            print("{rem}\\n")
            0
        Err(_) => 1

pub fn main() -> i32
    let m: u64 = 0xFFFFFFFFFFFFFFFF
    report(Ok(m))
""",
    "user_enum_payload": """\

enum Size
    Small
    Big(u64)

fn report(s: Size) -> i32
    match s
        Big(v) =>
            print("{v}\\n")
            if v > 1
                print("above\\n")
            let half: u64 = v / 2
            print("{half}\\n")
            let rem: u64 = v % 2
            print("{rem}\\n")
            0
        Small => 1

pub fn main() -> i32
    let m: u64 = 0xFFFFFFFFFFFFFFFF
    report(Size.Big(m))
""",
}


def _run(compiler: str, tmp_path: Path, name: str, program: str) -> tuple[int, str]:
    """Compile, link and run `program` with `compiler`: (exit code, stdout)."""
    src = tmp_path / f"{name}_{compiler}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    if compiler == "ritz0":
        comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        comp = subprocess.run(
            [str(RITZ1_BIN), str(src), "-o", str(ll)],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
        )
    assert comp.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile {name}:\n"
        f"{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}"
    )
    exe = tmp_path / f"{name}_{compiler}"
    link_cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler == "ritz1_bootstrap":
        link_cmd.insert(1, str(RITZ_START))
    link = fast_link.clang(link_cmd, cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, (
        f"{compiler} emitted IR that would not link ({name}):\n{link.stderr[-2000:]}"
    )
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return run.returncode, run.stdout


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz0_is_the_oracle(tmp_path, name):
    """The reference answer. If this changes, the oracle moved, not ritz1."""
    assert _run("ritz0", tmp_path, name, PROGRAMS[name]) == (0, EXPECTED)


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz1_match_u64_payload_is_unsigned(ritz1_bin, tmp_path, name):
    """print, `>`, `/` and `%` on a match-bound u64 are unsigned."""
    assert _run("ritz1_bootstrap", tmp_path, name, PROGRAMS[name]) == (0, EXPECTED)
