"""An `[N]T` has no methods: its one member is `.len` (LANGUAGE_SPEC §3.3).

A method call on an array is refused with a message that says the receiver
is an array and names the member to write, wherever the array comes from;
never as a method "on unknown type", which sends the reader looking for a
missing import.  `C.len` itself is the differential
ritz0/test/test_diff_const_array_len.ritz.

Oracle: the same refusal, at the receiver's line, from all three compilers.
"""

from textwrap import dedent

import pytest
from test_borrow_param_ref_field import _compile
from test_ritz1_for_iterable import SELFHOSTED_BIN

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

pytestmark = pytest.mark.integration

PRELUDE = dedent("""\
    import ritzlib.gvec
    import ritzlib.strview

    const WORDS: [3]StrView = ["a", "bb", "ccc"]

    struct Table
        rows: [4]i64

    fn f(n: i64) -> i64
        n

""")

# name: (body of main, the method refused).  Each receiver reaches the
# array's type by a different route: a module const in a generic call's
# argument (the form that was reported), a local, a reference parameter, a
# struct field; and a method other than `len`.
PROGRAMS = {
    "const_generic_arg": ("""\
pub fn main() -> i32
    let v: Vec<StrView> = vec_with_cap<StrView>(WORDS.len())
    v.len as i32
""", "len"),
    "local": ("""\
pub fn main() -> i32
    let xs: [5]i64 = [1, 2, 3, 4, 5]
    f(xs.len()) as i32
""", "len"),
    "ref_param": ("""\
fn count(xs: @[5]i64) -> i64
    xs.len()

pub fn main() -> i32
    let xs: [5]i64 = [1, 2, 3, 4, 5]
    count(@xs) as i32
""", "len"),
    "struct_field": ("""\
pub fn main() -> i32
    let t: Table = Table { rows: [1, 2, 3, 4] }
    f(t.rows.len()) as i32
""", "len"),
    "other_method": ("""\
pub fn main() -> i32
    f(WORDS.first()) as i32
""", "first"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_method_on_array_is_refused_naming_len(ritz1_bin, tmp_path, compiler, name):
    body, method = PROGRAMS[name]
    bins = {"ritz0": None, "ritz1_bootstrap": ritz1_bin, "ritz1": SELFHOSTED_BIN}
    kind = "ritz0" if compiler == "ritz0" else "ritz1_bootstrap"
    comp, ll, _ = _compile(kind, bins[compiler], tmp_path, name, PRELUDE + body)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} accepted an array method call"
    assert not ll.exists()
    want = f"no method `{method}` on an array: its only member is `.len`, its length"
    assert want in out, out[-2000:]
    assert "unknown type" not in out, out[-2000:]
