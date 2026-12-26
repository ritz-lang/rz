"""A type name that names nothing is refused, at the name (AGAST #3932).

`struct P` / `name: Nope` and `let q: Nope = 0` compiled under ritz0, which
laid `Nope` out as an opaque `{ i8 }`; ritz1_bootstrap and ritz1 emitted
`%Nope` IR clang refused with no source location ("use of undefined type
named 'Nope'", or "'%.3' defined with type 'i64' but expected '%Nope'").
The rule: every compiler says "unknown type `Nope`" where the name is
written, the words #3264 uses for an `impl` on one (ritz0/type_names.py,
ritz1/src/type_name_check.ritz).

Known names still compile and run: a generic's own parameter (a fn's, a
struct's, an impl's), `Self`, a type declared after its use, an imported one,
an enum, an alias, `StrView`, `usize`, a SIMD vector; and a slot ritz1's
parser fills with a name left over from an earlier type (`f: fn(i64) -> i64`
after `-> @&T`) is not judged by that name.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
from test_ref_into_value import COMPILERS, _compile, _run
from test_table_rows import assert_refusals
from ritz0_inproc import run_ritz0

pytestmark = [pytest.mark.integration, pytest.mark.batched]

RITZ_ROOT = Path(__file__).resolve().parents[2]
MAIN = "\npub fn main() -> i32\n    3\n"

# `^` marks where the error lands: on the name.
REFUSED = {
    # The ticket's two programs.
    "field": "struct P\n    name: ^Nope\n",
    "let": "fn f() -> i32\n    let q: ^Nope = 0\n    0\n",
    # Every other place a name is written, on all three compilers.
    "field_ptr": "struct P\n    a: *^Nope\n",
    "field_array": "struct P\n    a: [2]^Nope\n",
    "var_ptr": "fn f() -> i32\n    var q: *^Nope = null\n    0\n",
    "let_in_if": "fn f(c: i32) -> i32\n    if c == 1\n        let q: *^Nope = null\n    0\n",
    "param": "fn f(x: ^Nope) -> i32\n    0\n",
    "param_ptr": "fn f(x: *^Nope) -> i32\n    0\n",
    "param_ref": "fn f(x: @^Nope) -> i32\n    0\n",
    "ret": "fn f() -> ^Nope\n    0\n",
    "ret_ptr": "fn f() -> *^Nope\n    null\n",
    "method_param": "struct S\n    a: i32\n\nimpl S\n    fn m(self: *S, x: *^Nope) -> i32\n        0\n",
    "global": "var g: *^Nope = null\n",
    "generic_fn": "fn f<T>(x: *T, y: *^Nope) -> i32\n    0\n",
    # A generic's parameter is in scope only in its own item.
    "param_out_of_scope": "struct B<T>\n    v: T\n\nfn f(x: *^T) -> i32\n    0\n",
    # A name written where ritz1's AST keeps no source spelling:
    # a generic argument (mangled `Option$Nope`), an enum payload (no enum
    # node), an unused alias's target and a cast's type.
    "generic_arg": "struct P\n    a: Option<^Nope>\n",
    "generic_arg_nested": "fn f(x: *Option<Option<*^Nope>>) -> i32\n    0\n",
    "generic_arg_let": "fn f() -> i32\n    var q: *Option<^Nope> = null\n    0\n",
    "enum_payload": "enum E\n    A(^Nope)\n    B\n",
    "enum_payload_n": "enum E\n    A(i32, *^Nope)\n    B\n",
    "alias_target": "type X = ^Nope\n",
    "alias_target_ptr": "type X = *^Nope\n",
    "cast": "fn f(p: *u8) -> i32\n    let q: *u8 = p as *^Nope as *u8\n    0\n",
    "cast_generic": "fn f(p: *u8) -> i32\n    let q: *u8 = p as *Option<^Nope> as *u8\n    0\n",
    # A generic's parameter is in scope in its own item only, there too.
    "generic_arg_out_of_scope": "struct B<T>\n    v: T\n\nfn f(x: *Option<^T>) -> i32\n    0\n",
    "cast_out_of_scope": "fn g<T>(x: *T) -> i32\n    0\n\nfn f(p: *u8) -> i32\n    let q: *u8 = p as *^T as *u8\n    0\n",
    # A struct literal's name.  ritz1 compiled an unannotated
    # `let` of one to an uninitialised alloca, and refused one in an argument
    # with no location ("struct not found for literal").  A struct variant's
    # name builds the variant: `struct_lit_variant` runs in
    # test_named_struct_variants.py.
    "struct_lit": "fn f() -> i32\n    let a = ^Nope { code: 2 }\n    0\n",
    "struct_lit_empty": "fn f() -> i32\n    let a = ^Nope {}\n    0\n",
    # A struct-style variant's field (no StructDef to walk) and
    # a generic call's type argument (a bare token, never a type_spec).
    "variant_field": "enum E\n    A\n        x: ^Nope\n    B\n",
    "variant_field_ptr": "enum E\n    A\n        a: i32\n        x: *^Nope\n    B\n",
    "generic_call": "fn g<T>(x: i64) -> i64\n    x\n\nfn f() -> i64\n    g<^Nope>(3)\n",
    "generic_call_ptr": "fn g<T>(x: *T) -> i32\n    0\n\nfn f(p: *u8) -> i32\n    g<*^Nope>(null)\n",
    "generic_call_ref": "fn g<T>(x: @T) -> i32\n    0\n\nfn f(p: @i32) -> i32\n    g<@^Nope>(p)\n",
    "generic_call_array": "fn g<T>(x: i64) -> i64\n    x\n\nfn f() -> i64\n    g<[2]^Nope>(3)\n",
    "generic_call_list":"fn g<T, U>(x: i64) -> i64\n    x\n\nfn f() -> i64\n    g<i32, *^Nope>(3)\n",
    # A generic type's own name.  ritz1's slot keeps only the
    # mangled `Zork$u8`, so nothing judged `Zork`; nor `Vec` with no import.
    "generic_base_param": "fn f(a: ^Zork<u8>) -> i64\n    0\n",
    "generic_base_let": "fn f() -> i32\n    var q: *^Zork<u8> = null\n    0\n",
    "generic_base_field": "struct P\n    a: ^Zork<i64>\n",
    "generic_base_ret": "fn f() -> *^Zork<u8>\n    null\n",
    "generic_base_in_arg": "struct P\n    a: Option<*^Zork<u8>>\n",
    "vec_without_import": "fn f(a: @^Vec<u8>) -> i64\n    0\n",
    # A type inside another: a fn type's parameters and return, a tuple's
    # element; and the signatures no body follows.
    "fn_type_param": "struct P\n    f: fn(*^Nope) -> i32\n",
    "fn_type_ret": "struct P\n    f: fn(i32) -> *^Nope\n",
    "tuple_element": "fn f(p: (i32, *^Nope)) -> i32\n    0\n",
    "trait_param": "trait U\n    fn go(self: @Self, s: *^Nope) -> i32\n",
    "trait_ret": "trait U\n    fn go(self: @Self) -> *^Nope\n",
    "extern_param": "extern fn f(s: *^Nope) -> i32\n",
    "const_type": "const K: *^Nope = null\n",
    # A return type however far its fn's name is: a signature over 4 KiB,
    # on one line and broken across lines inside its brackets.
    "ret_after_long_params": "fn f(" + ", ".join(f"param_{k:03d}: i64" for k in range(300)) + ") -> ^Nope\n    0\n",
    "ret_after_long_params_lines": "fn f(\n" + "".join(f"    param_{k:03d}: i64,\n" for k in range(300)) + ") -> *^Nope\n    null\n",
}

# One case per compiler, a table of sites (`assert_refusals` batches the
# sites and names each failure).
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_unknown_type_name_is_refused(tmp_path, compiler):
    rows = {site: (marked + MAIN, f"unknown type `{re.search(r'\^(\w+)', marked).group(1)}`")
            for site, marked in REFUSED.items()}
    assert_refusals(compiler, tmp_path, rows)


# A struct literal's name is a known type that is no struct.  ritz1 built
# `Bytes {}` of an array alias as an uninitialised alloca.
NOT_A_STRUCT = {
    "array_alias": "type Bytes = [4]u8\n\nfn f() -> i32\n    let a = ^Bytes {}\n    0\n",
    "array_alias_typed": "type Bytes = [4]u8\n\nfn f() -> i32\n    var a: Bytes = ^Bytes {}\n    0\n",
    "int_alias": "type Id = i32\n\nfn f() -> i32\n    let a = ^Id {}\n    0\n",
    "enum": "enum E\n    A\n    B\n\nfn f() -> i32\n    let e = ^E {}\n    0\n",
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_struct_literal_of_another_type_is_refused(tmp_path, compiler):
    rows = {site: (marked + MAIN, f"`{re.search(r'\^(\w+)', marked).group(1)}` is not a struct: a struct literal names a struct")
            for site, marked in NOT_A_STRUCT.items()}
    assert_refusals(compiler, tmp_path, rows)


# An alias of a struct names it in every position a literal is written
# (LANGUAGE_SPEC §3.8), not only a const's.  A large struct is built in its
# slot, and an alias of an instance builds that instance.
STRUCT_ALIAS = """\
struct P
    x: i32

