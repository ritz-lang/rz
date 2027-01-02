"""LARB R84 (spec §2.2): a line continues after a trailing `=` and after `assert c,`.

THE RULE

A line whose last token is the `=` of a binding or an assignment (or a
compound one, `+=`), or the `,` after an assert's condition, continues on the
next line, which must be indented deeper than the statement.  At the same
indent it is an error: `let x =` then `f()` is not `let x = f()`.  No block
opens on a continuation line, after these tokens or after an operator: a
multi-line `if` or `match` there is an error at the keyword.  An inline `if`
breaks only inside parentheses.

HOW EACH COMPILER DOES IT

ritz0's parser lays the line out again once it has read the `=` or the `,`
(Parser._continue_deeper).  ritz1's lexer looks at the next line's indent and
joins the lines: no NEWLINE, no INDENT (lexer.ritz lexer_joins_deeper).  It
has to tell those tokens from an enum's discriminant and a type alias's `=`,
which don't continue a line: a refusal row each.

THE TESTS

One program per shape family runs on all three compilers; the refusals name
the place and the message, the same on all three.
"""

import pytest

from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

END_OF_LINE = "unexpected end of line"
BLOCK = ("a block can't open on a continuation line: start the `if`/`match` on the "
         "statement's first line, or bind it to a `let`")

BINDINGS = """\
const LIMIT: i32 =
    40

pub const TABLE: []i32 =
    [1, 2, 3]

var total: i32 =
    # a comment and a blank line are no line

    5

enum Kind: i32
    Read = 1
    Write = 2

struct P
    x: i32

fn two() -> (i32, i32)
    (3, 4)

fn sum(xs: [i32]) -> i32
    var n: i32 = 0
    for x in xs
        n +=
            x
    n

fn pick(k: i32) -> i32
    var t: i32 = 0
    match k
        1 => t =
            7
        _ => t = 8
    t

fn inc(x: i32) -> i32
    x + 1

fn nested(a: i32) -> i32
    if a > 0
        if a > 1
            let t: i32 =    # a comment after the `=`
                a +
                1
            return t
    0

pub fn main() -> i32
    let a: i32 =
        LIMIT
    let b =
      a
    var c: i32 =
            b
    let (d, e) =
        two()
    let s: [i32] =
        [1, 2]
    c =
        c + 1
    c -=
        1
    c *=
        2
    c /=
        2
    c +%=
        1
    c -%=
        1
    c *%=
        1
    let f: fn(i32) -> i32 =
        inc
    var p: P = P { x: 0 }
    p.x =
        if c == 40 then 2 else 9
    let q: i32 =
        if c == 40 and
            b == 40 then 1 else 9
    let w: i32 = (if c == 40 then 1
                  else 9)
    let x: i32 = (
        1)
    if a != 40 or b != 40 or c != 40 or d != 3 or e != 4
        return 1
    if sum(s) != 3 or sum(@TABLE) != 6 or total != 5
        return 2
    if pick(1) != 7 or pick(2) != 8 or nested(2) != 3 or nested(1) != 0
        return 3
    if f(1) != 2 or q != 1 or w != 1 or x != 1
        return 4
    c + p.x
"""

ASSERTS = """\
[[test_helper]]
fn check(a: i32, b: Option<i32>) -> i32
    assert a == 1,
        "a is one"
    assert a > 0 and
        a < 2,
        "a is in range"
    assert (a == 1 and
        a != 2),
            "a is one, broken in its brackets"
    match b
        Some(n) => assert n == 2,
            "b holds two"
        None => pass
    a

[[test]]
fn test_check() -> i32
    check(1, Some(2))
    0

pub fn main() -> i32
    42
"""

# A pattern's continuation ends at its `=>`: the arm's body may be a block.
PATTERN = """\
enum E
    A
    B
    C

fn f(e: E, n: i32) -> i32
    match e
        A |
        B => match n
            1 => 42
            _ => 2
        C => 3

pub fn main() -> i32
    f(E.B, 1)
"""

