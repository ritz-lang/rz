"""A match binding is immutable, like a `let` (LANGUAGE_SPEC §8.2).

THE DEFECT

A payload binding (`Some(c)`, `V(a, b)`, `V { a, b }`) and a catch-all's
binding of the scrutinee (`other =>`) hold a copy.  Both compilers accepted a
write through one (`c.n += 5`, `c.a[0] = 1`) and a mutable borrow of one
(`@&c`, `c.bump()` with `self: @&T`): the write changed the copy and was
lost.  A whole-binding `c = v` was ritz0's uncaught "Unknown variable".

THE RULE

The project owner's ruling: a match binding is a `let`.  A write or a mutable
borrow whose place is the binding's own storage is refused where the `let`
one is, located at the same expression, with the fix in the message: move the
value into a `var` first.  Reads, `@c`, and moving `c` (`var m = c`, passing
it by value) stay legal, as does a write through a payload that is a pointer
or an `@&T`.  A `for x in xs` element was already a `let` (AGAST #2389).

Each row runs on ritz0, ritz1 and ritz1, which must report the same
`line:col: message`.
"""

import pytest

from test_ref_into_value import _assert_refused, _run

pytestmark = [pytest.mark.integration, pytest.mark.batched]

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HEAD = """\
import ritzlib.option

struct Counter
    n: i64
    a: [4]i64

impl Counter
    fn bump(self: @&Counter)
        self.n += 1
    fn nudge(self:&)
        self.n += 1
    fn peek(self: @Counter) -> i64
        self.n

enum Shape
    Unit(Counter)
    Pair
        left: Counter
        tag: i64

fn make() -> Option<Counter>
    Some(Counter { n: 1, a: [0, 0, 0, 0] })

fn set(c: @&Counter)
    c.n = 9

fn set_lent(c:& Counter)
    c.n = 9

fn read_n(p: @&i64) -> i64
    *p

fn reshape(s: @&Shape)
    *s = Shape.Unit(Counter { n: 0, a: [0, 0, 0, 0] })

fn take(c: Counter) -> i64
    c.n

pub fn main() -> i32
"""

ASSIGN = "cannot assign to match binding `{}`; move it into a `var` first"
THROUGH = "cannot assign through match binding `{}`; move it into a `var` first"
BORROW = "cannot borrow match binding `{}` as mutable; move it into a `var` first"

# `Some(c) =>` over make(): `{L}` is the arm's one statement.
SOME_ARM = ("    match make()\n"
            "        None => pass\n"
            "        Some(c) =>\n"
            "            {L}\n"
            "    0\n")

