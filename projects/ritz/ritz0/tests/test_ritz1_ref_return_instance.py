"""AGAST #5753: a generic impl's `-> @W<T>` method refers to W at the instance.

`impl<A, M> T<A, M>` with `fn uref(self: @T<A, M>) -> @Ui<M, u8>`: ritz1
substituted a reference return only when it was a bare param (`-> @T`), so
`t.uref()` named the instance `Ui$M$u8`, M unsubstituted, and its
`Vec<El<M>>` field had no size ("sizeof: cannot determine the type").  Iris's
`TestUi.ui()` returns `@Ui<M, BlockGlyphs>`.  The reference return is now
substituted as a pointer return is (#3179).  ritz0 always took it.
"""

import pytest
from test_ritz1_builtin_struct_shadow import _run_pkg

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PROGRAM = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }

struct El<M>
    id: i64
    msg: Option<M>

struct Ui<M, G>
    els: Vec<El<M>>
    g: G

impl<M, G> Ui<M, G>
    fn add(self: @&Ui<M, G>, id: i64)
        let e: El<M> = El { id: id, msg: None }
        self.els.push(e)

    fn new(g: G) -> Ui<M, G>
        Ui { els: vec_new<El<M>>(), g: g }

    fn reset(self: @&Ui<M, G>)
        self.els.clear()

    fn count(self: @Ui<M, G>) -> i64
        var n: i64 = 0
        for i in 0..self.els.len()
            let e: @El<M> = @self.els[i]
            n += e.id
        n

struct T<A, M>
    a: A
    u: Ui<M, u8>

impl<A, M> T<A, M>
    fn make(a: A) -> T<A, M>
        var u: Ui<M, u8> = Ui.new(3)
        u.add(4)
        T { a: a, u: u }

    fn uref(self: @T<A, M>) -> @Ui<M, u8>
        @self.u

pub fn main() -> i32
    var u: Ui<i64, u8> = Ui.new(1)
    u.reset()
    u.add(2)
    let t: T<i64, i64> = T.make(5)
    let r: @Ui<i64, u8> = t.uref()
    (u.count() - 2 + r.count() - 4) as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_ref_return_of_generic_instance(tmp_path, compiler):
    assert _run_pkg(compiler, tmp_path, "ref_return", PROGRAM) == 0
