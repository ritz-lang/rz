#!/usr/bin/env python3
"""An array type's length is 0 to 2147483647 however it is written
(LANGUAGE_SPEC §3.3): a literal in any base, or a constant expression. One
outside that is refused at its `[`, in the words an array fill's count uses,
never folded to another length: `[0x100000010]u8` is not 16 bytes.
"""

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _ids, _main

# Each test's rows share one compile (batching.py).
pytestmark = [pytest.mark.integration, pytest.mark.batched]

OUT_OF_RANGE = {
    "hex field": "struct S\n    b: ^[0x100000010]u8\n",
    "decimal pointer array": "fn f() -> i32\n    var x: i32 = 0\n    var ps: ^[2147483648]*i32\n    0\n",
    "expression": "const BIG: i64 = 0x40000000\n\nfn f() -> i32\n    var b: ^[BIG * 2]u8\n    0\n",
    "negative": "fn f() -> i32\n    var b: ^[0 - 1]u8\n    0\n",
}


@pytest.mark.parametrize("name", _ids(OUT_OF_RANGE))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_length_out_of_range_is_refused_at_its_bracket(tmp_path, compiler, name):
    _assert_refused(compiler, tmp_path, name, _main(OUT_OF_RANGE[name], "    0\n"),
                    "array length is out of range (it must be 0 to 2147483647)")
