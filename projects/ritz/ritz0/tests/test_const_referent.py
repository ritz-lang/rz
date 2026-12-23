"""`@K` of a `const` is judged as `@g` of a module `var` is, on all three compilers.

A const's name has its declared type (LANGUAGE_SPEC §13.2-13.4, LARB R1), so
`@K` fits a slot for exactly that type, a `[4]u8` also a `[u8]` view, and a bare
`K` no reference slot.  A slot that takes another type would read the const's
bytes as that type: `@K` in an `@Span<u8>` read them as a `{ ptr, len }`.

ritz0 is the oracle: each REFUSED row names the place and words all three
compilers print, and nothing else.
"""

import re

import pytest
from test_ref_into_value import _compile, _emit, _run

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]
_FOUND = r"main\.ritz:(\d+:\d+): (?:error: )?(.*)"

OTHER_TYPE = "a reference to one type doesn't fit a reference to another: cast it with `as`"
BY_VALUE = "`@x` doesn't fit a by-value slot: drop the `@`"
INTO_REF = "a value doesn't fit a reference slot: write `@x` to borrow it"
ELEMENT = "an array only fits a slot of the same element type: write a loop to convert it"


def _misfit(fn, n, param, declared):
    """A struct parameter given `@K`, in the words naming both types."""
    return (f"argument {n} of `{fn}` has the wrong type: parameter `{param}` is declared "
            f"`{declared}` but its argument is a `@[4]u8`")

_HEAD = """import ritzlib.span { Span }
import ritzlib.strview { StrView }

struct P
    x: i32
    y: i32

struct H
    r: @P

const K: [4]u8 = [1, 2, 3, 4]
const N: i32 = 7
const T: P = P { x: 1, y: 2 }
const A: [2]P = [P { x: 1, y: 2 }, P { x: 3, y: 4 }]
const S: StrView = "abcd"
var g: [4]u8 = [1, 2, 3, 4]

"""
# The line of a row's first line.
_L = _HEAD.count("\n") + 1


def _call(slot, arg):
    """`h(arg)` with `h(s: slot)`; `arg` starts at 5:7 of the row."""
    return f"fn h(s: {slot})\n    pass\n\nfn f()\n    h({arg})\n"


# name -> (the program after _HEAD, the error's line:col counted from _L, its words)
REFUSED = {
    # A const array in a slot for something else: argument, `let`, method argument, return, field.
    "span_param": (_call("@Span<u8>", "@K"), "5:7", _misfit("h", 1, "s", "@Span$u8")),
    "struct_param": (_call("@P", "@K"), "5:7", _misfit("h", 1, "s", "@P")),
    "span_let": ("fn f()\n    let s: @Span<u8> = @K\n", "2:24", OTHER_TYPE),
    "span_method": ("fn f(v: [u8]) -> bool\n    v.eq(@K)\n", "2:10", _misfit("eq", 2, "other", "@Span$u8")),
    "returned": ("fn f() -> @P\n    @K\n", "2:5", OTHER_TYPE),
    "field": ("fn f()\n    let h = H { r: @K }\n", "2:20", OTHER_TYPE),
    # An array of another N or T, and its element's own type: `@K[0]` points at that.
    "another_length": (_call("*[3]u8", "@K"), "5:7", OTHER_TYPE),
    "another_element": (_call("@[4]i8", "@K"), "5:7", OTHER_TYPE),
    "element_pointer": (_call("*u8", "@K"), "5:7", OTHER_TYPE),
    "element_view": (_call("[i32]", "@K"), "5:7", ELEMENT),
    "element_of_it": (_call("@i32", "@K[1]"), "5:7", OTHER_TYPE),
    # A module `var`'s N counts as a const's does.
    "global_length": (_call("*[3]u8", "@g"), "5:7", OTHER_TYPE),
    # By value, and a value where a reference goes.
    "array_by_value": (_call("[4]u8", "@K"), "5:7", BY_VALUE),
    "struct_by_value": (_call("P", "@T"), "5:7", BY_VALUE),
    "scalar_by_value": (_call("i32", "@N"), "5:7", BY_VALUE),
    "text_by_value": (_call("StrView", "@S"), "5:7", BY_VALUE),
    "bare_array": (_call("@[4]u8", "K"), "5:7", INTO_REF),
    "bare_struct": (_call("@P", "T"), "5:7", INTO_REF),
    "bare_scalar": (_call("@i32", "N"), "5:7", INTO_REF),
    # A struct const's field, and a scalar const.
    "field_of_an_element": (_call("@u8", "@A[1].x"), "5:7", OTHER_TYPE),
    "scalar_referent": (_call("@i64", "@N"), "5:7", OTHER_TYPE),
}

