"""tools/ritz1_text_ratchet.py: ritz1's old emitter text form, pinned down-only (AGAST #4696)."""

import functools
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import ritz1_text_ratchet as rt
import standard_report
from case_table import assert_rows

# One worker measures the tree (_this_tree) once for every test that reads it.
pytestmark = [pytest.mark.unit, pytest.mark.xdist_group("ritz1_text_ratchet")]

PORTED = ("emitter_expr_arith", "emitter_ir", "text_bridge")


@functools.cache
def _this_tree() -> dict[str, dict[str, int]]:
    """rt.measure of ritz1's sources, once per process: a dozen tests read it,
    and each measure is a few CPU-seconds.  Nothing here changes the tree or
    the returned rows."""
    return rt.measure(rt.DEFAULT_SRC)


def test_counts_the_five_forms():
    text = "\n".join(
        [
            'fn put(s: @&EmitterState, t: *u8) -> *u8',
            '    emit_str(s, c"  ret void\\n")',
            '    emit_str(s, IR_NL)   # emit_str( c"x" in a comment',
            '    let p: *u8 = c"two" ; let q: *u8 = c"c"',
            '    name: *u8',
        ]
    )
    assert rt.count_file(text) == {**dict.fromkeys(rt.COLUMNS, 0), "c_literals": 3, "emit_str": 2, "u8_params": 2, "u8_locals": 2, "u8_fields": 1}


# a view unwrapped into a raw `*u8` local is the C form inside a
# body, where u8_params does not look.
_U8_LOCALS = (
    "    var name: *u8 = name_sv.ptr",
    "    let p: *u8 = v.ptr",
    "        var buf: *u8 = malloc(64) as *u8",
    "pub var g_input: *u8 = null",
)


def test_a_u8_local_is_counted():
    def check(line):
        assert rt.count_file(line)["u8_locals"] == 1
        assert rt.count_file(line)["u8_fields"] == 0

    assert_rows(check, [(repr(t), (t,)) for t in _U8_LOCALS])


# a struct field that holds a `*u8`, or a fn that takes or
# returns one, is text, a flag array or an opaque handle in C's clothes.
_U8_FIELDS = (
    "    name: *u8",
    "    shown: *u8        # how the nearest importer wrote it",
    "    bool_kind: fn(*u8, *Expr) -> i32",
    "  error_msg: *u8",
)


def test_a_u8_field_is_counted():
    def check(line):
        assert rt.count_file(line)["u8_fields"] == 1
        assert rt.count_file(line)["u8_locals"] == 0

    assert_rows(check, [(repr(t), (t,)) for t in _U8_FIELDS])


_NOT_U8_FIELDS = (
    "    var em: S = S { s: s as *u8, n: 0 }",
    "    name: StrView",
    "    marks: Vec<bool>",
    "    s: @&EmitterState",
    "        Some(p) => use(p as *u8)",
)


def test_a_literal_cast_or_typed_field_is_not_a_u8_field():
    def check(line):
        assert rt.count_file(line)["u8_fields"] == 0

    assert_rows(check, [(repr(t), (t,)) for t in _NOT_U8_FIELDS])


def test_a_view_local_a_cast_and_a_signature_are_not_u8_locals():
    text = (
        "fn f(p: *u8) -> *u8\n"
        "    let name: StrView = v\n"
        "    let n: i64 = len(p as *u8)\n"
        "    var q: *i32 = null   # was *u8\n"
    )
    assert rt.count_file(text)["u8_locals"] == 0


