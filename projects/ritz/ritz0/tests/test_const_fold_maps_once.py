"""The const evaluator's name maps are built once per module, not per fold.

AGAST #6265: `_fold_const_array_elem` rebuilt `_known_int_consts` and
`_u64_const_names` for every array element, so a module with many consts and
large const tables (prism's font tables) spent tens of seconds rebuilding the
same dicts. The maps are now built once and rebuilt only when a const is added.
The folded values must be what they were: every element is checked in the IR.
"""

from const_eval import evaluate_array_sizes
from emitter_llvmlite import LLVMEmitter
from lexer import tokenize
from parser import Parser


def _source(n: int) -> str:
    """A module whose `n`-element table names scalar consts, one of them
    `u64`, one folded from a later-declared const, one a plain literal."""
    elems = ", ".join(f"A + {i}" if i % 3 == 0 else
                      ("B" if i % 3 == 1 else "C") for i in range(n))
    return (
        f"const T: [{n}]i64 = [{elems}]\n"
        "const A: i64 = D * 2\n"
        "const B: u64 = 0xFFFFFFFFFFFFFFFF >> 1\n"
        "const C: i64 = 7\n"
        "const D: i64 = 5\n"
        "var G: i64 = A + C\n"
    )


def _emit(source: str, monkeypatch) -> tuple:
    """The module's IR and how many times the int-const map was built."""
    builds = []
    real = LLVMEmitter._known_int_consts

    def counted(self):
        builds.append(1)
        return real(self)

    monkeypatch.setattr(LLVMEmitter, "_known_int_consts", counted)
    module = Parser(tokenize(source)).parse_module()
    assert evaluate_array_sizes(module) == []
    emitter = LLVMEmitter()
    emitter.emit_module(module)
    return str(emitter.module), len(builds)


def test_map_builds_do_not_grow_with_table_length(monkeypatch):
    _, small = _emit(_source(4), monkeypatch)
    _, large = _emit(_source(400), monkeypatch)
    assert large == small


def test_folded_elements_and_global_unchanged(monkeypatch):
    ir_text, _ = _emit(_source(4), monkeypatch)
    b = (1 << 63) - 1
    assert f"[4 x i64] [i64 10, i64 {b}, i64 7, i64 13]" in ir_text
    assert "@\"G\" = " in ir_text or "@G = " in ir_text
    assert "i64 17" in ir_text


def test_defining_a_const_refreshes_the_evaluator():
    emitter = LLVMEmitter()
    expr = Parser(tokenize("const X: i64 = K + 1\n")).parse_module().items[0].value
    emitter._define_const("K", (1, emitter.i64))
    assert emitter._const_evaluator().evaluate(expr) == 2
    emitter._define_const("K", (41, emitter.i64))
    assert emitter._const_evaluator().evaluate(expr) == 42