struct Big
    a: [80]i32
    x: i32

struct Box<T>
    v: T

struct W
    p: P

type Q = P
type QQ = Q
type B = Big
type BoxI = Box<i32>

impl P
    fn get(self: @P) -> i32
        self.x

const C: Q = Q { x: 4 }

fn take(p: P) -> i32
    p.x

fn mk() -> Q
    Q { x: 1 }

fn mkb() -> B
    B { x: 7 }

pub fn main() -> i32
    let q = Q { x: 3 }
    var v = QQ { x: 2 }
    v.x += 1
    let t: P = Q { x: 5 }
    let w = W { p: Q { x: 8 } }
    let b = B { x: 9 }
    let bx = BoxI { v: 10 }
    let s = q.x + C.x + v.x + t.x + take(Q { x: 6 }) + mk().x + w.p.x + b.x + mkb().x
    s + bx.v + Q { x: 11 }.get() - 64
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_struct_literal_through_an_alias_in_a_fn_body(tmp_path, compiler):
    assert _run(compiler, tmp_path, "struct_alias", STRUCT_ALIAS) == 3


# The same rule across an import: the alias is judged by what it names.
LIB_ALIASES = """\
pub struct LP
    a: i32
    b: i32

pub type LPair = LP
pub type LPt = LPair
pub type LBytes = [4]u8
"""

