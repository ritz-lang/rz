"""ritz1's compiler contexts are lent as `@&T`, never passed as a raw `*T`.

EmitterState, Sema, Parser, ParseCtx and MonoCtx each live for a whole compile
and are never absent where a fn takes one, so a parameter that could be null
says something false.  The EmitterState helpers of emitter_core are methods.

The AST's own nodes (`*Expr`, `*Stmt`, ...) are not covered: see "AST nodes
are arena pointers" in ritz1/ARCHITECTURE.md.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from standard_report import fn_type_raw_params, parse_fns

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parent.parent / "ritz1" / "src"
CONTEXTS = ("EmitterState", "Sema", "Parser", "ParseCtx", "MonoCtx")
_RAW_CONTEXT = re.compile(rf"\*(?:{'|'.join(CONTEXTS)})\b")


def raw_context_params(text: str) -> list[str]:
    """`fn: param` for each parameter, or fn-typed parameter, taking a raw context."""
    return [
        f"{fn.name}: {name}: {ty}"
        for fn in parse_fns(text)[0]
        for name, ty in fn.params
        if any(_RAW_CONTEXT.match(t) for t in (ty, *fn_type_raw_params(ty)))
    ]


def free_fns_on_state(text: str) -> list[str]:
    """The free fns whose first parameter is the EmitterState."""
    return [
        fn.name
        for fn in parse_fns(text)[0]
        if fn.in_impl is None and fn.params
        and re.fullmatch(r"(?:\*|@&?)EmitterState", fn.params[0][1])
    ]


def test_no_fn_takes_a_raw_context():
    hits = [f"{f.name}: {h}" for f in sorted(SRC.glob("*.ritz"))
            for h in raw_context_params(f.read_text())]
    assert not hits, "take `@&T`:\n" + "\n".join(hits)


def test_emitter_core_helpers_are_methods():
    hits = free_fns_on_state((SRC / "emitter_core.ritz").read_text())
    assert not hits, f"put these in `impl EmitterState`: {hits}"


def test_planted_raw_contexts_are_found():
    text = (
        "fn a(p: *Parser) -> i32\n    0\n"
        "fn b(n: i32,\n     sm: *Sema)\n    pass\n"
        "fn c(f: fn(*ParseCtx, i32) -> i32)\n    pass\n"
        "fn d(s: @&EmitterState, e: *Expr, t: *SemaTy)\n    pass\n"
    )
    assert [h.split(":")[0] for h in raw_context_params(text)] == ["a", "b", "c"]


def test_planted_free_fns_are_found():
    text = (
        "fn a(s: @&EmitterState)\n    pass\n"
        "pub fn b(s: *EmitterState)\n    pass\n"
        "fn c(n: i32, s: @&EmitterState)\n    pass\n"
        "impl EmitterState\n    pub fn d(self: @&EmitterState)\n        pass\n"
    )
    assert free_fns_on_state(text) == ["a", "b"]
