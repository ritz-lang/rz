"""Checker false positives and crashes found running the corpus (AGAST #1823).

`--check-names` and the type checker (`--check-types` until AGAST #3556,
now on every compile) had never run over real code. Each test here
is a valid program a checker rejected or crashed on, or an invalid one a fix
must not start accepting.
"""

import pytest
from parser import parse, ParseError
from name_resolver import resolve_names
from type_checker import TypeChecker
from ref_rules import no_method


def names(source: str) -> list:
    return [str(e) for e in resolve_names(parse(source))]


def types(source: str) -> list:
    return [str(e) for e in TypeChecker().check(parse(source))]


ENUM = """
enum Color
    Red
    Green(i32)

"""
POINT = """
struct Point
    x: i32
    y: i32

impl Point
    fn origin() -> Point
        Point { x: 0, y: 0 }

"""


class TestNameResolverCrashes:
    def test_struct_literal_field_values_are_walked(self):
        src = POINT + "fn main() -> i32\n    let p = Point { x: 1, y: missing }\n    0\n"
        assert any("missing" in e for e in names(src))

    def test_match_scrutinee_is_walked(self):
        src = "fn main() -> i32\n    match missing\n        _ => 0\n"
        assert any("missing" in e for e in names(src))

    def test_variant_pattern_binds_its_fields(self):
        src = ENUM + (
            "fn f(c: Color) -> i32\n    match c\n        Green(n) => n\n"
            "        Red => 0\n")
        assert names(src) == []

    def test_struct_pattern_binds_its_fields(self):
        # The parser has no struct-pattern syntax yet, so build the node.
        import ritz_ast as rast
        module = parse(POINT + "fn f(p: Point) -> i32\n    match p\n        _ => 0\n")
        match = next(i for i in module.items
                     if isinstance(i, rast.FnDef) and i.name == "f").body.expr
        arm = match.arms[0]
        span = arm.span
        arm.pattern = rast.StructPattern(
            span, "Point", [("x", rast.IdentPattern(span, "a", False))])
        arm.body = rast.Ident(span, "a")
        assert resolve_names(module) == []


class TestNameResolverFalsePositives:
    @pytest.mark.parametrize("ty", ["usize", "isize", "StrView"])
    def test_builtin_types(self, ty):
        assert names(f"fn f(x: {ty}) -> i32\n    0\n") == []

    def test_fn_type_param(self):
        assert names("fn id<T>(x: T) -> T\n    x\n") == []

    def test_struct_type_param(self):
        assert names("struct Box<T>\n    v: T\n") == []

    def test_impl_type_param(self):
        src = "struct Box<T>\n    v: T\n\nimpl<T> Box<T>\n    fn get(self: @Box<T>) -> T\n        self.v\n"
        assert names(src) == []

    @pytest.mark.parametrize("fn", [
        "aesenc", "aesdec", "aesimc", "aesenclast", "aesdeclast",
        "aeskeygenassist", "simd_add", "simd_xor", "simd_rotl",
        "xgetbv", "sha256rnds2", "sha256msg1", "sha256msg2"])
    def test_emitter_intrinsics(self, fn):
        assert names(f"fn f() -> i32\n    {fn}(1, 2)\n    0\n") == []

    def test_nil_is_a_keyword(self):
        assert names("fn f() -> *u8\n    nil\n") == []

    def test_type_name_as_method_receiver(self):
        src = POINT + "fn f() -> Point\n    Point.origin()\n"
        assert names(src) == []

    def test_variant_constructor_and_unit_variant(self):
        src = ENUM + "fn f() -> Color\n    let a = Red\n    Green(1)\n"
        assert names(src) == []

    def test_call_through_local_fn_pointer(self):
        assert names("fn f(g: fn(i32) -> i32) -> i32\n    g(1)\n") == []

    def test_let_tuple_binds_its_names(self):
        assert names("fn f() -> i64\n    let (a, b) = (1, 2)\n    a + b\n") == []

    def test_still_rejects_unknown_function_and_type(self):
        errs = names("fn f(x: Nope) -> i32\n    nope(1)\n")
        assert any("Nope" in e for e in errs)
        assert any("nope" in e for e in errs)


