"""`sizeof` is a constant: a const's value and a global's initializer may use it
(LANGUAGE_SPEC §7.9, §4.3), with one answer from ritz0, ritz1_bootstrap and ritz1.
"""

import subprocess

import pytest

from test_ref_into_value import COMPILERS, _compile, _emit, _link
from test_table_rows import assert_refusals, assert_runs

# 24 bytes: 1, 7 of padding, 8, 4, 4 of padding.
TASK = "struct Task\n    tag: u8\n    at: i64\n    n: i32\n\n"
BOX = "struct Box<T>\n    v: T\n    tag: u8\n\n"


def _main(value: str) -> str:
    return f"\npub fn main() -> i32\n    {value}\n"


RUNS = {
    "const": (TASK + "const N: i64 = sizeof(Task)\n" + _main("N as i32"), 24),
    "const_cast": (TASK + "const N: u64 = sizeof(Task) as u64\n" + _main("N as i32"), 24),
    "const_in_arithmetic": (TASK + "const N: i64 = (sizeof(Task) + 8) * 2\n" + _main("N as i32"), 64),
    "const_in_a_comparison": (
        TASK + "const FITS: bool = sizeof(Task) <= 24\n" + _main("if FITS then 3 else 1"), 3),
    "const_of_a_const": (
        TASK + "const TWO: i64 = N * 2\nconst N: i64 = sizeof(Task)\n" + _main("TWO as i32"), 48),
    "const_float": (TASK + "const F: f64 = sizeof(Task) * 1.5\n" + _main("F as i32"), 36),
    "const_float_from_an_integer": (TASK + "const F: f64 = sizeof(Task)\n" + _main("F as i32"), 24),
    "const_table": (TASK + "const T: [2]i64 = [sizeof(Task), sizeof(u16)]\n" + _main("(T[0] + T[1]) as i32"), 26),
    "const_fill": (TASK + "const T: [2]i64 = [sizeof(Task); 2]\n" + _main("(T[0] + T[1]) as i32"), 48),
    "const_struct": (
        TASK + "struct P\n    a: i64\n    b: i32\n\nconst K: P = P { a: sizeof(Task), b: 1 }\n"
        + _main("K.a as i32 + K.b"), 25),
    "const_struct_table": (
        TASK + "struct P\n    a: i64\n    b: i32\n\nconst K: [1]P = [P { a: sizeof(Task), b: 1 }]\n"
        + _main("K[0].a as i32 + K[0].b"), 25),
    "global": (TASK + "var g: i64 = sizeof(Task)\n" + _main("g as i32"), 24),
    "global_cast": (TASK + "var g: u64 = sizeof(Task) as u64\n" + _main("g as i32"), 24),
    "global_in_arithmetic": (TASK + "var g: i64 = sizeof(Task) * 2 + 1\n" + _main("g as i32"), 49),
    "global_of_a_const": (
        TASK + "const N: i64 = sizeof(Task)\nvar g: u64 = N as u64\n" + _main("g as i32"), 24),
    "global_negated": (TASK + "var g: i64 = -sizeof(Task)\n" + _main("(g + 30) as i32"), 6),
    "global_bool": (TASK + "var g: bool = sizeof(Task) <= 24\n" + _main("if g then 3 else 1"), 3),
    "global_bool_of_two_comparisons": (
        "const K: i64 = 9\nvar g: bool = not (K < 8 or sizeof(u16) == 4)\n"
        + _main("if g then 3 else 1"), 3),
    "global_float": (TASK + "var g: f64 = sizeof(Task) * 0.5\n" + _main("g as i32"), 12),
    "global_table": (TASK + "var g: [2]i64 = [sizeof(Task), 1]\n" + _main("(g[0] + g[1]) as i32"), 25),
    "global_pointer": (
        TASK + "var g: *u8 = sizeof(Task) as *u8\n" + _main("(g as i64) as i32"), 24),
    # The operand: every kind of type, and a value, whose type is measured.
    "primitive": ("const N: i64 = sizeof(u32)\n" + _main("N as i32"), 4),
    "pointer_type": (TASK + "const N: i64 = sizeof(*Task)\n" + _main("N as i32"), 8),
    "array_type": (TASK + "const N: i64 = sizeof([3]Task)\n" + _main("N as i32"), 72),
    "array_of_a_const_length": (
        "const LEN: i64 = 5\nconst N: i64 = sizeof([LEN]u16)\n" + _main("N as i32"), 10),
    "alias": (TASK + "type Pair = [2]Task\nconst N: i64 = sizeof(Pair)\n" + _main("N as i32"), 48),
    "enum": ("enum E\n    A(i32)\n    B\n\nconst N: i64 = sizeof(E)\n"
             + _main("if N == sizeof(E) then 3 else 1"), 3),
    "generic_const": (BOX + "const N: i64 = sizeof(Box<i64>)\n" + _main("N as i32"), 16),
    "generic_global": (BOX + "var g: i64 = sizeof(Box<i32>)\n" + _main("g as i32"), 8),
    "nested_generic_const": (BOX + "const N: i64 = sizeof(Box<Box<i32>>)\n" + _main("N as i32"), 12),
    "nested_generic_global": (BOX + "var g: i64 = sizeof(Box<Box<i32>>)\n" + _main("g as i32"), 12),
    "generic_in_a_table": (BOX + "const T: [1]i64 = [sizeof(Box<i64>)]\n" + _main("T[0] as i32"), 16),
    "strview": ("const N: i64 = sizeof(StrView)\n" + _main("N as i32"), 16),
    "what_a_call_returns": (
        TASK + "const N: i64 = sizeof(f())\n\nfn f() -> Task\n    Task { tag: 1, at: 2, n: 3 }\n"
        + _main("N as i32"), 24),
    "an_element_of_a_global": (
        TASK + "const N: i64 = sizeof(tasks[0])\nvar tasks: [4]Task\n" + _main("N as i32"), 24),
}

