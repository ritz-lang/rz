"""ritz1: `g = "..."` into a `StrView` global (AGAST #6379).

THE DEFECT

ritz1 emits a bare `"..."` as a `%Span$u8`, and an un-annotated `let x =
"..."` local is one too. Every store site rebuilds such a value as the
layout-equal `%StrView` when the slot is a `StrView` (coerce_struct_ret_value)
except assignment to a struct-typed global, which stored the `%Span$u8`
register under `%StrView`. clang refused it ("'%.21' defined with type
'%"Span$u8"' but expected '%StrView'").

Found in harland: kfs.ritz takes `StrView` through `serial`'s re-export and
switches `g_kfs_boot_path` between two literals, so any host test whose import
closure reached kfs (one importing drivers.virtio.gpu) failed to compile.
The program has the same shape: two modules, `StrView` through a re-export.

Covered: a literal and a literal local, each into a `StrView` global; the
global is read back through the other module. The program returns 42, else a
distinct code per failed check. ritz0 is the oracle.
"""

import pytest

from test_ritz1_builtin_struct_shadow import _run_pkg

TEXT = """\
pub import ritzlib.strview { StrView }

pub fn text_len(s: StrView) -> i64
    s.len
"""

MAIN = """\
import text { StrView, text_len }

var g_path: StrView = "/var/boots"

fn pick(home: bool)
    if home
        g_path = "/home/boots"
    else
        g_path = "/var/boots"

fn pick_local()
    let tmp = "/tmp/b"
    g_path = tmp

pub fn main() -> i32
    pick(true)
    if text_len(g_path) != 11 or not g_path.eq("/home/boots")
        return 1
    pick(false)
    if text_len(g_path) != 10 or not g_path.eq("/var/boots")
        return 2
    pick_local()
    if not g_path.eq("/tmp/b")
        return 3
    42
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap", "ritz1"])
def test_strview_global_takes_a_literal(ritz1_bin, tmp_path, compiler):
    """Before the fix, ritz1: `store %StrView <%Span$u8>` -> clang error."""
    assert _run_pkg(compiler, tmp_path, "svglob", MAIN, {"text.ritz": TEXT}) == 42
