"""An async fn's return type that names nothing is refused, at the name (AGAST #6552).

`async fn f(p: i32) -> Nope` compiled under ritz1_bootstrap and ritz1: the
state-machine lowering built `f$Future` around the unknown payload, and clang
refused the IR ("Cannot allocate unsized type", at `alloca %f$Future`), with no
source location.  ritz0 said "unknown type `Nope`" at the name, as every
compiler does for a sync fn's return type (test_unknown_type_name.py).
"""

import pytest

from test_ref_into_value import COMPILERS, _emit
from test_table_rows import assert_refusals

pytestmark = [pytest.mark.integration, pytest.mark.batched]

MAIN = "\npub fn main() -> i32\n    0\n"

# name -> (program, `^` at the name, message)
REFUSED = {
    # The ticket's program.
    "ret": ("async fn f(p: i32) -> ^Nope\n    p\n", "Nope"),
    "pub_ret": ("pub async fn f(p: i32) -> ^Nope\n    p\n", "Nope"),
    "ret_ptr": ("async fn f(p: i32) -> *^Nope\n    null\n", "Nope"),
    # `String` is ritzlib.string's, and nothing here imports it.
    "unimported_string": ("async fn f(p: i32) -> ^String\n    p\n", "String"),
    "generic_arg": ("async fn f(p: i32) -> Option<^Nope>\n    None\n", "Nope"),
    # With an await in the body: the future gets a resume state.
    "with_await": ("async fn g() -> i32\n    1\n\n"
                   "async fn f(p: i32) -> ^Nope\n    let x: i32 = await g()\n    p\n", "Nope"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_unknown_return_type_is_refused(tmp_path, compiler):
    rows = {site: (marked + MAIN, f"unknown type `{name}`")
            for site, (marked, name) in REFUSED.items()}
    assert_refusals(compiler, tmp_path, rows)


# A pub async fn in an imported module is judged in its own file, at the name,
# and the importer emits no IR.
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_async_fn_unknown_return_type_is_refused(tmp_path, compiler):
    (tmp_path / "a.ritz").write_text("pub async fn fetch(x: i32) -> Nope\n    x\n")
    main = tmp_path / "main.ritz"
    main.write_text("import a\n\nasync fn main() -> i32\n    await fetch(41)\n")
    ll = tmp_path / "main.ll"
    comp = _emit(compiler, main, ll, tmp_path)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, out
    assert "a.ritz:1:31: " in out and "unknown type `Nope`" in out, out
    assert "unsized" not in out, out
    assert not ll.exists(), out