IMPORTED = {
    "alias_of_an_alias_of_a_struct": (
        "import lib_aliases { LPt }\n\nconst R: LPt = LPt { a: 1, b: 6 }\n\n"
        "pub fn main() -> i32\n    R.b - 6\n", None),
    "alias_of_an_alias_of_a_struct_in_a_fn_body": (
        "import lib_aliases { LPt }\n\n"
        "pub fn main() -> i32\n    let r = LPt { a: 1, b: 6 }\n    r.b - 6\n", None),
    # The alias is the name the file uses: importing its struct is not enough.
    "alias_not_imported": (
        "import lib_aliases { LP }\n\n"
        "pub fn main() -> i32\n    let r = LPt { a: 1, b: 6 }\n    r.b - 6\n",
        ("main.ritz:4:13:", "`LPt` is undefined")),
    "alias_of_an_array": (
        "import lib_aliases { LBytes }\n\npub fn main() -> i32\n    let a = LBytes {}\n    0\n",
        ("main.ritz:4:13:", "`LBytes` is not a struct: a struct literal names a struct")),
}


def _compile_with_lib(compiler, work, main_src):
    """Compile main.ritz beside lib_aliases.ritz; (exit code, stderr)."""
    work.mkdir()
    (work / "lib_aliases.ritz").write_text(LIB_ALIASES)
    (work / "main.ritz").write_text(main_src)
    env = dict(os.environ, RITZ_PATH=f"{work}:{RITZ_ROOT}", RITZ_CACHE_DIR=str(work / "cas"))
    out = ["main.ritz", "-o", str(work / "main.ll")]
    if compiler == "ritz0":
        proc = run_ritz0(out, cwd=work, env=env, timeout=300)
    else:
        proc = subprocess.run([str(RITZ_ROOT / "ritz1" / "build" / compiler)] + out, cwd=work,
                              env=env, capture_output=True, text=True, timeout=120, check=False)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("case", IMPORTED)
def test_a_struct_literal_through_an_imported_alias(tmp_path, compiler, case):
    main_src, refusal = IMPORTED[case]
    code, out = _compile_with_lib(compiler, tmp_path / case, main_src)
    if refusal is None:
        assert code == 0, out
    else:
        assert code != 0 and all(part in out for part in refusal), out


