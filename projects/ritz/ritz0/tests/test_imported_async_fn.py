"""AGAST #3726: an imported `async fn` is declared, not defined, in its importer.

    # a.ritz                          # main.ritz
    pub async fn fetch(x: i32) -> i32 import a
        x + 1                         async fn main() -> i32
                                          await fetch(41)

`_transform_async_functions` runs over the merged module, imports included.
The constructor (`fetch`) and poll fn (`fetch$poll`) it generated for an
imported async fn did not carry the original's `source_file`, so the importer
emitted their bodies as well as a.ritz's own object did: the link failed with
"multiple definition of `fetch'".  (54_async_fs, the corpus' only importer of
ritzlib.async.blocking_fs, was the program that hit it.)

ritz0 only: ritz1 has no async fns (ritz1/src/main.ritz).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]

A_SRC = "pub async fn fetch(x: i32) -> i32\n    x + 1\n"
MAIN_SRC = "import a\n\nasync fn main() -> i32\n    await fetch(41)\n"


def _compile(tmp_path, name, *extra):
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    proc = run_ritz0([f"{name}.ritz", "-o", str(ll), *extra],
                     cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return ll


def test_imported_async_fn_links_and_runs(tmp_path):
    (tmp_path / "a.ritz").write_text(A_SRC)
    (tmp_path / "main.ritz").write_text(MAIN_SRC)
    main_ll = _compile(tmp_path, "main")
    # Only the main object may carry a _start.
    a_ll = _compile(tmp_path, "a", "--no-runtime")

    # The importer declares fetch's constructor and poll fn; a.ritz defines them.
    lines = main_ll.read_text().splitlines()
    for sym in ("fetch", "fetch$poll"):
        heads = [l for l in lines if re.search(rf'@"?{re.escape(sym)}"?\(', l)
                 and l.startswith(("define", "declare"))]
        assert heads and all(l.startswith("declare") for l in heads), (sym, heads)

    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", str(main_ll), str(a_ll),
                            "-o", str(exe), "-nostdlib", "-no-pie"],
                           capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 42


# A future that moves a field out of a kept local, built by its own file's
# object and by an importer's, which can't see that the private `eat` it calls
# takes the field.  Both lay it out alike, and the drops are exact: each
# Loud once, in the order LANGUAGE_SPEC §16.5 gives, finished or dropped
# suspended.
PART_A_SRC = """\
pub var g_log: i32 = 0
pub var g_n: i32 = 0

pub struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

pub struct Pair
    a: Loud
    b: Loud

pub fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(0)

fn eat(l: Loud) -> i32
    l.id

pub async fn part(p: Pair) -> i32
    let q: Pair = Pair { a: Loud { id: 3 }, b: Loud { id: 4 } }
    let x: i32 = eat(q.a)
    let t: i32 = await tick()
    x + t + eat(p.b)
"""

PART_MAIN_SRC = """\
import a

fn cut()
    var f = part(Pair { a: Loud { id: 1 }, b: Loud { id: 2 } })
    let done: bool = future_poll(@&f)

pub fn main() -> i32
    let v: i32 = await part(Pair { a: Loud { id: 1 }, b: Loud { id: 2 } })
    if v != 5 or g_log != 3241
        return 1
    g_log = 0
    g_n = 0
    cut()
    if g_log != 3412
        return 10
    0
"""


def _future_layout(ll: Path, name: str) -> str:
    return next(line for line in ll.read_text().splitlines() if f'{name}$Future" = type' in line)


def test_a_part_moved_out_lays_the_future_out_alike_in_every_object(tmp_path):
    (tmp_path / "a.ritz").write_text(PART_A_SRC)
    (tmp_path / "main.ritz").write_text(PART_MAIN_SRC)
    main_ll = _compile(tmp_path, "main")
    a_ll = _compile(tmp_path, "a", "--no-runtime")
    assert _future_layout(main_ll, "part") == _future_layout(a_ll, "part")
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", str(main_ll), str(a_ll),
                            "-o", str(exe), "-nostdlib", "-no-pie"],
                           capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
