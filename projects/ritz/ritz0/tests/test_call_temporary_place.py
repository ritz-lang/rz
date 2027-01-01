"""AGAST #2518 / #3050: a call's by-value result is a temporary, not a place.

    fn mk() -> R
    mk().n[1] = 3               ritz0: ValueError traceback; ritz1: compiled, write lost
    let p: *i32 = @mk().n[1]    ritz0: the same; ritz1: compiled, a dangling pointer
    look(@mk())                 ritz0: "arg mismatch %R* != %R"; ritz1: "cannot take address"
    suma(@mka())                ritz0: 6; ritz1: "1 unlowerable expression(s)" (#3214)

Aaron's ruling (#2518, LARB review 4 "The three settled answers"):

- A store into a call's temporary is a located error on all three compilers:
  `=`, `+=`, into a field or an element, and a method whose `self` is
  `@&T` / `:& T` (R1 exception 4's auto-ref makes it the same store).
  A read, and a read-only method (`mk().get()`), stay.
- `@` / `@&` of a call's temporary, or of a field or element in it, is a
  located error, EXCEPT passed directly as a call's argument, `f(@mk())`:
  the temporary lives until that call returns and drops then (#3050). The
  drop counts are in test_ownership_free_count.py (`lent_temp_*`).
- A call returning `*R` yields a real place: `mkp().x = 1` and `@mkp().x`
  store and point into the struct it points at (test_store_through_call_pointer.py).
- The payload `?` unwraps from a call is a temporary too (AGAST #5997):
  ritz0 passed `@mkr()?` as the struct value where the callee wanted its
  address, an IR type mismatch, and ritz1 said "cannot take address".

Each run program returns 0, or the number of the first check that failed.
"""

import pytest

import ref_rules
from test_ritz1_array_pointer_index import COMPILERS, compile_with, run_with  # noqa: F401 (fixtures)

pytestmark = pytest.mark.batched

PRELUDE = """\
struct R
    x: i32
    n: [3]i32
    q: *i32
    rp: *R

var gr: R
var calls: i32 = 0

fn mk() -> R
    calls = calls + 1
    var r: R = R {}
    r.x = 1
    r.n[0] = 10
    r.n[1] = 20
    r.n[2] = 30
    r.q = @gr.n[0]
    r.rp = @gr
    return r

fn mkp() -> *R
    calls = calls + 1
    return @gr

impl R
    fn get(self: @R) -> i32
        return self.x
    fn bump(self: @&R)
        self.x = self.x + 1
    fn tick(self:& R)
        self.x = self.x + 1
    fn me(self: @R) -> R
        calls = calls + 1
        var r: R = R {}
        r.x = self.x + 1
        return r

struct Box
    p: *i32

fn look(r: @R) -> i32
    return r.x

fn poke(r: @&R) -> i32
    r.x = r.x + 5
    return r.x

fn at(p: @i32) -> i32
    return *p

fn raw(p: *i32) -> i32
    return *p

fn two(a: @R, b: i32) -> i32
    return a.n[2] + b

fn mka() -> [3]i32
    calls = calls + 1
    var a: [3]i32 = [1, 2, 3]
    return a

fn suma(a: @[3]i32) -> i32
    return a[0] + a[1] + a[2]

# 320 bytes: returned through sret (SRET_MIN_BYTES, #3181).
fn mkbig() -> [40]i64
    calls = calls + 1
    var a: [40]i64 = [0; 40]
    a[0] = 5
    a[39] = 7
    return a

fn ends(a: @[40]i64) -> i64
    return a[0] + a[39]

struct Sink
    k: i32

impl Sink
    fn see(self: @Sink, r: @R) -> i32
        return r.x + self.k
    fn seea(self: @Sink, a: @[3]i32) -> i32
        return a[2] + self.k

struct O
    r: R

fn mo() -> O
    calls = calls + 1
    var o: O = O {}
    o.r.x = 1
    return o

fn mra() -> [2]R
    calls = calls + 1
    var a: [2]R = [R {}; 2]
    a[1].x = 1
    a[1].n[2] = 30
    return a

enum K
    U
    V(i32)

enum Fail
    Never

fn mkr() -> Result<R, Fail>
    Ok(mk())

fn geti() -> i32
    calls = calls + 1
    return 7

fn ati(p: @i32) -> @i32
    return p

fn getr() -> Result<i32, Fail>
    Ok(geti())

impl K
    fn tag(self: @K) -> i32
        match *self
            U => 1
            V(n) => n

"""

