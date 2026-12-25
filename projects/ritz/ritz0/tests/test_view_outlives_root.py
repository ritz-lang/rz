"""A view that outlives the value it borrows from is a located error
(LANGUAGE_SPEC §13.5, AGAST #6246).

A value borrows from a local root when it's `@x`, `@&x` or `@x.f` of it, or the
result of a call returning a view type (StrView, Span<T>, `@T`, `@&T`, or a type
holding one) that was given a receiver or argument rooted in it. Borrowing
follows `let`/`var`, arm and block tails, Option/Result/tuple/struct literals
and assignment. A read of a borrowing value after its root is dropped (its
block, arm or loop body ends), moved or reassigned is an error at the read,
naming both and where the root went.

A value that leaves the fn (a `return`, or the tail through `if` and `match`
arms) is read after every local ended, so one that borrows from a local is the
same error at that value. Only where the borrow is sure: a call that could have
lent its result something else, or text a callee may have copied or made up,
isn't.

The matrices are table rows: one test per compiler and table, and a failure
names its rows. The refused rows mark the read with `^` and where the root went
with `~`, or both with `%`. The message carries the file, so each of them is
its own main.ritz.
"""

import functools
import re

import pytest

from ref_rules import returned_view_outlives, view_outlives
import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from test_ref_into_value import COMPILERS
from test_table_rows import Row, Run

compile_with = for_header.compile_with

pytestmark = pytest.mark.integration

TYPES = """\
import ritzlib.string
import ritzlib.strview
import ritzlib.option
import ritzlib.gvec
import ritzlib.span

struct Holder
    text: StrView

struct Slot
    n: Option<i64>

fn make() -> String
    string_from("abcd")

fn len_of(v: StrView) -> i64
    v.len

fn consume(s: String) -> i64
    s.len()
"""

ARM = "dropped at {at} (end of match arm)"
BLOCK = "dropped at {at} (end of block)"
LOOP = "dropped at {at} (end of loop body)"
MOVED = "moved at {at}"
REASSIGNED = "reassigned at {at}"

# Each: (body of `fn f(n: i64) -> i64`, view, root, how, scrutinee).
REFUSED = {
    # `@k` after a write of the place `k` matched: the arm's own copy.
    "payload_of_a_written_place": ("    var s = Slot { n: Some(n) }\n"
                                   "    let r: @&Slot = @&s\n"
                                   "    var kept: Option<@i64> = None\n"
                                   "    match r.n\n"
                                   "        Some(k) =>\n"
                                   "            r.n = None\n"
                                   "            ~kept = Some(@k)\n"
                                   "        None => pass\n"
                                   "    match ^kept\n"
                                   "        Some(k) => 1\n"
                                   "        None => 0\n",
                                   "kept", "k", ARM, ""),
    # 's dash: the String moves into the arm, whose end drops it.
    "match_arm_payload": ("    let cmdline: Option<String> = Some(make())\n"
                          "    let args: Option<StrView> = match cmdline\n"
                          "        Some(text) => ~Some(text.as_view())\n"
                          "        None => None\n"
                          "    match ^args\n"
                          "        Some(v) => v.len\n"
                          "        None => 0\n",
                          "args", "text", ARM, "cmdline"),
    # A block arm's tail: `let v = { let s = make(); s.as_view() }`.
    "match_arm_block_tail": ("    let o: Option<i64> = Some(n)\n"
                             "    let v: StrView = match o\n"
                             "        Some(k) =>\n"
                             "            let s = make()\n"
                             "            ~s.as_view()\n"
                             "        None => \"x\"\n"
                             "    ^v.len\n",
                             "v", "s", ARM, ""),
    "if_arm_tail": ("    let v: StrView = if n > 0\n"
                    "        let s = make()\n"
                    "        ~s.as_view()\n"
                    "    else\n"
                    "        \"x\"\n"
                    "    ^v.len\n",
                    "v", "s", BLOCK, ""),
    "struct_field": ("    var h = Holder { text: \"\" }\n"
                     "    if n > 0\n"
                     "        let s = make()\n"
                     "        ~h.text = s.as_view()\n"
                     "    ^h.text.len\n",
                     "h", "s", BLOCK, ""),
    "struct_literal": ("    var h = Holder { text: \"\" }\n"
                       "    if n > 0\n"
                       "        let s = make()\n"
                       "        ~h = Holder { text: s.as_view() }\n"
                       "    ^h.text.len\n",
                       "h", "s", BLOCK, ""),
    "reassigned_root": ("    var s = make()\n"
                        "    let v = s.as_view()\n"
                        "    ~s = make()\n"
                        "    ^v.len\n",
                        "v", "s", REASSIGNED, ""),
    # Moved into a call, which drops it.
    "moved_root": ("    let s = make()\n"
                   "    let v = s.as_view()\n"
                   "    let k = consume(~s)\n"
                   "    ^v.len + k\n",
                   "v", "s", MOVED, ""),
    # The next iteration reads the last one's String.
    "loop_iteration": ("    var last: StrView = \"\"\n"
                       "    var total: i64 = 0\n"
                       "    for i in 0..n\n"
                       "        total = total + ^last.len\n"
                       "        let s = make()\n"
                       "        ~last = s.as_view()\n"
                       "    total\n",
                       "last", "s", LOOP, ""),
    # Borrowing follows a `let` of a borrowing value.
    "through_a_let": ("    var w: StrView = \"\"\n"
                      "    if n > 0\n"
                      "        let s = make()\n"
                      "        let v = s.as_view()\n"
                      "        ~w = v\n"
                      "    ^w.len\n",
                      "w", "s", BLOCK, ""),
}

