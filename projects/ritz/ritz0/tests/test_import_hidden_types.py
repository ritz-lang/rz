"""A type an import hides is refused wherever a file writes it (LANGUAGE_SPEC §15.4).

A type's name is a use of it in a cast, a generic argument, a field, a payload
or an alias's target as much as in a `let`.  Each use is one error, at the name,
in source order.  Over test_import_private.py's chain (main imports b, b
imports c), on all three compilers.
"""

import re

import pytest
from test_import_generic_and_reexport import _main_with
from test_import_private import COMPILERS, _hidden

pytestmark = pytest.mark.integration

C = """\
pub struct CS
    x: i32

pub trait CT
    fn go(self: @Self) -> i32

pub type CA = i32

pub fn c_val() -> i32
    7
"""

# Every `^` is before a use.
USES = """\
import b
import ritzlib.gvec
import ritzlib.io
import ritzlib.memory
import ritzlib.option

struct Fields
    plain: ^CS
    pointer: **^CS
    borrow: @^CS
    array: [2]^CS
    to_array: *[2]^CS
    option: Option<^CS>
    callback: fn(*^CS, i32) -> *^CS
    pair: (i32, *^CS)

struct Generic<T>
    own: T
    other: *^CS

enum Payload
    One(^CS)
    Two(i32, *^CS)
    Named
        s: Option<^CS>

type Target = *^CS

const NOWHERE: *^CS = null
var g_one: *^CS = null
var g_some: [2]^CS
var g_cast: i64 = 0 as *^CS as i64

trait Takes
    fn take(self: @Self, s: *^CS) -> *^CS

struct Own
    n: i32

^impl CT for Own
    fn go(self: @Own) -> i32
        let p = 0 as *^CS
        1

extern fn outside(s: *^CS) -> i32

fn signature(s: [^CS], o: @Option<^CS>, f: fn(^CS) -> i32) -> Option<^CS>
    None

fn body<T>(n: T) -> i32
    let cast = 0 as *^CS
    let v = vec_new<^CS>()
    let o: Option<^CS> = None
    let both: *^CS = 0 as *^CS
    let f: fn(*^CS) -> i32 = null
    let lit = ^CS { x: ^c_val() }
    print("{^(0 as *CS) as i64}\\n")
    (sizeof(^CS) + sizeof([2]^CS)) as i32 + 0 as ^CA

pub fn main() -> i32
    0
"""

# Hidden names that are a type parameter's here, a use of an alias whose target
# the list leaves out, and a comparison that reads as a type's arguments.
NO_USES = """\
import c { CA, CSA, c_cs }
import ritzlib.option

struct Box<CS>
    v: CS
    o: Option<*CS>

enum Either<CS>
    Has(*CS)
    Not

trait Conv<CS>
    fn conv(self: @Self, s: *CS) -> *CS

impl<CS> Box<CS>
    fn get(self: @Box<CS>) -> *CS
        0 as *CS

fn f<CS>(n: *CS) -> *CS
    let o: Option<*CS> = None
    n as *CS

fn both(a: bool, b: bool) -> i32
    0

fn less(a: i32, c_val: i32, c: i32, d: i32) -> i32
    both(a as CA < c_val, c > d)

fn alias(s: CSA) -> *CSA
    let n = sizeof([2]CSA)
    let o: Option<CSA> = Some(s)
    0 as *CSA

pub fn main() -> i32
    0
"""

# An async fn's signature and body are judged as written, not as the future
# and poll fn they become: a trait's `async fn`, an impl's, an inherent async
# method, a generic async fn, and the fns an `await` names.
C_ASYNC = C + """
pub async fn c_go() -> i32
    3

pub fn c_tick() -> Option<i32>
    Some(4)
"""

