"""A range's bounds are read like any operand (LANGUAGE_SPEC §13.2): a bound that
reads a moved value is refused, in a `for` and in a slice, on all three compilers.
What a `for`'s bounds compute, and the drop of a temporary in one, is
ritz0/test/test_for_range_bounds_once.ritz.
"""

import re

import pytest

from test_ref_into_value import COMPILERS, _compile

# name -> (the statement on line 10, the column of its use of `v`, which `eat` took)
BOUNDS = {
    "for_end": ("for i in 0..v.len()\n        t += 1", 17),
    "for_start": ("for i in v.len()..9\n        t += 1", 14),
    "slice_end": ("t = w[0..v.len()].len", 14),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(BOUNDS))
def test_a_bound_reading_a_moved_value_is_refused(compiler, name, tmp_path):
    stmt, col = BOUNDS[name]
    src = ("import ritzlib.gvec\n\nfn eat(v: Vec<i64>) -> i64\n    v.len()\n\npub fn main() -> i32\n"
           "    let v: Vec<i64> = vec_new<i64>()\n    var t: i64 = eat(v)\n    let w: Vec<i64> = vec_new<i64>()\n"
           f"    {stmt}\n    t as i32\n")
    comp, _ll, _ = _compile(compiler, tmp_path, name, src)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} accepted {name}"
    assert re.search(rf"main\.ritz:10:{col}: (error: )?use of moved value: `v`", out), out
