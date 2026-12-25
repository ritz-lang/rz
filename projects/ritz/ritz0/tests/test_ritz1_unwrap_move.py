"""AGAST #4490: `.unwrap()` of a move-only Option consumes its carrier.

The free-count row `string_unwrap_moves_carrier` pins the owned binding
(one alloc, one free) on every compiler. These rows pin the refusal: a
borrowed receiver is "cannot move out of a reference", the same words
ritz0 uses. A copy payload, and a temporary receiver, still compile.
`.unwrap_or(d)` consumes a move-only carrier and its default alike.
"""

import pytest

from test_ref_into_value import COMPILERS as ALL_COMPILERS, _compile
from test_table_rows import Prefix, assert_refusals

COMPILERS = ["ritz1_bootstrap", "ritz1"]

BORROWED = """\
import ritzlib.option
import ritzlib.string

fn take(o: @Option<String>) -> i32
    let s: String = o.unwrap()
    return s.len() as i32

pub fn main() -> i32
    0
"""

LENT = """\
import ritzlib.option
import ritzlib.string

fn take(o:& Option<String>) -> i32
    let s: String = o.unwrap()
    return s.len() as i32

pub fn main() -> i32
    0
"""

COPY_PAYLOAD = """\
import ritzlib.option

fn take(o: Option<i32>) -> i32
    return o.unwrap()

pub fn main() -> i32
    let o: Option<i32> = Some(3)
    return take(o)
"""

TEMPORARY = """\
import ritzlib.option
import ritzlib.string

fn pick() -> Option<String>
    return Some(string_from("hi"))

fn build() -> i32
    let s: String = pick().unwrap()
    return s.len() as i32

pub fn main() -> i32
    return build()
"""


def _need(request, compiler):
    request.getfixturevalue("ritz1_bin")
    if compiler == "ritz1":
        request.getfixturevalue("ritz1")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("src", [BORROWED, LENT], ids=["shared", "lent"])
def test_borrowed_unwrap_is_refused(request, tmp_path, compiler, src):
    _need(request, compiler)
    comp, ll, _ = _compile(compiler, tmp_path, "unwrap_borrowed", src)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} accepted it:\n{out}"
    assert "cannot move out of a reference" in out, f"{compiler}:\n{out}"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("src", [COPY_PAYLOAD, TEMPORARY], ids=["copy", "temporary"])
def test_unwrap_of_a_copy_or_a_temporary_compiles(request, tmp_path, compiler, src):
    _need(request, compiler)
    comp, ll, _ = _compile(compiler, tmp_path, "unwrap_ok", src)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused it:\n{out}"


_TOKEN = """\
struct Token
    n: i64

impl Drop for Token
    fn drop(self: @&Token)
        pass

enum Slot
    Full(Token)
    Empty

fn eat(t: Token) -> i64
    t.n

fn make() -> Option<Token>
    Some(Token { n: 1 })

fn make_slot() -> Option<Slot>
    Some(Slot.Full(Token { n: 1 }))

"""

# name -> (program with `^` at the diagnostic, message).  No row imports
# ritzlib: the built-in carrier's `unwrap_or` moves what the imported one does.
MOVES = {
    "borrowed_carrier": (
        _TOKEN + "fn take(o: @Option<Token>) -> i64\n    let t = ^o.unwrap_or(Token { n: 2 })\n    t.n\n\n"
        "pub fn main() -> i32\n    0\n", "cannot move out of a reference"),
    "default_used_after": (
        _TOKEN + "pub fn main() -> i32\n    let d = Token { n: 2 }\n    let t = make().unwrap_or(d)\n"
        "    (t.n - ^d.n) as i32\n", Prefix("use of moved value: `d` (moved at ")),
    "matched_payload_used_after": (
        _TOKEN + "pub fn main() -> i32\n    match make_slot().unwrap()\n        Full(t) =>\n"
        "            let n: i64 = eat(t)\n            (n - ^t.n) as i32\n        Empty => 1\n",
        Prefix("use of moved value: `t` (moved at ")),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ALL_COMPILERS)
def test_what_unwrap_or_and_a_match_moved_is_gone(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, MOVES)