# One message, naming the type, and no IR: the ticket's clang failure was the
# second, unlocated, error.
@pytest.mark.parametrize("compiler", COMPILERS)
def test_one_located_message(tmp_path, compiler):
    src = (
        "struct P\n    name: Nope\n\nfn f() -> i32\n    let q: Nope = 0\n    0\n" + MAIN
    )
    comp, _, _ = _compile(compiler, tmp_path, "once", src)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, out
    assert out.count("unknown type `Nope`") == 2, out
    assert ":2:11: " in out and ":5:12: " in out, out
    assert "undefined type" not in out and "expected '%Nope" not in out, out


KNOWN = (
    "import ritzlib.strview\nimport ritzlib.gvec\n\n"
    "enum E\n    A\n    B\n\n"
    "type Id = i32\n\n"
    "struct Box<T>\n    v: T\n\n"
    "struct Holder\n    later: *Later\n    e: E\n    id: Id\n    s: StrView\n"
    "    n: usize\n    v: v4i32\n\n"
    "struct Later\n    x: i32\n\n"
    "impl<T> Box<T>\n    fn get(self: *Box<T>) -> T\n        self.v\n\n"
    # ritz1's parser leaves `T` in its state: a fn-typed field and a `-> *u8`
    # after it must not inherit it (the gate's first false positive).
    "    fn at(self: @&Box<T>) -> @&T\n        @&self.v\n\n"
    "struct Cb\n    f: fn(i64) -> i64\n\n"
    "enum CbE\n    V\n        f: fn(i64) -> i64\n    W\n\n"
    "fn raw(p: *u8) -> *u8\n    p\n\n"
    "impl Later\n    fn me(self: *Self) -> *Self\n        self\n\n"
    "fn first<T>(x: *T) -> T\n    let y: T = *x\n    y\n\n"
    # The positions judged, each with its item's own `T`: a
    # generic argument, a generic enum's payload, an alias's target, a cast.
    "enum Opt<T>\n    Has(*T)\n    Two(i32, Option<T>)\n    Not\n\n"
    "type BoxI = Box<i32>\n\ntype PL = *Later\n\n"
    "struct Wrap<T>\n    o: Option<*T>\n\n"
    "impl<T> Wrap<T>\n    fn raw(self: *Wrap<T>) -> *u8\n"
    "        let q: *Option<*T> = null\n        self as *Wrap<T> as *u8\n\n"
    "fn second<T>(x: *T) -> *u8\n    x as *Option<T> as *u8\n\n"
    # A struct-style variant's fields, and a generic call's
    # type argument naming the caller's own `T`.
    "enum Shape<T>\n    Pt\n        x: *T\n        l: *Later\n    Nil\n\n"
    "fn third<T>(x: *T) -> T\n    first<T>(x)\n\n"
    # A comparison after a cast: `b` and `c` are values, not `Id<b, c>`.
    "fn two(x: bool, y: bool) -> i32\n    0\n\n"
    "fn cmp(a: i32, b: i32, c: i32, d: i32) -> i32\n    two(a as Id < b, c > d)\n\n"
    # Values the grammar first tries as types: a tuple's element, a slice's.
    "fn cmp_casts(a: i32, b: i32) -> bool\n    (a as i64) < (b as i64)\n\n"
    "const LEN: i64 = 4\n\n"
    "fn sized() -> i32\n    var b: [LEN]u8 = [0; LEN]\n    b[0] = 1\n    b[0] as i32\n\n"
    # A generic's own name, declared, built in or imported.
    "fn built(a: Span<u8>, o: Option<i32>, r: Result<i32, i32>, x: Opt<i32>) -> i64\n"
    "    a.len\n\n"
    "fn vec_len(v: @Vec<u8>) -> i64\n    v.len\n\n"
    "pub fn main() -> i32\n    var l: Later = Later { x: 3 }\n"
    "    let p: *Later = l.me()\n    var b: Box<i32> = Box<i32> { v: p.x }\n"
    "    first<i32>(@b.v)\n"
)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_known_names_still_compile(tmp_path, compiler):
    assert _run(compiler, tmp_path, "known", KNOWN) == 3
