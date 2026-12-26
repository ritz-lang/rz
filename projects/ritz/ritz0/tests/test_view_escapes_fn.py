"""A fn can't return a view of its own by-value parameter or local
(LANGUAGE_SPEC §13.5).

The value returned is refused when it is, or holds, a view of one: located
where the local was lent, naming it. What a call returns counts when it surely
views what a local lent: the result's type views something the lent place owns,
and nothing else it was given could have lent that. The legal rows are what a
fn may return: a view of what the caller lent, of static text, of a value that
moves out with it, and a call's result that may be something else.

One table per compiler; a refused row marks the borrowed name with `^`.
"""

import pytest

from ref_rules import view_escapes
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

PRELUDE = """\
import ritzlib.gvec
import ritzlib.option
import ritzlib.result
import ritzlib.span
import ritzlib.string
import ritzlib.strview

const TABLE: [3]u8 = [7, 8, 9]

struct Token
    value: [8]u8
    len: i64

struct Command
    path: StrView
    args: Span<StrView>

struct Bytes
    all: [u8]

struct Named
    text: String

enum Fault
    Io(String)
    Closed

enum Step
    Text(StrView)
    Done

impl Named
    fn view(self: @Named) -> StrView
        self.text.as_view()

fn text_of(t: @Token) -> StrView
    StrView { ptr: @t.value[0], len: t.len }

fn command(path: StrView, args: [StrView]) -> Command
    Command { path: path, args: args }

fn say(f: @Fault) -> StrView
    match f
        Io(_) => "io"
        Closed => "closed"

# Leaks a copy, as a compiler's name table does.
fn keep(text: StrView) -> StrView
    var s = string_from(text)
    s.into_view()

fn lookup(table: @Token, key: @Token) -> StrView
    if key.len > 0 then text_of(table) else ""

fn token() -> Token
    Token { value: [65, 66, 67, 0, 0, 0, 0, 0], len: 3 }

"""

# Each: (program, the borrowed name, whether it is a parameter).
REFUSED = {
    "array_sized_by_a_const": (
        "const COUNT: i64 = 3\n\nfn f() -> StrView\n    let a: [COUNT]u8 = [7; COUNT]\n    StrView { ptr: @^a[0], len: 2 }\n", "a", False),
    "array_sized_by_its_literal": (
        "fn f() -> StrView\n    let a: []u8 = [7, 8]\n    StrView { ptr: @^a[0], len: 2 }\n", "a", False),
    "array_param_sized_by_a_const": (
        "const COUNT: i64 = 3\n\nfn f(a: [COUNT]u8) -> StrView\n    StrView { ptr: @^a[0], len: 2 }\n", "a", True),
    # The first pattern's shapes: a pointer into the copy, a span of it, and a
    # method's view.
    "view_struct_of_a_param": (
        "fn f(t: Token) -> StrView\n    StrView { ptr: @^t.value[0], len: t.len }\n", "t", True),
    "span_of_a_param": (
        "fn f(t: Token) -> Option<[u8]>\n    let s: [u8] = @^t.value\n    Some(s)\n", "t", True),
    "slice_of_a_vec": (
        "fn f(v: Vec<u8>) -> Option<[u8]>\n    let s: [u8] = ^v[1..2]\n    Some(s)\n", "v", True),
    "method_on_a_param_field": (
        "fn f(n: Named) -> StrView\n    return ^n.text.as_view()\n", "n", True),
    "call_lent_a_param": (
        "fn f(t: Token) -> StrView\n    text_of(@^t)\n", "t", True),
    # The second: a local array inside what a call returns.
    "array_in_a_struct_from_a_call": (
        "fn f() -> Command\n    let args: [2]StrView = [\"-c\", \"x\"]\n    command(\"/bin/sh\", @^args)\n",
        "args", False),
    "array_in_a_struct_literal": (
        "fn f() -> Command\n    let args: [2]StrView = [\"-c\", \"x\"]\n"
        "    Command { path: \"/bin/sh\", args: @^args }\n", "args", False),
    "through_a_let": (
        "fn f() -> StrView\n    let s = string_from(\"ab\")\n    let v = ^s.as_view()\n    v\n", "s", False),
    "field_store": (
        "fn f(given: [StrView]) -> Command\n    let args: [1]StrView = [\"x\"]\n"
        "    var c = Command { path: \"\", args: given }\n    c.args = @^args\n    c\n", "args", False),
    "option_payload": (
        "fn f(n: i64) -> Option<StrView>\n    let s = string_from(\"ab\")\n    if n > 0\n"
        "        return Some(^s.as_view())\n    None\n", "s", False),
    "reference_payload": (
        "fn f() -> Option<@Token>\n    let t = token()\n    Some(@^t)\n", "t", False),
    "pushed_text": (
        "fn all(s: @String) -> Vec<StrView>\n    var v: Vec<StrView> = vec_new<StrView>()\n"
        "    v.push(s.as_view())\n    v\n\n"
        "fn f() -> Vec<StrView>\n    let s = string_from(\"ab\")\n    all(@^s)\n", "s", False),
    "error_payload": (
        "fn f() -> Result<i64, StrView>\n    let s = string_from(\"ab\")\n    Err(^s.as_view())\n", "s", False),
    "enum_payload": (
        "fn f() -> Step\n    let s = string_from(\"ab\")\n    Step.Text(^s.as_view())\n", "s", False),
    "tuple_element": (
        "fn f() -> (i64, StrView)\n    let s = string_from(\"ab\")\n    (1, ^s.as_view())\n", "s", False),
    "vec_buffer": (
        "fn f() -> [i64]\n    var v: Vec<i64> = vec_new<i64>()\n    v.push(4)\n    span_from_vec<i64>(@^v)\n",
        "v", False),
    # A method of a view passes on what the view borrows.
    "view_of_a_view": (
        "fn f() -> StrView\n    let s = string_from(\" ab \")\n    ^s.as_view().trim()\n", "s", False),
    "if_tail": (
        "fn f(n: i64) -> StrView\n    let s = string_from(\"ab\")\n    if n > 0\n        ^s.as_view()\n"
        "    else\n        \"x\"\n", "s", False),
    "match_tail": (
        "fn f(o: Option<i64>) -> StrView\n    let s = string_from(\"ab\")\n    match o\n"
        "        Some(_) => ^s.as_view()\n        None => \"x\"\n", "s", False),
    "unsafe_block": (
        "fn f() -> StrView\n    let s = string_from(\"ab\")\n    unsafe\n        return ^s.as_view()\n", "s", False),
    "loop_local": (
        "fn f(n: i64) -> StrView\n    for i in 0..n\n        let s = string_from(\"ab\")\n"
        "        if i > 2\n            return ^s.as_view()\n    \"x\"\n", "s", False),
    # Only the table and the key hold text, and both are this fn's.
    "two_local_lenders": (
        "fn f(t: Token) -> StrView\n    let key = token()\n    lookup(@key, @^t)\n", "t", True),
}

