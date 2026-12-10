"""AGAST #5753: a bare `None` in an Option slot is Option's, whatever user
enums also declare `None` (LANGUAGE_SPEC §10.2, a carrier's constructor).

Iris's `Effect.None` beside ritzlib's `FileKind.None` made ritz0 refuse
`var at: Option<i64> = None` as "ambiguous enum variant 'None'": the
emitter's `var` and assignment paths checked the variant with no slot, so
the carrier exception never applied.  `let` passed its slot already.  ritz1
always took it.

One program per slot shape: `var`, `let`, an assignment, each in a plain fn
and in a generic impl's method.
"""

import pytest
from test_ritz1_builtin_struct_shadow import _run_pkg

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HEAD = """\
import ritzlib.option { Option }

enum Effect
    None
    Close

enum FileKind
    None
    File

struct U<M>
    m: M

"""

# name: the slot statement, which leaves `at` an Option<i64> that is None.
SLOTS = {
    "var": "var at: Option<i64> = None",
    "let": "let at: Option<i64> = None",
    "assign": "var at: Option<i64> = Some(1)\n        at = None",
}


def _program(slot: str) -> str:
    in_method = slot
    in_fn = slot.replace("\n        ", "\n    ")
    return HEAD + (
        "impl<M> U<M>\n"
        "    fn pick(self: @U<M>) -> Option<i64>\n"
        f"        {in_method}\n"
        "        at\n\n"
        "fn plain() -> Option<i64>\n"
        f"    {in_fn}\n"
        "    at\n\n"
        "pub fn main() -> i32\n"
        "    let u: U<u8> = U { m: 1 }\n"
        "    let e: Effect = Effect.Close\n"
        "    let f: FileKind = FileKind.File\n"
        "    (u.pick().unwrap_or(3) + plain().unwrap_or(4) - 7) as i32\n"
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(SLOTS))
def test_bare_none_in_option_slot_is_options(tmp_path, compiler, name):
    assert _run_pkg(compiler, tmp_path, name, _program(SLOTS[name])) == 0
