"""An element of a `*S` global is an S, on every compiler (AGAST #6446, #6440).

`g[i]`, with `g` a module `var g: *S`, is the S `g` points at, `i` elements
on, as it is for a `*S` local or parameter.  ritz1 typed the element of a
`[N]S` global and of a `*S` local, but not of a `*S` global, so every rule
that asks the element's type lost it:

- a method on an array field of it, `g[i].arr[j].m()`, was refused,
  "Cannot call method 'm' on unknown type" (#6446, lx's lxk);
- `g[i].kind as i64`, a fieldless enum field read as an integer, emitted the
  enum's `{ i8 }` where the i64 belongs, and clang refused the IR (#6440);
- `match g[i].kind` on a variant another enum declares too was refused, "can't
  type the scrutinee": lxk read every task's kind through a helper fn.

`e as U` on a fieldless enum is its discriminant (LANGUAGE_SPEC §10.4): its
declaration index without a representation type, its `= N` with one.  ritz0
ran every row.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

TYPES = (
    "enum Kind\n    Free\n    Ready\n    Running\n\n"
    "enum Code: u8\n    Low = 3\n    High = 40\n\n"
    # Declares `Running` too, so a match must type its scrutinee to pick Kind's.
    "enum Pick\n    Running\n    Done\n\n"
    "struct Action\n    h: i64\n\n"
    "impl Action\n"
    "    fn caught(self: @Action) -> bool\n        self.h != 0\n\n"
    "    fn handler(self) -> i64\n        self.h\n\n"
    "struct Task\n    kind: Kind\n    code: Code\n    actions: [4]Action\n\n"
    "var g_store: [3]Task\n"
    "var g_tasks: *Task\n\n"
    "fn slot_of(n: i64) -> i64\n    n\n\n"
    "fn handler_at(a: @Action) -> i64\n    a.h\n\n")

# Task 1's action 2 is caught, with handler 5; task 1 runs, and its code is High.
SETUP = (
    "    g_tasks = @g_store[0] as *Task\n"
    "    g_tasks[1].actions[2].h = 5\n"
    "    g_tasks[1].kind = Kind.Running\n"
    "    g_tasks[1].code = Code.High\n"
    "    let slot: i64 = 1\n")


def _main(body):
    return f"{TYPES}pub fn main() -> i32\n{SETUP}{body}"


ROWS = {
    # lxk's shape, the slot a call.
    "method_on_array_field_element": (_main(
        "    if g_tasks[slot_of(slot)].actions[2].caught() then 7 else 1\n"), 7),
    "method_by_value_receiver": (_main(
        "    g_tasks[slot].actions[2].handler() as i32\n"), 5),
    "lent_to_a_reference_parameter": (_main(
        "    handler_at(@g_tasks[slot].actions[2]) as i32\n"), 5),
    "an_uncaught_neighbour": (_main(
        "    if g_tasks[slot].actions[1].caught() then 1 else 9\n"), 9),
    # An enum field as an integer: its declaration index, or its `= N`.
    "enum_field_as_i64": (_main(
        "    let k: i64 = g_tasks[slot].kind as i64\n    k as i32\n"), 2),
    "repr_enum_field_as_i64": (_main(
        "    let c: i64 = g_tasks[slot].code as i64\n    c as i32\n"), 40),
    "enum_field_matched": (_main(
        "    match g_tasks[slot].kind\n"
        "        Kind.Running => 6\n"
        "        Kind.Free | Kind.Ready => 1\n"), 6),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_element_of_a_pointer_global_is_its_struct(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