# Each: (program, `main`'s body, its exit code).
LEGAL = {
    "a_view_of_an_empty_array": (
        "fn f() -> Bytes\n    let none: [0]u8 = []\n    Bytes { all: @none }\n", "    f().all.len as i32 + 2\n", 2),
    "a_view_of_a_lent_param": (
        "fn f(t: @Token) -> StrView\n    StrView { ptr: @t.value[0], len: t.len }\n",
        "    let t = token()\n    f(@t).len as i32\n", 3),
    "a_view_of_a_mutable_param": (
        "fn f(t:& Token) -> StrView\n    text_of(@t)\n",
        "    var t = token()\n    f(@&t).len as i32\n", 3),
    "a_view_param_passed_on": (
        "fn f(s: StrView) -> StrView\n    s.skip(1).trim()\n", "    f(\"abcd\").len as i32\n", 3),
    "a_static_array": (
        "fn f() -> [u8]\n    @TABLE\n", "    f()[1] as i32\n", 8),
    "static_text": (
        "fn f(n: i64) -> StrView\n    let s = string_from(\"ab\")\n    if s.len() > n then \"long\" else \"no\"\n",
        "    f(1).len as i32\n", 4),
    # An enum's text is often its variant's name.
    "text_of_an_enum": (
        "fn f() -> StrView\n    let e = Fault.Io(string_from(\"ab\"))\n    say(@e)\n", "    f().len as i32\n", 2),
    # A callee may keep a copy of a view it's passed, or what it's lent to
    # change.
    "a_kept_copy": (
        "fn f() -> StrView\n    let s = string_from(\"abc\")\n    keep(s.as_view())\n", "    f().len as i32\n", 3),
    "a_buffer_handed_over": (
        "fn f() -> StrView\n    var s = string_from(\"abc\")\n    s.into_view()\n", "    f().len as i32\n", 3),
    # `@bytes` into a view's slot is a view passed as an argument too.
    "text_about_a_lent_buffer": (
        "fn verdict(file: [u8]) -> StrView\n    if file.len > 9 then \"long\" else \"ok\"\n\n"
        "fn f() -> StrView\n    var bytes: Vec<u8> = vec_new<u8>()\n    bytes.push(4)\n    verdict(@bytes)\n",
        "    f().len as i32\n", 2),
    # The caller's table could have lent it, and the local key did not.
    "a_table_found_in_by_a_local_key": (
        "fn f(table: @Token) -> StrView\n    let key = token()\n    lookup(table, @key)\n",
        "    let t = token()\n    f(@t).len as i32\n", 3),
    # The heap a view points into moves out with its owner.
    "an_owner_moved_out_beside_its_view": (
        "fn f() -> (String, StrView)\n    let s = string_from(\"abc\")\n    let v = s.as_view()\n    (s, v)\n",
        "    let r = f()\n    r.1.len as i32\n", 3),
    "a_copy_out_of_a_view": (
        "fn f() -> i64\n    let s = string_from(\"abc\")\n    let v = s.as_view()\n    v.len\n",
        "    f() as i32\n", 3),
    # `Err` carries static text, whatever the call was lent.
    "a_lent_calls_error": (
        "fn size(t: @Token) -> Result<i64, StrView>\n    if t.len > 9 then Ok(t.len) else Err(\"short\")\n\n"
        "fn f() -> Result<i64, StrView>\n    let t = token()\n    size(@t)\n",
        "    match f()\n        Ok(_) => 0\n        Err(e) => e.len as i32\n", 5),
    "an_error_passed_on": (
        "fn read(t: @Token) -> Result<StrView, StrView>\n"
        "    if t.len > 9 then Ok(text_of(t)) else Err(\"short\")\n\n"
        "fn f() -> Result<i64, StrView>\n    let t = token()\n    match read(@t)\n"
        "        Ok(v) => Ok(v.len)\n        Err(e) => Err(e)\n",
        "    match f()\n        Ok(_) => 0\n        Err(e) => e.len as i32\n", 5),
}


