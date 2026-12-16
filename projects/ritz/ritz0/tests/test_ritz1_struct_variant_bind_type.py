"""A binding from a struct-variant pattern has its field's type in ritz1.

`variant_field_payload_type` (ritz1/src/monomorph.ritz) typed the bindings
of a tuple-variant pattern, `E.A(s)`, but returned nothing for a struct
variant, `E.A { s }`, which named_variants has already rewritten into the
same positional shape.  `s` was left untyped, so a method call on it,
`s.clone()`, was instantiated for every `clone` in scope: with a
`Vec<Item>` of a move-only `Item` in the module, `Vec<Item>.clone`'s
`slice` refused the move (`cannot move out of a reference`, gvec.ritz).
ritz0 typed the binding all along.

The program binds struct-variant fields by name, in and out of their
declared order, calls a `clone` method on each binding, and keeps a `Vec`
of a move-only struct in the module so the untyped fallback would fail the
compile; it returns 0 only when each clone carries the value matched.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PROGRAM = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }

struct Item
    v: Vec<i64>

struct Name
    n: i64

impl Name
    fn clone(self: @Name) -> Name
        Name { n: self.n }

enum E
    One
        s: Name
    Two
        a: Name
        b: Name

fn first(e: @E) -> Option<Name>
    match *e
        E.One { s } => Some(s.clone())
        E.Two { b, a } => Some(a.clone())

fn second(e: @E) -> Option<Name>
    match *e
        E.One { s } => None
        E.Two { a, b } => Some(b.clone())

fn number(o: Option<Name>) -> i64
    match o
        Some(name) => name.n
        None => 0

pub fn main() -> i32
    var items: Vec<Item> = vec_new<Item>()
    items.push(Item { v: vec_new<i64>() })
    let one: E = E.One { s: Name { n: 5 } }
    let two: E = E.Two { a: Name { n: 6 }, b: Name { n: 7 } }
    if number(first(@one)) != 5
        return 1
    if number(first(@two)) != 6
        return 2
    if number(second(@two)) != 7
        return 3
    if items.len() != 1
        return 4
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_struct_variant_binding_has_its_field_type(run_with, compiler):
    assert run_with(compiler, "struct_variant_bind", PROGRAM) == 0