# (body, binding, message); `^` marks the column every compiler reports.
REFUSED = {
    "whole": (SOME_ARM.replace("{L}", "^c = Counter { n: 2, a: [0, 0, 0, 0] }"), "c", ASSIGN),
    "field": (SOME_ARM.replace("{L}", "^c.n = 5"), "c", THROUGH),
    "field_compound": (SOME_ARM.replace("{L}", "^c.n += 5"), "c", THROUGH),
    "elem": (SOME_ARM.replace("{L}", "^c.a[0] = 1"), "c", THROUGH),
    "elem_compound": (SOME_ARM.replace("{L}", "^c.a[0] += 1"), "c", THROUGH),
    "borrow": (SOME_ARM.replace("{L}", "set(^@&c)"), "c", BORROW),
    # `@c` where an `@&T` goes asks for the same borrow.
    "shared_into_mut": (SOME_ARM.replace("{L}", "set(^@c)"), "c", BORROW),
    "borrow_field": (SOME_ARM.replace("{L}", "let k = read_n(^@&c.n)"), "c", BORROW),
    "recv_ref": (SOME_ARM.replace("{L}", "^c.bump()"), "c", BORROW),
    "recv_bare": (SOME_ARM.replace("{L}", "^c.nudge()"), "c", BORROW),
    "arg_lent": (SOME_ARM.replace("{L}", "set_lent(^c)"), "c", BORROW),
    # A one-line arm is an assignment expression, not a statement.
    "expr_arm": ("    match make()\n"
                 "        None => pass\n"
                 "        Some(c) => ^c.n = 5\n"
                 "    0\n", "c", THROUGH),
    "scalar_payload": ("    let o: Option<i64> = Some(3)\n"
                       "    match o\n"
                       "        None => pass\n"
                       "        Some(v) =>\n"
                       "            ^v += 1\n"
                       "    0\n", "v", ASSIGN),
    "tuple_variant": ("    let s = Shape.Unit(Counter { n: 1, a: [0, 0, 0, 0] })\n"
                      "    match s\n"
                      "        Shape.Unit(u) =>\n"
                      "            ^u.bump()\n"
                      "        Shape.Pair(l, t) => pass\n"
                      "    0\n", "u", BORROW),
    "struct_variant_field": ("    let s = Shape.Pair { left: Counter { n: 1, a: [0, 0, 0, 0] }, tag: 2 }\n"
                             "    match s\n"
                             "        Shape.Unit(u) => pass\n"
                             "        Shape.Pair { left, tag } =>\n"
                             "            ^left.n += 1\n"
                             "    0\n", "left", THROUGH),
    "struct_variant_whole": ("    let s = Shape.Pair { left: Counter { n: 1, a: [0, 0, 0, 0] }, tag: 2 }\n"
                             "    match s\n"
                             "        Shape.Unit(u) => pass\n"
                             "        Shape.Pair { left, tag } =>\n"
                             "            ^tag = 3\n"
                             "    0\n", "tag", ASSIGN),
    "catchall_scalar": ("    let k: i64 = 3\n"
                        "    match k\n"
                        "        0 => pass\n"
                        "        other =>\n"
                        "            ^other += 1\n"
                        "    0\n", "other", ASSIGN),
    "catchall_enum": ("    let s = Shape.Unit(Counter { n: 1, a: [0, 0, 0, 0] })\n"
                      "    match s\n"
                      "        Shape.Pair(l, t) => pass\n"
                      "        other =>\n"
                      "            reshape(^@&other)\n"
                      "    0\n", "other", BORROW),
    # The binding stays immutable inside a nested match's arm.
    "nested_arm": ("    let o: Option<i64> = Some(3)\n"
                   "    match make()\n"
                   "        None => pass\n"
                   "        Some(c) =>\n"
                   "            match o\n"
                   "                None => pass\n"
                   "                Some(v) =>\n"
                   "                    ^c.n = v\n"
                   "    0\n", "c", THROUGH),
    # `match @&place` lends `c` as an `@&Counter` into the place (§8.2): the
    # place must be one a mutable borrow may take, `c` itself is still
    # immutable, and it is a reference, not the value.
    "lent_let_place": ("    let o = make()\n"
                       "    match ^@&o\n"
                       "        None => pass\n"
                       "        Some(c) => pass\n"
                       "    0\n", "o", "cannot borrow `let` binding `{}` as mutable; declare it `var`"),
    "lent_rebound": ("    var o = make()\n"
                     "    var other = Counter { n: 2, a: [0, 0, 0, 0] }\n"
                     "    match @&o\n"
                     "        None => pass\n"
                     "        Some(c) =>\n"
                     "            ^c = @&other\n"
                     "    0\n", "c", ASSIGN),
    "lent_by_value": ("    var o = make()\n"
                      "    match @&o\n"
                      "        None => 0\n"
                      "        Some(c) => take(^c) as i32\n",
                      "c", "a reference or pointer doesn't fit a by-value slot: write `*` to read through it"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(REFUSED))
def test_writing_a_match_binding_is_refused(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    body, name, message = REFUSED[row]
    _assert_refused(compiler, tmp_path, f"match_bind_{row}", HEAD + body, message.format(name))


# (body, exit code): each compiles, and the write lands where it was meant to.
ACCEPTED = {
    "read_and_shared": ("    var got: i64 = 0\n"
                        "    match make()\n"
                        "        None => pass\n"
                        "        Some(c) =>\n"
                        "            got = c.n + c.peek() + c.a[0]\n"
                        "    got as i32\n", 2),
    "move_into_var": ("    var got: i64 = 0\n"
                      "    match make()\n"
                      "        None => pass\n"
                      "        Some(c) =>\n"
                      "            var m = c\n"
                      "            m.n += 5\n"
                      "            m.a[1] = 1\n"
                      "            m.bump()\n"
                      "            set(@&m)\n"
                      "            got = m.n + m.a[1]\n"
                      "    got as i32\n", 10),
    "match_as_value": ("    var m = match make()\n"
                       "        Some(c) => c\n"
                       "        None => Counter { n: 0, a: [0, 0, 0, 0] }\n"
                       "    m.bump()\n"
                       "    m.n as i32\n", 2),
    "by_value_arg": ("    match make()\n"
                     "        None => 0\n"
                     "        Some(c) => take(c) as i32\n", 1),
    "pointer_payload": ("    var held = Counter { n: 1, a: [0, 0, 0, 0] }\n"
                        "    let o: Option<*Counter> = Some(@&held)\n"
                        "    match o\n"
                        "        None => pass\n"
                        "        Some(p) =>\n"
                        "            p.n += 1\n"
                        "            p.bump()\n"
                        "    held.n as i32\n", 3),
    "ref_payload": ("    var held = Counter { n: 1, a: [0, 0, 0, 0] }\n"
                    "    let o: Option<@&Counter> = Some(@&held)\n"
                    "    match o\n"
                    "        None => pass\n"
                    "        Some(r) =>\n"
                    "            r.n += 1\n"
                    "            r.bump()\n"
                    "            set(r)\n"
                    "    held.n as i32\n", 9),
    # The name is free again once the arm ends: a later `var c` is mutable.
    "var_after_arm": ("    match make()\n"
                      "        None => pass\n"
                      "        Some(c) => pass\n"
                      "    var c = Counter { n: 4, a: [0, 0, 0, 0] }\n"
                      "    c.n += 1\n"
                      "    c.bump()\n"
                      "    c.n as i32\n", 6),
    "outer_var_in_arm": ("    var total: i64 = 1\n"
                         "    let o: Option<i64> = Some(3)\n"
                         "    match o\n"
                         "        None => pass\n"
                         "        Some(v) => total = total + v\n"
                         "    total as i32\n", 4),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(ACCEPTED))
def test_reading_or_moving_a_match_binding_compiles(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    body, want = ACCEPTED[row]
    assert _run(compiler, tmp_path, f"match_bind_ok_{row}", HEAD + body) == want
