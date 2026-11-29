"""AGAST #5023: an async fn's future holds a borrowed param across an await.

An async fn's params are fields of its future (LANGUAGE_SPEC §16.1), and the
future outlives the call that made it, so a borrowed param has to stay a
borrow there: `b: @T` and `b: @&T` a reference field, and `n:& T` (§13.4,
`n` is the caller's place) an `@&T` field that `n` reads and writes through.

ritz1 refused every one: "ritz1 can't yet hold `b`'s type in a future: an
array, reference or fn type", so ritzlib's async_read / async_write took
`f: Fd` instead of the `@Fd` they mean.  ritz0 held `@T` / `@&T`, but stored
an `n:& T` param by value: a write through `n` never reached the caller, and
a sync fn's `await f(k)` passed `k`'s value where the constructor takes its
address, which crashed.

Each RUNS row separates one path.  `tick` is Pending on every other poll, so
an `await` of it really suspends and the poll that resumes reads the borrow
from the future.  `drive` is a minimal block_on (ritzlib's needs a source
that waits on io_uring; ritzlib/tests/test_async_blocking_fs.ritz drives an
`@Fd` borrow through Runtime.block_on).
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS, RITZ1_BUILD, _emit
from test_table_rows import assert_refusals, assert_runs

_PRELUDE = """\
var TICKS: i32 = 0

# Pending on every other poll: an await of it suspends once, then resumes.
fn tick() -> Option<i32>
    TICKS += 1
    if TICKS % 2 == 1
        return None
    Some(0)

struct Box
    v: i32

impl Box
    fn get(self: @Box) -> i32
        self.v

