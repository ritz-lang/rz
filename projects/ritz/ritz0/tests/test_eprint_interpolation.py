"""AGAST #1641: the `eprint` builtin, and StrView values in print/eprint placeholders.

THE GAP

    eprint("option '{name}' needs a value\\n")    # name: StrView

had two problems. There was no stderr counterpart to `print`, so error paths
were hand-rolled chains of eprints/eprint_int calls. And `{name}` was a
compile error in both compilers when `name` was a StrView
(`Cannot print value of type {i8*, i64}`), which is the most common thing a
message wants to print.

THE FIX

* `eprint(<literal>)` lowers exactly as `print(<literal>)` does, but writes to
  fd 2. That covers the placeholder rules, the `{{` escape, and the c-string
  rejection from #1394. ritz0 threads the fd through `_emit_interp_string_print`
  and `_emit_print_value`, and ritz1 passes 2 to `emit_print_literal`, which
  #1521 already parameterised by fd.
* A StrView placeholder (including the `%Span$u8` a bare `"..."` produces, and
  an `@StrView` / `*StrView`) writes its `len` bytes from `ptr`. It does not
  stop at a NUL, and it does not run past `len`.
* A String prints through its view, `s.as_view()` (ritzlib.string);
  that case lives in the matrix file test/test_eprint_interpolation.ritz.

ORACLE

Each program is compiled by ritz0 and by ritz1 and run. Both binaries must
exit 0 and produce byte-identical stdout AND stderr, and each stream is also
pinned to a literal, so a bug both compilers share cannot pass.
"""

import os
import re
import subprocess
from pathlib import Path

import fast_link
import pytest
from ritz0_inproc import run_ritz0
from test_ritz1_builtin_struct_shadow import RITZ1_BIN, RITZ_ROOT, RITZ_START

# Build ritz1 (and the runtime start object) once for the module.
pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("ritz1_bin")]

COMPILERS = ("ritz0", "ritz1_bootstrap")


def _compile(compiler: str, tmp_path: Path, name: str, program: str):
    """Compile `program`; return (CompletedProcess, path to .ll)."""
    src = tmp_path / f"{name}_{compiler}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        cmd = [str(RITZ1_BIN), str(src), "-o", str(ll)]
        proc = subprocess.run(
            cmd,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    return proc, ll


def _run(compiler: str, tmp_path: Path, name: str, program: str):
    """Compile, link, run; return (stdout, stderr) bytes. Asserts each step."""
    comp, ll = _compile(compiler, tmp_path, name, program)
    assert comp.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile {name}:\n"
        f"{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}"
    )
    exe = tmp_path / f"{name}_{compiler}"
    link_cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler == "ritz1_bootstrap":
        link_cmd.insert(2, str(RITZ_START))
    link = fast_link.clang(link_cmd, cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, (
        f"{compiler} emitted IR that would not link for {name}:\n{link.stderr[-2000:]}"
    )
    run = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False)
    assert run.returncode == 0, (
        f"{compiler} binary for {name} exited {run.returncode}; "
        f"stderr={run.stderr[-500:]!r}"
    )
    return run.stdout, run.stderr


def _assert_parity(
    tmp_path: Path, name: str, program: str, out: bytes, err: bytes
) -> None:
    got = {c: _run(c, tmp_path, name, program) for c in COMPILERS}
    for c in COMPILERS:
        # Literal pins first: they name the right answer, not just agreement.
        assert got[c][0] == out, f"{c} stdout for {name}: {got[c][0]!r}"
        assert got[c][1] == err, f"{c} stderr for {name}: {got[c][1]!r}"


# ---------------------------------------------------------------------------
# eprint: same lowering as print, fd 2.
# ---------------------------------------------------------------------------

EPRINT_SCALARS = """\
fn twice(n: i64) -> i64
    return n * 2

pub fn main() -> i32
    let x: i64 = -21
    let b: i32 = 7
    let t: bool = true
    let s: *u8 = c"cs"
    eprint("x={x} b={b} t={t} cmp={x > 0} call={twice(x)} s={s}\\n")
    eprint("plain\\n")
    return 0
"""


INTERLEAVED = """\
pub fn main() -> i32
    let n: i64 = 3
    print("out {n}\\n")
    eprint("err {n}\\n")
    print("out2\\n")
    eprint("err2 {{n}}\\n")
    return 0
"""


# eprint's value, a Result<(), Errno>, needs ritzlib.errno
# (test_print_result.py pins it); here each call is a statement.
EPRINT_PLAIN = """\
pub fn main() -> i32
    eprint("abcd\\n")
    eprint(c"cstr ok\\n")
    return 0
"""


# ---------------------------------------------------------------------------
# StrView placeholders, in print and eprint.
# ---------------------------------------------------------------------------

STRVIEW = """\
import ritzlib.strview

struct Opt
    name: StrView
    n: i64

fn pick(i: i64) -> StrView
    if i > 0
        return "yes"
    return "no"

fn by_param(v: StrView)
    print("param=[{v}]\\n")

fn by_ref(v: @StrView)
    print("ref=[{v}]\\n")

pub fn main() -> i32
    let v: StrView = "view"
    # A view of 2 bytes onto a longer NUL-terminated buffer: prints exactly
    # 2 bytes, so the printer uses len, not strlen.
    let part: StrView = StrView { ptr: c"hello", len: 2 }
    let empty: StrView = StrView { ptr: c"zzz", len: 0 }
    let o: Opt = Opt { name: "opt", n: 1 }
    print("local=[{v}] part=[{part}] empty=[{empty}]\\n")
    print("call=[{pick(1)}],[{pick(0)}] field=[{o.name}]\\n")
    by_param(v)
    by_ref(@v)
    eprint("option '{v}' needs a value ({part})\\n")
    return 0
"""