# Each runs, and returns its value: `f(3)`.
LEGAL = {
    # 's fix: the arm borrows the scrutinee in place, which outlives it.
    "match_a_reference": ("    let cmdline: Option<String> = Some(make())\n"
                          "    let args: Option<StrView> = match @cmdline\n"
                          "        Some(text) => Some(text.as_view())\n"
                          "        None => None\n"
                          "    match args\n"
                          "        Some(v) => v.len\n"
                          "        None => 0\n", 4),
    "view_of_a_param": ("    g(make(), @make())\n", 8),
    "view_of_a_mut_param": ("    var s = make()\n    h(s)\n", 4),
    # Passed straight into a call: nothing holds it.
    "view_into_a_call": ("    var total: i64 = 0\n"
                         "    for i in 0..n\n"
                         "        let s = make()\n"
                         "        total = total + len_of(s.as_view())\n"
                         "    total\n", 12),
    # The String outlives every read of its view.
    "longer_lived_root": ("    let s = make()\n"
                          "    var w: StrView = \"\"\n"
                          "    if n > 0\n"
                          "        w = s.as_view()\n"
                          "    w.len\n", 4),
    # The dangling view is written before it's read again.
    "view_reassigned_first": ("    var w: StrView = \"\"\n"
                              "    var k: i64 = 0\n"
                              "    if n > 0\n"
                              "        let s = make()\n"
                              "        w = s.as_view()\n"
                              "        k = w.len\n"
                              "    w = \"xyz\"\n"
                              "    w.len + k - 4\n", 3),
    # Read in the iteration that owns the String, never after.
    "loop_view_reset": ("    var total: i64 = 0\n"
                        "    for i in 0..n\n"
                        "        let s = make()\n"
                        "        var v: StrView = s.as_view()\n"
                        "        total = total + v.len\n"
                        "        v = \"\"\n"
                        "    total\n", 12),
    # Moved into a local: the String's bytes move with it, and live on.
    "moved_into_a_local": ("    let s = make()\n"
                           "    let v = s.as_view()\n"
                           "    let t = s\n"
                           "    let h = Holder { text: v }\n"
                           "    h.text.len + t.len() - 5\n", 3),
    # A moved root's views, never read after the move.
    "moved_after_last_read": ("    let s = make()\n"
                              "    let v = s.as_view()\n"
                              "    let k = v.len\n"
                              "    let t = s\n"
                              "    k + t.len() - 5\n", 3),
    # A root moved on a path that leaves: the view is read on the other.
    "moved_then_returned": ("    let s = make()\n"
                            "    let v = s.as_view()\n"
                            "    if n > 5\n"
                            "        let t = s\n"
                            "        return t.len()\n"
                            "    v.len - 1\n", 3),
}

HELPERS = """\
fn g(s: String, r: @String) -> i64
    let v = s.as_view()
    let w = r.as_view()
    v.len + w.len

fn h(s:& String) -> i64
    let v = s.as_view()
    v.len
"""


def _program(body):
    return f"{TYPES}\n{HELPERS}\nfn f(n: i64) -> i64\n{body}\npub fn main() -> i32\n    f(3) as i32\n"