# Every slot a const fits; main returns 0 when each reads the const's own bytes.
FITS = """fn sum(s: [u8]) -> i64
    var n: i64 = 0
    for b in s
        n = n + b as i64
    n

fn third(s: @[4]u8) -> u8
    s[2]

fn third_raw(s: *[4]u8) -> u8
    s[2]

fn first(s: *u8) -> u8
    *s

fn y_of(p: @P) -> i32
    p.y

fn last_y(ps: [P]) -> i32
    ps[1].y

pub fn main() -> i32
    if sum(@K) != 10
        return 1
    if third(@K) != 3 or third_raw(@K) != 3
        return 2
    if first(@K[0]) != 1
        return 3
    if y_of(@T) != 2 or y_of(@A[1]) != 4 or last_y(@A) != 4
        return 4
    let view: [u8] = @K
    if view.len != 4
        return 5
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_const_in_another_type_s_slot_is_refused(request, tmp_path, compiler):
    # One table test per compiler (docs/TESTING.md, "What a ritz0 pytest case
    # costs"): a failure still names its own row.
    request.getfixturevalue("ritz1_bin")
    bad = []
    for name, (body, at, words) in sorted(REFUSED.items()):
        src = _HEAD + body + "\npub fn main() -> i32\n    0\n"
        comp, _, _ = _compile(compiler, tmp_path, name, src)
        out = comp.stdout + comp.stderr
        line, col = (int(n) for n in at.split(":"))
        want = [(f"{_L + line - 1}:{col}", words)]
        if comp.returncode == 0 or re.findall(_FOUND, out) != want:
            bad.append(f"{name}: wanted {want}, got:\n{out}")
    assert not bad, f"{compiler}:\n" + "\n".join(bad)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_const_fits_its_own_type(request, tmp_path, compiler):
    request.getfixturevalue("ritz1_bin")
    assert _run(compiler, tmp_path, "fits", _HEAD + FITS) == 0


# Each file has its own private K, and `@K` is that file's: the importer's
# compile judges its instance of y_plus by pair.ritz's K.
_MODULE = """struct Pair
    x: i32
    y: i32

const K: Pair = Pair { x: 1, y: 2 }

pub fn y_of(p: @Pair) -> i32
    p.y

pub fn y_plus<X>(x: X) -> i32
    y_of(@K) + x as i32
"""
_IMPORTER = """import pair { y_plus }

const K: [4]u8 = [1, 2, 3, 4]

fn third(s: @[4]u8) -> u8
    s[2]

pub fn main() -> i32
    y_plus<i64>(1) + third(@K) as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_private_const_is_its_own_file_s(request, tmp_path, compiler):
    request.getfixturevalue("ritz1_bin")
    (tmp_path / "pair.ritz").write_text(_MODULE)
    main = tmp_path / "main.ritz"
    main.write_text(_IMPORTER)
    for path in (main, tmp_path / "pair.ritz"):
        ll = path.with_suffix(".ll")
        comp = _emit(compiler, path, ll, tmp_path)
        assert comp.returncode == 0 and ll.exists(), comp.stdout + comp.stderr