# One test runs every row (to keep the suite
# under its cap); each row is still checked, and named, on its own.
#   eprint_scalars: eprint writes stderr only
#   interleaved:    print and eprint keep their streams
#   eprint_plain:   a plain eprint takes a c"..." too
#   awaits:         an await in a placeholder, in a sync fn and in an async one,
#                   where it is pending and the placeholders keep their order
#   strview:        a StrView placeholder prints len bytes, not to a NUL
AWAITS = """\
var g_polls: i32 = 0

fn ready() -> Option<i32>
    g_polls += 1
    if g_polls % 3 != 0
        return None
    Some(g_polls)

async fn slow() -> i32
    await ready()

async fn add(a: i32, b: i32) -> i32
    a + b

async fn go() -> i32
    var total: i32 = 1
    for i in 0..2
        print("{total} {await slow()} {total + 1}\\n")
        total += 1
    eprint("{if total > 2 then await slow() else 0}\\n")
    total

fn main() -> i32
    print("{await add(1, 2)}\\n")
    var f = go()
    var pending: i32 = 0
    while not future_poll(@&f)
        pending += 1
    pending - 6
"""

PARITY = {
    "awaits": (AWAITS, b"3\n1 3 2\n2 6 3\n", b"9\n"),
    "eprint_scalars": (
        EPRINT_SCALARS,
        b"",
        b"x=-21 b=7 t=true cmp=false call=-42 s=cs\nplain\n",
    ),
    "interleaved": (INTERLEAVED, b"out 3\nout2\n", b"err 3\nerr2 {n}\n"),
    "eprint_plain": (EPRINT_PLAIN, b"", b"abcd\ncstr ok\n"),
    "strview": (
        STRVIEW,
        (
            b"local=[view] part=[he] empty=[]\ncall=[yes],[no] field=[opt]\n"
            b"param=[view]\nref=[view]\n"
        ),
        b"option 'view' needs a value (he)\n",
    ),
}


def test_every_parity_row(tmp_path):
    failed = []
    for name, (program, out, err) in PARITY.items():
        try:
            _assert_parity(tmp_path, name, program, out, err)
        except AssertionError as e:
            failed.append(f"{name}: {e}")
    assert not failed, "\n\n".join(failed)


# String (string_as_view) is covered by the matrix file
# ritz0/test/test_eprint_interpolation.ritz: it needs ritzlib.string linked,
# which this single-file harness does not do.


# ---------------------------------------------------------------------------
# Fail closed, as print does.
# ---------------------------------------------------------------------------

REJECT = {
    # Mirrored: c"..." does not interpolate.
    "eprint_cstring": ('let x: i64 = 1\n    eprint(c"c={x}\\n")', "eprint("),
    "eprint_empty": ('eprint("e={}\\n")', "eprint("),
    "eprint_float": ('let f: f64 = 1.5\n    eprint("f={f}\\n")', "eprint("),
}

# The rows both compilers refuse in the same words: ritz1 from Sema, as a
# checked error, not as an emitter that cannot lower the print.
SAME_WORDS = {
    "eprint_cstring": (
        "`c\"...\"` literals do not interpolate: the placeholder would be printed "
        "verbatim. Use a plain string literal `\"...\"` here, or `{{` to print a "
        "literal brace"
    ),
    "eprint_float": "type `f64` doesn't implement Display; add `impl Display for f64`",
}


def _check_reject(tmp_path, case: str) -> None:
    body, marker = REJECT[case]
    program = "pub fn main() -> i32\n    " + body + "\n    return 0\n"
    for compiler in COMPILERS:
        comp, _ = _compile(compiler, tmp_path, f"reject_{case}", program)
        assert comp.returncode != 0, (
            f"{compiler} accepted {case}:\n{comp.stdout[-1000:]}\n{comp.stderr[-1000:]}"
        )
        line = next(
            i for i, text in enumerate(program.splitlines(), 1) if marker in text
        )
        if compiler == "ritz1_bootstrap":
            assert re.search(rf"\.ritz:{line}:\d+: error: ", comp.stderr), (
                comp.stderr
            )
        if case in SAME_WORDS:
            text = comp.stdout + comp.stderr
            assert re.search(rf"\.ritz:{line}:\d+: ", text), (compiler, text)
            assert SAME_WORDS[case] in text, (compiler, text)
            assert "ritz1 cannot emit" not in text, (compiler, text)
        if case == "eprint_cstring":
            # The c-string refusal names the fix, not just the failure.
            assert "do not interpolate" in comp.stdout + comp.stderr, (
                compiler,
                comp.stderr,
            )


def test_eprint_rejects_what_print_rejects(tmp_path):
    """Every REJECT row, by name, in one test (AGAST #4962, the suite cap)."""
    failed = []
    for case in sorted(REJECT):
        try:
            _check_reject(tmp_path, case)
        except AssertionError as e:
            failed.append(f"{case}: {e}")
    assert not failed, "\n\n".join(failed)