# A continued condition is still followed by its block, which holds blocks.
CONDITION = """\
pub fn main() -> i32
    let a: i32 = 1
    if a == 1 and
            a != 2
        match a
            1 => return 42
            _ => return 3
    0
"""

RUNS = {"bindings": BINDINGS, "asserts": ASSERTS, "pattern": PATTERN, "condition": CONDITION}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_continued_lines_run(tmp_path, compiler):
    assert_runs(compiler, tmp_path, {name: (src, 42) for name, src in RUNS.items()})


def _fn(body):
    return "fn f() -> i32\n    1\n\npub fn main() -> i32\n    var t: i32 = 1\n" + body + "    t\n"


def _test(body):
    return "[[test]]\nfn test_it() -> i32\n    let t: i32 = 1\n" + body


# `^` marks where the error is.
REFUSED = {
    # Not deeper: the statement is unfinished.
    "let_same_indent": (_fn("    let x: i32 =^\n    f()\n"), END_OF_LINE),
    "assign_same_indent": (_fn("    t =^\n    f()\n"), END_OF_LINE),
    "compound_same_indent": (_fn("    t +=^\n    f()\n"), END_OF_LINE),
    "const_same_indent": ("const N: i32 =^\n3\n\n" + _fn(""), END_OF_LINE),
    "let_shallower": (_fn("    if t == 1\n        t =^\n    f()\n"), END_OF_LINE),
    "assert_same_indent": (_test('    assert t == 1,^\n    "msg"\n    0\n'), END_OF_LINE),
    "assert_no_message": (_test("    assert t == 1,^\n    0\n"), END_OF_LINE),
    "assert_no_message_at_dedent": (
        _test("    if t == 1\n        assert t == 1,^\n    0\n"), END_OF_LINE),
    # An inline `if` breaks only inside parentheses.
    "inline_if_before_else": (
        _fn("    let x: i32 = if t == 1 then 2^\n        else 3\n"), END_OF_LINE),
    "inline_if_after_then": (
        _fn("    let x: i32 = if t == 1 then^\n        2 else 3\n"), END_OF_LINE),
    "inline_if_after_else": (
        _fn("    let x: i32 = if t == 1 then 2 else^\n        3\n"), END_OF_LINE),
    # An `=` that is neither a binding's nor an assignment's.
    "enum_discriminant": ("enum E: i32\n    A =^\n        1\n\n" + _fn(""), END_OF_LINE),
    "type_alias": ("type T =^\n    i32\n\n" + _fn(""), END_OF_LINE),
    # No block on a continuation line, after each kind of token.
    "match_after_assign": (
        _fn("    let x: i32 =\n        ^match t\n            1 => 2\n            _ => 3\n"), BLOCK),
    "if_after_assign": (
        _fn("    t =\n        ^if t == 1\n            2\n        else\n            3\n"), BLOCK),
    "match_after_operator": (
        _fn("    let x: i32 = t +\n    ^match t\n        1 => 2\n        _ => 3\n"), BLOCK),
    "if_after_operator": (
        _fn("    let x: i32 = t +\n        ^if t == 1\n            2\n        else\n"
            "            3\n"), BLOCK),
    "match_inside_the_line": (
        _fn("    let x: i32 =\n        5 + ^match t\n            1 => 2\n            _ => 3\n"),
        BLOCK),
    "match_after_a_broken_bracket": (
        _fn("    let x: i32 =\n        (t +\n        1) + ^match t\n            1 => 2\n"
            "            _ => 3\n"), BLOCK),
    "if_holding_an_inline_if": (
        _fn("    let x: i32 =\n        ^if (if t == 1 then 2 else 3) == 2\n            2\n"
            "        else\n            3\n"), BLOCK),
    "if_whose_condition_continues": (
        _fn("    let x: i32 =\n        ^if t == 1 and\n            t != 2\n            2\n"
            "        else\n            3\n"), BLOCK),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_refused_lines(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED)