# `Words` owns the StrViews in its Vec and views their text; `Plan.command` is a
# Span of the Vec's own buffer.
ESCAPE_TYPES = """\
struct Words
    items: Vec<StrView>

struct Plan
    name: StrView
    command: Span<StrView>

enum Refused
    Named(StrView)
    Other

fn words(n: i64) -> Option<Words>
    var v: Vec<StrView> = vec_new<StrView>()
    v.push("ab")
    v.push("cde")
    if n < 0
        return None
    Some(Words { items: v })

fn plan_of(w: @Words) -> Option<Plan>
    Some(Plan { name: w.items.get(0), command: w.items[0..w.items.len()] })

fn no_plan() -> Plan
    Plan { name: "", command: span_empty<StrView>() }

fn text(n: i64) -> Option<String>
    if n < 0
        return None
    Some(make())

fn intern(pool: @&String, s: StrView) -> StrView
    pool.push_str(s)
    pool.as_view()

fn label_of(s: @String) -> StrView
    if s.len() > 2
        return "long"
    "short"

fn entry_of(all: @Vec<Slot>, name: StrView) -> Option<@Slot>
    if all.len() < name.len
        return None
    Some(@all[0])

fn checked(s: @String) -> Result<i64, StrView>
    if s.len() == 0
        return Err("empty")
    Ok(s.len())

fn count_of(w: @Words) -> Result<i64, Span<StrView>>
    if w.items.len() > 9
        return Err(w.items[9..w.items.len()])
    Ok(w.items.len())
"""

FN_END = "dropped at {at} (end of fn)"
RETURN = "dropped at {at} (return)"

# Each: (fn text, view or "" for a value that is no binding, root, how, scrutinee).
ESCAPES = {
    # The view leaves through two arms, and its root ends with the outer one.
    "payload_of_a_dropped_owner": ("fn f(n: i64) -> Plan\n"
                          "    match words(n)\n"
                          "        Some(parsed) =>\n"
                          "            ~match plan_of(@parsed)\n"
                          "                Some(p) => ^p\n"
                          "                None => no_plan()\n"
                          "        None => no_plan()\n",
                          "p", "parsed", ARM, ""),
    # A read of the binding, so §13.5's read rule: it is `@parsed` that counts.
    "let_bound": ("fn f(n: i64) -> Plan\n"
                  "    let r: Plan = match words(n)\n"
                  "        Some(parsed) =>\n"
                  "            ~match plan_of(@parsed)\n"
                  "                Some(p) => p\n"
                  "                None => no_plan()\n"
                  "        None => no_plan()\n"
                  "    ^r\n",
                  "r", "parsed", ARM, ""),
    "call_in_the_tail": ("fn f(n: i64) -> Option<Plan>\n"
                         "    let w: Words = words(n)?\n"
                         "    %plan_of(@w)\n",
                         "", "w", FN_END, ""),
    "returned": ("fn f(n: i64) -> StrView\n"
                 "    let s: String = make()\n"
                 "    if n > 0\n"
                 "        ~return ^s.as_view()\n"
                 "    \"\"\n",
                 "", "s", RETURN, ""),
    "by_value_param": ("fn f(s: String) -> StrView\n"
                       "    %s.as_view()\n",
                       "", "s", FN_END, ""),
    # An error that names a local's text.
    "in_an_error": ("fn f(n: i64) -> Result<i64, Refused>\n"
                    "    var name: StrView = \"x\"\n"
                    "    var joined: String = string_new()\n"
                    "    if n > 0\n"
                    "        joined = make()\n"
                    "        name = joined.as_view()\n"
                    "    ~return ^Err(Refused.Named(name))\n",
                    "", "joined", RETURN, ""),
    "in_a_literal": ("fn f(n: i64) -> Holder\n"
                     "    let s: String = make()\n"
                     "    %Holder { text: s.as_view() }\n",
                     "", "s", FN_END, ""),
    "slice_of_a_vec_of_views": ("fn f(n: i64) -> Plan\n"
                                "    var v: Vec<StrView> = vec_new<StrView>()\n"
                                "    v.push(\"ab\")\n"
                                "    let all: Span<StrView> = v[0..v.len()]\n"
                                "    %Plan { name: \"\", command: all }\n",
                                "", "v", FN_END, ""),
    "span_through_a_call": ("fn same(s: Span<i32>) -> Span<i32>\n"
                            "    s\n\n"
                            "fn f(n: i64) -> Span<i32>\n"
                            "    var a: [2]i32 = [1, 2]\n"
                            "    ~return ^same(@a)\n",
                            "", "a", RETURN, ""),
    "reference_in_an_option": ("fn f(n: i64) -> Option<@Slot>\n"
                               "    let s: Slot = Slot { n: Some(n) }\n"
                               "    ~return ^Some(@s)\n",
                               "", "s", RETURN, ""),
    # A generic result's arguments, each a type of its own.
    "span_in_a_result": ("fn all_of(w: @Words) -> Result<Span<StrView>, i64>\n"
                         "    Ok(w.items[0..w.items.len()])\n\n"
                         "fn f(n: i64) -> Result<Span<StrView>, i64>\n"
                         "    match words(n)\n"
                         "        Some(w) => %all_of(@w)\n"
                         "        None => Err(1)\n",
                         "", "w", ARM, ""),
    "span_of_a_generic": ("struct Rows\n    all: Vec<Vec<i32>>\n\n"
                          "fn all_of(r: @Rows) -> Option<Span<Vec<i32>>>\n"
                          "    Some(r.all[0..r.all.len()])\n\n"
                          "fn f(n: i64) -> Option<Span<Vec<i32>>>\n"
                          "    let r: Rows = Rows { all: vec_new<Vec<i32>>() }\n"
                          "    %all_of(@r)\n",
                          "", "r", FN_END, ""),
    "reference_from_a_call": ("fn slot_of(v: @Vec<Slot>) -> Option<@Slot>\n"
                              "    Some(@v[0])\n\n"
                              "fn f(n: i64) -> Option<@Slot>\n"
                              "    var v: Vec<Slot> = vec_new<Slot>()\n"
                              "    v.push(Slot { n: Some(n) })\n"
                              "    %slot_of(@v)\n",
                              "", "v", FN_END, ""),
    "match_scrutinee_hint": ("fn f(n: i64) -> StrView\n"
                             "    let o: Option<String> = text(n)\n"
                             "    match o\n"
                             "        Some(s) => %s.as_view()\n"
                             "        None => \"\"\n",
                             "", "s", ARM, "o"),
}

