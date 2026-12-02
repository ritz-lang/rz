#!/usr/bin/env python3
"""An `Option` / `Result` whose payload is an array wider than 144 bytes.

ritz1 sizes a tagged enum's payload from its mangled type arguments
(emitter_core's mangled_type_size_align). An array argument, spelled
`arr` N `_` E, was not measured, so the layout fell back to the 144-byte
default: `Result<[64]i64, E>` carried a 512-byte array in 144 bytes, and the
`Ok(a)` binding read `a[0]` back wrong while ritz0 read it right. The imaging
JPEG decoder's `Result<[64]i64, ImageError>` coefficient blocks found it.

Each row runs on ritz0, ritz1_bootstrap and ritz1 and must return ritz0's
result on all three: a primitive element, a struct element, and an array on
Result's error side.
"""

import pytest

from test_ref_into_value import COMPILERS, _run

pytestmark = pytest.mark.integration

ROWS = {
    "result_ok_i64_block": ("""\
import ritzlib.result

fn block() -> Result<[64]i64, i32>
    var c: [64]i64 = [0; 64]
    c[0] = 7
    c[63] = 9
    Ok(c)

pub fn main() -> i32
    match block()
        Ok(c) => return (c[0] * 10 + c[63]) as i32
        Err(e) => return e
""", 79),
    "option_struct_elements": ("""\
import ritzlib.option

struct P
    x: i64
    y: i64

fn points() -> Option<[20]P>
    var ps: [20]P = [P { x: 0, y: 0 }; 20]
    ps[19] = P { x: 4, y: 5 }
    Some(ps)

pub fn main() -> i32
    match points()
        Some(ps) => return (ps[19].x + ps[19].y + ps[0].x) as i32
        None => return 1
""", 9),
    "result_err_array": ("""\
import ritzlib.result

fn fail() -> Result<i32, [40]i64>
    var e: [40]i64 = [0; 40]
    e[39] = 6
    Err(e)

pub fn main() -> i32
    match fail()
        Ok(v) => return v
        Err(e) => return e[39] as i32
""", 6),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", sorted(ROWS))
def test_large_array_payload_round_trips(tmp_path, compiler, site):
    src, want = ROWS[site]
    assert _run(compiler, tmp_path, site, src) == want
