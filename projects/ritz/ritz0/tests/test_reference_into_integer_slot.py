"""A reference is no integer: `@T` / `@&T` never lands in an integer slot.

buddhafinger's `fd_borrow(held.fd())` passed the `@Fd` that `fd()` returns
for `fd_borrow`'s `raw: i32`.  ritz0 refused it ("expected i32, got @Fd");
ritz1 Sema judged only a raw `*T` against an integer slot, so it built, and
the program read from whatever number the reference's address truncated to.

Every compiler refuses a reference, of a struct or a scalar, borrowed or
lent, in an i32, i64 or u8 slot, in ritz0's words, at the value (at the
statement for a `let`).  A raw `*T` is an address an i64 holds, so it still
fits one; a reference is not, so `@T` into an i64 is refused too.  The way
from a reference to an integer is to read through it, `*r` or a method that
returns the integer (`held.fd().raw()`).
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

PRELUDE = ("struct H\n    n: i32\n\n"
           "impl H\n"
           "    fn me(self: @H) -> @H\n        self\n"
           "    fn raw(self: @H) -> i32\n        self.n\n\n"
           "fn take(raw: i32) -> i32\n    raw\n\n"
           "fn take64(raw: i64) -> i32\n    (raw != 0) as i32\n\n"
           "fn take8(raw: u8) -> i32\n    raw as i32\n\n")


def _main(body):
    return PRELUDE + "fn main() -> i32\n" + body


H = "    var h: H = H { n: 7 }\n"

REFUSED_ROWS = {
    "struct_ref_i32": (_main(H + "    let r: @H = @h\n    take(^r)\n"),
                       "argument 1 ('raw'): expected i32, got @H"),
    "struct_mutref_u8": (_main(H + "    let r: @&H = @&h\n    take8(^r)\n"),
                         "argument 1 ('raw'): expected u8, got @&H"),
    "struct_ref_i64": (_main(H + "    let r: @H = @h\n    take64(^r)\n"),
                       "argument 1 ('raw'): expected i64, got @H"),
    "scalar_ref_i64": (_main("    let n: i32 = 7\n    let r: @i32 = @n\n    take64(^r)\n"),
                       "argument 1 ('raw'): expected i64, got @i32"),
    "scalar_mutref_i32": (_main("    var b: u8 = 7\n    let r: @&u8 = @&b\n    take(^r)\n"),
                          "argument 1 ('raw'): expected i32, got @&u8"),
    "lent_in_place": (_main(H + "    take(^@h)\n"),
                      "argument 1 ('raw'): expected i32, got @H"),
    "lent_mut_in_place": (_main(H + "    take64(^@&h)\n"),
                          "argument 1 ('raw'): expected i64, got @&H"),
    "method_returning_a_reference": (_main(H + "    take(^h.me())\n"),
                                     "argument 1 ('raw'): expected i32, got @H"),
    "reference_param": (PRELUDE + "fn pass(r: @H) -> i32\n    take(^r)\n\n"
                        "fn main() -> i32\n" + H + "    pass(@h)\n",
                        "argument 1 ('raw'): expected i32, got @H"),
    "let": (_main(H + "    let r: @H = @h\n    ^let n: i64 = r\n    0\n"),
            "cannot initialize i64 with @H"),
    "fn_tail": (PRELUDE + "fn back(r: @H) -> i32\n    ^r\n\n"
                "fn main() -> i32\n" + H + "    back(@h)\n",
                "block expression has type @H, expected i32"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_reference_in_an_integer_slot_is_refused(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED_ROWS)


RUN_ROWS = {
    "integer_method": (_main(H + "    take(h.me().raw())\n"), 7),
    "read_through": (_main("    let n: i32 = 9\n    let r: @i32 = @n\n    take(*r)\n"), 9),
    "raw_pointer_as_address": (_main(H + "    let p: *H = @h\n    take64(p)\n"), 1),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_integer_read_from_a_reference_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUN_ROWS)
