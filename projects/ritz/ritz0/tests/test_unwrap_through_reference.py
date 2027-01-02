"""A method of an Option or Result on a value that refers to one (LANGUAGE_SPEC §13.2).

`g(@a).unwrap()` with `g -> @Option<String>` would leave the String with two
owners, as `r.unwrap()` of an `r: @Option<String>` does: both are refused,
however the receiver comes by its reference.  A copy payload is read through
it, and a temporary carrier, which nothing else owns, is still spent.
"""

import pytest

import test_ritz1_for_header as for_header
from test_index_through_reference import _string_objects
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
import ritzlib.option
import ritzlib.result
import ritzlib.string

struct P
    a: i64
    b: i64

struct H<T>
    o: Option<T>

impl<T> H<T>
    fn at(self: @H<T>) -> @Option<T>
        @self.o

    fn at_mut(self: @&H<T>) -> @&Option<T>
        @&self.o

fn lent<T>(x: @T) -> @T
    x

fn text(o: @Option<String>) -> @Option<String>
    o

fn text_mut(o: @&Option<String>) -> @&Option<String>
    o

fn text_ptr(o: *Option<String>) -> *Option<String>
    o

fn text_ok(r: @Result<String, i32>) -> @Result<String, i32>
    r

fn num(o: @Option<i32>) -> @Option<i32>
    o

fn num_ptr(o: *Option<i32>) -> *Option<i32>
    o

fn pair(o: @Option<P>) -> @Option<P>
    o

fn half(o: @Option<f64>) -> @Option<f64>
    o

fn num_ok(r: @Result<i32, i32>) -> @Result<i32, i32>
    r

fn make() -> Option<String>
    Some(string_from("hi"))

"""


def _main(setup: str, value: str) -> str:
    lines = "".join(f"    {line}\n" for line in setup.split("; "))
    return f"{PRELUDE}pub fn main() -> i32\n{lines}    {value}\n"


OWNED = "var a: Option<String> = make()"
POINTER = f"{OWNED}; let p: *Option<String> = @&a"

# name -> (setup, the receiver of `.unwrap()`)
RECEIVERS = {
    "call": (OWNED, "^text(@a)"),
    "call_mut": (OWNED, "^text_mut(@&a)"),
    "call_pointer": (POINTER, "^text_ptr(p)"),
    "call_result": ("let a: Result<String, i32> = Ok(string_from(\"hi\"))", "^text_ok(@a)"),
    "generic_call": (OWNED, "^lent(@a)"),
    "grouped_call": (OWNED, "(^text(@a))"),
    "method": ("let h = H<String> { o: make() }", "^h.at()"),
    "method_mut": ("var h = H<String> { o: make() }", "^h.at_mut()"),
    "borrow": (OWNED, "(^@a)"),
    "cast": (OWNED, "(^@a as *Option<String>)"),
    "pointer_step": (POINTER, "(^p + 0)"),
    "inferred_local": (f"{OWNED}; let r = text(@a)", "^r"),
    # Places behind a reference, whose own type is the carrier's.
    "deref_of_call": (OWNED, "(^*text(@a))"),
    "field_of_call": ("let h = H<String> { o: make() }", "^lent(@h).o"),
}

REFUSED = {name: (_main(setup, f"let s: String = {receiver}.unwrap()\n    s.len() as i32"),
                  "cannot move out of a reference")
           for name, (setup, receiver) in RECEIVERS.items()}
REFUSED["lent_param"] = (PRELUDE + "fn take(o:& Option<String>) -> i64\n"
                         "    let s: String = ^o.unwrap()\n    s.len()\n\n"
                         "pub fn main() -> i32\n    0\n", "cannot move out of a reference")

SOME = "let a: Option<i32> = Some(3)"
NONE = "let a: Option<i32> = None"

RUNS = {
    "call": (_main(SOME, "num(@a).unwrap()"), 3),
    "call_pointer": (_main("var a: Option<i32> = Some(3); let p: *Option<i32> = @&a", "num_ptr(p).unwrap()"), 3),
    "generic_call": (_main(SOME, "lent(@a).unwrap()"), 3),
    "method": (_main("let h = H<i32> { o: Some(3) }", "h.at().unwrap()"), 3),
    "struct_payload": (_main("let a: Option<P> = Some(P { a: 2, b: 5 }); let p: P = pair(@a).unwrap()",
                             "(p.a * 10 + p.b) as i32"), 25),
    "float_payload": (_main("let a: Option<f64> = Some(2.5)", "(half(@a).unwrap() * 2.0) as i32"), 5),
    "unwrap_or_some": (_main(SOME, "num(@a).unwrap_or(9)"), 3),
    "unwrap_or_none": (_main(NONE, "num(@a).unwrap_or(9)"), 9),
    "method_unwrap_or_none": (_main("let h = H<i32> { o: None }", "h.at().unwrap_or(9)"), 9),
    "is_none": (_main(NONE, "if num(@a).is_none() then 4 else 5"), 4),
    "is_err": (_main("let a: Result<i32, i32> = Err(4)", "if num_ok(@a).is_err() then 4 else 5"), 4),
    "predicate_of_a_move_only_payload": (_main("let h = H<String> { o: make() }",
                                               "if h.at().is_some() then 4 else 5"), 4),
    # What's taken is the reference in the payload, which copies.
    "reference_payload": (_main("let t: String = string_from(\"hi\"); let a: Option<@String> = Some(@t)",
                                "lent(@a).unwrap().len() as i32"), 2),
    "temporary": (_main("let s: String = make().unwrap()", "s.len() as i32"), 2),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_move_only_payload_stays_behind_its_reference(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_carrier_behind_a_reference_is_read(ritz1_bin, tmp_path, compiler):
    build = for_header.batch_build(ritz1_bin, lambda c: _string_objects(c, ritz1_bin))
    assert_runs(compiler, tmp_path, RUNS, build=build, compile=for_header.batch_compile(ritz1_bin))
