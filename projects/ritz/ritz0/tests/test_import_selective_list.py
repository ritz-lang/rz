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

# A listed alias is a use of the alias, not of the type it names.
MAIN_LISTED_ALIAS = """\
import c { CGA, CSA, c_cg, c_cs }

fn keep(s: CSA, g: CGA) -> CSA
    let t: CSA = s
    let h: CGA = g
    pick(t, h)

fn pick(t: CSA, h: CGA) -> CSA
    t

pub fn main() -> i32
    let s: CSA = keep(c_cs(), c_cg())
    s.x
"""

# A bare `None` is Option's, not the variant of an enum the list leaves out
# (d's DF), even where that is the one enum declaring it the file could see
# through its imports (e's EF declares it too, behind d's plain import).
D_ENUM = """\
import e

pub enum DF
    Kill
    None

pub fn d_val() -> i32
    e_val()
"""

E_ENUM = """\
pub enum EF
    None
    Stop

pub fn e_val() -> i32
    3
"""

MAIN_BARE_NONE = """\
import ritzlib.option { Option }
import d { d_val }

fn pick(n: i32) -> Option<i32>
    if n == 0
        return Some(d_val())
    None

pub fn main() -> i32
    match pick(1)
        Some(v) => v
        None => 0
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
def test_a_listed_alias_does_not_use_the_type_it_names(tmp_path, compiler):
    """`CSA` and `CGA` are listed; `CS` and `CG`, which they name, are not."""
    rc, errors = _compile(compiler, tmp_path, False, MAIN_LISTED_ALIAS)
    assert (rc, errors) == (0, [])


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bare_variant_is_not_an_unlisted_enums(tmp_path, compiler):
    """lx's sched.ritz: `import lib.proc { NextRun, RunKind }` and a bare
    `None`, which lib.proc's unlisted SigFate also declares."""
    (tmp_path / "d.ritz").write_text(D_ENUM)
    (tmp_path / "e.ritz").write_text(E_ENUM)
    rc, errors = _compile(compiler, tmp_path, False, MAIN_BARE_NONE)
    assert (rc, errors) == (0, [])
