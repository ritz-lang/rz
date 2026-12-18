"""A `{...}` placeholder of print, eprint, println and format_into is an
expression the move check sees (AGAST #6708; LANGUAGE_SPEC §2.6, §13).

    match outcome
        Err(e) =>
            eprint("reported: {e.describe().as_view()}\n")   # describe(self)

`describe` takes `self` by value, so the call moves `e`.  No compiler looked
inside the placeholder: `e` was never marked moved, its drop flag stayed set,
and the payload was dropped twice, in `describe` and again at the arm's end
(tempest's z8_bridge reported a heap gone bad, not a refusal).  The same blind
spot let a use after such a move compile, let a placeholder move out of a
borrow, and left a temporary made in a placeholder undropped.

Each run row's exit status is how many times its `Tracked` values dropped,
counted after `g` returns: one drop per value, wherever it was consumed.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Refused, Row, Run

pytestmark = pytest.mark.integration

PRELUDE = """\
import ritzlib.string { String, string_new }

var DROPS: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        DROPS = DROPS + 1

impl Tracked
    fn burn(self) -> i32
        self.id

    fn look(self: @Tracked) -> i32
        self.id

fn make(id: i32) -> Tracked
    Tracked { id: id }

fn consume(t: Tracked) -> i32
    t.id

enum Why
    Start
    Syntax(Tracked)

impl Why
    fn describe(self) -> i32
        match self
            Start => 0
            Syntax(t) => t.burn()

enum Outcome
    Done
    Failed(Why)

fn failed() -> Outcome
    Outcome.Failed(Why.Syntax(make(7)))

"""

MAIN = "\npub fn main() -> i32\n    g()\n    DROPS\n"

# name -> (the body of `fn g()`, how many drops)
RUNS = {
    # The ticket's shape: a match-bound payload consumed in a placeholder.
    "match_payload_by_value": ("""
    match failed()
        Done => pass
        Failed(e) => eprint("reported: {e.describe()}\\n")
""", 1),
    "print_receiver": ("""
    let t: Tracked = make(1)
    print("{t.burn()}\\n")
""", 1),
    "eprint_receiver": ("""
    let t: Tracked = make(1)
    eprint("{t.burn()}\\n")
""", 1),
    "println_receiver": ("""
    let t: Tracked = make(1)
    println("{t.burn()}")
""", 1),
    "format_into_receiver": ("""
    let t: Tracked = make(1)
    var out: String = string_new()
    format_into(@&out, "{t.burn()}")
""", 1),
    "argument": ("""
    let t: Tracked = make(1)
    print("{consume(t)}\\n")
""", 1),
    "two_values_one_literal": ("""
    let t: Tracked = make(1)
    let u: Tracked = make(2)
    print("{t.burn()} {u.burn()}\\n")
""", 2),
    # A lending method, or a field read, leaves the binding its owner.
    "lent_then_consumed": ("""
    let t: Tracked = make(1)
    print("{t.look()} {t.id}\\n")
    consume(t)
""", 1),
    "consumed_on_one_path_taken": ("""
    let t: Tracked = make(1)
    var n: i32 = 1
    if n == 1
        print("{t.burn()}\\n")
""", 1),
    "consumed_on_one_path_not_taken": ("""
    let t: Tracked = make(1)
    var n: i32 = 0
    if n == 1
        print("{t.burn()}\\n")
""", 1),
    "in_a_loop": ("""
    var i: i32 = 0
    while i < 3
        let t: Tracked = make(1)
        print("{t.burn()}\\n")
        i += 1
""", 3),
    # A temporary made in a placeholder and only lent drops at the
    # statement's end.
    "lent_temporary": ("""
    print("{make(1).look()}\\n")
""", 1),
}

# name -> (the body of `fn g()`, what the refusal says)
REFUSED = {
    "use_after_receiver_move": ("""
    let t: Tracked = make(1)
    print("{t.burn()}\\n")
    consume(t)
""", "use of moved value: `t`"),
    "moved_twice_in_one_literal": ("""
    let t: Tracked = make(1)
    print("{t.burn()} {t.burn()}\\n")
""", "use of moved value: `t`"),
    "use_after_argument_move": ("""
    let t: Tracked = make(1)
    eprint("{consume(t)}\\n")
    print("{t.id}\\n")
""", "use of moved value: `t`"),
    "read_after_move": ("""
    let t: Tracked = make(1)
    consume(t)
    print("{t.id}\\n")
""", "use of moved value: `t`"),
}

LENT = """
fn h(t:& Tracked)
    print("{t.burn()}\\n")

fn g()
    var t: Tracked = make(1)
    h(t)
"""

ROWS = ([Row(f"interp_moves[{name}]", ALL, Run(PRELUDE + "fn g()" + body + MAIN, want))
         for name, (body, want) in sorted(RUNS.items())]
        + [Row(f"interp_refused[{name}]", ALL,
               Refused(PRELUDE + "fn g()" + body + MAIN, message))
           for name, (body, message) in sorted(REFUSED.items())]
        + [Row("interp_refused[move_out_of_lent_param]", ALL,
               Refused(PRELUDE + LENT + MAIN, "cannot move out of a reference"))])


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk),
                                   ritz1_bin, tmp_path)
