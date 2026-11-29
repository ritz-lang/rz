"""AGAST #5029: the shapes that stopped ritz0 building Buddhafinger.

#4843's REAP built Buddhafinger on ritz0; by #4973 it no longer did, and as
ritz0 is the default compiler, neither did `./rz test buddhafinger`.  Each
row is one of the failures, reduced; all three compilers run it.

- A trait-bound generic fn's un-annotated `let list = files.list(n)` was
  typed `unknown` (the typing pass never read `F`'s bound), so monomorph
  wanted `list.get` on every Vec instance and refused the move-only ones:
  "cannot move out of a reference" in gvec.ritz.  The trait's signature types
  the call now (type_checker._bound_method_ret).
- `view.selection = if c then ed.selection() else None` built the `None` for
  whichever Option was specialised last (`Option<Kind>`), which clang refused
  at the phi.  An assignment's value is emitted with the target's enum
  expected, as a `let x: T = ...`'s is (emitter/stmts._emit_assign_value).
- A procedure's statement `match` with a bool arm (`String.push`) beside an
  arm ending in an `if`/`else` of procedures, or in a `match` of them, was
  refused as "bool as an integer" / "integer as bool": those arms have no
  value either (LLVMEmitter._arm_has_no_value).
- `line.as_ptr() + i` on a `[u8]` with no `import ritzlib.span`: no
  compiler lowers `as_ptr` on a built-in span, so it is "no method", which
  ritz0 said and ritz1 hid by calling `StrView_as_ptr` on the span.  ritz1
  takes a `Span<u8>` method as StrView's only for a receiver that is a
  StrView in ritz0 (a `"..."` local, #3579).  The lexer slices instead
  (S-TEXT-1): `line.slice(i, j).as_strview()`.
"""

from __future__ import annotations

import pytest

import test_table_rows as table_rows
from test_ref_into_value import COMPILERS
from test_table_rows import Run, assert_refusals

# A trait method returning a struct, called through a bound; a move-only
# Vec<String> in scope is what an untyped `list.get` was also wanted on.
_TRAIT_BOUND = """\
import ritzlib.gvec
import ritzlib.string

struct Names
    n: Vec<i64>

impl Names
    pub fn len(self: @Names) -> i64
        self.n.len()
    pub fn get(self: @Names, k: i64) -> i64
        self.n.get(k)

trait Lister
    fn list(self: @&Self, limit: i64) -> Names

struct Real
    k: i64

impl Lister for Real
    fn list(self: @&Real, limit: i64) -> Names
        var v: Vec<i64> = vec_new<i64>()
        v.push(self.k)
        v.push(limit)
        Names { n: v }

fn total<F: Lister>(f: @&F) -> i64
    var owned: Vec<String> = vec_new<String>()
    owned.push(string_from("x"))
    let list = f.list(5)
    var sum: i64 = 0
    for i in 0..list.len()
        sum += list.get(i)
    sum + owned.len()

pub fn main() -> i32
    var r = Real { k: 3 }
    total<Real>(@&r) as i32
"""

# Two Option instances; the field's is not the last one specialised.
_OPTION_FIELD = """\
import ritzlib.option

enum Kind
    A
    B

struct Sel
    a: i64
    b: i64

struct View
    sel: Option<Sel>
    kind: Option<Kind>

fn pick(n: i64) -> Option<Sel>
    Some(Sel { a: n, b: n + 1 })

pub fn main() -> i32
    var v = View { sel: None, kind: Some(Kind.B) }
    let on = true
    v.sel = if on then pick(4) else None
    var r: i32 = 0
    match v.sel
        Some(s) => r = s.b as i32
        None => r = 1
    v.sel = if not on then pick(4) else None
    match v.sel
        Some(s) => r = r + 100
        None => r = r + 10
    r
"""

# `ed.line.push(c)` is a bool; the other arms have no value.
_IF_ELSE_ARM = """\
import ritzlib.string

enum Key
    Tab
    Esc
    Other

struct Ed
    line: String
    flag: bool

fn note(ed: @&Ed)
    ed.flag = false

fn key(ed: @&Ed, k: Key)
    match k
        Key.Esc =>
            if ed.flag
                note(ed)
            else
                if ed.line.len() > 3
                    note(ed)
        Key.Tab => ed.line.push('\\t')
        _ => pass

pub fn main() -> i32
    var ed = Ed { line: string_new(), flag: true }
    key(@&ed, Key.Tab)
    key(@&ed, Key.Esc)
    key(@&ed, Key.Tab)
    if ed.flag
        return 1
    ed.line.len() as i32
"""

# `room = scan(k)` is a bool; the other arm is a match with no value.
_MATCH_ARM = """\
import ritzlib.option

fn half(x: i64) -> Option<i64>
    if x % 2 == 0
        return Some(x / 2)
    None

fn scan(x: i64) -> bool
    x > 1

fn look(x: i64) -> i32
    var room = false
    var n: i64 = 0
    match half(x)
        Some(k) => room = scan(k)
        None =>
            match half(x + 1)
                Some(v) =>
                    if v > 0
                        n = v
                None => pass
    if room
        return 7
    n as i32

pub fn main() -> i32
    look(4) * 10 + look(3)
"""

# The decided form of the lexer's `StrView { ptr: line.as_ptr() + i, ... }`.
_SPAN_SLICE = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.strview { StrView }

fn word(line: [u8], i: i64, j: i64) -> StrView
    line.slice(i, j).as_strview()

pub fn main() -> i32
    var v: Vec<u8> = vec_new<u8>()
    v.push_view("let x")
    let w = word(v[0..5], 0, 3)
    if not w.eq("let")
        return 1
    w.len as i32
"""

# The rows import ritzlib: each module is compiled once per compiler and
# linked onto the batch (test_table_rows.ritzlib_build, #3906).
RUNS = [table_rows.Row(name, table_rows.ALL, Run(program, want)) for name, program, want in (
    ("trait_bound_method_types_the_let", _TRAIT_BOUND, 9),
    ("assignment_builds_the_targets_option", _OPTION_FIELD, 15),
    ("if_else_arm_beside_a_bool_arm", _IF_ELSE_ARM, 2),
    ("match_arm_beside_a_bool_arm", _MATCH_ARM, 72),
    ("span_slice_as_strview", _SPAN_SLICE, 3),
)]

REFUSALS = {
    # No ritzlib.span: a built-in span has no `as_ptr`, and is no StrView.
    "span_as_ptr_without_ritzlib_span": (
        "import ritzlib.gvec\n\n"
        "fn peek(line: [u8]) -> *u8\n    line.^as_ptr()\n\n"
        "pub fn main() -> i32\n    var v: Vec<u8> = vec_new<u8>()\n    v.push(7)\n"
        "    *peek(v[0..1]) as i32\n",
        "no method `as_ptr` on `Span$u8`"),
}


# One test per compiler for both tables: the ritz0 suite has a test-count
# cap (tools/test_budget.toml), so the refusal rides with the runs.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_buddhafinger_shapes(ritz1_bin, tmp_path, compiler):
    runs, refusals = tmp_path / "runs", tmp_path / "refusals"
    runs.mkdir()
    refusals.mkdir()
    table_rows.assert_ritzlib_rows(compiler, RUNS, ritz1_bin, runs)
    assert_refusals(compiler, refusals, REFUSALS)
