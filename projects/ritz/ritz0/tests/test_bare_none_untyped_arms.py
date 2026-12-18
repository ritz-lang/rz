"""A bare `None` / `Ok(..)` / `Err(..)` arm of an untyped if or match is the
carrier another arm builds, whatever user enums declare the name (LANGUAGE_SPEC
§10 "Bare variants"; ritz1's users_variant_wins).  The positive cases run in
the matrix, ritz0/test/test_bare_none_untyped.ritz.  These pin the rule's
edges: with no arm naming a carrier the name is the user's, or ambiguous.
"""

import pytest

from test_ambiguous_enum_variant import _assert_located_error, _compile, _link_run

COMPILERS = ("ritz0", "ritz1_bootstrap")

TWO_NONES = """\
enum BodyKind
    None
    Text
enum FileKind
    None
    File
"""

MSG_NONE = ("ambiguous enum variant 'None': declared by enum 'BodyKind' and "
            "enum 'FileKind'; qualify it, e.g. 'BodyKind.None'")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_arms_naming_no_carrier_leave_none_ambiguous(tmp_path, compiler):
    program = TWO_NONES + (
        "pub fn main() -> i32\n"
        "    let k = if true then None else None\n"
        "    0\n"
    )
    comp, ll, src = _compile(compiler, tmp_path, "no_carrier", program)
    _assert_located_error(compiler, comp, ll, src, 8, 26, MSG_NONE)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_lone_bare_none_is_its_one_declarers(tmp_path, compiler):
    program = (
        "enum FileKind\n"
        "    None\n"
        "    File\n"
        "pub fn main() -> i32\n"
        "    let k = if true then None else FileKind.File\n"
        "    if k == FileKind.None then 7 else 1\n"
    )
    comp, ll, _ = _compile(compiler, tmp_path, "lone", program)
    assert comp.returncode == 0 and ll.exists(), comp.stdout[-2000:] + comp.stderr[-2000:]
    assert _link_run(compiler, tmp_path, "lone", [ll]) == 7
