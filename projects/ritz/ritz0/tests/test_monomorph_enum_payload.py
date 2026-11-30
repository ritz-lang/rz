"""AGAST #5341: a generic payload field of a non-generic enum is an instance.

THE DEFECT

`Monomorphizer._visit_item` walked a non-generic struct's fields, a function's
signature and body, and a module `var`, but never an enum's variants.  So a
generic type named only as an enum payload was never instantiated:

    enum Box<T>
        Full(T)
        Empty

    enum Mixed
        Func(Box<i64>)      # Box<i64> is named here and nowhere else
        Num(i32)

The rewrite then found no `Box$i64` for `Box<i64>` and fell back to the bare
template name, dropping the type arguments (`NamedType("Box", [])`).  In the
emitter that field was an unknown type, and constructing a variant whose
payload was `Option<Struct>` resolved `Some` through whichever Option
instantiation registered last: z8's `Node.Function(.., Option<StrView>, ..)`
built `Some("f")` as `Option$SplitPair` (ritzlib.strview's `split_once`
returned one) and stored a StrView where a SplitPair belonged.

THE TESTS

  * registered: the monomorphised enum's field is the instance, `Box$i64`,
    and that instance's payload is `i64`.
  * generic_enum_payload: the same, for a generic enum whose payload names an
    instance only after its type parameter is substituted (`Holder<i64>`'s
    `H(Box<T>)` names `Box<i64>`).
  * option_struct_payload: the reported program, built and run by ritz0.  The
    `Some("f")` payload is an `Option<StrView>`; the method reading the next
    field (`run.count`) must see 3, not 0 from the 32-byte `Option<SplitPair>`
    layout it used to resolve to.
"""

import pytest

import ritz_ast as rast
from monomorph import monomorphize
from parser import parse
from test_ritz1_builtin_struct_shadow import _run_pkg

BOX = """\
enum Box<T>
    Full(T)
    Empty

enum Mixed
    Func(Box<i64>)
    Num(i32)

fn main() -> i32
    0
"""


def _enum(items, name):
    return next(item for item in items
                if isinstance(item, rast.EnumDef) and item.name == name)


def test_enum_payload_generic_instance_is_registered():
    result = monomorphize(parse(BOX))

    field = _enum(result.items, "Mixed").variants[0].fields[0]
    assert isinstance(field, rast.NamedType)
    assert field.name == "Box$i64", field.name
    assert field.args == []

    instance = _enum(result.items, "Box$i64")
    assert instance.variants[0].fields[0].name == "i64"


HOLDER = """\
enum Box<T>
    Full(T)
    Empty

enum Holder<T>
    H(Box<T>)
    N

fn take(h: Holder<i64>) -> i32
    0

fn main() -> i32
    0
"""


def test_generic_enum_payload_instance_is_registered():
    result = monomorphize(parse(HOLDER))

    field = _enum(result.items, "Holder$i64").variants[0].fields[0]
    assert isinstance(field, rast.NamedType)
    assert field.name == "Box$i64", field.name
    assert field.args == []

    instance = _enum(result.items, "Box$i64")
    assert instance.variants[0].fields[0].name == "i64"


OPTION_STRUCT_PAYLOAD = """\
import ritzlib.option { Option }
import ritzlib.strview { StrView }

enum Kind
    Decl
    Expr

struct Run
    start: i64
    count: i64

enum MixedFour
    Func(Kind, Option<StrView>, Run, i64)
    Num(f64)

impl MixedFour
    fn count_inside(self: @MixedFour) -> i64
        match self
            Func(kind, name, run, body) => run.count
            Num(_) => 0

pub fn main() -> i32
    let n: MixedFour = MixedFour.Func(Kind.Decl, Some("f"), Run { start: 7, count: 3 }, 42)
    n.count_inside() as i32
"""


@pytest.mark.integration
def test_option_struct_payload_compiles_and_reads_the_next_field(tmp_path):
    assert _run_pkg("ritz0", tmp_path, "option_struct_payload",
                    OPTION_STRUCT_PAYLOAD) == 3