def test_an_added_unwrap_breaks_the_ratchet(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    body = "fn f(v: StrView) -> i64\n    v.len\n"
    (src / "a.ritz").write_text(body)
    base = tmp_path / "base.json"
    assert rt.main(["--src", str(src), "--baseline", str(base), "--update"]) == 0
    (src / "a.ritz").write_text(body.replace("    v.len", "    var p: *u8 = v.ptr\n    v.len"))
    assert rt.main(["--src", str(src), "--baseline", str(base)]) == 1


def test_raw_allocation_is_counted():
    text = "    let p = malloc(8)\n    let q = realloc(p, 16)\n    free(q)\n    # malloc(9) in a comment\n    format_into(s, \"malloc(9)\")\n"
    row = rt.count_file(text)
    assert row["malloc"] == 1
    assert row["realloc"] == 1
    assert row["free"] == 1
    # calloc is the same bypass, zeroed.  An Allocator's own method (an
    # Arena's `a.malloc(n)`, `a.free(p)`) is the owning form and not counted.
    row = rt.count_file("    let p = calloc(1, 8)\n    let q = a.calloc(1, 8)\n    let r = a.malloc(8)\n    a.free(r)\n")
    assert (row["calloc"], row["malloc"], row["free"]) == (1, 0, 0)


def test_raw_write_and_memory_primitives_are_counted():
    text = (
        "    sys_write(2, v.ptr, v.len)\n"
        "    let _: i64 = sys_write(STDERR, t.ptr, t.len)\n"
        "    if memcmp(a.ptr, b.ptr, a.len) == 0\n"
        "    memcpy(d, s, n)\n"
        "    memmove(d, s, n)\n"
        "    # memcpy(d, s, n) in a comment\n"
        '    eprints("sys_write(2, x, 1)")\n'
    )
    row = rt.count_file(text)
    assert (row["sys_write"], row["memcmp"], row["memcpy"], row["memmove"]) == (2, 1, 1, 1)
    # A method of the same name is a type's own, not the C primitive.
    row = rt.count_file("    f.sys_write(x)\n    a.memcpy(b)\n    ritz_sys_write(1)\n")
    assert (row["sys_write"], row["memcpy"]) == (0, 0)


def test_ritz1_has_no_raw_write_or_memory_primitive():
    def check(col):
        assert {name: row[col] for name, row in _this_tree().items() if row[col]} == {}
        assert {name: row[col] for name, row in rt.load(rt.DEFAULT_BASELINE).items() if row.get(col)} == {}

    assert_rows(check, [(c, (c,)) for c in ("sys_write", "memcmp", "memcpy", "memmove")])


def test_a_string_holding_the_words_is_not_a_call():
    row = rt.count_file('    format_into(s, "emit_str(x) is the old form")\n')
    assert row["emit_str"] == 0


def test_a_ported_form_counts_nothing():
    text = 'fn add(s: @&EmitterState, r: i32) -> i32\n    format_into(s, "  %.{r} = add i64 0, 0\\n")\n    r\n'
    assert rt.count_file(text) == dict.fromkeys(rt.COLUMNS, 0)


def test_a_count_above_its_pin_is_a_breach_and_below_is_not():
    row = {**dict.fromkeys(rt.COLUMNS, 0), "c_literals": 3, "emit_str": 2, "u8_params": 1, "u8_locals": 1}
    assert rt.breaches({"f": row}, {"f": row}) == []
    assert rt.breaches({"f": row}, {"f": {**row, "c_literals": 4, "u8_params": 9}}) == []
    assert rt.breaches({"f": row}, {"f": {**row, "c_literals": 2}}) == ["f.c_literals: 3 > pin 2"]


def test_a_file_with_no_pin_is_pinned_at_zero():
    row = {**dict.fromkeys(rt.COLUMNS, 0), "c_literals": 1}
    assert rt.breaches({"new": row}, {}) == ["new.c_literals: 1 > pin 0"]


def test_update_writes_this_trees_counts_and_refuses_to_raise(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.ritz").write_text('fn f()\n    emit_str(s, c"x")\n')
    (src / "ported.ritz").write_text("fn g() -> i64\n    0\n")
    (src / "parser_gen.ritz").write_text('emit_str(s, c"generated")\n')
    base = tmp_path / "base.json"
    assert rt.main(["--src", str(src), "--baseline", str(base), "--update"]) == 0
    files = json.loads(base.read_text())["files"]
    assert files == {"a": {**dict.fromkeys(rt.COLUMNS, 0), "c_literals": 1, "emit_str": 1}}
    (src / "a.ritz").write_text('fn f()\n    emit_str(s, c"x")\n    emit_str(s, c"y")\n')
    assert rt.main(["--src", str(src), "--baseline", str(base)]) == 1
    assert rt.main(["--src", str(src), "--baseline", str(base), "--update"]) == 1
    assert json.loads(base.read_text())["files"] == files


def test_update_seeds_a_column_the_baseline_does_not_have_yet(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.ritz").write_text("fn f(v: StrView) -> i64\n    var p: *u8 = v.ptr\n    0\n")
    base = tmp_path / "base.json"
    old = {"a": {"c_literals": 0, "emit_str": 0, "u8_params": 1}}
    base.write_text(json.dumps({"files": old}))
    # Without --update the unseeded column is pinned at 0, like any other.
    assert rt.main(["--src", str(src), "--baseline", str(base)]) == 1
    assert rt.main(["--src", str(src), "--baseline", str(base), "--update"]) == 0
    assert json.loads(base.read_text())["files"]["a"]["u8_locals"] == 1
    # Once seeded it is down-only.
    (src / "a.ritz").write_text("fn f(v: StrView) -> i64\n    var p: *u8 = v.ptr\n    var q: *u8 = p\n    0\n")
    assert rt.main(["--src", str(src), "--baseline", str(base), "--update"]) == 1


def test_this_tree_is_within_its_baseline():
    assert rt.breaches(_this_tree(), rt.load(rt.DEFAULT_BASELINE)) == []


# No ritz1 fn signature and no
# struct field names `*u8`, and the baseline pins both at 0, so neither can
# come back.  (u8_locals, the allocator buffers and FFI, belongs to the raw-array
# ticket's.)
def test_the_text_columns_are_at_their_floor():
    measured, baseline = _this_tree(), rt.load(rt.DEFAULT_BASELINE)

    def check(col):
        assert {name: row[col] for name, row in measured.items() if row[col]} == {}
        assert {name: row[col] for name, row in baseline.items() if row.get(col)} == {}

    assert_rows(check, [(c, (c,)) for c in ("c_literals", "emit_str", "u8_params", "u8_fields")])


def test_a_ported_file_is_pinned_at_zero_in_every_text_column():
    text = [c for c in rt.COLUMNS if c != "out_params"]

    def check(name):
        assert {c: n for c, n in rt.load(rt.DEFAULT_BASELINE).get(name, {}).items() if c in text and n} == {}
        assert {c: n for c, n in _this_tree()[name].items() if c in text and n} == {}

    assert_rows(check, [(name, (name,)) for name in PORTED])


# outside the emitter, literal text is a plain "..." StrView. A
# C literal wrapped in a hand-counted view, or compared with memcmp /
# bytes_eq_cstr, is the C form the port removed: its length is counted by hand.
_C_VIEW = re.compile(r'ptr: \(c"')
_C_COMPARE = re.compile(r'\b(?:memcmp|bytes_eq_cstr)\([^)]*c"')


def c_text_forms(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if _C_VIEW.search(line) or _C_COMPARE.search(line)]


_C_TEXT_FORMS = (
    '    f(StrView { ptr: (c"self"), len: (4) as i64 })',
    '    if len > 4 and memcmp(name, c"ptr_", 4) == 0',
    '    if bytes_eq_cstr(name, c"Ok") == 1',
)


def test_a_c_literal_view_or_compare_is_found():
    def check(line):
        assert c_text_forms(line) == [line.strip()]

    assert_rows(check, [(repr(t), (t,)) for t in _C_TEXT_FORMS])


def test_a_plain_literal_and_a_pointer_compare_are_not():
    text = '    f("self")\n    if name.starts_with("ptr_")\n    memcmp(a, b, n)\n'
    assert c_text_forms(text) == []


def test_the_generated_lexer_is_counted_at_zero():
    row = _this_tree()["lexer_scan_gen"]
    assert row == dict.fromkeys(rt.COLUMNS, 0)


def test_no_c_literal_text_outside_the_emitter():
    found = [
        f"{p.name}: {line}"
        for p in sorted(rt.DEFAULT_SRC.glob("*.ritz"))
        if not p.name.startswith("emitter") and p.stem not in rt.GENERATED_MODULES
        for line in c_text_forms(p.read_text())
    ]
    assert found == []


# a source or import path is a StrView from argv on; ritzlib's
# fd_open and fs terminate it for the kernel, so no ritz1 module holds one as
# NUL-terminated `*u8`.
_PATH_NAME = r"(?:[a-z_]*_)?(?:file|path)"
_PATH_PARAM = re.compile(rf"\b{_PATH_NAME}\s*:\s*\*u8\b")
_PATH_SLOT = re.compile(rf"^\s*(?:(?:pub\s+)?var\s+g_[a-z_]*(?:file|path|input)|{_PATH_NAME})\s*:\s*\*u8\b")
_PATH_RETURN = re.compile(r"^\s*(?:pub\s+)?fn\s+\w*(?:file|path)\s*\(.*\)\s*->\s*\*u8\b")


def c_path_forms(text: str) -> list[str]:
    out = []
    for raw in text.splitlines():
        line = rt._code(raw)
        if rt._FN_LINE.match(line) and (_PATH_PARAM.search(line) or _PATH_RETURN.match(line)):
            out.append(raw.strip())
        elif _PATH_SLOT.match(line):
            out.append(raw.strip())
    return out


C_PATH_LINES = [
    "fn read_file(path: *u8) -> Vec<u8>",
    "pub fn diag_error(file: *u8, span: SrcSpan, msg: StrView)",
    "fn tt_key(main_path: *u8) -> String",
    "pub fn diag_source_file() -> *u8",
    "    def_file: *u8",
    "    file: *u8          # null: the main file",
    "var g_si_file: *u8 = null",
    "var g_gi_input: *u8 = null",
]


def test_a_c_path_param_field_or_global_is_found():
    def check(line):
        assert c_path_forms(line) == [line.strip()]

    assert_rows(check, [(line.strip(), (line,)) for line in C_PATH_LINES])


def test_a_view_path_and_a_non_path_pointer_are_not():
    text = (
        "fn read_file(path: StrView) -> Vec<u8>\n"
        "fn read_file_to_buf(path: StrView, out_len: *i64) -> *u8\n"
        "    def_file: StrView\n"
        "fn emit(name: *u8, profile: i32)\n"
        "    name: *u8\n"
        "var g_count: i32 = 0\n"
    )
    assert c_path_forms(text) == []


def test_no_c_path_in_ritz1():
    found = [
        f"{p.name}: {line}"
        for p in sorted(rt.DEFAULT_SRC.glob("*.ritz"))
        if not p.name.startswith("emitter") and p.stem not in rt.GENERATED_MODULES
        for line in c_path_forms(p.read_text())
    ]
    assert found == []


# ritz1's fixed type / attribute spelling tables hand out their
# spellings as StrViews, and the IR helpers that print one take a StrView, so
# no caller measures a C string back into a view (text_bridge.llvm_text).
SPELLING_TABLES = {
    "types": ("ty_mem_llvm", "ty_value_llvm", "tr_mem_llvm", "tr_value_llvm"),
    "ast_expr_syntax": ("primitive_name_sv", "word_type"),
    "ast_helpers": ("enum_tag_llvm", "fn_inline_attr", "fn_callconv_kw"),
    "emitter_ir": ("ir_inttoptr_to", "ir_load", "ir_store", "ir_phi_start"),
}


def _signature(text: str, fn: str) -> str | None:
    pat = re.compile(rf"^\s*(?:pub\s+)?fn\s+{fn}\s*\(")
    return next((line for line in text.splitlines() if pat.match(line)), None)


def test_a_spelling_table_takes_and_returns_a_view():
    def check(module, fn):
        sig = _signature((rt.DEFAULT_SRC / f"{module}.ritz").read_text(), fn)
        assert sig is not None, f"{module}.{fn} is gone"
        assert "*u8" not in sig

    assert_rows(check, [(f"{m}-{f}", (m, f)) for m, fns in SPELLING_TABLES.items() for f in fns])


def test_no_c_string_is_measured_back_into_a_spelling():
    gone = ("llvm_text", "primitive_name_from_type", "primitive_spelling")
    found = [
        f"{p.name}: {name}"
        for p in sorted(rt.DEFAULT_SRC.glob("*.ritz"))
        for name in gone
        if re.search(rf"\b{name}\(", "\n".join(rt._code(line) for line in p.read_text().splitlines()))
    ]
    assert found == []


# S-BOOL-2/3: a predicate returns bool and a flag is a bool.  A fn `-> i32`
# whose every value is the literal 0 or 1 is a predicate in C's clothes; a
# flag-named i32 (`is_*`, `has_*`, `in_*`, `first`, `seen`, `ok`, `done`,
# `found`, `mute`) is a flag.
_I32_FLAGS = (
        "fn f(p: @&Parser) -> i32\n    if p.error\n        return 0\n    g(p)\n    1\n",
        "pub fn f(n: i64) -> i32\n    if n > 0\n        return 1\n    return 0\n",
        "fn f(n: i64,\n      m: i64) -> i32\n    if n > m then 1 else 0\n",
        "fn f(k: Kind) -> i32\n    match k\n        Kind.A => 1\n        _ => 0\n",
        "fn f(a: i64, b: i64) -> i32\n    (a == b and b > 0) as i32\n",
        "fn f(n: StrView) -> i32\n    if n.len == 0\n        return 0\n    n.starts_with(\"x\") as i32\n",
        "fn f(a: i32, is_err: i32)\n    pass\n",
        "    has_drop: i32        # 1 when it has an `impl Drop`\n",
        "    var found: i32 = 0\n",
        "    let in_tail: i32 = (a == 1) as i32\n",
        "    let is_err: i32 = if ok then 0 else 1\n",
)

_NOT_I32_FLAGS = (
    "fn f(e: *Expr) -> i32\n    match place_of(e)\n        Some(reg) => return reg\n        None => pass\n    return 0\n",
        "fn f(n: i64) -> i32\n    var c: i32 = 0\n    c += 1\n    c\n",
        "fn f(n: i64) -> i32\n    if n > 0\n        return 1\n    return -1\n",
        "fn f(n: i64) -> i32\n    if n > 0\n        return 0\n    g(n)\n",
        "fn f(b: u64, k: u64) -> i32\n    ((b >> k) & 1) as i32\n",
        "fn f(v: Vec<i64>) -> i32\n    (v.len() - 1) as i32\n",
        "fn f(s: @&EmitterState) -> i32\n    let ok: i32 = s.next_label()\n    ok\n",
        "fn f(b: Bind) -> i32\n    match b\n        Bind.At(base) => base\n        Bind.Copy => 0\n",
        "fn f(n: i64) -> bool\n    n > 0\n",
        "[[test]]\nfn test_f() -> i32\n    assert true\n    0\n",
        "pub fn main(args: Span<StrView>) -> i32\n    0\n",
        "    var n: i32 = 0\n",
        "    var found: i32 = -1\n",
        "    let first: i32 = i + 2\n",
        "    var is_local: bool = false\n",
        "    in_idx_count: i64\n",
)


# One test per table, not one case per row (tools_budget.toml caps the count).
def test_an_i32_flag_is_counted():
    def check(text):
        assert rt.count_file(text)["i32_flags"] == 1

    assert_rows(check, [(repr(t), (t,)) for t in _I32_FLAGS])


def test_a_counter_a_register_or_a_bool_is_not_an_i32_flag():
    def check(text):
        assert rt.count_file(text)["i32_flags"] == 0

    assert_rows(check, [(repr(t), (t,)) for t in _NOT_I32_FLAGS])


def test_ritz1_has_no_i32_flag():
    assert {name: row["i32_flags"] for name, row in _this_tree().items() if row["i32_flags"]} == {}


# S-RESULT-3: a result comes back as the return value, not through a
# parameter.  standard_report's out-param rule, applied to every ritz1 fn: a
# private helper is as much ritz1's code as a `pub` one.
_OUT_PARAMS = (
        "pub fn f(s: @&EmitterState, align: *i64) -> i64\n    *align = 8\n    8\n",
        "fn f(e: *Expr, out: *StrView)\n    *out = e.ident\n",
        "fn f(arm: **MatchArm) -> *MatchArm\n    let a: *MatchArm = *arm\n    *arm = a.next\n    a\n",
        "fn f(is_local: *bool) -> i32\n    *is_local = true\n    0\n",
)

_NOT_OUT_PARAMS = (
        "pub fn f(s: @&EmitterState, align: i64) -> TypeLayout\n    TypeLayout { size: 8, align: align }\n",
        "fn f(p: *Point) -> i64\n    p.x\n",
        "fn f(buf: *u8)\n    *buf = 0\n",
        "fn f(s: @&EmitterState)\n    s.count = 0\n",
        "[[test]]\nfn test_f(n: *i32) -> i32\n    *n = 1\n    0\n",
)


def test_an_out_param_is_counted_and_a_result_a_read_or_a_byte_buffer_is_not():
    def check(text, n):
        assert rt.count_file(text)["out_params"] == n

    assert_rows(check, [(repr(t), (t, 1)) for t in _OUT_PARAMS]
                + [(repr(t), (t, 0)) for t in _NOT_OUT_PARAMS])


# What is left is private helpers not yet ported, pinned per file so the count
# can only go down.
def test_the_ported_helpers_have_no_out_param():
    ported = {
        "advance", "sbk_receiver", "mangled_type_layout", "tagged_enum_layout",
        "user_enum_layout", "nd_chain_base", "elem_layout", "field_array_layout",
        "elem_recorded_pointee", "fn_ptr_return_pointee", "nd_index_shape",
        "own_assign_begin", "own_field_store_begin", "ref_local_in",
    }
    left = {fn for p in rt.DEFAULT_SRC.glob("*.ritz") for fn in rt.out_param_fns(p.read_text())}
    assert sorted(ported & left) == []
    assert rt.load(rt.DEFAULT_BASELINE).get("emitter_ir", {}).get("out_params", 0) == 0


# A module-level `var` is state no signature shows.  The two left are what an
# allocator and a hook that takes no argument need.
_OWNED_BY_THE_PROCESS = {"compile_arena": 1, "out_of_memory": 1}


def test_a_module_level_var_is_counted_and_a_local_or_const_is_not():
    text = "var g_n: i32 = 0\npub var RV_SEEN: *u8 = null\nconst N: i32 = 1\nfn f()\n    var n: i32 = 0\n# var g_old: i32\n"
    assert rt.count_file(text)["globals"] == 2


def test_ritz1s_state_is_owned_by_the_compile():
    assert {name: row["globals"] for name, row in _this_tree().items() if row["globals"]} == _OWNED_BY_THE_PROCESS


# S-RESULT-1: a lookup answers with an Option.  Collapsing it to a negative
# number and testing the sign on the next line loses the `match` that made the
# absent case impossible to forget.
_UNWRAP_SENTINELS = (
    "    let idx: i32 = find_local_idx(s, name).unwrap_or(-1)",
    "    if find_dollar_sign(name).unwrap_or( -1 ) <= 0",
    "    at = rl_root(sm, place).unwrap_or(0 - 1)",
    "    let v: i64 = find_builtin_const(name).unwrap_or(-9999)",
)

_NOT_UNWRAP_SENTINELS = (
    "    let n: i64 = map.get(key).unwrap_or(0)",
    "    let at: i32 = found.unwrap_or(count - 1)",
    "    let sel: i32 = selector(arm).unwrap_or(fallback(arm))",
    '    eprints("x.unwrap_or(-1)")   # x.unwrap_or(-1)',
)


def test_an_option_unwrapped_to_a_negative_is_counted_and_a_real_default_is_not():
    def check(text, n):
        assert rt.count_file(text)["unwrap_sentinel"] == n

    assert_rows(check, [(repr(t), (t, 1)) for t in _UNWRAP_SENTINELS]
                + [(repr(t), (t, 0)) for t in _NOT_UNWRAP_SENTINELS])


def test_ritz1_unwraps_no_option_to_a_sentinel():
    assert {name: row["unwrap_sentinel"] for name, row in _this_tree().items() if row["unwrap_sentinel"]} == {}
    assert {name: row for name, row in rt.load(rt.DEFAULT_BASELINE).items() if row.get("unwrap_sentinel", 0)} == {}


# S-OPTION-1: an API fn that answers "not found" with `null` instead of None.
# The column counts what standard_report's null-return rule counts.
_NULL_RETURNS = (
    ("pub fn find(xs: *Node, k: i64) -> *Node\n    if xs == null\n        return null\n    xs\n", 1),
    ("pub fn find(xs: *Node, k: i64) -> Option<*Node>\n    if xs == null\n        return None\n    Some(xs)\n", 0),
    ("fn walk(xs: *Node) -> *Node\n    return null\n", 0),
)


def test_null_returns_counts_an_api_fns_null():
    def check(text, n):
        assert rt.count_file(text)["null_returns"] == n

    assert_rows(check, [(repr(t), (t, n)) for t, n in _NULL_RETURNS])


# parser_gen is generated, so the ratchet skips it; the rule itself does not.
def test_ritz1_has_no_null_return():
    sites = [s for s in standard_report.scan_tree([rt.DEFAULT_SRC]) if s.key == "null-return"]
    assert [f"{s.path}:{s.line}: {s.fn}" for s in sites] == []
