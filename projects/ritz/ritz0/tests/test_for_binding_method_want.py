"""AGAST #5753: a `for` binding's method call wants the element's method.

In a generic fn, `for p in ps` with `ps: @Vec<P>` left `p` untyped in both
compilers' monomorph scan, so `p.first()` was a call on an unknown receiver,
wanted at every instance: `Vec<String>.first`, a copy-only method, was
specialised and refused ("cannot move out of a reference").  Iris met it as
soon as a `Vec` of a move-only type shared a unit with iris.core's grid.  The
binding is a copy of an element (§6.3), so it now takes the element type of
a Vec or Span it walks.

One program per iterable shape: a borrowed Vec, an owned Vec, a Span.
"""

import pytest
from test_ritz1_builtin_struct_shadow import _run_pkg

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HEAD = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.span { Span, span_from_vec }
import ritzlib.string { String, string_from }

struct P
    a: i64

impl P
    fn first(self: @P) -> i64
        self.a

trait Tr
    fn t(self: @Self) -> i64

struct Q
    z: i64

impl Tr for Q
    fn t(self: @Q) -> i64
        self.z

"""

# name: a generic fn `sum` over the shape, then main; each returns 0.
PROGRAMS = {
    "borrowed_vec": (
        "fn sum<T: Tr>(ps: @Vec<P>, x: @T) -> i64\n"
        "    var s: i64 = x.t()\n"
        "    for p in ps\n"
        "        s += p.first()\n"
        "    s\n\n"
        "pub fn main() -> i32\n"
        "    var names: Vec<String> = vec_new<String>()\n"
        "    names.push(string_from(\"a\"))\n"
        "    let q: Q = Q { z: 1 }\n"
        "    var ps: Vec<P> = vec_new<P>()\n"
        "    ps.push(P { a: 2 })\n"
        "    (sum(@ps, @q) - 3 + names.len() - 1) as i32\n"
    ),
    "owned_vec": (
        "fn sum<T: Tr>(ps: Vec<P>, x: @T) -> i64\n"
        "    var s: i64 = x.t()\n"
        "    for p in ps\n"
        "        s += p.first()\n"
        "    s\n\n"
        "pub fn main() -> i32\n"
        "    var names: Vec<String> = vec_new<String>()\n"
        "    names.push(string_from(\"a\"))\n"
        "    let q: Q = Q { z: 1 }\n"
        "    var ps: Vec<P> = vec_new<P>()\n"
        "    ps.push(P { a: 2 })\n"
        "    (sum(ps, @q) - 3 + names.len() - 1) as i32\n"
    ),
    "span": (
        "fn sum<T: Tr>(ps: Span<P>, x: @T) -> i64\n"
        "    var s: i64 = x.t()\n"
        "    for p in ps\n"
        "        s += p.first()\n"
        "    s\n\n"
        "pub fn main() -> i32\n"
        "    var names: Vec<String> = vec_new<String>()\n"
        "    names.push(string_from(\"a\"))\n"
        "    let q: Q = Q { z: 1 }\n"
        "    var ps: Vec<P> = vec_new<P>()\n"
        "    ps.push(P { a: 2 })\n"
        "    (sum(span_from_vec(@ps), @q) - 3 + names.len() - 1) as i32\n"
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_for_binding_wants_the_element_method(tmp_path, compiler, name):
    program = HEAD + PROGRAMS[name]
    assert _run_pkg(compiler, tmp_path, name, program) == 0