"""

# Poll `call` until Ready, then exit with its result.
def _drive(call: str) -> str:
    return (f"fn drive() -> i32\n    var f = {call}\n"
            "    while !future_poll(@&f)\n        pass\n"
            "    let r: i32 = await f\n    r\n\n")

# The acceptance row: a shared borrow read, and a method called on it, after
# an await has suspended.
_READ_AFTER = ("async fn read_after(b: @Box) -> i32\n"
               "    let t: i32 = await tick()\n"
               "    b.v + b.get() + t\n\n")
_SHARED = (_PRELUDE + _READ_AFTER
           + "pub fn main() -> i32\n    let bx = Box { v: 7 }\n    var f = read_after(@bx)\n"
             "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n    r\n")

# name -> (program, exit code)
RUNS = {
    "shared_ref_struct": (_SHARED, 14),
    # A write through an `@&T` after an await reaches the caller's value.
    "mut_ref_struct_write": (_PRELUDE + "async fn bump(b: @&Box) -> i32\n"
                             "    let t: i32 = await tick()\n    b.v += 1\n    t\n\n"
                             + "pub fn main() -> i32\n    var bx = Box { v: 7 }\n    var f = bump(@&bx)\n"
                               "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n"
                               "    bx.v + r\n", 8),
    # A reference to a scalar, read after two awaits.
    "shared_ref_scalar": (_PRELUDE + "async fn twice(p: @i32) -> i32\n"
                          "    let t: i32 = await tick()\n    let u: i32 = await tick()\n    *p * 2 + t + u\n\n"
                          + "pub fn main() -> i32\n    let q: i32 = 21\n    var f = twice(@q)\n"
                            "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n    r\n", 42),
    # `n:& T`: `n` is the caller's place, written on both sides of an await,
    # and read back after the second.
    "lent_scalar": (_PRELUDE + "async fn add(n:& i32) -> i32\n"
                    "    n += 10\n    let t: i32 = await tick()\n    n = n * 2 + t\n"
                    "    let u: i32 = await tick()\n    n + u\n\n"
                    + "pub fn main() -> i32\n    var k: i32 = 1\n    var f = add(k)\n"
                      "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n"
                      "    if r != 22\n        return 1\n    k\n", 22),
    # A lent struct: a field write and a method call through it.
    "lent_struct": (_PRELUDE + "async fn bump(b:& Box) -> i32\n"
                    "    let t: i32 = await tick()\n    b.v += 5\n    b.get() + t\n\n"
                    + "pub fn main() -> i32\n    var bx = Box { v: 7 }\n    var f = bump(bx)\n"
                      "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n"
                      "    if r != 12\n        return 1\n    bx.v\n", 12),
    # No await: the poll is the whole body.  A sync fn's `await f(k)` lends
    # `k` as a direct call does.
    "lent_no_await_awaited_in_a_sync_fn": (_PRELUDE + "async fn add(n:& i32) -> i32\n    n += 10\n    0\n\n"
                                           + "pub fn main() -> i32\n    var k: i32 = 1\n"
                                             "    let r: i32 = await add(k)\n    k + r\n", 11),
    # The borrow handed on, inside a future, to another async fn's `:&`:
    # the inner future holds the same caller's place.
    "lent_handed_on": (_PRELUDE + "async fn inner(n:& i32) -> i32\n"
                       "    let t: i32 = await tick()\n    n += 1\n    t\n\n"
                       "async fn outer(n:& i32) -> i32\n"
                       "    let a: i32 = await inner(n)\n    let b: i32 = await inner(n)\n    n * 10 + a + b\n\n"
                       + "pub fn main() -> i32\n    var k: i32 = 3\n    var f = outer(k)\n"
                         "    while !future_poll(@&f)\n        pass\n    let r: i32 = await f\n"
                         "    if k != 5\n        return 1\n    r\n", 50),
    # What the lowering leans on, in a sync fn: `*q.p` of an `@&T` field is a
    # place a `:& T` borrows.  ritz1 couldn't type it ("can't tell what this
    # argument is"), since Sema meets the field before lower_ref_fields.
    "deref_of_a_ref_field_lent": ("struct Box\n    v: i32\n\nstruct S\n    p: @&i32\n    b: @&Box\n\n"
                                  "fn inc(n:& i32)\n    n += 1\n\nfn add2(b:& Box)\n    b.v += 2\n\n"
                                  "pub fn main() -> i32\n    var k: i32 = 3\n    var bx = Box { v: 10 }\n"
                                  "    var s = S { p: @&k, b: @&bx }\n    let q: *S = @&s\n"
                                  "    inc(*q.p)\n    add2(*q.b)\n    k * 10 + bx.v\n", 52),
}

# Through an `@T` field the place is read-only: refused as any `@T` is.
REFUSALS = {
    "deref_of_a_shared_ref_field_lent": ("struct S\n    p: @i32\n\nfn inc(n:& i32)\n    n += 1\n\n"
                                         "pub fn main() -> i32\n    let k: i32 = 3\n    var s = S { p: @k }\n"
                                         "    let q: *S = @&s\n    inc(^*q.p)\n    k\n",
                                         "argument 1 of `inc` has the wrong type: a `:&` parameter can't"
                                         " borrow through an `@T`, which is read-only"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_shared_ref_field_is_not_lent(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSALS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_borrowed_param_lives_in_the_future(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
def test_ritz1_and_its_self_build_lower_a_borrowed_param_alike(tmp_path):
    """The bootstrap closes on this lowering too: same IR from both."""
    src = tmp_path / "main.ritz"
    src.write_text(_READ_AFTER + RUNS["lent_handed_on"][0])
    irs = {}
    for compiler in ("ritz1_bootstrap", "ritz1_selfhosted"):
        assert (RITZ1_BUILD / compiler).exists(), f"{compiler} missing; run `make -C ritz1 bootstrap`"
        ll = tmp_path / f"{compiler}.ll"
        res = _emit(compiler, src, ll, tmp_path)
        assert res.returncode == 0, f"{compiler} refused it:\n{res.stdout}{res.stderr}"
        irs[compiler] = ll.read_text()
    assert irs["ritz1_bootstrap"] == irs["ritz1_selfhosted"]
