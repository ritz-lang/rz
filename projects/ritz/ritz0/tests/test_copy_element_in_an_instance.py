#!/usr/bin/env python3
"""A copy element read through `@Vec<T>` inside a generic instance is a copy.

LANGUAGE_SPEC §13.1: a struct of copy fields is a copy type, so
`let run: Run = runs[r]` with `runs: @Vec<Run>` copies a Run out (§13.2).
Inside an instance of a generic fn the Vec's type is the monomorphised
`Vec$Run`, which has no type arguments left: its element is what its `data`
field points at, as the emitter reads it, not the Vec (which is Drop, so
taking the place for the Vec refuses the read as "cannot move out of a
reference"; goliath's pool_open<ImageDevice> in pool_mount.ritz). Only an
instance at a move-only type argument is checked that way, so D implements
Drop.

A move-only element there is still refused, on every compiler.
"""

import pytest

from ref_rules import MOVE_OUT_OF_REF
from test_ref_into_value import COMPILERS, _assert_refused, _compile

pytestmark = pytest.mark.integration

# `{E}` is the element's fields. D is Drop, so `total<D>`'s instance is
# checked as well as its generic body, with `Vec<Run>` monomorphised.
PROGRAM = """\
import ritzlib.gvec
import ritzlib.string

struct Run
{E}

struct Held
    runs: Vec<Run>

trait Dev
    fn id(self: @Self) -> i64

struct D
    n: i64

impl Drop for D
    fn drop(self: @&D)
        self.n = 0

impl Dev for D
    fn id(self: @D) -> i64
        self.n

fn total<T: Dev>(d: @T, held: @Vec<Held>) -> i64
    var sum: i64 = d.id()
    for s in 0..held.len()
        let runs: @Vec<Run> = @held[s].runs
        for r in 0..runs.len()
            let run: Run = {READ}
            sum += 1
    sum

pub fn main() -> i32
    let held: Vec<Held> = vec_new<Held>()
    let d = D { n: 0 }
    total<D>(@d, @held) as i32
"""

COPY_FIELDS = "    start: i64\n    count: i64\n"
DROP_FIELDS = "    name: String\n"


def _program(fields, read):
    return PROGRAM.replace("{E}\n", fields).replace("{READ}", read)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_copy_element_through_a_ref_in_an_instance_copies(compiler, tmp_path):
    src = _program(COPY_FIELDS, "runs[r]")
    comp, ll, _ = _compile(compiler, tmp_path, "copy_in_instance", src)
    assert comp.returncode == 0 and ll.exists(), \
        f"{compiler} refused a copy element in an instance:\n{(comp.stdout + comp.stderr)[-1500:]}"


@pytest.mark.parametrize("compiler", COMPILERS)
def test_move_only_element_through_a_ref_in_an_instance_is_refused(compiler, tmp_path):
    src = _program(DROP_FIELDS, "^runs[r]")
    _assert_refused(compiler, tmp_path, "move_in_instance", src, MOVE_OUT_OF_REF)
