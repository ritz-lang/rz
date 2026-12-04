"""`for x in h.flags` over a Vec or Span of bool field binds a bool.

ritz1's bool_check judged the element of a `for` over a local Vec or Span,
and over a `[N]T` field, but not over a Vec or Span field: `if x` in
`for x in h.flags` was refused with "ritz1 cannot tell that it is", which
ritz0 compiles. One program walks each field form, through a `@H`
parameter and through `@`; it compiles on all three compilers.
"""

import pytest

from test_ref_into_value import _compile

pytestmark = pytest.mark.integration

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PROGRAM = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.span { Span, span_from_vec }

struct H
    flags: Vec<bool>
    view: Span<bool>

fn count_vec(h: @H) -> i32
    var n: i32 = 0
    for x in h.flags
        if x
            n += 1
    n

fn count_span(h: @H) -> i32
    var n: i32 = 0
    for x in h.view
        if x
            n += 1
    n

fn main() -> i32
    var backing: Vec<bool> = vec_new<bool>()
    backing.push(true)
    backing.push(false)
    backing.push(true)
    var h: H = H { flags: vec_new<bool>(), view: span_from_vec<bool>(@backing) }
    h.flags.push(false)
    h.flags.push(true)
    var n: i32 = count_vec(@h) * 10 + count_span(@h)
    for x in @h.flags
        if x
            n += 100
    n
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bool_element_of_a_vec_or_span_field_is_a_condition(request, tmp_path, compiler):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    comp, ll, _ = _compile(compiler, tmp_path, "for_bool_field", PROGRAM)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused the program:\n{out}"