class TestTypeCheckerFalsePositives:
    def test_global_var(self):
        assert types("var g_n: i32 = 0\n\nfn f() -> i32\n    g_n + 1\n") == []

    @pytest.mark.parametrize("ty", ["usize", "isize"])
    def test_pointer_sized_ints_are_integers(self, ty):
        assert types(f"fn f(a: [4]i32, i: {ty}) -> i32\n    a[i + 1]\n") == []

    def test_intrinsic(self):
        assert types("fn f() -> i32\n    aesenc(1, 2)\n    0\n") == []

    def test_enum_name_as_field_base(self):
        assert types(ENUM + "fn f() -> Color\n    Color.Red\n") == []

    def test_struct_name_as_static_receiver(self):
        assert types(POINT + "fn f() -> i32\n    Point.origin().x\n") == []

    def test_interp_string(self):
        assert types('fn f(n: i32) -> i32\n    print("n={n}\\n")\n    0\n') == []

    def test_interp_string_walks_its_expressions(self):
        errs = types('fn f() -> i32\n    print("n={nope}\\n")\n    0\n')
        assert any("nope" in e for e in errs)

    def test_float_literal_takes_f32_from_context(self):
        src = ("struct Q\n    a: f32\n\n"
               "fn f(q: Q) -> bool\n    let x: f32 = 1.5\n    q.a != 9.5\n")
        assert types(src) == []

    def test_f64_variable_is_not_an_f32(self):
        src = "fn f(d: f64) -> i32\n    let x: f32 = d\n    0\n"
        assert any("f32" in e for e in types(src))

    def test_null_for_a_type_param(self):
        src = "fn g<T>(d: T) -> T\n    d\n\nfn h<T>() -> T\n    g<T>(null)\n"
        assert types(src) == []

    def test_impl_type_param_is_opaque(self):
        src = ("struct Box<T>\n    v: T\n\nimpl<T> Box<T>\n"
               "    fn twice(self: @Box<T>) -> T\n        self.v + self.v\n")
        assert types(src) == []

    def test_method_return_checks_against_its_own_signature(self):
        # `size` as a free fn returns *u8; the method must not inherit that.
        src = ("struct S\n    n: i32\n\nfn size() -> *u8\n    null\n\nimpl S\n"
               "    fn size(self: @S) -> i32\n        return self.n\n")
        assert types(src) == []

    def test_type_alias_resolves(self):
        src = "type Fd = i32\n\nfn f(a: Fd) -> i32\n    a + 1\n"
        assert types(src) == []

    def test_fn_name_as_value(self):
        src = ("fn inc(x: i32) -> i32\n    x + 1\n\n"
               "fn f() -> i32\n    let g: fn(i32) -> i32 = inc\n    g(1)\n")
        assert types(src) == []

    def test_let_tuple_and_unsafe_block(self):
        src = ("fn f() -> i64\n    let (a, b) = (1, 2)\n    unsafe\n"
               "        let c = a\n    a + b\n")
        assert types(src) == []

    def test_unknown_does_not_cascade(self):
        errs = types("fn f() -> i32\n    let v = missing\n    v.x + 1\n")
        assert len(errs) == 1 and "missing" in errs[0]


class TestStillRejected:
    """The acceptance cases: loosening must not lose these."""

    def test_ptr_where_strview_expected(self):
        src = "fn t(s: StrView) -> i32\n    0\n\nfn f(p: *u8) -> i32\n    t(p)\n"
        errs = types(src)
        assert any("expected StrView, got *u8" in e for e in errs)

    def test_error_carries_line_and_column(self):
        src = "fn t(s: StrView) -> i32\n    0\n\nfn f(p: *u8) -> i32\n    t(p)\n"
        assert any(":5:7:" in e for e in types(src))

    def test_int_mask_condition(self):
        # `x & 0x80 != 0` parses as `x & (0x80 != 0)`: an int, not a bool.
        errs = types("fn f(x: i32) -> i32\n    if x & 0x80 != 0\n        return 1\n    0\n")
        assert any("if condition must be bool" in e for e in errs)

    def test_undefined_variable(self):
        assert any("undefined variable: nope" in e
                   for e in types("fn f() -> i32\n    nope\n"))


