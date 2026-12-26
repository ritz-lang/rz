"""AGAST #7244 (LARB R46, spec "Line continuation"): a top-level const continues
after a trailing operator.

THE DEFECT

    const B: u32 = A | 2 |
        4                    # ritz1: unexpected end of file

ritz1 outlines a file's top-level items before it parses them
(closure_scan.ritz `item_end`): an item was its first line plus the block
indented under it, so the const above was cut at the NEWLINE after `|` and
`4` became an item of its own.  Inside a fn body the same line compiled,
because the body is one item.

THE RULE

The line after one ending in a binary operator or `as` continues it, at the
same indent or deeper.  After `>` / `>>` only a deeper line continues it: on
a declaration's line (`type T = Box<i32>`) that `>` closes a generic list.

THE TESTS

One program, on all three compilers: a const and a pub const continued after
`|` and `+`, at the same and a deeper indent, a `>` continued deeper, a
continued const used as an array length (the outline's facts parse it on its
own), a `type` alias ending in `>` followed by an item at the same indent, and
a fn whose header ends in `>` before its body.

An importer reads a module's consts and aliases from its outline, so a second
program imports them: an item the outline runs into the one before it is lost
there, and the array lengths naming it don't fold.
"""

import pytest

from test_ref_into_value import _emit, _run

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

ACCEPTED = """\
struct Box<T>
    v: T

type IntBox = Box<i32>
const A: u32 = 1
const SAME: u32 = A | 2 |
4
pub const DEEP: u32 = A +
    10 +
        100
pub const PSAME: i32 = 5 +
6
const GT: bool = DEEP >
    100
pub const LEN: i64 = 2 |
    1

fn wrap(x: i32) -> Box<i32>
    Box { v: x }

fn main() -> i32
    let b: IntBox = wrap(3)
    let buf: [LEN]u8 = [1, 2, 3]
    if SAME != 7 or DEEP != 111 or PSAME != 11 or not GT
        return 1
    b.v + buf[2] as i32
"""


@pytest.mark.integration
@pytest.mark.batched
@pytest.mark.parametrize("compiler", COMPILERS)
def test_top_level_const_continues_after_operator(tmp_path, compiler):
    assert _run(compiler, tmp_path, "const_cont", ACCEPTED) == 6


LIB = """\
pub struct Box<T>
    v: T

pub fn wrap(x: i32) -> Box<i32>
    Box { v: x }
pub const WIDTH: i64 = 3
pub type IntBox = Box<i32>
pub const LEN: i64 = 1 +
2
"""

IMPORTER = """\
import lib

fn main() -> i32
    let buf: [WIDTH]u8 = [1, 2, 3]
    let more: [LEN]u8 = [1, 2, 3]
    let b: IntBox = wrap(buf[2] as i32 + more[0] as i32)
    b.v
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_importer_reads_items_after_continued_and_generic_lines(tmp_path, compiler):
    (tmp_path / "lib.ritz").write_text(LIB)
    path = tmp_path / "main.ritz"
    path.write_text(IMPORTER)
    ll = tmp_path / "main.ll"
    comp = _emit(compiler, path, ll, tmp_path)
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused it:\n{comp.stdout}{comp.stderr}"
