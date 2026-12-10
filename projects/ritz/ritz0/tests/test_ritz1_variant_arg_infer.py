"""AGAST #5753: an enum variant argument binds a generic call's T.

`fn hold<M>(msg: M)` called as `hold(Msg.Clear)` or `hold(Msg.Digit(4))`
infers M = Msg on ritz0, whose typing pass types the variant.  ritz1's
generic_infer typed a member or method expression only through a struct, so
it said "can't infer `M` for `hold`": Iris's `button("1", Msg.Digit(1))`
needed `button<Msg>(...)`.  gi_variant_type now types `E.V` and `E.V(..)`
of a concrete enum as `E`.

The matrix is the two expression forms, a unit and a payload variant.
"""

import pytest
from test_ritz1_builtin_struct_shadow import _run_pkg

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HEAD = """\
enum Msg
    Clear
    Digit(i64)

struct Holder<M>
    msg: M

fn hold<M>(label: i64, msg: M) -> Holder<M>
    Holder { msg: msg }

fn digit(h: Holder<Msg>) -> i64
    match h.msg
        Clear => 0
        Digit(d) => d

"""

# name: main's body; each returns 0 when M bound to Msg.
PROGRAMS = {
    "unit_variant": (
        "    let h: Holder<Msg> = hold(1, Msg.Clear)\n"
        "    digit(h) as i32\n"
    ),
    "payload_variant": (
        "    let h: Holder<Msg> = hold(1, Msg.Digit(4))\n"
        "    (digit(h) - 4) as i32\n"
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_variant_argument_binds_t(tmp_path, compiler, name):
    program = HEAD + "pub fn main() -> i32\n" + PROGRAMS[name]
    assert _run_pkg(compiler, tmp_path, name, program) == 0
