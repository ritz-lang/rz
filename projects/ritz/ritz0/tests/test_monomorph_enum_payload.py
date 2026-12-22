"""AGAST #5341: an enum variant's payload types are monomorph instantiations.

A non-generic enum's variant payload is concrete source — `Func(Option<StrView>)`
— but monomorph's `_visit_item` had no `EnumDef` branch, so a generic the payload
named was never registered from there.  Whatever else used the generic first
decided which instance the payload got: for z8's
`Function(FunctionKind, Option<StrView>, ChildRun, NodeId)` the `Option` instance
that won was `Option<SplitPair>`, from `StrView.split_once`, and the enum's
payload field lowered at that 32-byte type.  The ticket's repro died with

    cannot store %"struct.ritz_module_1.StrView" to %"struct.ritz_module_1.SplitPair"*

and the same field-offset shift made a library method read `ChildRun.count` as 0
while a direct `match` in the test read it correctly.

A generic enum has the same hole one level down: `Holder<Box<T>>`'s payload is an
instance only once `T` is substituted, so the specialization round must register
it before the fields are mangled, as a struct's `_register_field_instances` does.

Each repro compiles, links and exits 0, so a wrong registration fails the compile
or the run rather than silently reading the wrong layout.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link

RITZ_ROOT = Path(__file__).resolve().parents[2]


REPRO_SRC = """\
import ritzlib.option { Option }
import ritzlib.strview { StrView }

enum Kind
    Decl
    Expr

struct Run
    start: i64
    count: i64

enum MixedFour
    Func(Kind, Option<StrView>, Run, i64)
    Num(f64)

impl MixedFour
    fn count_inside(self: @MixedFour) -> i64
        match self
            Func(kind, name, run, body) => run.count
            Num(_) => 0

pub fn main() -> i32
    let n: MixedFour = MixedFour.Func(Kind.Decl, Some("f"), Run { start: 7, count: 3 }, 42)
    if n.count_inside() != 3
        return 1
    0
"""


GENERIC_SRC = """\
struct Box<T>
    value: T

enum Holder<T>
    H(Box<T>)
    N

fn unwrap(h: @Holder<i64>) -> i64
    match h
        H(b) => b.value
        N => 0

pub fn main() -> i32
    let h: Holder<i64> = N
    if unwrap(@h) != 0
        return 1
    0
"""


def _compile_and_run(tmp_path: Path, name: str, source: str):
    from ritz0_inproc import run_ritz0

    src = tmp_path / f"{name}.ritz"
    src.write_text(source)
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    assert comp.returncode == 0 and ll.exists(), comp.stderr[-2000:]
    exe = tmp_path / name
    link = fast_link.clang(["clang", str(ll), "-o", str(exe), "-nostdlib"],
                           capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-2000:]
    return ll.read_text(), subprocess.run([str(exe)], timeout=60).returncode


@pytest.mark.integration
def test_non_generic_enum_payload_names_its_own_option(tmp_path: Path):
    """The ticket's program: the payload is `Option<StrView>`, not SplitPair."""
    ir, rc = _compile_and_run(tmp_path, "enum_option", REPRO_SRC)
    assert "Option$StrView" in ir
    assert rc == 0


@pytest.mark.integration
def test_generic_enum_payload_registers_after_substitution(tmp_path: Path):
    """`Holder<i64>`'s payload is `Box<i64>`, built by the specialization round."""
    ir, rc = _compile_and_run(tmp_path, "enum_generic", GENERIC_SRC)
    assert "Box$i64" in ir
    assert rc == 0


# `Node<Msg>` is specialised in the first round, and its field is the first to
# name `Option<Choices<Msg>>`: the field's type and the `let`'s are one type.
FIELD_SRC = """\
import ritzlib.option { Option }

struct Choices<M>
    chosen: M

struct Node<M>
    id: i64
    choices: Option<Choices<M>>

struct Msg
    code: i64

fn node<M>(chosen: M) -> Node<M>
    Node<M> { id: 1, choices: Some(Choices<M> { chosen: chosen }) }

fn chosen_or<M>(n: Node<M>, other: M) -> M
    let choices: Option<Choices<M>> = n.choices
    match choices
        Some(c) => c.chosen
        None => other

pub fn main() -> i32
    let n: Node<Msg> = node<Msg>(Msg { code: 7 })
    if chosen_or<Msg>(n, Msg { code: 0 }).code != 7
        return 1
    return 0
"""


@pytest.mark.integration
def test_a_struct_field_is_first_to_name_an_enum_instance(tmp_path: Path):
    ir, rc = _compile_and_run(tmp_path, "field_first", FIELD_SRC)
    assert "Option$Choices$Msg" not in ir, "one type has two names"
    assert rc == 0
