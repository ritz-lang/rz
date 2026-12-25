"""A constructor's payload is typed where it is written (AGAST #7140).

    let d = match opt
        Some(c) => Some(c.text())       # text() returns a struct
        None => None

ritz1 named d's enum from outside the arm, where `c` means nothing, and took the
payload for an i64: d was an Option<i64> holding eight bytes of the struct.  The
same struct in a slot declared `Option<i64>` was stored whole, past the slot's end.

What runs on all three compilers is ritz0/test/test_diff_let_ctor_arm_payload.ritz.
Here: the payloads ritz0 refuses to infer and ritz1 names, and the refusals.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
RITZ1S = ["ritz1_bootstrap", "ritz1"]
COMPILERS = ["ritz0", *RITZ1S]

_TYPES = """struct Text
    a: i64
    b: i64
    c: i64
impl Text
    fn flip(self: @Text) -> Text
        Text { a: self.c, b: self.b, c: self.a }
    fn code(self: @Text) -> i32
        (self.a * 100 + self.b * 10 + self.c) as i32
struct Code
    t: Text
    rows: [2]Text
    m: i32
impl Code
    fn text(self: @Code) -> Text
        self.t
fn code() -> Code
    let t = Text { a: 1, b: 2, c: 3 }
    Code { t: t, rows: [t, t.flip()], m: 20 }
fn some_code() -> Option<Code>
    Some(code())
fn show(d: Option<Text>) -> i32
    match d
        Some(x) => x.code()
        None => 1
"""


def _main(*lines, fn="fn main() -> i32\n"):
    return fn + "".join(f"    {line}\n" for line in lines)


def _shown(payload):
    """`d` from an arm building `payload`, passed to show()."""
    return _TYPES + _main("let d = match some_code()", f"    Some(c) => Some({payload})",
                          "    None => None", "show(d)")


# ritz1 names these; the exit code is what the program says.
NAMED = {
    "field": (_shown("c.t"), 123),
    "element": (_shown("c.rows[1]"), 321 % 256),
    "a_let_in_the_arm": (
        _TYPES + _main("let d = match some_code()", "    Some(c) =>", "        let t = c.text()",
                       "        Some(t)", "    None => None", "show(d)"), 123),
    "the_binding_itself": (
        _TYPES + _main("let d = match some_code()", "    Some(c) => Some(c)", "    None => None",
                       "match d", "    Some(x) => x.t.code()", "    None => 1"), 123),
    "an_i32_field": (
        _TYPES + "fn small(d: Option<i32>) -> i32\n    match d\n        Some(x) => x\n"
        "        None => 1\n"
        + _main("let d = match some_code()", "    Some(c) => Some(c.m)", "    None => None",
                "small(d)"), 20),
    # Each let is typed for the next one's arms.
    "from_another_untyped_let": (
        _TYPES + _main("let e = match some_code()", "    Some(c) => Some(c.text())",
                       "    None => None", "let d = match e", "    Some(t) => Some(t.flip())",
                       "    None => None", "show(d)"), 321 % 256),
    # An earlier arm bound the same name to another type.
    "a_name_an_earlier_arm_bound": (
        _TYPES + _main("let n: Option<i64> = Some(1)", "let z = match n", "    Some(c) => c",
                       "    None => 0", "let d = match some_code()", "    Some(c) => Some(c.t)",
                       "    None => None", "show(d)"), 123),
}


def _misfit(want):
    return f"`Some`'s payload is `{want}` but this argument has type `Text`"


# name: (program, the line of the misfit's `Some(`, message), on every compiler.
REFUSED = {
    "a_typed_let": (
        _TYPES + _main("let d: Option<i64> = match some_code()", "    Some(c) => Some(c.text())",
                       "    None => None", "0"), "Some(c.text())", _misfit("i64")),
    "an_argument": (
        _TYPES + "fn take(d: Option<i64>) -> i32\n    0\n"
        + _main("take(Some(code().text()))"), "Some(code().text())", _misfit("i64")),
    "a_tail": (
        _TYPES + _main("match some_code()", "    Some(c) => Some(c.text())", "    None => None",
                       fn="fn go() -> Option<i64>\n") + _main("0"),
        "Some(c.text())", _misfit("i64")),
    # An untyped let takes the enum of the fn's return type.
    "an_untyped_let_in_an_option_fn": (
        _TYPES + _main("let d = match some_code()", "    Some(c) => Some(c.text())",
                       "    None => None", "d", fn="fn go() -> Option<i64>\n") + _main("0"),
        "Some(c.text())", _misfit("i64")),
    # Reported at the payload, ahead of the call that takes d for what it holds.
    "an_untyped_let_read_as_its_payload": (
        _TYPES + _main("let d = match some_code()", "    Some(c) => Some(c.text())",
                       "    None => None", "Some(show(d) as i64)", fn="fn go() -> Option<i64>\n")
        + _main("0"), "Some(c.text())", _misfit("i64")),
    # Bare `Http(3)` would be the slot's Remote; this one names its enum.
    "a_plain_enum_sharing_a_generic_ones_variant": (
        "enum Fault\n    Http(i64)\nenum Remote<S>\n    Http(S)\n"
        + _main("let r: Option<Remote<i64>> = Some(Fault.Http(3))", "0"),
        "Some(Fault.Http(3))",
        "`Some`'s payload is `Remote$i64` but this argument has type `Fault`"),
}

_UNNAMED = "this constructor's type can't be inferred here: bind it with a typed `let` first"


def _compile(request, compiler, tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    ll = tmp_path / "unit.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    args = [str(src), "-o", str(ll)]
    if compiler == "ritz0":
        return run_ritz0(args, cwd=tmp_path, env=env, timeout=300), ll
    request.getfixturevalue("ritz1_bin")
    return subprocess.run([str(RITZ1_BUILD / compiler), *args], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=300), ll


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
@pytest.mark.parametrize("name", sorted(NAMED))
def test_ritz1_types_the_payload_in_its_arm(request, tmp_path, compiler, name):
    source, code = NAMED[name]
    proc, ll = _compile(request, compiler, tmp_path, source)
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-800:]
    exe = tmp_path / "unit"
    fast_link.clang(["clang", "-w", str(ll), str(RITZ_START), "-o", str(exe), "-nostdlib"],
                    check=True)
    assert subprocess.run([str(exe)], timeout=60).returncode == code


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_struct_is_no_payload_of_another_type(request, tmp_path, compiler, name):
    source, ctor, message = REFUSED[name]
    proc, ll = _compile(request, compiler, tmp_path, source)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"{compiler} accepted {name}"
    lines = source.split("\n")
    line = next(i for i, text in enumerate(lines, 1) if ctor in text)
    col = lines[line - 1].index(ctor) + len("Some(") + 1
    assert re.search(rf"unit\.ritz:{line}:{col}: (?:error: )?{re.escape(message)}$", out, re.M), \
        out[-800:]
    assert not ll.exists()


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
def test_ritz1_refuses_a_payload_it_cannot_name(request, tmp_path, compiler):
    source = _shown("(c.m, 4)")
    proc, ll = _compile(request, compiler, tmp_path, source)
    assert proc.returncode != 0
    line = next(i for i, text in enumerate(source.split("\n"), 1) if "(c.m, 4)" in text)
    assert f"unit.ritz:{line}:20: error: {_UNNAMED}" in proc.stdout + proc.stderr
    assert not ll.exists()
