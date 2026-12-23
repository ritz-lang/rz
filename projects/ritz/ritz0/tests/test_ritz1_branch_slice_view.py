"""A Vec slice that is a branch's value is a view in a `[T]` slot (AGAST #6989).

LANGUAGE_SPEC §7.8: `v[lo..hi]` in a Span slot views `v`.  The slot reaches the
slice through the arms of a `match` or an `if`, wherever the slice stands in them:

    fn head(r: @&Recs, i: i64) -> Option<[u8]>
        match r.entries.len() > i
            true => Some(r.entries[i].bytes[0..2])     # ritz1: vec_slice's copy
            false => None

ritz1 gave the fn's slot to a tail expression and not to a tail `match` or `if`
statement, sliced an expression's arms before their bindings were typed, and
refused an element (`lists[i][0..2]`) as the slice's base.

Each `f` hands main a view of bytes 1, 2, 3.  main writes 11 through it and
returns the owner's own byte: 11 for a view, 2 for a copy.  ritz0 is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_slice_value_local as slice_local

pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = slice_local.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HEADER = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

struct Rec
    n: i64
    bytes: Vec<u8>

struct Recs
    entries: Vec<Rec>
    lists: Vec<Vec<u8>>
    names: Vec<String>

fn bytes_123() -> Vec<u8>
    var b: Vec<u8> = vec_new<u8>()
    b.push(1)
    b.push(2)
    b.push(3)
    b

fn first(r: @&Recs) -> Option<*Vec<u8>>
    Some(@r.entries[0].bytes)

"""

MAIN = """
pub fn main() -> i32
    var r: Recs = Recs {{ entries: vec_new<Rec>(), lists: vec_new<Vec<u8>>(), names: vec_new<String>() }}
    r.entries.push(Rec {{ n: 3, bytes: bytes_123() }})
    r.lists.push(bytes_123())
    var name: String = string_new()
    name.data = bytes_123()
    r.names.push(name)
    match f(@&r, 0)
        Some(v) => v[1] = 11
        None => return 99
    {owner}[1] as i32
"""

FIELD = "r.entries[0].bytes"
ELEMENT = "r.lists[0]"
STRING = "r.names[0].data"

F = "fn f(r: @&Recs, i: i64) -> Option<[u8]>\n"
SLICE = "Some(r.entries[i].bytes[0..r.entries[i].bytes.len()])"

# name -> (the fns, the Vec whose bytes `f` views)
VIEWS = {
    "match_arm": (F + f"""\
    match r.entries.len() > i
        true => {SLICE}
        false => None
""", FIELD),
    # `q` is typed only once the arm's own statements are walked.
    "block_arm_local": (F + """\
    match r.entries.len() > i
        true =>
            let q: *Vec<u8> = @r.entries[i].bytes
            Some(q[0..2])
        false => None
""", FIELD),
    "match_in_a_block_arm": (F + f"""\
    match r.entries.len() > i
        true =>
            match i == 0
                true => {SLICE}
                false => None
        false => None
""", FIELD),
    "if_in_an_arm": (F + f"""\
    match r.entries.len() > i
        true => if i == 0 then {SLICE} else None
        false => None
""", FIELD),
    "payload_binding": (F + """\
    match first(r)
        Some(p) => Some(p[0..2])
        None => None
""", FIELD),
    "payload_binding_returned": (F + """\
    return match first(r)
        Some(p) => Some(p[0..2])
        None => None
""", FIELD),
    "payload_binding_in_a_let": (F + """\
    let o: Option<[u8]> = match first(r)
        Some(p) => Some(p[0..2])
        None => None
    o
""", FIELD),
    "if_then_else": (F + f"    if r.entries.len() > i then {SLICE} else None\n", FIELD),
    "if_block": (F + f"""\
    if i > 5
        None
    else if i == 0
        {SLICE}
    else
        None
""", FIELD),
    "bare_span": ("""\
fn head(r: @&Recs, i: i64) -> [u8]
    match i == 0
        true => r.entries[i].bytes[0..2]
        false => r.entries[i].bytes[0..1]

""" + F + "    Some(head(r, i))\n", FIELD),
    "generic": ("""\
fn head<T>(v: @&Vec<T>, i: i64) -> Option<[T]>
    match i == 0
        true => Some(v[0..2])
        false => None

""" + F + "    head<u8>(@&r.entries[i].bytes, i)\n", FIELD),
    "vec_element_in_a_match_arm": (F + """\
    match r.lists.len() > i
        true => Some(r.lists[i][0..2])
        false => None
""", ELEMENT),
    "vec_element_in_an_if": (F + """\
    if r.lists.len() > i then Some(r.lists[i][0..2]) else None
""", ELEMENT),
    "string_element": (F + "    Some(r.names[i][0..2])\n", STRING),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(VIEWS))
def test_a_branch_gives_the_view(run_with, name, compiler):
    fns, owner = VIEWS[name]
    assert run_with(compiler, name, HEADER + fns + MAIN.format(owner=owner)) == 11
