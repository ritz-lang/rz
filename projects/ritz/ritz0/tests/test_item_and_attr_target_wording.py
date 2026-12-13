"""A stray top-level token and a misplaced attribute read the same on every
compiler (AGAST #6406, self-hosting goal 3: same diagnostics).

Where no item can start, ritz0 said `Expected item, got CSTRING` (its token
enum's name) and ritz1 `cannot parse item starting at 'c"a"'; expected one
of: fn, pub, ...`; now both say ritz1's.  An attribute on an item kind it
does not take was `applies to struct items, not impl` on ritz0 and `applies
to struct items only` on ritz1; now both name the kind it was put on.
"""

import pytest
from test_ref_into_value import COMPILERS
from test_table_rows import Whole, assert_refusals

pytestmark = [pytest.mark.integration, pytest.mark.batched]

ITEM_STARTS = "fn, pub, extern, var, const, struct, import, impl, trait, enum, type, async, [["
# After `pub`, the keywords that can follow it.
AFTER_PUB = "fn, extern, var, const, struct, import, trait, enum, type, async"

STRUCT_P = "struct P\n    x: i32\n\n"
METHOD = "    fn f(self: @P) -> i32\n        0\n"

# `^` marks where the message is reported.
ROWS = {
    # No item starts here: a literal or an expression at top level.
    "cstring": ('^c"a"\n', f"cannot parse item starting at 'c\"a\"'; expected one of: {ITEM_STARTS}"),
    "int": ("^42u8\n", f"cannot parse item starting at '42u8'; expected one of: {ITEM_STARTS}"),
    "expr": ("^x + 1\n", f"cannot parse item starting at 'x'; expected one of: {ITEM_STARTS}"),
    "ident_pair": ("^foo bar\n", f"cannot parse item starting at 'foo bar'; expected one of: {ITEM_STARTS}"),
    "after_pub": ("pub ^42\n", f"unexpected '42'; expected one of: {AFTER_PUB}"),
    # A flag attribute on the wrong kind of item names the kind.
    "packed_on_impl": (f"{STRUCT_P}[[^packed]]\nimpl P\n{METHOD}",
                       "attribute 'packed' applies to struct items, not impl"),
    "inline_on_impl": (f"{STRUCT_P}[[^inline]]\nimpl P\n{METHOD}",
                       "attribute 'inline' applies to fn items, not impl"),
    "packed_on_fn": ("[[^packed]]\nfn g() -> i32\n    0\n",
                     "attribute 'packed' applies to struct items, not fn"),
    "test_on_struct": ("[[^test]]\nstruct Q\n    x: i32\n",
                       "attribute 'test' applies to fn items, not struct"),
    "inline_on_const": ("[[^inline]]\nconst K: i32 = 1\n",
                        "attribute 'inline' applies to fn items, not const"),
    "packed_on_extern_fn": ("[[^packed]]\nextern fn ext() -> i32\n",
                            "attribute 'packed' applies to struct items, not extern fn"),
    "packed_on_fn_alias": ("[[^packed]]\ntype F = fn(i32) -> i32\n",
                           "attribute 'packed' applies to struct items, not type"),
    # The valued attributes say it the same way.
    "callconv_on_struct": ('[[^callconv = "win64"]]\nstruct Q\n    x: i32\n',
                           "attribute 'callconv' applies to fn or extern fn or type items, not struct"),
    "target_os_on_extern_fn": ('[[^target_os = "linux"]]\nextern fn ext() -> i32\n',
                               "attribute 'target_os' applies to fn or struct or const or impl items, "
                               "not extern fn"),
    "target_arch_on_extern_fn": ('[[^target_arch = "x86_64"]]\nextern fn ext() -> i32\n',
                                 "attribute 'target_arch' applies to fn or struct or const or impl items, "
                                 "not extern fn"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_item_and_attr_target_wording(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, {name: (marked, Whole(message))
                                         for name, (marked, message) in ROWS.items()})
