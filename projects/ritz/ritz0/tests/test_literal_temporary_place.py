"""`@` / `@&` of a struct or array literal lends a temporary.

    sum(@P { x: 1, y: 2 })      ritz0: "cannot take the address of a value with
                                no place"; ritz1: "cannot take address"

A literal is a temporary, as a call's by-value result is (LANGUAGE_SPEC
§13, "temporaries"): `@` or `@&` of it is allowed passed straight to a call
as an argument, where it lives until that call returns and drops then. Any
other `@` of it would outlive it and is refused, on all three compilers, in
the same words. The drop counts are in test_ownership_free_count.py
(`lent_lit_*`), and so is the refusal of a call returning a reference.

Each run program returns 0, or the number of the first check that failed.
"""

import pytest

import ref_rules
from test_call_temporary_place import _located
from test_ritz1_array_pointer_index import COMPILERS, compile_with, run_with  # noqa: F401 (fixtures)

pytestmark = pytest.mark.batched

PRELUDE = """\
struct P
    x: i32
    y: i32

struct Box
    p: @P

fn sum(p: @P) -> i32
    p.x + p.y

fn bump(p: @&P) -> i32
    p.x = p.x + 10
    p.x + p.y

fn suma(a: [i64]) -> i64
    a[0] + a[1] + a[2]

struct Sink
    k: i32

impl Sink
    fn see(self: @Sink, p: @P) -> i32
        p.x + self.k

"""


def _prog(body: str) -> str:
    lines = "".join("    " + line + "\n" for line in body.splitlines())
    return PRELUDE + "fn row() -> i32\n" + lines + "    return 0\n\npub fn main() -> i32\n    row()\n"


RUNS = {
    # The ticket's repro.
    "struct_arg": "if sum(@P { x: 1, y: 2 }) != 3\n    return 1",
    "struct_arg_mut": "if bump(@&P { x: 1, y: 2 }) != 13\n    return 1",
    "struct_arg_of_method": "var s = Sink { k: 100 }\nif s.see(@P { x: 1, y: 2 }) != 101\n    return 1",
    "struct_arg_nested": "if sum(@P { x: sum(@P { x: 1, y: 2 }), y: 4 }) != 7\n    return 1",
    "struct_arg_in_let": "let v = sum(@P { x: 1, y: 2 }) + sum(@P { x: 3, y: 4 })\nif v != 10\n    return 1",
    "array_arg": "if suma(@[1, 2, 3]) != 6\n    return 1",
}


# Each refusal: the body, with `^` where the error is. Every row is a place an
# `@` of a literal outlives the statement it is in.
REFUSED = {
    "struct_let": "let p: @P = ^@P { x: 1, y: 2 }\nif p.x != 1\n    return 1",
    "struct_let_mut": "let p: @&P = ^@&P { x: 1, y: 2 }\np.x = 2",
    "struct_field": "let b = Box { p: ^@P { x: 1, y: 2 } }\nif b.p.x != 1\n    return 1",
    "array_let": "let a: @[3]i64 = ^@[1, 2, 3]\nif a[0] != 1\n    return 1",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_literal_lent_to_a_call_runs(run_with, name, compiler):
    assert run_with(compiler, name, _prog(RUNS[name])) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_lasting_at_of_a_literal_is_refused(compile_with, name, compiler):
    body, where = _located(REFUSED[name], PRELUDE)
    comp, ll, _ = compile_with(compiler, name, _prog(body))
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} took {name}:\n{out[-1500:]}"
    assert "Traceback" not in out, out[-2000:]
    assert ref_rules.ADDR_OF_LIT_TEMP in out, out[-1500:]
    assert f"main.ritz:{where}:" in out, f"wanted {where}:\n{out[-1500:]}"
