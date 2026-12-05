#!/usr/bin/env python3
"""A generic trait, `trait Conv<T>`, implemented as `impl Conv<i64> for S`
and required as `A: Conv<T>` (LANGUAGE_SPEC §12.3, AGAST #5761).

The trait's arguments are part of what an impl provides and what a bound
asks for, checked where the generic is instantiated after substitution.
A trait is given exactly as many arguments as it declares, at the impl and
at the bound, and a type implements a generic trait once: its methods are
found by name (§12.2), so a second impl would be a second `conv`.  That
one impl is also what infers a parameter named only in a bound's trait
arguments.

Every row runs on ritz0, ritz1_bootstrap and ritz1, and all three must
agree.  One row per code path.
"""

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _run

pytestmark = pytest.mark.integration

PRELUDE = """\
trait Conv<T>
    fn conv(self: @Self) -> T

trait Area
    fn area(self: @Self) -> i64

struct S
    v: i64

struct Box<T>
    v: T

fn get<T, A: Conv<T>>(a: @A) -> T
    a.conv()
"""

IMPL_S = """\
impl Conv<i64> for S
    fn conv(self: @S) -> i64
        self.v
"""

IMPL_BOX = """\
impl<T> Conv<T> for Box<T>
    fn conv(self: @Box<T>) -> T
        self.v
"""

# Each row: the program after PRELUDE; main returns 0 when it is right.
RUNS = {
    # A concrete impl: its method by name, and through the bound.
    "concrete_impl": IMPL_S + (
        "fn main() -> i32\n"
        "    let s = S { v: 7 }\n"
        "    let x: i64 = s.conv()\n"
        "    (x + get<i64, S>(@s) - 14) as i32\n"),
    # A generic impl: the trait's argument is the impl's parameter.
    "generic_impl": IMPL_BOX + (
        "fn main() -> i32\n"
        "    let b = Box<i64> { v: 5 }\n"
        "    (get<i64, Box<i64>>(@b) - 5) as i32\n"),
    # A parameter only in the bound's trait arguments is inferred from the
    # impl: `get(@s)` is `get<i64, S>`, `get(@b)` is `get<i64, Box<i64>>`.
    "inferred_from_impl": IMPL_S + IMPL_BOX + (
        "fn main() -> i32\n"
        "    let s = S { v: 7 }\n"
        "    let b = Box<i64> { v: 5 }\n"
        "    (get(@s) + get(@b) - 12) as i32\n"),
    # Two trait parameters, and a bound with concrete arguments.
    "two_params_concrete_bound": (
        "trait Pair<K, V>\n"
        "    fn key(self: @Self) -> K\n"
        "    fn val(self: @Self) -> V\n"
        "impl Pair<i64, bool> for S\n"
        "    fn key(self: @S) -> i64\n"
        "        self.v\n"
        "    fn val(self: @S) -> bool\n"
        "        self.v > 0\n"
        "fn key_if<A: Pair<i64, bool>>(a: @A) -> i64\n"
        "    if a.val() then a.key() else 0\n"
        "fn main() -> i32\n"
        "    let s = S { v: 3 }\n"
        "    (key_if(@s) - 3) as i32\n"),
}

# Each row: (program after PRELUDE with `^` at the error, message).
REFUSED = {
    # The bound's argument, substituted, is not the impl's.
    "unmet_trait_arg": (IMPL_S + (
        "fn main() -> i32\n"
        "    let s = S { v: 7 }\n"
        "    if get<bool, ^S>(@s) then 1 else 0\n"),
        "`S` doesn't implement `Conv<bool>`, which `A` of `get` requires"),
    # ...through a generic impl: `Box<i64>` is `Conv<i64>` only.
    "unmet_generic_impl_arg": (IMPL_BOX + (
        "fn main() -> i32\n"
        "    let b = Box<i64> { v: 5 }\n"
        "    if get<bool, ^Box<i64>>(@b) then 1 else 0\n"),
        "`Box<i64>` doesn't implement `Conv<bool>`, which `A` of `get` requires"),
    # An impl of a generic trait gives its arguments...
    "impl_missing_args": (
        "impl ^Conv for S\n"
        "    fn conv(self: @S) -> i64\n"
        "        self.v\n"
        "fn main() -> i32\n"
        "    0\n",
        "trait `Conv` takes 1 type argument, not 0"),
    # ...and an impl of a plain trait gives none.
    "impl_extra_args": (
        "impl ^Area<i64> for S\n"
        "    fn area(self: @S) -> i64\n"
        "        self.v\n"
        "fn main() -> i32\n"
        "    0\n",
        "trait `Area` takes 0 type arguments, not 1"),
    # A bound counts them the same way.
    "bound_missing_args": (
        "fn f<A: ^Conv>(a: @A) -> i64\n"
        "    0\n"
        "fn main() -> i32\n"
        "    0\n",
        "trait `Conv` takes 1 type argument, not 0"),
    # A trait's parameter takes no bound: its users state what they need.
    "trait_param_bound": (
        "trait Bad<T: ^Area>\n"
        "    fn bad(self: @Self) -> T\n"
        "fn main() -> i32\n"
        "    0\n",
        "a trait's parameter takes no bound: write `T`, and bound it where the trait is used"),
    # One impl of a generic trait per type.
    "second_impl": (IMPL_S + (
        "impl ^Conv<bool> for S\n"
        "    fn conv(self: @S) -> bool\n"
        "        self.v > 0\n"
        "fn main() -> i32\n"
        "    0\n"),
        "`S` already implements `Conv`: a type implements a generic trait once (§12.3)"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(RUNS))
def test_generic_trait_runs(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    assert _run(compiler, tmp_path, row, PRELUDE + RUNS[row]) == 0


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(REFUSED))
def test_generic_trait_refused(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    body, message = REFUSED[row]
    _assert_refused(compiler, tmp_path, row, PRELUDE + body, message)