# An async fn's result outlives its locals and by-value params as a sync
# fn's does: checked as written, before lowering makes them fields of the
# future (§16.1). An await of a call is that call's result.
TICK = "fn tick() -> Option<i32>\n    Some(1)\n\n"

VIEW_OF = "async fn view_of(t: @Token) -> StrView\n    text_of(t)\n\n"

ASYNC_REFUSED = {
    "async_view_of_a_param_with_no_await": (
        "async fn f(t: Token) -> StrView\n    StrView { ptr: @^t.value[0], len: t.len }\n", "t", True),
    "async_view_of_a_param_after_an_await": (
        TICK + "async fn f(t: Token) -> StrView\n    let n: i32 = await tick()\n"
        "    StrView { ptr: @^t.value[0], len: t.len }\n", "t", True),
    "async_view_of_a_local_after_an_await": (
        TICK + "async fn f() -> StrView\n    let t = token()\n    let n: i32 = await tick()\n    text_of(@^t)\n",
        "t", False),
    "async_awaited_call_lent_a_local": (
        VIEW_OF + "async fn f() -> StrView\n    let t = token()\n    await view_of(@^t)\n", "t", False),
}

# ritz1 checks an async fn after lowering, where its params and kept locals
# are fields of the future.
RITZ1_ASYNC_GAPS = {name: 7350 for name in ASYNC_REFUSED}

ASYNC_LEGAL = {
    "async_view_of_a_lent_param": (
        TICK + "async fn f(t: @Token) -> StrView\n    let n: i32 = await tick()\n    text_of(t)\n",
        "    let t = token()\n    let v: StrView = await f(@t)\n    v.len as i32\n", 3),
    "async_awaited_call_lent_a_param": (
        VIEW_OF + "async fn f(t: @Token) -> StrView\n    await view_of(t)\n",
        "    let t = token()\n    let v: StrView = await f(@t)\n    v.len as i32\n", 3),
    "async_owned_text": (
        TICK + "async fn f() -> String\n    let n: i32 = await tick()\n    string_from(\"abcd\")\n",
        "    let s: String = await f()\n    s.len() as i32\n", 4),
}


def _refusal(body, name, is_param):
    return f"{PRELUDE}{body}\npub fn main() -> i32\n    0\n", view_escapes(name, is_param)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_of_a_local_is_not_returned(compiler, tmp_path, ritz1_bin):
    assert_refusals(compiler, tmp_path, {name: _refusal(*row) for name, row in REFUSED.items()},
                    build=ritzlib_build(ritz1_bin))


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_of_anything_else_is(compiler, tmp_path, ritz1_bin):
    assert_runs(compiler, tmp_path,
                {name: (f"{PRELUDE}{body}\npub fn main() -> i32\n{main}", want)
                 for name, (body, main, want) in LEGAL.items()},
                build=ritzlib_build(ritz1_bin))


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_returns_no_view_of_its_own(compiler, tmp_path, ritz1_bin):
    assert_refusals(compiler, tmp_path, {name: _refusal(*row) for name, row in ASYNC_REFUSED.items()},
                    gaps=RITZ1_ASYNC_GAPS if compiler != "ritz0" else None, build=ritzlib_build(ritz1_bin))


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_returns_what_outlives_it(compiler, tmp_path, ritz1_bin):
    assert_runs(compiler, tmp_path,
                {name: (f"{PRELUDE}{body}\npub fn main() -> i32\n{main}", want)
                 for name, (body, main, want) in ASYNC_LEGAL.items()},
                build=ritzlib_build(ritz1_bin))