# A Span returned by value: what it views is `gra`, not the temporary.
# Only the `span_` and `unwrap_` rows import ritzlib, so the rest don't pay for it.
SPAN_PRELUDE = "import ritzlib.span { Span, span_from_ptr }\n\n" + PRELUDE + """\
var gra: [2]R

fn mks() -> Span<R>
    calls = calls + 1
    gra[1].x = 1
    span_from_ptr<R>(@gra[0], 2)

"""

UNWRAP_PRELUDE = "import ritzlib.option { Option }\n\n" + PRELUDE + """\
fn mko() -> Option<R>
    Some(mk())

fn same(r: @R) -> @R
    r

fn geto() -> Option<i32>
    calls = calls + 1
    Some(7)

"""

# `Vec` owns its elements through a `*T`, so a result that may be one holds a pointer.
VEC_PRELUDE = ("import ritzlib.gvec { Vec, vec_new }\nimport ritzlib.option { Option }\n"
               "import ritzlib.result { Result }\n\n" + PRELUDE + """\
fn load(r: @R) -> Result<Vec<u8>, i32>
    if r.x == 0 then Err(1) else Ok(vec_new<u8>())

fn pick(o: @Option<i32>) -> @Option<i32>
    o

""")


# Results that own their elements through a Vec: an element is part of the
# temporary, and drops with it. What runs is in test/test_vec_element_of_temporary.ritz,
# whose harness links ritzlib.
OWNED_PRELUDE = ("import ritzlib.gvec { Vec, vec_new }\nimport ritzlib.string { String, string_from }\n\n" + PRELUDE + """\
struct W
    rs: Vec<R>
    names: Vec<String>
    shelves: Vec<Vec<R>>

fn mkl() -> Vec<R>
    calls = calls + 1
    var v: Vec<R> = vec_new<R>()
    v.push(R {})
    v.push(R {})
    v[1].x = 7
    v

fn mkw() -> W
    var names: Vec<String> = vec_new<String>()
    names.push(string_from("abc"))
    names.push(string_from("vwxyz"))
    var shelves: Vec<Vec<R>> = vec_new<Vec<R>>()
    shelves.push(mkl())
    W { rs: mkl(), names: names, shelves: shelves }

fn same_text(s: @String) -> @String
    s

""")


def _prelude(name: str) -> str:
    if name.startswith("vec_"):
        return VEC_PRELUDE
    if name.startswith("unwrap_"):
        return UNWRAP_PRELUDE
    return SPAN_PRELUDE if name.startswith("span_") else PRELUDE


def _prog(body: str, calls: int = 1, prelude: str = PRELUDE) -> str:
    lines = "".join("    " + line + "\n" for line in body.splitlines())
    return (prelude + "pub fn main() -> i32\n" + lines
            + f"    if calls != {calls}\n        return 9\n    return 0\n")