ASYNC_USES = """\
import b
import ritzlib.option

trait Reads
    async fn read(self: @&Self, s: *^CS) -> Option<^CS>

struct R
    n: i32

impl Reads for R
    async fn read(self: @&R, s: *^CS) -> Option<^CS>
        let n: i32 = await ^c_go()
        None

impl R
    async fn bump(self: @&R) -> i32
        let p: *^CS = 0 as *^CS
        ^c_val() + await ^c_tick()

async fn run(s: *^CS) -> *^CS
    let v: ^CS = ^CS { x: await ^c_go() }
    let o: Option<^CS> = None
    0 as *^CS

async fn each<T>(t: T) -> i32
    await ^c_go() + sizeof(^CS) as i32

pub fn main() -> i32
    0
"""

# What is gated out for another target is never compiled.
GATED = """\
import b

[[target_os = "harland"]]
fn f(s: *CS, a: CA) -> i32
    let p = 0 as *CS
    c_val()

[[target_os = "harland"]]
struct Q
    s: CS

pub fn main() -> i32
    0
"""


def _marked(src):
    """`src` without its `^`s, and [(line, column, name)] for each."""
    spots = []
    lines = src.split("\n")
    for i, text in enumerate(lines):
        while "^" in text:
            col = text.index("^")
            text = text[:col] + text[col + 1:]
            name = re.match(r"\w+", text[col:])
            spots.append((i + 1, col + 1, name.group(0) if name else "CS"))
        lines[i] = text
    return "\n".join(lines), spots


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("imports", ["import b", "import b { b_val }"],
                         ids=["plain", "listed"])
def test_every_use_of_a_hidden_type_is_refused(tmp_path, monkeypatch, compiler, imports):
    src, spots = _marked(USES.replace("import b", imports, 1))
    b_src = "import c\n\npub fn b_val() -> i32\n    c_val()\n"
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, src, b_src, C)
    assert rc != 0
    # An impl of a hidden trait is refused at its `impl`; a placeholder's
    # names are located at the literal.
    at_print = src.split("\n").index('    print("{(0 as *CS) as i64}\\n")') + 1
    want = [_hidden(line, 11 if line == at_print else col, "CT" if name == "impl" else name)
            for line, col, name in spots]
    assert errors == want


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("imports", ["import b", "import b { b_val }"],
                         ids=["plain", "listed"])
def test_a_hidden_name_in_async_code_is_refused(tmp_path, monkeypatch, compiler, imports):
    src, spots = _marked(ASYNC_USES.replace("import b", imports, 1))
    b_src = "import c\n\npub fn b_val() -> i32\n    c_val()\n"
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, src, b_src, C_ASYNC)
    assert rc != 0
    assert errors == [_hidden(line, col, name) for line, col, name in spots]


# An imported async fn keeps its body, which names what its own file imports.
# b's text is a format string (test_import_private.py).
B_ASYNC = """\
import c

pub struct BR
    n: i32

impl BR
    pub async fn bump(self: @&BR) -> i32
        let p: *CS = 0 as *CS
        c_val() + await c_go()

pub async fn b_go() -> i32
    let s: CS = CS {{ x: await c_go() }}
    s.x + await c_tick()
"""

ASYNC_CALLER = """\
import b

pub fn main() -> i32
    var r: BR = BR { n: 0 }
    let n: i32 = await b_go() + await r.bump()
    if n == 17 then 0 else 1
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_async_body_is_judged_in_its_own_file(tmp_path, monkeypatch, compiler):
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, ASYNC_CALLER, B_ASYNC, C_ASYNC)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_type_param_or_a_listed_alias_is_no_use(tmp_path, monkeypatch, compiler):
    c_src = C + "\npub type CSA = CS\n\npub fn c_cs() -> CS\n    CS { x: 3 }\n"
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, NO_USES, None, c_src)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_item_gated_out_uses_nothing(tmp_path, monkeypatch, compiler):
    b_src = "import c\n\npub fn b_val() -> i32\n    c_val()\n"
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, GATED, b_src, C)
    assert (rc, errors) == (0, [])
