"""Names a file may use, in two places a compiler can miss (LANGUAGE_SPEC §15.1).

A generic's body is judged where it is written, whether or not its file
instantiates it: a name an import hides, and a name nothing declares, are
errors at the use, once each.  And `pub import c { X }` re-exports X alone:
c's other names reach an importer through neither `import b` nor
`import b { … }`, and the hint names c, where the name is.

Over test_import_private.py's chain (main imports b, b imports c), on all
three compilers.
"""

import pytest
from test_import_private import COMPILERS, _compile, _hidden
from test_import_selective_list import _unlisted

pytestmark = pytest.mark.integration

GENERIC_UNLISTED = """\
import c { CS }

fn f<T>(n: T) -> CS
    let e = CE.A
    CS { x: c_val() }

pub fn main() -> i32
    0
"""

GENERIC_HIDDEN = """\
import b

fn f<T>(n: T) -> i32
    let h = CE.A
    match h
        CE.A => c_val()
        CE.B(k) => C_K

pub fn main() -> i32
    0
"""

GENERIC_UNKNOWN = """\
import b

fn f<T>(n: T) -> i32
    let h = nowhere_at_all
    nowhere.x = 1
    match n
        Nope.A => 1
        _ => mod.b_val()
    no_such_fn(nobody.y, f)

pub fn main() -> i32
    0
"""

# A method of a generic impl, with a print placeholder among its uses.
GENERIC_METHOD = """\
import b

struct Box<T>
    v: T

impl<T> Box<T>
    fn hidden(self: @Box<T>) -> i32
        print("{C_K}\\n")
        c_val()

    fn unknown(self: @Box<T>) -> i32
        nowhere_at_all

pub fn main() -> i32
    0
"""

GENERIC_INSTANTIATED = """\
import b

fn f<T>(n: T) -> i32
    c_val()

pub fn main() -> i32
    f<i32>(1) + f<i64>(2)
"""

# Each binder and type parameter has a hidden fn's or type's name (a const's no
# local may take), and every use is the local's.
GENERIC_SHADOWED = """\
import b

struct Box<CS>
    v: CS

impl<CS> Box<CS>
    fn get(self: @Box<CS>, c_val: i32) -> i32
        c_val + sizeof(CS) as i32

fn f<CE>(c_val: i32, n: CE) -> i32
    var total: i32 = c_val + sizeof(CE) as i32
    for c_cs in 0..3
        total += c_cs as i32
    let (c_cs, c_cg) = (1, 2)
    total += (c_cs + c_cg) as i32
    match Some(total)
        Some(CA) => CA
        None => 0

pub fn main() -> i32
    0
"""

# What a template may name without an import of its own: a builtin, its own
# file's items, a type parameter's method, and a variant.
GENERIC_KNOWN = """\
import b

trait Sized
    fn size(self: @Self) -> i32

enum Own
    One
    Two(i32)

const OWN_K: i32 = 4
var own_count: i32 = 0

fn helper<T>(n: T) -> Option<i32>
    Some(OWN_K)

fn f<T: Sized>(n: @T, g: fn(i32) -> i32) -> i32
    own_count = own_count + 1
    let o: Own = if n.size() > 2 then Own.One else Own.Two(3)
    print("{own_count} {OWN_K}\\n")
    let s: Span<u8> = Span.empty()
    match o
        Own.One => g(b_val())
        Two(k) => k + helper<i64>(1).unwrap_or(0) + s.len as i32

pub fn main() -> i32
    0
"""

# `b` of `a < b < c` is written once, though both comparisons read it.
CHAIN = """\
import b

fn f<T>(n: T) -> bool
    0 < c_val() < C_K

pub fn main() -> i32
    0
"""

B_REEXPORTS_SOME = """\
pub import c {{ c_val, CS, CU, CSA }}

pub const B_K: i32 = 3

pub fn b_val() -> i32
    c_val()
"""

REEXPORT_PLAIN = """\
import b

pub fn main() -> i32
    C_K + B_K
"""

REEXPORT_LISTED = """\
import b { B_K }

pub fn main() -> i32
    C_K + B_K
"""

# c_val is b's to list; C_K is not.
REEXPORT_LISTABLE = """\
import b { B_K }

pub fn main() -> i32
    c_val() + B_K
"""

REEXPORT_KEEPS_PLAIN = """\
import b

fn keep(s: CSA) -> CSA
    s

pub fn main() -> i32
    match CU.from(2)
        Some(u) => if u == CU.High then c_val() + CS.make().get() else CS_make().x
        None => keep(CS { x: 1 }).x
"""

