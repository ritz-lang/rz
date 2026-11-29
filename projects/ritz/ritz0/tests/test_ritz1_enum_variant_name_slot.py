"""ritz1: a bare unit variant in a builtin enum's payload slot takes that
enum's type, not a same-named variant of another enum (AGAST #5077).

`Ok(None)` in a `Result<Option<i64>, i32>` builds `%Option$i64` for the payload
but named its store type from `variant_payload_aggregate`'s bare-variant guess.
With a fieldless enum declaring `None` (buddhafinger's `NumberMode`), that
guess was the fieldless enum, so the emitter wrote

    store %NumberMode <Option$i64 value>

which clang rejects ("expected '%NumberMode'").  The builtin slot's declared
payload type is the register's; `emit_payload_into_slot` built the value in it.

Every program exits 42 under ritz0 (the oracle) and must under ritz1.
"""

import pytest

from test_ritz1_qualified_variant_ctor import EXPECTED, _run

PROGRAMS = {
    # `Ok(None)` over `Option<i64>`, with a fieldless enum that declares a
    # `None` variant of its own beside it.
    "ok_none_beside_fieldless_enum": """\
import ritzlib.option
import ritzlib.result

enum NumberMode
    None
    Absolute
    Relative
    Hybrid

fn stat(has: bool) -> Result<Option<i64>, i32>
    if not has
        return Err(7)
    Ok(None)

pub fn main() -> i32
    let m: NumberMode = NumberMode.Absolute
    if m == NumberMode.Absolute
        match stat(true)
            Ok(o) => match o
                Some(v) => return v as i32
                None => return 42
            Err(e) => return e
    return 1
""",
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz0_is_the_oracle(tmp_path, name):
    assert _run("ritz0", tmp_path, name, PROGRAMS[name]) == EXPECTED


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz1_takes_the_slots_enum(ritz1_bin, tmp_path, name):
    assert _run("ritz1_bootstrap", tmp_path, name, PROGRAMS[name]) == EXPECTED