# Each: (fn text, what main returns, main's value).
STAYS = {
    # The caller owns what the Plan views.
    "caller_owns_the_root": ("fn f(w: @Words) -> Plan\n"
                             "    match plan_of(w)\n"
                             "        Some(p) => p\n"
                             "        None => no_plan()\n",
                             "    match words(3)\n"
                             "        Some(w) =>\n"
                             "            let p: Plan = f(@w)\n"
                             "            (p.command.len + p.name.len) as i32\n"
                             "        None => 0\n", 4),
    # The element's text is the caller's, not the Vec's.
    "text_out_of_a_vec_of_views": ("fn f(n: i64) -> StrView\n"
                                   "    match words(n)\n"
                                   "        Some(w) =>\n"
                                   "            match plan_of(@w)\n"
                                   "                Some(p) => p.command[1]\n"
                                   "                None => \"\"\n"
                                   "        None => \"\"\n",
                                   "    f(3).len as i32\n", 3),
    # The bytes move out with their String.
    "root_leaves_too": ("struct Both\n    owner: String\n    view: StrView\n\n"
                        "fn f(n: i64) -> Both\n"
                        "    let s: String = make()\n"
                        "    let v: StrView = s.as_view()\n"
                        "    Both { owner: s, view: v }\n",
                        "    let b: Both = f(3)\n    b.view.len as i32\n", 4),
    # A callee's copy: its signature is `trim`'s.
    "interned_text": ("fn f(pool: @&String) -> StrView\n"
                      "    let s: String = make()\n"
                      "    intern(pool, s.as_view())\n",
                      "    var pool: String = string_new()\n"
                      "    f(@&pool).len as i32\n", 4),
    # Text a callee made up.
    "literal_text": ("fn f(n: i64) -> StrView\n"
                     "    let s: String = make()\n"
                     "    label_of(@s)\n",
                     "    f(3).len as i32\n", 4),
    "literal_error": ("fn f(n: i64) -> Result<i64, StrView>\n"
                      "    let s: String = make()\n"
                      "    checked(@s)\n",
                      "    match f(3)\n"
                      "        Ok(k) => k as i32\n"
                      "        Err(_) => 0\n", 4),
    # The key can't hold what the result views.
    "looked_up_by_a_local_key": ("fn f(all: @Vec<Slot>) -> Option<@Slot>\n"
                                 "    let key: String = string_from(\"a\")\n"
                                 "    entry_of(all, key.as_view())\n",
                                 "    var all: Vec<Slot> = vec_new<Slot>()\n"
                                 "    all.push(Slot { n: Some(7) })\n"
                                 "    match f(@all)\n"
                                 "        Some(_) => 5\n"
                                 "        None => 0\n", 5),
    # `?` takes the count out: the views its error could hold aren't in it.
    "tried_value_is_no_view": ("struct Counted\n    n: i64\n    name: StrView\n\n"
                               "fn f(n: i64) -> Result<Counted, Span<StrView>>\n"
                               "    match words(n)\n"
                               "        Some(w) => Ok(Counted { n: count_of(@w)?, name: \"\" })\n"
                               "        None => Err(span_empty<StrView>())\n",
                               "    match f(3)\n"
                               "        Ok(c) => c.n as i32\n"
                               "        Err(_) => 0\n", 2),
    # Two that could have lent it: the signature doesn't say which did.
    "either_of_two_lent_it": ("fn first_of(a: @Words, b: @Words) -> Option<Plan>\n"
                              "    if b.items.len() == 0\n"
                              "        return None\n"
                              "    plan_of(a)\n\n"
                              "fn last_of(a: @Words, b: @Words) -> Option<Plan>\n"
                              "    first_of(b, a)\n\n"
                              "fn f(w: @Words) -> Option<Plan>\n"
                              "    let other: Words = words(3)?\n"
                              "    if w.items.len() > 9\n"
                              "        return last_of(@other, w)\n"
                              "    first_of(w, @other)\n",
                              "    match words(3)\n"
                              "        Some(w) =>\n"
                              "            match f(@w)\n"
                              "                Some(p) => p.command.len as i32\n"
                              "                None => 0\n"
                              "        None => 0\n", 2),
    "mut_param": ("fn f(s:& String) -> StrView\n"
                  "    s.as_view()\n",
                  "    var s: String = make()\n    f(s).len as i32\n", 4),
    # The payload is the viewed storage's, not the arm's.
    "matched_in_a_span": ("fn f(all: Span<Option<String>>) -> StrView\n"
                          "    match all[0]\n"
                          "        Some(s) => s.as_view()\n"
                          "        None => \"\"\n",
                          "    var v: Vec<Option<String>> = vec_new<Option<String>>()\n"
                          "    v.push(Some(make()))\n"
                          "    f(@v).len as i32\n", 4),
}


