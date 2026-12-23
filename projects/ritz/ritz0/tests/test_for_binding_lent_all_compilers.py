"""AGAST #6394: a move-only value copied out of what still owns it.

THE CHANGE

A `for` binding is a copy of its element, taken before the body runs
(LANGUAGE_SPEC §6.3), and the iterable still holds that element and drops it.
When the element is move-only, moving the binding (`out.push(f)`, `let k = f`,
passing it by value, returning it) gave the value a second owner, so it was
dropped twice or its buffers were freed under the other owner. All three
compilers accepted it. steven's `with_fields` lost its strings this way. The
binding is now lent, as a payload of a match that owns nothing is (§13.2):
reading it, borrowing it and calling `@T` methods on it are fine, and a
by-value use is "cannot move out of a reference".

The other half of the ticket is a match through a borrow (`match self.reply`
with `self: @&Live`). Its payload binding is a copy too, and §8.2 already
refuses borrowing a match binding mutably. ritz1 missed that rule in two
places: a call in a nested match's scrutinee (`match reply.next()`, steven's
form) and in an if-expression's condition. Every write through the binding
reached only the copy, and steven re-read the same bytes forever.

THE TESTS

- REFUSED: one row per iterable shape (an owned Vec, an `@Vec`, `for c in
  @v`, a by-value array, a Span) and per kind of move (a push, a `let`, a
  by-value argument, a `return`), an element that is a tail `if`'s arm, and
  the two ritz1 positions of the match binding rule. Each is refused at the binding's use, in the same words, by
  all three compilers.
- OPEN: what moves nothing stays accepted: reading the binding, `@c`, an
  `@T` method, an element type that copies, a range.
"""

import re

import pytest

from test_ref_into_value import _compile

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

_PRELUDE = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.option

struct Client
    buf: Vec<u8>
    pos: i64

impl Client
    fn next(self: @&Client) -> i64
        self.pos += 1
        self.pos

    fn at(self: @Client) -> i64
        self.pos

struct Live
    reply: Option<Client>

fn consume(c: Client) -> i64
    c.pos

fn look(c: @Client) -> i64
    c.pos