REEXPORT_KEEPS_LISTED = REEXPORT_KEEPS_PLAIN.replace(
    "import b\n", "import b { c_val, CS, CU, CSA }\n")

# d reaches main through c's whole `pub import`, behind b's plain import of
# c: the nearest module that defines d_val is c.
D = """\
pub fn d_val() -> i32
    3
"""

C_REEXPORTS_D = """\
pub import d
"""

REEXPORT_BEHIND_PLAIN = """\
import b

pub fn main() -> i32
    d_val()
"""


def _main_with(tmp_path, monkeypatch, compiler, main_src, b_src=None, c_src=None):
    """`_compile` with b (and c) replaced."""
    import test_import_private as chain
    if b_src is not None:
        monkeypatch.setattr(chain, "B", b_src)
    if c_src is not None:
        monkeypatch.setattr(chain, "C", c_src)
    return _compile(compiler, tmp_path, False, main_src)



@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generic_body_uses_only_listed_names(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_UNLISTED)
    assert rc != 0
    assert errors == [_unlisted(4, 13, "CE", "c"), _unlisted(5, 13, "c_val", "c")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generic_body_uses_no_name_behind_a_plain_import(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_HIDDEN)
    assert rc != 0
    assert errors == [_hidden(4, 13, "CE"), _hidden(6, 9, "CE"),
                      _hidden(6, 17, "c_val"), _hidden(7, 9, "CE"),
                      _hidden(7, 20, "C_K")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generic_body_names_nothing_undeclared(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_UNKNOWN)
    assert rc != 0
    assert errors == [
        "main.ritz:4:13: Unknown identifier: nowhere_at_all",
        "main.ritz:5:5: Unknown identifier: nowhere",
        "main.ritz:7:9: Unknown enum: Nope",
        "main.ritz:8:14: `mod.b_val`: there is no `module.item` access "
        "(LANGUAGE_SPEC §15.3). Imported names share one namespace, so write `b_val`",
        "main.ritz:9:5: Unknown function: no_such_fn",
        "main.ritz:9:16: Unknown identifier: nobody",
        "main.ritz:9:26: `f` is generic, so it can't be used as a value: call it",
    ]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_method_of_a_generic_impl_is_judged(tmp_path, compiler):
    """A hidden name stops the compile before the unknown ones are looked for."""
    hidden = [_hidden(8, 15, "C_K"), _hidden(9, 9, "c_val")]
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_METHOD)
    assert rc != 0
    assert errors == hidden

    unhidden = GENERIC_METHOD.replace("{C_K}", "").replace("c_val()", "1")
    rc, errors = _compile(compiler, tmp_path, False, unhidden)
    assert rc != 0
    assert errors == ["main.ritz:12:9: Unknown identifier: nowhere_at_all"]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_instantiated_generic_is_reported_once(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_INSTANTIATED)
    assert rc != 0
    assert errors == [_hidden(4, 5, "c_val")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_comparison_chains_middle_is_reported_once(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, CHAIN)
    assert rc != 0
    assert errors == [_hidden(4, 9, "c_val"), _hidden(4, 19, "C_K")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_local_or_type_param_of_a_hidden_name_is_its_own(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_SHADOWED)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_a_generic_body_may_name(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, GENERIC_KNOWN)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("main_src", [REEXPORT_PLAIN, REEXPORT_LISTED],
                         ids=["plain", "listed"])
def test_a_listed_reexport_leaves_the_rest_undefined(tmp_path, monkeypatch, compiler, main_src):
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, main_src, B_REEXPORTS_SOME)
    assert rc != 0
    assert errors == [_hidden(4, 5, "C_K")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_listed_reexport_is_the_modules_to_list(tmp_path, monkeypatch, compiler):
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, REEXPORT_LISTABLE, B_REEXPORTS_SOME)
    assert rc != 0
    assert errors == [_unlisted(4, 5, "c_val", "b")]


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("main_src", [REEXPORT_KEEPS_PLAIN, REEXPORT_KEEPS_LISTED],
                         ids=["plain", "listed"])
def test_a_listed_reexport_passes_its_list_on(tmp_path, monkeypatch, compiler, main_src):
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, main_src, B_REEXPORTS_SOME)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_hint_names_the_nearest_module_that_defines_it(tmp_path, monkeypatch, compiler):
    (tmp_path / "d.ritz").write_text(D)
    b_src = "import c\n\npub fn b_val() -> i32\n    d_val()\n"
    rc, errors = _main_with(tmp_path, monkeypatch, compiler, REEXPORT_BEHIND_PLAIN,
                            b_src, C_REEXPORTS_D)
    assert rc != 0
    assert errors == [_hidden(4, 5, "d_val")]