# Each refusal: (body with `^` where the error is, the message). Every row is
# a different place the refusal must be made: a field, an element, a
# compound store, each kind of mutating receiver, each `@`, and each place
# an `@` can go that outlives its statement.
REFUSED = {
    # Stores.
    "store_field": ("^mk().x = 1", ref_rules.STORE_INTO_TEMP),
    "store_elem": ("^mk().n[1] = 3", ref_rules.STORE_INTO_TEMP),
    "store_compound": ("^mk().x += 1", ref_rules.STORE_INTO_TEMP),
    "store_method_temp": ("var k: R = R {}\n^k.me().x = 4", ref_rules.STORE_INTO_TEMP),
    "mut_self_ref": ("^mk().bump()", ref_rules.MUT_SELF_ON_TEMP),
    "mut_self_borrow": ("^mk().tick()", ref_rules.MUT_SELF_ON_TEMP),
    # A field of the temporary is in it: the store is as lost.
    "mut_self_field_ref": ("^mo().r.bump()", ref_rules.MUT_SELF_ON_TEMP),
    "mut_self_field_borrow": ("^mo().r.tick()", ref_rules.MUT_SELF_ON_TEMP),
    # So is an element of an array temporary: it reads as a field
    # does, and a store into it is as lost.
    "store_array_elem_field": ("^mra()[1].x = 3", ref_rules.STORE_INTO_TEMP),
    "store_array_elem": ("var k: R = R {}\n^mra()[1] = k", ref_rules.STORE_INTO_TEMP),
    "mut_self_array_elem": ("^mra()[1].bump()", ref_rules.MUT_SELF_ON_TEMP),
    # `@` that outlives the statement.
    "addr_let": ("let p: @R = ^@mk()\nif p.x != 1\n    return 1", ref_rules.ADDR_OF_TEMP),
    "addr_mut_let": ("let p: @&R = ^@&mk()\np.x = 2", ref_rules.ADDR_OF_TEMP),
    "addr_elem_let": ("let p: *i32 = ^@mk().n[1]\nif *p != 20\n    return 1", ref_rules.ADDR_OF_TEMP),
    "addr_field_store": ("var b: Box = Box {}\nb.p = ^@mk().x", ref_rules.ADDR_OF_TEMP),
    # A struct literal's field is no call's argument: the Box outlives it.
    "addr_struct_lit": ("let b = Box { p: ^@mk().n[2] }", ref_rules.ADDR_OF_TEMP),
    # An element of a Span returned by value is refused as ritz1 refuses it.
    "span_mut_self_elem": ("^mks()[1].bump()", ref_rules.MUT_SELF_ON_TEMP),
    "span_addr_elem_let": ("let p: @&R = ^@&mks()[1]\np.x = 2", ref_rules.ADDR_OF_TEMP),
    # The payload `.unwrap()` gives is a temporary too.
    "unwrap_addr_let": ("let p: @R = ^@mko().unwrap()\nif p.x != 1\n    return 1", ref_rules.ADDR_OF_TEMP),
    "unwrap_store_field": ("^mko().unwrap().x = 1", ref_rules.STORE_INTO_TEMP),
    "unwrap_mut_self": ("^mko().unwrap().bump()", ref_rules.MUT_SELF_ON_TEMP),
    "unwrap_returned_ref": ("if same(^@mko().unwrap()).x != 1\n    return 1",
                            ref_rules.lent_temp_escapes("@mko().unwrap()")),
    "vec_returned_result": ("let v = load(^@mk())", ref_rules.lent_temp_escapes("@mk()")),
    # Option's own variant, which no slot here names an instance for.
    "vec_some_returned_ref": ("let n: i32 = 7\nlet o = pick(^@Some(n))",
                              ref_rules.lent_temp_escapes("@Some(n)")),
    # A variant is a value with no place, as a call's result is.
    "variant_let": ("let p: @K = ^@K.V(3)", ref_rules.ADDR_OF_TEMP),
    "variant_scrutinee": ("match ^@K.V(3)\n    V(n) => return 1\n    U => pass", ref_rules.ADDR_OF_TEMP),
    "bare_variant_let": ("let p: @K = ^@V(3)", ref_rules.ADDR_OF_TEMP),
    # So is a scalar result, whatever gives it.
    "scalar_addr_let": ("let p: @i32 = ^@geti()\nif *p != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    "scalar_mut_let": ("let p: @&i32 = ^@&geti()\n*p = 2", ref_rules.ADDR_OF_TEMP),
    "scalar_returned_ref": ("if *ati(^@geti()) != 7\n    return 1",
                            ref_rules.lent_temp_escapes("@geti()")),
    "scalar_builtin_let": ("let p = ^@sizeof(R)\nif *p != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    "unwrap_scalar_let": ("let p = ^@geto().unwrap()\nif *p != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    # A receiver bound by a `match`, which ritz1's Sema can't type.
    "unwrap_scalar_match_let": ("let o = match geto()\n    Some(n) => Some(n)\n    None => None\n"
                                "let p = ^@o.unwrap()\nif *p != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    "unwrap_scalar_wrong_width": ("let o: Option<u8> = Some(7)\nif at(^@o.unwrap()) != 7\n    return 1",
                                  ref_rules.REF_TO_OTHER_TYPE),
    # A fn value's result, which Sema types by the value's signature.
    "fn_value_scalar_let": ("let f: fn() -> i32 = geti\nlet p = ^@f()\nif *p != 7\n    return 1",
                            ref_rules.ADDR_OF_TEMP),
    "fn_value_struct_let": ("let f: fn() -> R = mk\nlet p = ^@f()\nif p.x != 1\n    return 1",
                            ref_rules.ADDR_OF_TEMP),
}


# An element of a Vec the temporary owns is freed with it. One test a compiler
# takes every row, for the suite's count is capped (tools/test_budget.toml).
OWNED_REFUSED = {
    "store_elem_field": ("^mkw().rs[1].x = 3", ref_rules.STORE_INTO_TEMP),
    "store_elem_array": ("^mkw().rs[1].n[2] = 3", ref_rules.STORE_INTO_TEMP),
    "store_nested_elem_field": ("^mkw().shelves[0][1].x = 3", ref_rules.STORE_INTO_TEMP),
    "store_nested_elem": ("^mkw().shelves[0][1] = mk()", ref_rules.STORE_INTO_TEMP),
    "mut_self_nested_elem": ("^mkw().shelves[0][1].bump()", ref_rules.MUT_SELF_ON_TEMP),
    "addr_nested_elem_let": ("let p: @R = ^@mkw().shelves[0][1]\nif p.x != 7\n    return 1",
                             ref_rules.ADDR_OF_TEMP),
    "store_result_elem_field": ("^mkl()[1].x = 3", ref_rules.STORE_INTO_TEMP),
    "store_result_elem_array": ("^mkl()[1].n[2] = 3", ref_rules.STORE_INTO_TEMP),
    "store_elem": ("^mkl()[1] = mk()", ref_rules.STORE_INTO_TEMP),
    "mut_self_elem": ("^mkw().rs[1].bump()", ref_rules.MUT_SELF_ON_TEMP),
    "mut_self_string": ("^mkw().names[0].push_str(\"de\")", ref_rules.MUT_SELF_ON_TEMP),
    "addr_elem_let": ("let p: @R = ^@mkw().rs[1]\nif p.x != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    "addr_string_let": ("let s: @String = ^@mkw().names[1]\nif s.len() != 5\n    return 1",
                        ref_rules.ADDR_OF_TEMP),
    "addr_result_elem_let": ("let p: @R = ^@mkl()[1]\nif p.x != 7\n    return 1", ref_rules.ADDR_OF_TEMP),
    "returned_ref": ("if same_text(^@mkw().names[1]).len() != 5\n    return 1",
                     ref_rules.lent_temp_escapes("@mkw().names[1]")),
}

# ritz0 indexes a String only by name, so this shape is ritz1's alone.
OWNED_REFUSED_RITZ1 = {
    "addr_string_byte": ("let p: @u8 = ^@mkw().names[1][0]\nif *p != 118\n    return 1", ref_rules.ADDR_OF_TEMP),
}


def _located(text: str, prelude: str = PRELUDE) -> tuple[str, str]:
    """`text` without its `^`, and where the `^` was in the program, `line:col`:
    line 1 of the body is the line after the prelude and `fn main`."""
    before = text[:text.index("^")]
    line = prelude.count("\n") + 2 + before.count("\n")
    col = len(before) - (before.rfind("\n") + 1) + 5   # the body's 4-space indent
    return text.replace("^", "", 1), f"{line}:{col}"


def _check_refused(compile_with, compiler: str, name: str, row: tuple[str, str], prelude: str) -> None:
    """`compiler` refuses the row with its message, at its `^`."""
    marked, message = row
    body, where = _located(marked, prelude)
    comp, ll, _ = compile_with(compiler, name, _prog(body, prelude=prelude))
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} took {name}:\n{out[-1500:]}"
    assert "Traceback" not in out, f"{name}:\n{out[-2000:]}"
    assert message in out, f"{name}:\n{out[-1500:]}"
    assert f"main.ritz:{where}:" in out, f"{name}: wanted {where}:\n{out[-1500:]}"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_store_or_lasting_at_into_a_calls_temporary_is_refused(compile_with, name, compiler):
    _check_refused(compile_with, compiler, name, REFUSED[name], _prelude(name))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_store_or_lasting_at_into_a_temporarys_vec_element_is_refused(compile_with, compiler):
    rows = OWNED_REFUSED if compiler == "ritz0" else OWNED_REFUSED | OWNED_REFUSED_RITZ1
    for name, row in rows.items():
        _check_refused(compile_with, compiler, name, row, OWNED_PRELUDE)


# What still compiles and runs: reads, a read-only method, and `@` of a
# temporary passed straight to a call, by each route a call takes
# its arguments.
RUNS = {
    # Reads stay.
    "read_field": "if mk().x != 1\n    return 1",
    "read_elem": "if mk().n[1] != 20\n    return 1",
    "read_method": "if mk().get() != 1\n    return 1",
    # A read-only method on a field of one lends it from a spill.
    "read_method_field": "if mo().r.get() != 1\n    return 1",
    # ...and so does one on an element of an array one.
    "read_method_array_elem": "if mra()[1].get() != 1\n    return 1",
    # ...and one on a variant, a value with no place (ritz0
    # looked for a variable named for the enum).
    "read_method_unit_variant": "if K.U.tag() != 1 or K.V(3).tag() != 3\n    return 1\n"
                                "if mk().x != 1\n    return 1",
    "read_array_elem_array": "if mra()[1].n[2] != 30\n    return 1",
    "read_array_elem_copy": "let q = mra()[1]\nif q.x != 1\n    return 1",
    "arg_array_elem": "if look(@mra()[1]) != 1\n    return 1",
    # `@` straight into a call's argument.
    "arg_whole": "if look(@mk()) != 1\n    return 1",
    "arg_mut": "if poke(@&mk()) != 6\n    return 1",
    "arg_field": "if at(@mk().x) != 1\n    return 1",
    "arg_elem": "if at(@mk().n[1]) != 20\n    return 1",
    "arg_raw_ptr": "if raw(@mk().n[2]) != 30\n    return 1",
    "arg_method_temp": "var k: R = R {}\nk.x = 4\nif look(@k.me()) != 5\n    return 1",
    "arg_of_method": "var s = Sink { k: 100 }\nif s.see(@mk()) != 101\n    return 1",
    "arg_with_others": "if two(@mk(), 3) != 33\n    return 1",
    "arg_bare_variant": "if K_tag(@V(3)) != 3 or mk().x != 1\n    return 1",
    "arg_scalar": "if at(@geti()) != 7\n    return 1",
    "arg_scalar_mut_raw": "if raw(@&geti()) != 7\n    return 1",
    "unwrap_arg_scalar": "if at(@geto().unwrap()) != 7\n    return 1",
    "arg_nested": "if two(@mk(), look(@mk())) != 31\n    return 1",
    "arg_in_let": "let v = look(@mk()) + at(@mk().n[0])\nif v != 11\n    return 1",
    # An array result is lent the same way.
    "arg_array": "if suma(@mka()) != 6\n    return 1",
    "arg_array_sret": "if ends(@mkbig()) != 12\n    return 1",
    "arg_array_of_method": "var s = Sink { k: 100 }\nif s.seea(@mka()) != 103\n    return 1",
    # A `*R` result is a place: stores and `@` land in `gr`.
    "pointer_store": "mkp().x = 7\nif gr.x != 7\n    return 1",
    "pointer_addr": "let p: *i32 = @mkp().n[1]\n*p = 8\nif gr.n[1] != 8\n    return 1",
    "pointer_mut_method": "mkp().bump()\nif gr.x != 1\n    return 1",
    # So is what a pointer field of a by-value result points at: a store or
    # `@` there lands in `gr`, not in the temporary.
    "pointer_field_store": "mk().rp.x = 7\nif gr.x != 7\n    return 1",
    "pointer_field_elem": "mk().q[1] = 9\nif gr.n[1] != 9\n    return 1",
    "pointer_field_addr": "let p: *i32 = @mk().rp.n[2]\n*p = 6\nif gr.n[2] != 6\n    return 1",
    # An element of a Span result is in what the Span views: a read-only
    # method on it, a read through it, and the element lent to a call.
    "span_read_method_elem": "if mks()[1].get() != 1\n    return 1",
    "span_arg_elem": "if look(@mks()[1]) != 1\n    return 1",
    "span_read_elem_array": "gra[1].n[2] = 30\nif mks()[1].n[2] != 30\n    return 1",
}
_CALLS = {"arg_method_temp": 1, "arg_nested": 2, "arg_in_let": 2}


def _try_prog(body: str, calls: int = 1) -> str:
    """`body` in a `-> Result<i32, Fail>` fn, so it can use `?`: its line 1
    is where _prog puts it. It returns `Ok(n)` for failed check n."""
    lines = "".join("    " + line + "\n" for line in body.splitlines())
    return (PRELUDE + "fn row() -> Result<i32, Fail>\n" + lines + "    Ok(0)\n\n"
            "pub fn main() -> i32\n    let n: i32 = match row()\n        Ok(v) => v\n"
            "        Err(_) => 8\n    if n != 0\n        return n\n"
            f"    if calls != {calls}\n        return 9\n    return 0\n")


# `@` of `mkr()?`, and stores into it, as of `mk()`.
TRY_REFUSED = {
    "try_addr_let": ("let p: @R = ^@mkr()?\nif p.x != 1\n    return Ok(1)", ref_rules.ADDR_OF_TEMP),
    "try_addr_elem_let": ("let p: *i32 = ^@mkr()?.n[1]\nif *p != 20\n    return Ok(1)",
                          ref_rules.ADDR_OF_TEMP),
    "try_scalar_let": ("let p = ^@getr()?\nif *p != 7\n    return Ok(1)", ref_rules.ADDR_OF_TEMP),
    "try_store_field": ("^mkr()?.x = 1", ref_rules.STORE_INTO_TEMP),
}

# `@` of a value that is no call's temporary has nothing to point at. ritz0
# handed the value itself to the callee as its address, an IR type mismatch.
# Every compiler refuses it in the same words, ritz1 on Sema.
NO_PLACE = {
    "no_place_arith": "if at(^@(calls + 1)) != 1\n    return 1",
    "no_place_if_value": "if look(^@(if calls == 0 then mk() else mk())) != 1\n    return 1",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(NO_PLACE))
def test_at_of_a_value_with_no_place_is_refused(compile_with, name, compiler):
    body, where = _located(NO_PLACE[name])
    comp, ll, _ = compile_with(compiler, name, _prog(body, 0))
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} took {name}:\n{out[-1500:]}"
    assert "Traceback" not in out, out[-2000:]
    assert ref_rules.ADDR_OF_VALUE in out, out[-1500:]
    assert f"main.ritz:{where}:" in out, f"wanted {where}:\n{out[-1500:]}"