# A batch moves its rows' declarations, so these are compiled one by one.
IN_THIS_ORDER = {
    "type": ("const N: i64 = sizeof(Task)\n\n" + TASK + _main("N as i32"), 24),
    "const": ("const N: i64 = sizeof(K)\nconst K: u16 = 7\n" + _main("N as i32"), 2),
    "strview_const": (
        "const N: i64 = sizeof(S)\nconst S: StrView = \"abc\"\n" + _main("N as i32"), 16),
    "global": ("var g: i64 = sizeof(key)\nvar key: [40]u8\n" + _main("g as i32"), 40),
    "fn": ("const N: i64 = sizeof(f())\n\nfn f() -> u16\n    1\n" + _main("N as i32"), 2),
}

UNKNOWN = "sizeof: unknown type or value `Nope`"
ONE = "sizeof takes exactly one argument (a type or an expression)"

REFUSED = {
    "unknown_in_a_const": ("const N: i64 = sizeof(^Nope)\n" + _main("0"), UNKNOWN),
    "unknown_in_a_global": ("var g: i64 = sizeof(^Nope)\n" + _main("0"), UNKNOWN),
    "unknown_in_a_table": ("const T: [2]i64 = [1, sizeof(^Nope)]\n" + _main("0"), UNKNOWN),
    "two_operands": ("const N: i64 = ^sizeof(i32, i64)\n" + _main("0"), ONE),
    "another_call_is_still_no_constant": (
        "fn n() -> i64\n    1\n\n^const N: i64 = sizeof(i32) + n()\n" + _main("0"),
        "const 'N': value is not a constant expression (a call is not a constant)"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_sizeof_in_a_constant_initializer(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_initializer_may_measure_what_is_declared_after_it(compiler, tmp_path):
    exits = {}
    for name, (program, _) in IN_THIS_ORDER.items():
        compiled, ll, work = _compile(compiler, tmp_path, name, program)
        assert compiled.returncode == 0, f"{name}: {compiled.stdout}{compiled.stderr}"
        link, exe = _link(compiler, ll, work)
        assert link.returncode == 0, f"{name}: {link.stderr}"
        exits[name] = subprocess.run([str(exe)]).returncode
    assert exits == {name: want for name, (_, want) in IN_THIS_ORDER.items()}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_sizeof_cannot_measure_is_refused_in_an_initializer(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_array_length_is_folded_before_a_type_has_a_size(compiler, tmp_path):
    program = "const N: i64 = sizeof(i32)\nvar g: [N]u8\n" + _main("0")
    compiled, _, _ = _compile(compiler, tmp_path, "length", program)
    assert compiled.returncode != 0, f"{compiler} accepted it"


def _with_lib(compiler, tmp_path, lib: str, main: str):
    (tmp_path / "lib.ritz").write_text(lib)
    path = tmp_path / "main.ritz"
    path.write_text(main)
    ll = tmp_path / "main.ll"
    return _emit(compiler, path, ll, tmp_path), ll


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_const_measures_what_its_own_module_names(compiler, tmp_path):
    lib = TASK.replace("Task", "Priv") + "const K: u16 = 7\npub const N: i64 = sizeof(Priv) + sizeof(K)\n"
    main = ("import lib\n\nstruct Priv\n    z: u8\n\nconst K: u64 = 7\n"
            "const P: i64 = sizeof(Priv) + sizeof(K)\n" + _main("(N * 10 + P - 200) as i32"))
    compiled, ll = _with_lib(compiler, tmp_path, lib, main)
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    link, exe = _link(compiler, ll, tmp_path)
    assert link.returncode == 0, link.stderr
    assert subprocess.run([str(exe)]).returncode == 69


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_consts_error_is_in_its_own_file(compiler, tmp_path):
    lib = "# one\n\npub const N: i64 = sizeof(Nope)\n"
    compiled, _ = _with_lib(compiler, tmp_path, lib, "import lib\n" + _main("N as i32"))
    said = compiled.stdout + compiled.stderr
    assert compiled.returncode != 0
    assert "lib.ritz:3:27" in said and UNKNOWN in said, said
