"""Two modules may each declare a private item of one name (LANGUAGE_SPEC
§15.2): an array const, a scalar const, a fn, a struct with a method and an
enum, and each file's code reaches its own.

ritz1 once resolved the importer's own `const WORDS: [3]StrView` to an
import's private `[2]` one, so `for w in WORDS` read past its end; packages
renamed private helpers and types (`Slot`) to dodge the collision.

Each module checks every one of its names and returns a bitmask of the
wrong ones, so a failure names what resolved to the other module's item.
Every case runs ritz0 and both ritz1 binaries, compiles each file to its own
object as build.py does, links and runs.
"""

import pytest

from test_private_const_no_clash import COMPILERS, _run, _write

pytestmark = pytest.mark.integration


def _module(words, k, field, payload, helper):
    """The names every module declares privately, with different shapes,
    and `fn check() -> i32`: 0 when each name is this module's own."""
    word_list = ", ".join(f'"{w}"' for w in words)
    total = sum(len(w) for w in words)
    return f"""\
const WORDS: [{len(words)}]StrView = [{word_list}]
const K: i32 = {k}

struct Slot
    pad: [{len(words)}]i64
    {field}: i32

impl Slot
    fn get(self: @Slot) -> i32
        self.{field}

enum Kind
    Empty
    Full({payload})

fn helper() -> i32
    {helper}

fn check() -> i32
    var bad: i32 = 0
    var n: i64 = 0
    for w in WORDS
        n = n + w.len
    if n != {total}
        bad = bad + 1
    if K != {k}
        bad = bad + 2
    if helper() != {helper}
        bad = bad + 4
    let s: Slot = Slot {{ pad: [0; {len(words)}], {field}: K }}
    if s.get() != {k}
        bad = bad + 8
    let kind: Kind = Kind.Full({k})
    match kind
        Kind.Full(v) =>
            if v as i32 != {k}
                bad = bad + 16
        Kind.Empty => bad = bad + 16
    bad
"""


def _lib(fn, *shape):
    return _module(*shape) + f"\npub fn {fn}() -> i32\n    check()\n"


OTHER = _lib("check_other", ["a", "bb"], 100, "x", "i64", 1000)
SIBLING = _lib("check_sibling", ["q", "rr", "sss", "tttt"], 50, "y", "u8", 4000)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_importers_private_names_are_its_own(compiler, tmp_path):
    """The ticket's program: main lists only `check_other` and declares
    every name again, its array one element longer."""
    main = (_module(["ccc", "dddd", "eeeee"], 7, "z", "i32", 20000)
            + "\nfn main() -> i32\n    check() + check_other() * 32\n")
    _write(tmp_path, {"other": OTHER, "t": "import other { check_other }\n\n" + main})
    assert _run(compiler, tmp_path, ["other", "t"]) == 0


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_imports_private_names_are_their_own(compiler, tmp_path):
    """Two imports declare them, one importing the other; main declares none."""
    _write(tmp_path, {
        "other": OTHER,
        "sibling": "import other { check_other }\n\n" + SIBLING,
        "t": "import other { check_other }\nimport sibling { check_sibling }\n\n"
             "fn main() -> i32\n    check_other() + check_sibling() * 32\n"})
    assert _run(compiler, tmp_path, ["other", "sibling", "t"]) == 0
