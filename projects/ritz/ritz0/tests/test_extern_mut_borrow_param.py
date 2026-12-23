#!/usr/bin/env python3
"""A `name:& T` parameter of an `extern fn` takes the caller's address
(LANGUAGE_SPEC §5.3, §13.4), and its argument is judged as a defined fn's is.

The run rows link a C callee that writes through the pointer, so they hold each
compiler to the C ABI and not just to itself.
"""

import os
import subprocess

import llvmlite.binding as llvm
import pytest

import fast_link
import test_ref_into_value as harness
from ref_rules import ADDR_INTO_MUT, let_into_mut
from ritz0_inproc import run_ritz0
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

CALLEE = """\
struct pt { int x, y; };
struct big { long a[8]; };

void modify(int *v) { *v += 1; }
void vec_push(int *v, int val) { *v += val; }
int grow(int by, struct pt *p) { p->y += by; return p->x; }
void fill(struct big *b) { b->a[7] = 9; }
void advance(int **p) { *p += 1; }
"""

DECLS = """\
struct Pt
    x: i32
    y: i32

struct Big
    a: [8]i64

extern fn modify(v:& i32)
extern fn vec_push(v:& i32, val: i32)
extern fn grow(by: i32, p:& Pt) -> i32
extern fn fill(b:& Big)
extern fn advance(p:& *i32)

"""


def _program(body, before=""):
    return f"{DECLS}{before}pub fn main() -> i32\n{body}"


RUNS = {
    "bare": (_program("    var x: i32 = 42\n    modify(x)\n    x\n"), 43),
    "written": (_program("    var x: i32 = 42\n    modify(@&x)\n    x\n"), 43),
    "same_statement": (_program(
        "    var x: i32 = 42\n    modify(@&x)\n    modify(@&x)\n    modify(@&x)\n    x\n"), 45),
    "in_a_loop": (_program(
        "    var x: i32 = 0\n    while x < 10\n        vec_push(@&x, 1)\n"
        "        vec_push(@&x, 2)\n        x = x + 1\n    x\n"), 12),
    "struct_after_a_value": (_program(
        "    var p = Pt { x: 5, y: 1 }\n    let r = grow(3, p)\n    r * 10 + p.y\n"), 54),
    "large_struct": (_program("    var b = Big { a: [0; 8] }\n    fill(b)\n    b.a[7] as i32\n"), 9),
    "field": (_program("    var p = Pt { x: 5, y: 1 }\n    modify(p.y)\n    p.x * 10 + p.y\n"), 52),
    "pointer": (_program(
        "    var a: [2]i32 = [3, 9]\n    var p: *i32 = @&a[0]\n    advance(p)\n    *p\n"), 9),
    "lent_on": (_program("    var x: i32 = 42\n    twice(x)\n    x\n",
                         "fn twice(n:& i32)\n    modify(n)\n    modify(@&n)\n\n"), 44),
    "fn_value": (_program("    var x: i32 = 42\n    let f = modify\n    f(x)\n    x\n"), 43),
}

NOT_A_PLACE = ("argument 1 of `modify` has the wrong type: "
               "a `:&` parameter needs a place to borrow, and this is a temporary")
MISFIT = ("argument 1 of `modify` has the wrong type: "
          "this place doesn't hold what the `:&` parameter borrows")

REFUSALS = {
    "let": (_program("    let x: i32 = 42\n    modify(^x)\n    x\n"), let_into_mut("x")),
    "shared": (_program("    var x: i32 = 42\n    modify(^@x)\n    x\n"), ADDR_INTO_MUT),
    "temporary": (_program("    modify(^5)\n    0\n"), NOT_A_PLACE),
    "wider_place": (_program("    var x: i64 = 42\n    modify(^x)\n    0\n"), MISFIT),
    "unsigned_place": (_program("    var x: u32 = 42\n    modify(^x)\n    0\n"), MISFIT),
}


@pytest.fixture(scope="module")
def callee(tmp_path_factory):
    work = tmp_path_factory.mktemp("callee")
    (work / "callee.c").write_text(CALLEE)
    subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", "-c", "-O2", "-ffreestanding",
                    "callee.c", "-o", "callee.o"], cwd=work, check=True, timeout=60)
    return work / "callee.o"


@pytest.mark.parametrize("compiler", harness.COMPILERS)
def test_an_extern_callee_writes_the_callers_place(tmp_path, callee, compiler):
    def build(compiler, path, work):
        ll = work / "main.ll"
        comp = harness._emit(compiler, path, ll, work)
        if comp.returncode != 0 or not ll.exists():
            return False, comp.stdout + comp.stderr, None
        exe = work / "main"
        start = [] if compiler == "ritz0" else [str(harness.RITZ_START)]
        link = fast_link.clang(
            ["clang", *start, "--target=x86_64-unknown-linux-gnu", str(ll), str(callee),
             "-o", str(exe), "-nostdlib", "-no-pie"],
            cwd=work, capture_output=True, text=True)
        return link.returncode == 0, link.stderr, exe

    assert_runs(compiler, tmp_path, RUNS, build=build)


@pytest.mark.parametrize("compiler", harness.COMPILERS)
def test_an_argument_an_extern_cannot_borrow_is_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSALS)


def test_a_definition_beside_its_extern_is_valid_ir(tmp_path):
    """The body is emitted under the extern's declaration, so the two must
    lower the parameter alike."""
    (tmp_path / "user.ritz").write_text(
        "extern fn modify(v:& i32)\n\npub fn use_it(n:& i32)\n    modify(n)\n")
    (tmp_path / "main.ritz").write_text(
        "import user\n\npub fn modify(v:& i32)\n    v = v + 1\n")
    ll = tmp_path / "main.ll"
    env = dict(os.environ, RITZ_PATH=f"{harness.RITZ_ROOT}:{tmp_path}")
    proc = run_ritz0([str(tmp_path / "main.ritz"), "--no-runtime", "-o", str(ll)],
                     cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    llvm.parse_assembly(ll.read_text()).verify()
