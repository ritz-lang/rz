"""`+`, `-` and `*` stop the program on overflow at their type (LARB R63:
ritz0 AGAST #3488, ritz1_bootstrap and ritz1 AGAST #3489).

    fn f(a: i8, b: i8) -> i32
        let r = a + b        # a stray 127 + 1 stops here

The rule (LANGUAGE_SPEC §7.1, §7.4):

- `+`, `-`, `*` stop the program on overflow at their type, after writing
  `<file>:<line>:<col>: integer overflow in `<op>`` to stderr and exiting 1;
- `+%`, `-%` and `*%` wrap, and `op=` follows its operator;
- signed `/` and `%` of the minimum by -1, division (or remainder) by zero,
  and a shift count outside `0..width-1` stop it too;
- overflow in a constant expression is a compile error;
- `as` still truncates, and bits shifted out by `<<` don't trap;
- a freestanding target stops through `ritz_platform_fatal`, not a syscall.

Every row runs on all three compilers.  The freestanding rows (AGAST #4607)
pass ritz1 `--target` as build_pipeline does; a failing assert, the overflow
trap's twin, stops through `ritz_platform_fatal` there as well.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

pytestmark = [pytest.mark.integration]

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
# Build product, not a tracked file: ritz1's modules take `_start` from it.
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
FILE = "main.ritz"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]


@pytest.fixture(params=COMPILERS)
def compiler(request):
    if request.param != "ritz0":
        request.getfixturevalue("ritz1_bin")
    return request.param


def _compile(tmp_path, name, src, compiler):
    work = tmp_path / name
    work.mkdir()
    path = work / "main.ritz"
    path.write_text(src)
    ll = work / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(path), "-o", str(ll)], cwd=work, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        comp = subprocess.run([str(binary), str(path), "-o", str(ll)], cwd=work,
                              env=env, capture_output=True, text=True, timeout=300)
    return comp, ll, work


def _compile_run(tmp_path, name, src, compiler):
    comp, ll, work = _compile(tmp_path, name, src, compiler)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), \
        f"{compiler} refused {name}:\n{src}\n{out[-2000:]}"
    exe = work / "main"
    cmd = ["clang", "--target=x86_64-unknown-linux-gnu", str(ll), "-o", str(exe),
           "-nostdlib", "-no-pie"]
    if compiler != "ritz0":
        cmd.insert(2, str(RITZ_START))
    link = fast_link.clang(cmd, cwd=work, capture_output=True, text=True)
    assert link.returncode == 0, f"clang refused {name}:\n{link.stderr[-2000:]}"
    return subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)


# clang's spelling of x86_64-none-elf, as build_pipeline passes it.
FREESTANDING = "x86_64-unknown-none-elf"


def _freestanding_ir(compiler, tmp_path, src, env=None):
    """`src` as kernel.ritz, compiled by `compiler` for --target
    x86_64-none-elf as build_pipeline compiles a kernel module (AGAST #4607),
    and checked to be IR clang accepts: its text."""
    path = tmp_path / "kernel.ritz"
    path.write_text(src)
    out = tmp_path / f"kernel_{compiler}.ll"
    env = dict(env or os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(path), "-o", str(out), "--no-runtime",
                          "--target", FREESTANDING],
                         cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        comp = subprocess.run([str(binary), str(path), "-o", str(out),
                               "--target", FREESTANDING],
                              cwd=tmp_path, env=env, capture_output=True,
                              text=True, timeout=300)
    assert comp.returncode == 0 and out.exists(), \
        f"{compiler}: {comp.stdout + comp.stderr}"
    obj = subprocess.run(["clang", "-c", f"--target={FREESTANDING}",
                          str(out), "-o", str(tmp_path / f"kernel_{compiler}.o")],
                         capture_output=True, text=True)
    assert obj.returncode == 0, f"{compiler}: clang refused the IR:\n{obj.stderr[-2000:]}"
    return out.read_text()


def test_a_freestanding_trap_calls_the_platform_hook(compiler, tmp_path):
    """A kernel has no exit syscall (AGAST #4119): the stop is the
    `ritz_platform_fatal` hook a kernel already defines, so its IR must hold
    no syscall at all."""
    ir = _freestanding_ir(compiler, tmp_path,
                          "fn f(a: i64) -> i64\n    a + 1\n\n"
                          "pub fn kmain() -> i32\n    return f(0) as i32\n")
    assert "syscall" not in ir, "a freestanding trap issued a syscall"
    assert "ritz_platform_fatal" in ir, "the trap did not reach the platform hook"
    # The message bytes end at the op, with no newline: the hook writes its
    # own, as for an assert (a kernel report got a blank line).
    # The NUL is the constant's terminator, outside the length passed.
    msgs = re.findall(r'c"(kernel\.ritz:2:5: integer overflow in `\+`[^"]*)"', ir)
    assert msgs == ["kernel.ritz:2:5: integer overflow in `+`\\00"], \
        f"{compiler}: wanted the trap message without a newline, got {msgs}"


# A failing assert's stop, the overflow trap's twin: one
# `ritz_platform_fatal(msg, len, 1)` with the report's head line, in a
# [[test]] fn and a [[test_helper]] alike.  The hook may be absent from the
# module (declared for it), declared by it, or defined by it.
_ASSERT_BODY = ("[[test_helper]]\n"
                "fn check(x: i64)\n"
                "    assert x == 2\n\n"
                "fn k() -> i64\n    7\n\n"
                "[[test]]\n"
                "fn test_k() -> i32\n"
                "    check(2)\n"
                "    assert k() == 7, \"k is seven\"\n"
                "    0\n")
ASSERT_HOOKS = {
    "absent": "",
    "declared": "extern fn ritz_platform_fatal(msg: *u8, len: i64, status: i32)\n\n",
    "defined": ("var FATAL: i32 = 0\n\n"
                "pub fn ritz_platform_fatal(msg: *u8, len: i64, status: i32)\n"
                "    FATAL = status\n\n"),
}


@pytest.mark.parametrize("hook", sorted(ASSERT_HOOKS))
def test_a_freestanding_assert_calls_the_platform_hook(compiler, hook, tmp_path):
    ir = _freestanding_ir(compiler, tmp_path, ASSERT_HOOKS[hook] + _ASSERT_BODY)
    assert "syscall" not in ir, f"{compiler}: a freestanding assert issued a syscall"
    calls = re.findall(r'call \w+ @"?ritz_platform_fatal"?\(', ir)
    assert len(calls) == 2, f"{compiler}: wanted both asserts to stop through the hook:\n{ir}"
    # The head line, located at the assert itself (no newline: the hook
    # writes its own).
    line = 3 + ASSERT_HOOKS[hook].count("\n")
    assert f"kernel.ritz:{line}: assertion failed: left == right" in ir, ir
    assert f"kernel.ritz:{line + 8}: assertion failed: k is seven" in ir, ir


def _located(src):
    """`src` without its `^`, and where the `^` was as `line:col`."""
    before = src[:src.index("^")]
    line = before.count("\n") + 1
    return src.replace("^", "", 1), f"{FILE}:{line}:{len(before) - before.rfind(chr(10))}"

@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1"])
def test_a_hosted_compile_does_not_feed_a_freestanding_one(compiler, ritz1_bin, tmp_path):
    """ritz1's fn cache keys on a freestanding --target (fn_cache.ritz
    cache_fingerprint): the same source compiled hosted first must not hand
    its exit-syscall IR to the kernel build."""
    src = "fn f(a: i64) -> i64\n    a + 1\n\npub fn kmain() -> i32\n    return f(0) as i32\n"
    env = dict(os.environ, RITZ_CACHE_DIR=str(tmp_path / "cache"))
    hosted = tmp_path / "kernel.ritz"
    hosted.write_text(src)
    comp = subprocess.run([str(RITZ1_BUILD / compiler), str(hosted), "-o", str(tmp_path / "h.ll")],
                          cwd=tmp_path, env=dict(env, RITZ_PATH=str(RITZ_ROOT)),
                          capture_output=True, text=True, timeout=300)
    assert comp.returncode == 0, comp.stderr
    assert "syscall" in (tmp_path / "h.ll").read_text()
    ir = _freestanding_ir(compiler, tmp_path, src, env=env)
    assert "syscall" not in ir and "ritz_platform_fatal" in ir, ir


# --- every operator, both type classes --------------------------------------------

SIGNED = {
    "i8": (-128, 127),
    "i16": (-32768, 32767),
    "i32": (-2147483648, 2147483647),
    "i64": (-9223372036854775808, 9223372036854775807),
}
UNSIGNED = {
    "u8": (0, 255),
    "u16": (0, 65535),
    "u32": (0, 4294967295),
    "u64": (0, 18446744073709551615),
}


def _operand(ty):
    """`(a, b)` from `main` that is one past the edge for `op` at `ty`."""
    signed = ty in SIGNED
    lo, hi = SIGNED[ty] if signed else UNSIGNED[ty]
    return {
        "+": (hi, 1),
        "-": (lo, 1),
        "*": (hi, 2),
    }


def _trap_source(ty, op):
    a, b = _operand(ty)[op]
    return (f"fn f(a: {ty}, b: {ty}) -> i32\n"
            f"    let r = ^a {op} b\n"
            f"    r as i32\n"
            f"\npub fn main() -> i32\n"
            f"    f({a}, {b})\n")


TRAPS = {
    f"{ty}_{op}": (ty, op)
    for table in (SIGNED, UNSIGNED)
    for ty in table
    for op in ("+", "-", "*")
}


@pytest.mark.parametrize("name", sorted(TRAPS))
def test_arithmetic_overflow_stops_the_program(tmp_path, compiler, name):
    ty, op = TRAPS[name]
    marked = _trap_source(ty, op)
    src, where = _located(marked)
    got = _compile_run(tmp_path, name, src, compiler)
    assert got.returncode == 1, f"{name}: expected exit 1, got {got.returncode}\n{got.stderr}"
    # Hosted, the trap writes its own newline (only a
    # freestanding message drops it, for ritz_platform_fatal adds one).
    want = f"{where}: integer overflow in `{op}`\n"
    assert got.stderr == want, f"{name}: wanted {want!r}, got {got.stderr!r}"


# `op=` follows its operator: the same trap, same message.
COMPOUND = [("i8", "+"), ("u32", "-"), ("i64", "*"), ("u8", "*")]


def test_compound_assignment_traps_like_its_operator(tmp_path, compiler):
    for ty, op in COMPOUND:
        a, b = _operand(ty)[op]
        marked = (f"fn f(a: {ty}, b: {ty}) -> i32\n"
                  f"    var r = a\n"
                  f"    ^r {op}= b\n"
                  f"    r as i32\n"
                  f"\npub fn main() -> i32\n"
                  f"    f({a}, {b})\n")
        src, where = _located(marked)
        got = _compile_run(tmp_path, f"{ty}_{op}_eq", src, compiler)
        assert got.returncode == 1, f"{ty} {op}=: {got.stderr}"
        assert f"{where}: integer overflow in `{op}`" in got.stderr, f"{ty} {op}=: {got.stderr}"


# --- a wider slot: the operation runs, and is checked, at the slot's type ---------

# name -> (operand type, slot type, expression, a, b, value); §7.1 "Wider slots".
WIDER = {
    "u32_mul_into_i64": ("u32", "i64", "a * b", 4294967295, 1000, 4294967295000),
    "u32_add_into_i64": ("u32", "i64", "a + b", 4294967295, 1, 4294967296),
    "u8_mul_into_u16": ("u8", "u16", "a * a", 200, 0, 40000),
    "i32_sub_into_i64": ("i32", "i64", "a - b", -2147483648, 1, -2147483649),
    # The count is checked against the slot's width too: 40 < 64.
    "u8_shl_into_i64": ("u8", "i64", "a << b", 1, 40, 1099511627776),
}


@pytest.mark.parametrize("name", sorted(WIDER))
def test_a_wider_slot_is_checked_at_its_type(tmp_path, compiler, name):
    ty, slot, expr, a, b, want = WIDER[name]
    src = (f"fn f(a: {ty}, b: {ty}) -> i32\n"
           f"    let r: {slot} = {expr}\n"
           f"    if r == {want}\n"
           f"        return 3\n"
           f"    return 4\n"
           f"\npub fn main() -> i32\n"
           f"    f({a}, {b})\n")
    got = _compile_run(tmp_path, name, src, compiler)
    assert got.returncode == 3, f"{name}: got {got.returncode}\n{got.stderr}"


# name -> (source, operator): each stops at the `^`, at the type its slot is.
STOPS = {
    # 255 * 255 * 255 is a u16 multiply in a u16 slot, and leaves u16.
    "u16_slot": ("fn f(a: u8) -> i32\n"
                 "    let r: u16 = ^a * a * a\n"
                 "    r as i32\n"
                 "\npub fn main() -> i32\n"
                 "    f(255)\n", "*"),
    # `p[i]` on a `*[N]i32` is an i32 (§7.8): no wider slot, so `+` is at i32.
    "array_pointer_elem": ("pub fn main() -> i32\n"
                           "    var a: [3]i32 = [0; 3]\n"
                           "    a[1] = 2147483647\n"
                           "    let p: *[3]i32 = @&a\n"
                           "    var n = ^p[1] + 1\n"
                           "    n - 1\n", "+"),
    # and so is an untyped `let` of one, through a global `*[N]i32`.
    "global_array_pointer_elem": ("var G: [3]i32 = [0; 3]\n"
                                  "var GP: *[3]i32 = null\n"
                                  "\npub fn main() -> i32\n"
                                  "    G[1] = 2147483647\n"
                                  "    GP = @&G\n"
                                  "    let y = GP[1]\n"
                                  "    let n = ^y + 1\n"
                                  "    n - 1\n", "+"),
}


def test_a_slot_stops_outside_its_type(tmp_path, compiler):
    for name, (marked, op) in STOPS.items():
        src, where = _located(marked)
        got = _compile_run(tmp_path, name, src, compiler)
        assert got.returncode == 1, f"{name}: {got.stderr}"
        assert f"{where}: integer overflow in `{op}`" in got.stderr, f"{name}: {got.stderr}"


# --- wrapping operators stay wrapping ----------------------------------------------

def _wrap_source(ty, op, a, b):
    return (f"fn f(a: {ty}, b: {ty}) -> i32\n"
            f"    let r = a {op}% b\n"
            f"    if r == WANT\n"
            f"        return 3\n"
            f"    return 4\n"
            f"\npub fn main() -> i32\n"
            f"    f({a}, {b})\n")


WRAPS = {
    "i8_add": ("i8", "+", 127, 1, -128),
    "i8_sub": ("i8", "-", -128, 1, 127),
    "i8_mul": ("i8", "*", 127, 2, -2),
    "u8_add": ("u8", "+", 255, 1, 0),
    "u8_sub": ("u8", "-", 0, 1, 255),
    "u8_mul": ("u8", "*", 255, 2, 254),
    "i32_add": ("i32", "+", 2147483647, 1, -2147483648),
    "u32_mul": ("u32", "*", 4294967295, 2, 4294967294),
    "i64_sub": ("i64", "-", -9223372036854775808, 1, 9223372036854775807),
    "u64_add": ("u64", "+", 18446744073709551615, 1, 0),
    "u64_mul": ("u64", "*", 18446744073709551615, 2, 18446744073709551614),
}


@pytest.mark.parametrize("name", sorted(WRAPS))
def test_wrapping_operator_does_not_trap(tmp_path, compiler, name):
    ty, op, a, b, want = WRAPS[name]
    src = _wrap_source(ty, op, a, b).replace("WANT", str(want))
    assert _compile_run(tmp_path, name, src, compiler).returncode == 3


# --- division and remainder -------------------------------------------------------

DIV_TRAPS = {
    # The signed minimum by -1 overflows the type.
    "i8_div_min": ("i8", "/", -128, -1, "integer overflow in `/`"),
    "i8_rem_min": ("i8", "%", -128, -1, "integer overflow in `%`"),
    "i32_div_min": ("i32", "/", -2147483648, -1, "integer overflow in `/`"),
    "i64_rem_min": ("i64", "%", -9223372036854775808, -1, "integer overflow in `%`"),
    # Division and remainder by zero, signed and unsigned.
    "i32_div_zero": ("i32", "/", 7, 0, "division by zero in `/`"),
    "u32_div_zero": ("u32", "/", 7, 0, "division by zero in `/`"),
    "i64_rem_zero": ("i64", "%", 7, 0, "division by zero in `%`"),
    "u8_rem_zero": ("u8", "%", 7, 0, "division by zero in `%`"),
}


@pytest.mark.parametrize("name", sorted(DIV_TRAPS))
def test_division_traps(tmp_path, compiler, name):
    ty, op, a, b, message = DIV_TRAPS[name]
    marked = (f"fn f(a: {ty}, b: {ty}) -> i32\n"
              f"    let r = ^a {op} b\n"
              f"    r as i32\n"
              f"\npub fn main() -> i32\n"
              f"    f({a}, {b})\n")
    src, where = _located(marked)
    got = _compile_run(tmp_path, name, src, compiler)
    assert got.returncode == 1, f"{name}: got {got.returncode}\n{got.stderr}"
    assert f"{where}: {message}" in got.stderr, f"{name}: {got.stderr!r}"


def test_unsigned_division_by_minus_one_is_not_a_trap(tmp_path, compiler):
    """Only the signed minimum by -1 overflows; a unsigned wraps nothing."""
    src = ("fn f(a: u32) -> i32\n"
           "    let r = a / 4294967295\n"
           "    if r == 0\n"
           "        return 3\n"
           "    return 4\n"
           "\npub fn main() -> i32\n"
           "    f(7)\n")
    assert _compile_run(tmp_path, "u32_div", src, compiler).returncode == 3


# --- shifts: the count must be in 0..width-1 --------------------------------------

SHIFT_TRAPS = {
    "u8_shl_width": ("u8", "<<", 1, 8, 8),
    "u8_shr_width": ("u8", ">>", 255, 8, 8),
    "i32_shl_width": ("i32", "<<", 1, 32, 32),
    "i64_shr_width": ("i64", ">>", 1, 64, 64),
    "i32_shl_negative": ("i32", "<<", 1, -1, 32),
    "i64_shr_negative": ("i64", ">>", 1, -1, 64),
}


@pytest.mark.parametrize("name", sorted(SHIFT_TRAPS))
def test_shift_count_out_of_range_stops_the_program(tmp_path, compiler, name):
    ty, op, a, b, width = SHIFT_TRAPS[name]
    marked = (f"fn f(a: {ty}, b: {ty}) -> i32\n"
              f"    let r = ^a {op} b\n"
              f"    r as i32\n"
              f"\npub fn main() -> i32\n"
              f"    f({a}, {b})\n")
    src, where = _located(marked)
    got = _compile_run(tmp_path, name, src, compiler)
    assert got.returncode == 1, f"{name}: got {got.returncode}\n{got.stderr}"
    want = f"{where}: shift count out of range in `{op}`"
    assert want in got.stderr, f"{name}: {got.stderr!r}"


@pytest.mark.parametrize("ty,op,a,b,want", [
    ("u8", "<<", 1, 7, 128),          # the last valid count
    ("u8", ">>", 128, 7, 1),
    ("i32", "<<", 1, 31, -2147483648),
    ("i64", ">>", -8, 1, -4),
    # Bits shifted out by `<<` don't trap: 255 << 4 is 240 in a u8.
    ("u8", "<<", 255, 4, 240),
])
def test_shift_counts_inside_the_width_do_not_trap(tmp_path, compiler, ty, op, a, b, want):
    src = (f"fn f(a: {ty}, b: {ty}) -> i32\n"
           f"    let r = a {op} b\n"
           f"    if r == {want}\n"
           f"        return 3\n"
           f"    return 4\n"
           f"\npub fn main() -> i32\n"
           f"    f({a}, {b})\n")
    assert _compile_run(tmp_path, f"{ty}_{op}_{b}", src, compiler).returncode == 3


def test_a_cast_still_truncates(tmp_path, compiler):
    src = ("fn f(x: i64) -> i32\n"
           "    let y = x as i32\n"
           "    if y == 0\n"
           "        return 3\n"
           "    return 4\n"
           "\npub fn main() -> i32\n"
           "    f(4294967296)\n")
    assert _compile_run(tmp_path, "cast_truncates", src, compiler).returncode == 3


# --- constant expressions: overflow is a compile error ---------------------------

# name -> (program, the diagnostic's pattern)
_OVERFLOW = r"integer overflow in `\+`"
CONST_ERRORS = {
    # A constant expression, folded by the const evaluator (array size).
    "array_size": ("fn f() -> void\n    var buf: [9223372036854775807 + 1]u8\n", _OVERFLOW),
    # An all-literal operator in value position, outside i64.
    "literal_value": ("pub fn main() -> i32\n    let z = 9223372036854775807 + 1\n    0\n", _OVERFLOW),
    # A named const folded to an overflowing i64.
    "named_const": ("const MAXV: i64 = 9223372036854775807\n"
                    "const OVER: i64 = MAXV + 1\n"
                    "pub fn main() -> i32\n    0\n",
                    r"ritz:2:1: (?:error: )?const 'OVER': value is not a constant expression "
                    r"\(integer overflow in `\+` in constant expression\)"),
}


@pytest.mark.parametrize("name", sorted(CONST_ERRORS))
def test_overflow_in_a_constant_expression_is_a_compile_error(tmp_path, compiler, name):
    program, pattern = CONST_ERRORS[name]
    comp, ll, _ = _compile(tmp_path, name, program, compiler)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} {name}: accepted a constant overflow:\n{out}"
    assert not ll.exists()
    assert re.search(pattern, out), out