TRY_RUNS = {
    "try_arg_whole": "if look(@mkr()?) != 1\n    return Ok(1)",
    "try_arg_scalar": "if at(@getr()?) != 7\n    return Ok(1)",
    "try_arg_mut": "if poke(@&mkr()?) != 6\n    return Ok(1)",
    "try_arg_field": "if at(@mkr()?.x) != 1\n    return Ok(1)",
    "try_arg_elem": "if at(@mkr()?.n[1]) != 20\n    return Ok(1)",
    "try_arg_of_method": "var s = Sink { k: 100 }\nif s.see(@mkr()?) != 101\n    return Ok(1)",
    # The ticket's shape: an `if` expression with a `?` in each arm.
    "try_arg_in_if_arms": "let v: i32 = if calls == 0 then look(@mkr()?) else two(@mkr()?, 3)\n"
                          "if v != 1\n    return Ok(1)",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(TRY_REFUSED))
def test_a_store_or_lasting_at_into_a_try_payload_is_refused(compile_with, name, compiler):
    marked, message = TRY_REFUSED[name]
    body, where = _located(marked)
    comp, ll, _ = compile_with(compiler, name, _try_prog(body))
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} took {name}:\n{out[-1500:]}"
    assert "Traceback" not in out, out[-2000:]
    assert message in out, out[-1500:]
    assert f"main.ritz:{where}:" in out, f"wanted {where}:\n{out[-1500:]}"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_read_or_an_argument_of_a_calls_temporary_runs(run_with, name, compiler):
    assert run_with(compiler, name, _prog(RUNS[name], _CALLS.get(name, 1), _prelude(name))) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(TRY_RUNS))
def test_a_try_payload_lent_to_a_call_runs(run_with, name, compiler):
    assert run_with(compiler, name, _try_prog(TRY_RUNS[name])) == 0
