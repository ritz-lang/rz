"""`match h.o` on a field `o: @Option<T>`, `@&Option<T>` or `@&Result<T, E>`.

The field's reference is matched as the enum it refers to, as a local of that
type is (LANGUAGE_SPEC §8.2), whichever way the scrutinee says it: `h.o`,
`*h.o` or `@*h.o`.  A param an async fn keeps across an await is such a field
too, of the fn's future.  So is every other expression that is a reference: a
call's or a method's result, and an element of an array, a Vec or a Span.
"""

import pytest

import test_ritz1_for_header as for_header
from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
import ritzlib.option { Option }
import ritzlib.result { Result }

struct P
    a: i64
    b: i64

enum E
    Two(P)
    Zero

fn tick() -> Option<i32>
    Some(1)

fn sum(p: @P) -> i64
    p.a * 10 + p.b

"""

PAIR = "P { a: 2, b: 5 }"

# The field's type -> (the enum, its two values, the two arms).  The first value is 25, the second 9.
FIELDS = {
    "ref_option": ("@Option<P>", f"Some({PAIR})", "None", "Some(p) => p.a * 10 + p.b", "None => 9"),
    "mut_ref_option": ("@&Option<P>", f"Some({PAIR})", "None", "Some(p) => p.a * 10 + p.b", "None => 9"),
    "mut_ref_scalar_option": ("@&Option<i64>", "Some(25)", "None", "Some(n) => n", "None => 9"),
    "mut_ref_result": ("@&Result<P, i64>", f"Ok({PAIR})", "Err(9)", "Ok(p) => p.a * 10 + p.b", "Err(e) => e"),
    "mut_ref_user_enum": ("@&E", f"E.Two({PAIR})", "E.Zero", "Two(p) => p.a * 10 + p.b", "Zero => 9"),
}

SCRUTINEES = {"field": "h.o", "deref": "*h.o", "borrow_of_deref": "@*h.o"}


def _borrow(ref: str) -> str:
    return "@&" if ref.startswith("@&") else "@"


def _main(ref: str, first: str, second: str, go: str) -> str:
    """Exits 0 when `go` is 25 for `first` and 9 for `second`."""
    held = ref.lstrip("@&")
    return ("pub fn main() -> i32\n"
            f"    var v: {held} = {first}\n    var w: {held} = {second}\n"
            f"    if {go.format('v')} != 25\n        return 1\n"
            f"    if {go.format('w')} != 9\n        return 2\n    0\n")


def _field(name: str, scrutinee: str) -> str:
    ref, first, second, one, two = FIELDS[name]
    arms = f"        {one}\n        {two}\n"
    return (PRELUDE + f"struct H\n    o: {ref}\n\nstruct Outer\n    h: H\n\n"
            f"fn lent(h: @H) -> i64\n    match {scrutinee}\n{arms}\n"
            f"fn local(o: {ref}) -> i64\n    let h: H = H {{ o: o }}\n"
            f"    let got = match {scrutinee}\n{arms}    got\n\n"
            f"fn nested(x: @Outer) -> i64\n    match {scrutinee.replace('h.o', 'x.h.o')}\n{arms}\n"
            f"fn go(o: {ref}) -> i64\n"
            "    let x: Outer = Outer { h: H { o: o } }\n"
            "    let a = lent(@x.h)\n    if a != local(o) or a != nested(@x)\n        return 100\n    a\n\n"
            + _main(ref, first, second, f"go({_borrow(ref)}{{}})"))


def _async(name: str, scrutinee: str) -> str:
    ref, first, second, one, two = FIELDS[name]
    pattern, value = one.split(" => ")
    return (PRELUDE + f"async fn go(o: {ref}) -> i64\n    match {scrutinee}\n"
            f"        {pattern} =>\n            let _ = await tick()\n            {value}\n        {two}\n\n"
            + _main(ref, first, second, f"(await go({_borrow(ref)}{{}}))"))


ROWS = {f"{name}-{form}": (_field(name, text), 0) for name in FIELDS for form, text in SCRUTINEES.items()}
ASYNC_ROWS = {f"{name}-{form}": (_async(name, text), 0)
              for name in FIELDS for form, text in {"param": "o", "borrow_of_deref": "@*o"}.items()}

ARMS = {
    "payload_read_after_the_arm_writes_through_the_field": (PRELUDE
        + "struct H\n    o: @&Option<P>\n\nfn take(h: @&H) -> i64\n    match h.o\n        Some(p) =>\n"
          "            *h.o = None\n            p.a * 10 + p.b\n        None => 9\n\n"
          "pub fn main() -> i32\n" f"    var v: Option<P> = Some({PAIR})\n    var h: H = H {{ o: @&v }}\n"
          "    if take(@&h) != 25\n        return 1\n    take(@&h) as i32\n", 9),
    "address_of_a_payload_is_in_the_enum": (PRELUDE
        + "struct H\n    o: @&Option<P>\n\nfn first(h: @H) -> Option<@P>\n    match h.o\n"
          "        Some(p) => Some(@p)\n        None => None\n\n"
          "pub fn main() -> i32\n" f"    var v: Option<P> = Some({PAIR})\n    let h: H = H {{ o: @&v }}\n"
          "    let start: u64 = @v as u64\n    match first(@h)\n        Some(p) =>\n"
          "            if p as u64 <= start or p as u64 >= start + sizeof(Option<P>) as u64\n"
          "                return 1\n            sum(p) as i32\n        None => 2\n", 25),
}


HOLDERS = """\
import ritzlib.gvec
import ritzlib.span