"""

LENT = "cannot move out of a reference"
ARRAY_LENT = "cannot move out of an array element: the array still drops it; borrow it with `@a[i]`"
MATCH_MUT = "cannot borrow match binding `c` as mutable; move it into a `var` first"

# name -> (the row's fns, then each error as (line in the row, col, words)).
REFUSED = {
    # steven's with_fields: each element pushed into another Vec.
    "owned_vec_push": (
        "fn r_push(v: Vec<Client>) -> Vec<Client>\n    var out: Vec<Client> = vec_new<Client>()\n"
        "    for c in v\n        out.push(c)\n    out\n",
        [(4, 18, LENT)]),
    "borrowed_vec_let": (
        "fn r_let(v: @Vec<Client>) -> i64\n    var t: i64 = 0\n    for c in v\n"
        "        let k: Client = c\n        t += k.pos\n    t\n",
        [(4, 25, LENT)]),
    "addr_of_vec_arg": (
        "fn r_arg(v: Vec<Client>) -> i64\n    var t: i64 = 0\n    for c in @v\n"
        "        t += consume(c)\n    t\n",
        [(4, 22, LENT)]),
    "array_return": (
        "fn r_ret(a: [2]Client) -> Client\n    for c in a\n        return c\n"
        "    Client { buf: vec_new<u8>(), pos: 0 }\n",
        [(3, 16, LENT)]),
    "span_arg": (
        "fn r_span(s: Span<Client>) -> i64\n    var t: i64 = 0\n    for c in s\n"
        "        t += consume(c)\n    t\n",
        [(4, 22, LENT)]),
    # A tail `if`'s arm is the fn's value, so an element there moves too.
    "vec_element_tail_if": (
        "fn r_tail(v: Vec<Client>, d: Client) -> Client\n    if v.len() > 0\n        v[0]\n"
        "    else\n        d\n",
        [(3, 9, LENT)]),
    "array_element_tail_if": (
        "fn r_tail_array(d: Client, e: Client) -> Client\n    let a: [1]Client = [e]\n"
        "    if d.pos > 0\n        a[0]\n    else\n        d\n",
        [(4, 9, ARRAY_LENT)]),
}

# ritz0 stops at the first of these, so each is its own program.
MATCH_REFUSED = {
    # steven's next_chunk: a write through the copy is lost.
    "match_binding_nested_scrutinee": (
        "fn r_nested(l: @&Live) -> i64\n    match l.reply\n        Some(c) =>\n"
        "            match c.next()\n                1 => 1\n                _ => 0\n        None => 0\n",
        [(4, 19, MATCH_MUT)]),
    "match_binding_if_expr_cond": (
        "fn r_cond(l: @&Live) -> i64\n    match l.reply\n        Some(c) =>\n"
        "            let z: i64 = if c.next() > 0 then 1 else 0\n            z\n        None => 0\n",
        [(4, 29, MATCH_MUT)]),
}

OPEN = {
    "reads": (
        "fn o_reads(v: Vec<Client>) -> i64\n    var t: i64 = 0\n    for c in v\n"
        "        t += c.pos + look(@c) + c.at()\n    t\n"),
    "copy_element": (
        "fn o_copy(v: @Vec<i64>) -> Vec<i64>\n    var out: Vec<i64> = vec_new<i64>()\n"
        "    for x in v\n        out.push(x)\n    out\n"),
    "range": (
        "fn o_range(n: i64) -> i64\n    var t: i64 = 0\n    for i in 0..n\n        t += i\n    t\n"),
    # a lent match payload is read, and borrowed shared, as before.
    "match_binding_read": (
        "fn o_match(l: @&Live) -> i64\n    match l.reply\n        Some(c) =>\n"
        "            match c.at()\n                1 => 1\n                _ => look(@c)\n        None => 0\n"),
}


def _refused(compiler, tmp_path, label, rows):
    """Compile `rows` as one program; each row's mismatch, and the output."""
    src, starts = _program([(n, body) for n, (body, _) in sorted(rows.items())])
    comp, ll, _ = _compile(compiler, tmp_path, label, src)
    out = comp.stdout + comp.stderr
    found = re.findall(r"main\.ritz:(\d+):(\d+): (?:error: )?(.*)", out)
    found = [(int(line), int(col), words) for line, col, words in found]
    bad = []
    for name, (body, errors) in sorted(rows.items()):
        base = starts[name] - 1
        want = [(base + line, col, words) for line, col, words in errors]
        got = [f for f in found if starts[name] <= f[0] < starts[name] + body.count("\n")]
        if got != want:
            bad.append(f"{name}: wanted {want}, got {got}")
    if comp.returncode == 0:
        bad.append(f"{label}: accepted")
    return bad, out


def _program(rows):
    """The prelude and every row; each row's first line, 1-based."""
    src = _PRELUDE
    starts = {}
    for name, body in rows:
        starts[name] = src.count("\n") + 1
        src += body + "\n"
    return src + "pub fn main() -> i32\n    0\n", starts


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_copy_of_a_move_only_value_is_lent(request, tmp_path, compiler):
    # One program per compiler (docs/TESTING.md, "What a ritz0 pytest case
    # costs"): each row is its own fn, and a failure names its row.
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    bad, out = _refused(compiler, tmp_path, "refused", REFUSED)
    for name in sorted(MATCH_REFUSED):
        more, more_out = _refused(compiler, tmp_path, name, {name: MATCH_REFUSED[name]})
        bad += more
        out += more_out
    assert not bad, f"{compiler}:\n" + "\n".join(bad) + f"\n--- output:\n{out}"
    src, _ = _program(sorted(OPEN.items()))
    comp, ll, _ = _compile(compiler, tmp_path, "open", src)
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused:\n{comp.stdout + comp.stderr}"
