"""A selective import brings in only its list (LANGUAGE_SPEC §15.1).

`import c { C_K }` makes `C_K` visible and nothing else of c's: a use of an
unlisted name is an error at the use, with the list as its hint:

    main.ritz:4:5: `c_val` is undefined: `c` declares it; add it to the file's `import c { … }`

lxk used lib.layout's PC_CPU and PC_CUR with neither in its list, and every
compiler took them.  Over test_import_private.py's chain (main imports b, b
imports c), on all three compilers.
"""

import pytest
from test_import_private import COMPILERS, _compile

pytestmark = pytest.mark.integration

# An unlisted const and an unlisted fn: only the fn is used unlisted.
MAIN_UNLISTED = """\
import c { C_K }

pub fn main() -> i32
    c_val() + C_K
"""

# `CS.make()` names CS, and `CS_make()` is its method by its mangled name.
MAIN_UNLISTED_TYPE = """\
import c { c_val }

pub fn main() -> i32
    CS.make().x + CS_make().x + c_val()
"""

# A type behind `@` in a signature is a use of its name.
MAIN_UNLISTED_REF = """\
import c { c_val }

fn read(s: @CS) -> i32
    s.x

pub fn main() -> i32
    c_val()
"""

# A listed type brings its methods, and a listed `enum: u8` its `from`.
MAIN_LISTED_TYPE = """\
import c { CS, CU }

pub fn main() -> i32
    match CU.from(2)
        Some(u) => if u == CU.High then CS.make().x + CS_make().get() else 1
        None => 2
"""

# A list may name what its module re-exports (b `pub import`s c).
MAIN_LISTS_A_REEXPORT = """\
import b { b_val, c_val }

pub fn main() -> i32
    b_val() + c_val()
"""

# What a module re-exports is left out of its list as its own names are.
MAIN_UNLISTED_REEXPORT = """\
import b { b_val }

pub fn main() -> i32
    b_val() + C_K
"""

# A plain import of the same module brings in all of it.
MAIN_PLAIN_AND_LISTED = """\
import c { C_K }
import c

pub fn main() -> i32
    c_val() + C_K
"""

# `d` aliases a struct and a generic struct's instance.
D = """\
pub struct DPlain
    x: i32

pub struct DBox<T>
    v: T

pub type DP = DPlain
pub type DB = DBox<i32>

pub fn d_plain() -> DP
    DPlain { x: 2 }

pub fn d_box() -> DB
    DBox<i32> { v: 3 }
"""

# A listed alias names its target wherever it is written, unlisted as it is.
MAIN_LISTED_ALIAS = """\
import d { DP, DB, d_plain, d_box }

fn get(b: @DB) -> i32
    b.v

fn plain() -> DP
    d_plain()

fn read(p: DP) -> i32
    p.x

pub fn main() -> i32
    let p: DP = plain()
    let b: DB = d_box()
    read(p) + get(@b) - 5
"""

# Written by its own name, the alias's target is a use of it.
MAIN_ALIAS_TARGET_BY_NAME = """\
import d { DP, d_plain }

pub fn main() -> i32
    let p: DP = d_plain()
    let q: DPlain = d_plain()
    p.x - q.x
"""

# `e` and the `f` it imports each declare an enum with a `None` variant.
E = """\
import f

pub enum EFate
    Kill
    None

pub fn e_val() -> i32
    f_val()
"""

F = """\
pub enum FMode
    On
    None

pub fn f_val() -> i32
    0
"""

# An enum left out of the list is not one whose variants a bare name is.
MAIN_BARE_CARRIER_BESIDE_UNLISTED_ENUM = """\
import ritzlib.option { Option }
import e { e_val }

fn pick(n: i32) -> Option<i32>
    if n == 0
        return Some(n)
    None

pub fn main() -> i32
    match pick(e_val())
        Some(_) => 1
        None => 0
"""


def _unlisted(line, col, name, module):
    return (f"main.ritz:{line}:{col}: `{name}` is undefined: `{module}` declares "
            f"it; add it to the file's `import {module} {{ … }}`")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_name_left_out_of_the_list_is_undefined(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, MAIN_UNLISTED)
    assert rc != 0
    assert errors == [_unlisted(4, 5, "c_val", "c")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_type_left_out_of_the_list_hides_its_methods(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, MAIN_UNLISTED_TYPE)
    assert rc != 0
    assert errors == [_unlisted(4, 5, "CS", "c"), _unlisted(4, 19, "CS_make", "c")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_list_takes_what_its_module_reexports(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, True, MAIN_LISTS_A_REEXPORT)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_reexport_left_out_of_the_list_is_undefined(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, True, MAIN_UNLISTED_REEXPORT)
    assert rc != 0
    assert errors == [_unlisted(4, 15, "C_K", "b")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_plain_import_beside_a_list_brings_in_everything(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, MAIN_PLAIN_AND_LISTED)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_listed_type_brings_its_methods_and_from(tmp_path, compiler):
    rc, errors = _compile(compiler, tmp_path, False, MAIN_LISTED_TYPE)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_type_behind_a_ref_left_out_of_the_list_is_undefined(tmp_path, compiler):
    """ritz1 reports a signature's type at the fn, ritz0 at the type."""
    rc, errors = _compile(compiler, tmp_path, False, MAIN_UNLISTED_REF)
    assert rc != 0
    assert errors and all(e.startswith("main.ritz:3:") and "`CS` is undefined: `c` declares it" in e
                          for e in errors), errors


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_listed_alias_brings_its_target(tmp_path, compiler):
    (tmp_path / "d.ritz").write_text(D)
    rc, errors = _compile(compiler, tmp_path, False, MAIN_LISTED_ALIAS)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_alias_target_written_by_name_is_a_use_of_it(tmp_path, compiler):
    """ritz1 reports a let's type at the let, ritz0 at the type."""
    (tmp_path / "d.ritz").write_text(D)
    rc, errors = _compile(compiler, tmp_path, False, MAIN_ALIAS_TARGET_BY_NAME)
    assert rc != 0
    assert errors and all(e.startswith("main.ritz:5:") and "`DPlain` is undefined: `d` declares it" in e
                          for e in errors), errors


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bare_carrier_is_not_an_unlisted_enums_variant(tmp_path, compiler):
    (tmp_path / "e.ritz").write_text(E)
    (tmp_path / "f.ritz").write_text(F)
    rc, errors = _compile(compiler, tmp_path, False, MAIN_BARE_CARRIER_BESIDE_UNLISTED_ENUM)
    assert (rc, errors) == (0, [])