enum Mode
    On(i64)
    Off

impl Mode
    fn live(self: @Mode) -> bool
        match *self
            On(_) => true
            Off => false

struct H
    o: @Option<P>

struct Raw
    o: *Option<P>

impl H
    fn get(self: @H) -> @Option<P>
        self.o

fn same(o: @&Option<P>) -> @&Option<P>
    o

"""


def _held(scrutinee: str, setup: str = "") -> tuple:
    """Exits 25, the payload of `v` matched as `scrutinee`."""
    return (PRELUDE + HOLDERS + "pub fn main() -> i32\n"
            f"    var v: Option<P> = Some({PAIR})\n{setup}"
            f"    let got: i64 = match {scrutinee}\n        Some(p) => p.a * 10 + p.b\n        None => 9\n"
            "    got as i32\n", 25)


VEC = "    var xs = vec_new<@Option<P>>()\n    xs.push(@v)\n"
MODES = "    let on: Mode = Mode.On(3)\n    var ms = vec_new<@Mode>()\n    ms.push(@on)\n"

ELSEWHERE = {
    "method_result": _held("h.get()", "    let h: H = H { o: @v }\n"),
    "deref_of_method_result": _held("*h.get()", "    let h: H = H { o: @v }\n"),
    "call_result": _held("same(@&v)"),
    "deref_of_pointer_field": _held("*r.o", "    let r: Raw = Raw { o: @v as *Option<P> }\n"),
    "array_element": _held("xs[0]", "    let xs: [1]@Option<P> = [@v]\n"),
    "deref_of_array_element": _held("*xs[0]", "    let xs: [1]@Option<P> = [@v]\n"),
    "vec_element": _held("xs[0]", VEC),
    "deref_of_vec_element": _held("*xs[0]", VEC),
    "span_element": (PRELUDE + HOLDERS
                     + "fn head(xs: Span<@Option<P>>) -> i64\n    match xs[0]\n"
                     "        Some(p) => p.a * 10 + p.b\n        None => 9\n\npub fn main() -> i32\n"
                     f"    let v: Option<P> = Some({PAIR})\n    let xs: [1]@Option<P> = [@v]\n"
                     "    head(@xs) as i32\n", 25),
    "user_enum_in_a_vec": (PRELUDE + HOLDERS + "pub fn main() -> i32\n" + MODES
                           + "    match ms[0]\n        On(n) => n as i32\n        Off => 9\n", 3),
    # Not matched: the reference's own address, not the enum's tag.
    "address_of_an_enum_in_a_vec": (PRELUDE + HOLDERS + "pub fn main() -> i32\n" + MODES
                                    + "    if ms[0] as u64 == @on as u64 then 3 else 9\n", 3),
    "method_of_an_enum_in_a_vec": (PRELUDE + HOLDERS + "pub fn main() -> i32\n" + MODES
                                   + "    let live = ms[0].live()\n    if live and ms[0].live() then 3 else 9\n", 3),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_reference_field_is_matched_as_its_enum(tmp_path, compiler):
    assert_runs(compiler, tmp_path, ROWS)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_param_is_matched_as_its_enum(tmp_path, compiler):
    assert_runs(compiler, tmp_path, ASYNC_ROWS)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_payloads_of_a_reference_field(tmp_path, compiler):
    assert_runs(compiler, tmp_path, ARMS)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_any_other_reference_is_matched_as_its_enum(ritz1_bin, tmp_path, compiler):
    assert_runs(compiler, tmp_path, ELSEWHERE, build=for_header.batch_build(ritz1_bin),
                compile=for_header.batch_compile(ritz1_bin))