def _escape_program(fn, main="    0\n"):
    return f"{TYPES}\n{ESCAPE_TYPES}\n{fn}\npub fn main() -> i32\n{main}"


def _locate(text, mark):
    """`text` without its first `mark`, and where it was as `line:col`."""
    i = text.index(mark)
    before = text[:i]
    return text[:i] + text[i + 1:], f"{before.count(chr(10)) + 1}:{i - before.rfind(chr(10))}"


def _refusal(compile_with, compiler, site, marked, words):
    """`marked` is refused at its `^`, in `words(where the root went)`: at `~`,
    or at `%` for both."""
    src, gone = _locate(marked.replace("%", "~^"), "~")
    src, use = _locate(src, "^")
    # `~` after `^` on one line would shift: no row does that.
    assert src.count("^") == 0 and src.count("~") == 0
    comp, _ll, _work = compile_with(compiler, site, src)
    assert comp.returncode != 0, f"accepted:\n{src}"
    out = comp.stdout + comp.stderr
    found = [(at, re.sub(r"\S*main\.ritz:", "main.ritz:", msg))
             for at, msg in re.findall(r"main\.ritz:(\d+:\d+): (?:error: )?(.*)", out)]
    want = words(f"main.ritz:{gone}")
    assert (use, want) in found, f"wanted {use}: {want}, got {found}\n{src}"


def _assert_refused(compile_with, compiler, table, program):
    """Every row of `table`: (body, view or "", root, how, scrutinee)."""
    def said(view, root, how, scrutinee):
        return lambda at: (view_outlives(view, root, how.format(at=at), scrutinee) if view
                           else returned_view_outlives(root, how.format(at=at), scrutinee))
    table_rows.assert_checks(compiler, {
        site: functools.partial(_refusal, compile_with, compiler, site, program(body), said(*rest))
        for site, (body, *rest) in table.items()})


def _assert_runs(ritz1_bin, tmp_path, compiler, programs):
    """Every row of `programs`: (program, exit code)."""
    table_rows.assert_ritzlib_rows(
        compiler, [Row(site, (compiler,), Run(*row)) for site, row in programs.items()], ritz1_bin, tmp_path)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_read_after_its_root_is_refused(compile_with, compiler):
    _assert_refused(compile_with, compiler, REFUSED, _program)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_read_while_its_root_lives_runs(ritz1_bin, tmp_path, compiler):
    _assert_runs(ritz1_bin, tmp_path, compiler,
                 {site: (_program(body), want) for site, (body, want) in LEGAL.items()})


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_that_leaves_without_its_root_is_refused(compile_with, compiler):
    _assert_refused(compile_with, compiler, ESCAPES, _escape_program)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_that_leaves_with_what_it_views_runs(ritz1_bin, tmp_path, compiler):
    _assert_runs(ritz1_bin, tmp_path, compiler,
                 {site: (_escape_program(fn, main), want) for site, (fn, main, want) in STAYS.items()})