class TestEmitterBuiltins:
    """Names the emitter supplies, with no declaration in any source file."""

    def test_pass_statement(self):
        src = "fn f() -> i32\n    pass\n    0\n"
        assert names(src) == [] and types(src) == []

    @pytest.mark.parametrize("ty", ["Option<i32>", "Result<i32, StrView>", "Span<u8>"])
    def test_builtin_generic_types(self, ty):
        assert names(f"fn f(x: {ty}) -> i32\n    0\n") == []

    def test_builtin_variants(self):
        src = ("fn a() -> Option<i32>\n    Some(1)\n\nfn b() -> Option<i32>\n    None\n\n"
               "fn c() -> Result<i32, i32>\n    Ok(1)\n\n"
               "fn d() -> Result<i32, i32>\n    Err(1)\n")
        assert names(src) == [] and types(src) == []

    def test_self_type(self):
        src = "struct S\n    n: i32\n\nimpl S\n    fn mk() -> Self\n        S { n: 0 }\n"
        assert names(src) == [] and types(src) == []

    def test_strview_fields(self):
        assert types("fn f(s: StrView) -> i64\n    s.len\n") == []

    def test_strview_has_no_other_fields(self):
        errs = types("fn f(s: StrView) -> i32\n    s.data\n    0\n")
        assert any("no field 'data'" in e for e in errs)

    @pytest.mark.parametrize("recv,method", [
        ("Result<i32, i32>", "unwrap"), ("Span<u8>", "len"),
        ("u32", "popcnt"), ("f32", "ceil")])
    def test_methods_the_emitter_provides(self, recv, method):
        assert types(f"fn f(x: {recv}) -> i32\n    x.{method}()\n    0\n") == []

    def test_method_missing_on_a_user_struct_is_still_an_error(self):
        errs = types("struct S\n    n: i32\n\nfn f(s: S) -> i32\n    s.nope()\n    0\n")
        # Method syntax reaches only impl methods.
        assert any(no_method("nope", "S") in e for e in errs)


class TestModuleQualifiers:
    """`import lib.css.token` makes `token.X` a name to the checkers.

    The emitter refuses it, located (LANGUAGE_SPEC §15.3, AGAST #2215:
    test_qualified_access_refused.py); the checkers leave it to that refusal
    rather than reporting `token` as undefined first.  A qualified *type*
    (`token.Tok`) no longer parses."""

    SRC = ("struct Tok\n    kind: i32\n\nconst K: i32 = 1\n\n"
           "fn f(t: Tok) -> i32\n"
           "    if t.kind == token.K\n        return 1\n    0\n")

    def test_names(self):
        assert resolve_names(parse(self.SRC), {"token"}) == []

    def test_types(self):
        assert TypeChecker({"token"}).check(parse(self.SRC)) == []

    def test_qualifier_on_a_pattern(self):
        src = ("enum E\n    A\n\nfn f(e: E) -> i32\n    match e\n"
               "        token.A => 1\n        _ => 0\n")
        assert resolve_names(parse(src), {"token"}) == []

    def test_unimported_qualifier_is_still_an_error(self):
        assert resolve_names(parse(self.SRC), set()) != []


class TestRoundThree:
    def test_single_capital_struct_is_not_a_type_param(self):
        src = "struct S\n    n: i32\n\nfn f(s: S) -> i32\n    let p: *u8 = s\n    0\n"
        assert any("cannot initialize" in e for e in types(src))

    def test_variant_constructor_through_enum_name(self):
        assert types(ENUM + "fn f() -> Color\n    Color.Green(1)\n") == []

    def test_sizeof_takes_a_type(self):
        src = "fn f() -> i64\n    sizeof(i32) + sizeof(u8)\n"
        assert names(src) == [] and types(src) == []

    def test_multi_segment_qualifier_is_refused_at_parse(self):
        # Was accepted by both checkers; §15.3 has no `module.item`.
        src = "struct K\n    n: i32\n\nfn f(k: fs.kblob.K) -> i32\n    k.n\n"
        with pytest.raises(ParseError, match=r"`fs\.kblob\.K`: there is no `module\.item` access"):
            parse(src)

    def test_async_fn_future_type_is_unnameable(self):
        # The generated future's type is unspellable (`get$Future`),
        # so a rename-era `get_Future` annotation is an ordinary unknown type.
        src = "async fn get() -> i32\n    1\n\nfn f(p: get_Future) -> i32\n    0\n"
        got = names(src)
        assert len(got) == 1 and "Unknown type: get_Future" in got[0], got

    def test_builtin_variant_pattern_binds(self):
        src = ("fn g(n: i32) -> i32\n    n\n\n"
               "fn f(r: Result<i32, i32>) -> i32\n    match r\n"
               "        Ok(v) => g(v)\n        Err(e) => g(e)\n")
        assert names(src) == [] and types(src) == []

    def test_held_async_future_is_held_untyped(self):
        # A bare async call yields its future, whose type no source
        # can spell, so an executor holds it untyped (`var p = get()`).  The
        # emitter refuses a mismatched annotation (`var p: i32 = get()`); the
        # checker leaves the opaque call alone, as it always has.
        src = ("async fn get() -> i32\n    1\n\n"
               "fn f() -> i32\n    var p = get()\n    0\n")
        assert names(src) == [] and types(src) == []


