"""AGAST #5886: a method on a local bound, unannotated, from `f()?`.

`let x = f()?` where `f` returns `Result<Frag, E>` and `Frag` holds a
`Vec<Blk>`, then `x.clone()`: ritz1 instantiated `Vec<Blk>.clone` for the
call instead of taking `Frag.clone`, and `Vec.clone` of a move-only element
does not compile ("cannot move out of a reference" in `Vec.slice`).  Each
row binds a local from `?` with no annotation and calls the Ok (or Some)
type's own `clone` on it; `Blk` is move-only so a wrong instantiation fails
to compile rather than passing unseen.
"""

from __future__ import annotations

import pytest

import test_table_rows as table_rows
from test_ref_into_value import COMPILERS
from test_table_rows import Row, Run

_PRELUDE = """\
import ritzlib.gvec

struct Blk
    items: Vec<i32>

impl Blk
    fn clone(self: @Blk) -> Blk
        Blk { items: self.items.clone() }

struct Frag
    blocks: Vec<Blk>

impl Frag
    fn clone(self: @Frag) -> Frag
        var out = vec_new<Blk>()
        for i in 0..self.blocks.len
            out.push(self.blocks[i].clone())
        out.push(Blk { items: vec_new<i32>() })
        Frag { blocks: out }

struct Doc
    frag: Frag

impl Doc
    fn copy(self: @Doc) -> Result<Frag, i32>
        Ok(self.frag.clone())

fn frag(n: i32) -> Frag
    var items = vec_new<i32>()
    items.push(n)
    var blocks = vec_new<Blk>()
    blocks.push(Blk { items: items })
    Frag { blocks: blocks }

fn make(n: i32) -> Result<Frag, i32>
    Ok(frag(n))

fn maybe(n: i32) -> Option<Frag>
    Some(frag(n))

"""


def _main(body: str, ret: str = "Result<i32, i32>") -> str:
    lines = "".join(f"    {line}\n" for line in body.split("\n"))
    arms = ("        Ok(t) => t\n        Err(e) => 100 + e\n" if ret.startswith("Result")
            else "        Some(t) => t\n        None => 99\n")
    return _PRELUDE + f"fn run() -> {ret}\n{lines}\n" + "pub fn main() -> i32\n    match run()\n" + arms


# `g` is `f`'s clone: one block more than `f`, the first holding `n`.
_SCORE = "Ok(g.blocks.len as i32 * 10 + g.blocks[0].items[0])"

# name -> (program, exit code)
_RUNS = {
    # The ticket's shape: a free fn's Result, then the Ok type's clone.
    "fn_result_clone": (_main(f"let f = make(5)?\nlet g = f.clone()\n{_SCORE}"), 25),
    # A method's Result, as richtext's Editor.toggle_style binds Document.copy;
    # the copy clones once and `g` once more.
    "method_result_clone": (_main(f"let d = Doc {{ frag: frag(3) }}\nlet f = d.copy()?\nlet g = f.clone()\n{_SCORE}"), 33),
    # Option's `?` unwraps Some.
    "option_clone": (_main("let f = maybe(2)?\nlet g = f.clone()\n" + _SCORE.replace("Ok(", "Some("),
                           "Option<i32>"), 22),
}

RUNS = [Row(name, table_rows.ALL, Run(*_RUNS[name])) for name in _RUNS]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_method_on_a_try_bound_local(ritz1_bin, tmp_path, compiler):
    table_rows.assert_ritzlib_rows(compiler, RUNS, ritz1_bin, tmp_path)