class TestMutationSurvivors:
    """Each of these was a mutant the tests above let through."""

    def test_impl_type_param_with_a_long_name(self):
        src = ("struct Box<Elem>\n    v: Elem\n\nimpl<Elem> Box<Elem>\n"
               "    fn twice(self: @Box<Elem>) -> Elem\n        self.v + self.v\n")
        assert types(src) == []

    def test_unsafe_body_is_checked(self):
        src = "fn f() -> i32\n    unsafe\n        nope\n    0\n"
        assert any("undefined variable: nope" in e for e in types(src))

    def test_module_qualified_const_keeps_its_type(self):
        src = "const K: i32 = 1\n\nfn f() -> i32\n    let p: *u8 = token.K\n    0\n"
        errs = [str(e) for e in TypeChecker({"token"}).check(parse(src))]
        assert any("cannot initialize *u8 with i32" in e for e in errs)


@pytest.mark.integration
class TestThroughCompileFile:
    """The flags end to end: the wiring in ritz0.py, not just the passes."""

    def run(self, tmp_path, source, *flags):
        import subprocess
        import sys
        from pathlib import Path
        (tmp_path / "token.ritz").write_text("pub const KIND: i32 = 1\n")
        main = tmp_path / "main.ritz"
        main.write_text(source)
        ritz0 = Path(__file__).parents[1] / "ritz0.py"
        return subprocess.run(
            [sys.executable, str(ritz0), str(main), "-o", str(tmp_path / "o.ll"),
             "--no-runtime", "--project-root", str(tmp_path), *flags],
            capture_output=True, text=True)

    def test_ill_typed_program_rejected_with_location(self, tmp_path):
        # One the emitter lowers: where it refuses too, its words are
        # printed, and the typing pass's after it never are.
        r = self.run(tmp_path, "fn f(p: *u8) -> i32\n    let n: i32 = p\n    n\n")
        assert r.returncode != 0
        assert "Type error: " in r.stderr, r.stderr
        assert "main.ritz:2:5: cannot initialize i32 with *u8" in r.stderr, r.stderr
        assert not (tmp_path / "o.ll").exists()

    def test_import_is_a_qualifier_for_both_checkers(self, tmp_path):
        # Neither checker calls `token` undefined; the emitter refuses the
        # module access, located (§15.3).
        r = self.run(tmp_path, "import token\n\nfn f() -> i32\n    token.KIND\n",
                     "--check-names")
        assert r.returncode != 0
        assert "main.ritz:4:5: `token.KIND`: there is no `module.item` access" in r.stderr, r.stderr
        assert "undefined" not in r.stderr, r.stderr


class TestUnitIsOneType:
    """`void` (a fn with no return type) and `()` are the same unit type
    (AGAST #3594): prism's `RenderCommand.Nop => ()` next to unit-call arms."""

    G = "fn g()\n    pass\n\n"

    @pytest.mark.parametrize("arms", [
        "        1 => g()\n        _ => ()\n",
        "        1 => ()\n        _ => g()\n",
    ], ids=["void-then-unit", "unit-then-void"])
    def test_match_arms_void_and_unit_agree(self, arms):
        src = self.G + "fn f(k: i32)\n    match k\n" + arms
        assert types(src) == []

    def test_unit_fn_tail_is_a_void_call(self):
        assert types(self.G + "fn f() -> ()\n    g()\n") == []
        # And gives no value, `()` written out included.
        for value in ("    return ()\n", "    match 1\n        1 => return ()\n        _ => return\n"):
            said = types("fn f() -> ()\n" + value)
            assert any("`return <value>` in a fn with no return type" in e for e in said), (value, said)

    def test_unit_still_differs_from_i32(self):
        src = "fn f(k: i32) -> i32\n    match k\n        1 => 3\n        _ => ()\n"
        assert any("different types" in e for e in types(src))
