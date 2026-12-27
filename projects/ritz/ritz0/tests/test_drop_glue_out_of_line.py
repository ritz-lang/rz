"""A type's drop glue is written once per module, not at every drop site (AGAST #7466).

ritz1 wrote the glue of a value it drops (its own drop, then each move-only
field's, recursively) inline at the drop site. A value dropped at many sites
paid its whole tree at each one: steven's async port put a 25 KB `Session`
drop on every exit of every poll fn, and `__ritz_main`'s one drop of the main
future walked every nested future, 8,526 calls in 1.6 MB of IR. Its build took
ten times as long.

The IR rows count work: the drop calls of a fixed type must not grow with the
number of sites that drop it, nor with how deep its futures nest. The run
rows check that every value is still dropped exactly once: on each early
return, at an async chain's end, and when the chain is dropped suspended.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from test_ref_into_value import COMPILERS, RITZ1_BUILD, _batch_compile, _emit, _link
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

FIELDS = 6

PRELUDE = (
    "var g_drops: i64 = 0\nvar g_n: i32 = 0\n\n"
    "struct Inner\n    id: i64\n\n"
    "impl Drop for Inner\n    fn drop(self: @&Inner)\n        g_drops += 1\n\n"
    "struct Outer\n" + "".join(f"    f{i}: Inner\n" for i in range(FIELDS)) + "\n"
    "fn outer() -> Outer\n    Outer { "
    + ", ".join(f"f{i}: Inner {{ id: {i} }}" for i in range(FIELDS)) + " }\n\n"
    "# A poll source, Pending every other call.\n"
    "fn tick() -> Option<i32>\n    g_n = g_n + 1\n    if g_n % 2 != 0\n        return None\n    Some(1)\n\n"
)


def early_returns(sites: int) -> str:
    """`leave` holds an Outer and can return at `sites` places; main takes
    the first and checks that all six Inners were dropped, once."""
    body = "".join(f"    if n == {k}\n        return {k}\n" for k in range(sites))
    return (PRELUDE + f"fn leave(n: i64) -> i64\n    let o: Outer = outer()\n{body}    o.f0.id\n\n"
            f"pub fn main() -> i32\n    let got: i64 = leave(0)\n"
            f"    if got != 0 or g_drops != {FIELDS}\n        return 1\n    0\n")


def chain(depth: int) -> str:
    """`f<k>` holds an Outer across its await of `f<k-1>`; `f0` awaits tick."""
    out = "async fn f0() -> i64\n    let o: Outer = outer()\n    let _ = await tick()\n    o.f0.id\n\n"
    for k in range(1, depth):
        out += (f"async fn f{k}() -> i64\n    let o: Outer = outer()\n"
                f"    let v: i64 = await f{k - 1}()\n    v + o.f1.id\n\n")
    return PRELUDE + out


def chain_run(depth: int) -> str:
    """The chain's future kept in main and awaited to its end."""
    return (chain(depth) + f"pub fn main() -> i32\n    var p = f{depth - 1}()\n    let got: i64 = await p\n"
            f"    if got != {depth - 1} or g_drops != {FIELDS * depth}\n        return 1\n    0\n")


def chain_suspended(depth: int) -> str:
    """Polled once, every level holds its Outer and f0 waits on tick: dropping
    the future drops each Outer, once."""
    return (chain(depth) + f"fn cut()\n    var p = f{depth - 1}()\n    let done: bool = future_poll(@&p)\n\n"
            f"pub fn main() -> i32\n    cut()\n    if g_drops != {FIELDS * depth}\n        return 1\n    0\n")


def held_across_returns(decl: str, drops: int, setup: str = "") -> str:
    """`keep` declares `decl` and returns at one of three places; main takes
    each in turn and checks `drops` drops per call."""
    body = "".join(f"    if n == {k}\n        return {k}\n" for k in range(3))
    calls = "".join(f"    if keep({k}) != {k} or g_drops != {drops * (k + 1)}\n        return {k + 1}\n"
                    for k in range(3))
    return (PRELUDE + setup + f"fn keep(n: i64) -> i64\n{decl}{body}    9\n\n"
            f"pub fn main() -> i32\n{calls}    0\n")


def unfinished(cut: str, log: int) -> str:
    """LANGUAGE_SPEC §16.5: `work` holds `p`, `a` and `b`; `cut` drops its
    future unfinished, which must leave `log`, the drops in order."""
    return ("var g_log: i64 = 0\nvar g_n: i32 = 0\n\n"
            "struct G\n    id: i64\n\n"
            "impl Drop for G\n    fn drop(self: @&G)\n        g_log = g_log * 10 + self.id\n\n"
            "fn tick() -> Option<i32>\n    g_n = g_n + 1\n    if g_n % 2 != 0\n        return None\n    Some(1)\n\n"
            "async fn work(p: G) -> i64\n    let a: G = G { id: 2 }\n    let b: G = G { id: 3 }\n"
            "    let _ = await tick()\n    p.id + a.id + b.id\n\n"
            f"fn cut()\n{cut}\npub fn main() -> i32\n    cut()\n    if g_log != {log}\n        return 1\n    0\n")


ENUM = "enum Held\n    Empty\n    One(Outer)\n\n"
EAT = "fn eat(i: Inner) -> i64\n    i.id\n\n"

ROWS = {
    "every_early_return_drops_the_held_value_once": (early_returns(12), 0),
    "an_enum_payload_is_dropped_once": (
        held_across_returns("    let h: Held = Held.One(outer())\n", FIELDS, ENUM), 0),
    "an_option_payload_is_dropped_once": (
        held_across_returns("    let h: Option<Outer> = Some(outer())\n", FIELDS), 0),
    "each_element_of_an_array_is_dropped_once": (
        held_across_returns("    let xs: [3]Outer = [outer(), outer(), outer()]\n", 3 * FIELDS), 0),
    "a_partly_moved_struct_drops_the_rest_once": (
        held_across_returns("    let o: Outer = outer()\n    let got: i64 = eat(o.f2)\n", FIELDS, EAT), 0),
    "a_finished_chain_drops_each_level_once": (chain_run(6), 0),
    "a_suspended_chain_drops_each_level_once": (chain_suspended(6), 0),
    "a_suspended_future_drops_its_locals_then_its_parameter": (
        unfinished("    var f = work(G { id: 1 })\n    let done: bool = future_poll(@&f)\n", 321), 0),
    "a_future_never_polled_drops_its_parameter": (
        unfinished("    var f = work(G { id: 1 })\n", 1), 0),
}


# Row -> the ticket of what the compiler still gets wrong.
GAPS = {"ritz0": {"a_suspended_chain_drops_each_level_once": 7293,
                  "a_suspended_future_drops_its_locals_then_its_parameter": 7293,
                  "a_future_never_polled_drops_its_parameter": 7293}}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_values_are_dropped_once_on_every_path(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS, GAPS.get(compiler))


# ---- a mask wider than 64 bits, through rllvm ----------------------------
#
# A partly moved binding's glue fn takes its moved-field mask, one bit per
# movable path. Past 64 paths the mask is an i96 or wider, which rllvm
# splits into words but cannot take as a parameter. Harland has no clang to
# fall back to, so these rows are compiled by rllvm alone and run.

WIDE_FIELDS = 70

WIDE = ("struct Wide\n" + "".join(f"    w{i}: Inner\n" for i in range(WIDE_FIELDS)) + "\n"
        "fn wide() -> Wide\n    Wide { "
        + ", ".join(f"w{i}: Inner {{ id: {i} }}" for i in range(WIDE_FIELDS)) + " }\n\n" + EAT)

WIDE_ROWS = {
    "a_wide_partly_moved_struct_drops_the_rest_once": (
        held_across_returns("    let o: Wide = wide()\n    let got: i64 = eat(o.w67)\n",
                            WIDE_FIELDS, WIDE), 0),
    "a_wide_struct_moved_from_on_one_path_drops_the_rest_once": (
        held_across_returns("    let o: Wide = wide()\n    if n == 1\n        let got: i64 = eat(o.w3)\n",
                            WIDE_FIELDS, WIDE), 0),
}


def _rllvm_build(rllvm: Path):
    """assert_runs's `build`: the module compiled by rllvm, never clang; clang
    only links the object."""
    def build(compiler, path, work):
        ll = work / "main.ll"
        comp = _emit(compiler, path, ll, work)
        if comp.returncode != 0 or not ll.exists():
            return False, comp.stdout + comp.stderr, None
        obj = work / "main.o"
        cc = subprocess.run([str(rllvm), "-c", str(ll), "-o", str(obj)],
                            capture_output=True, text=True, timeout=300, check=False)
        if cc.returncode != 0:
            return False, cc.stderr, None
        return _link(compiler, obj, work)[0].returncode == 0, "", work / "main"
    return build


@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1"])
def test_a_wide_mask_reaches_its_glue_fn_through_rllvm(compiler, rllvm, tmp_path):
    assert_runs(compiler, tmp_path, WIDE_ROWS, build=_rllvm_build(rllvm), compile=_batch_compile)


# ---- IR: the work does not grow with the drop sites ----------------------

INNER_DROP = re.compile(r'call void @"?Inner_drop(__\w+)?"?\(')
ANY_CALL = re.compile(r"^\s+call void @", re.MULTILINE)


def _ir(compiler: str, tmp_path: Path, name: str, source: str) -> str:
    src = tmp_path / f"{name}.ritz"
    src.write_text(source)
    ll = src.with_suffix(".ll")
    subprocess.run([str(RITZ1_BUILD / compiler), str(src), "-o", str(ll)],
                   cwd=tmp_path, check=True, capture_output=True, timeout=300)
    return ll.read_text()


def _fn_body(ir: str, fn: str) -> str:
    m = re.search(rf"^define [^\n]*@{re.escape(fn)}\(.*?^}}", ir, re.MULTILINE | re.DOTALL)
    assert m, f"no `define @{fn}` in the IR"
    return m.group(0)


@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1"])
def test_a_types_glue_does_not_grow_with_its_drop_sites(compiler, tmp_path):
    few = _ir(compiler, tmp_path, "few", early_returns(2))
    many = _ir(compiler, tmp_path, "many", early_returns(20))
    assert len(INNER_DROP.findall(few)) == len(INNER_DROP.findall(many)), \
        "an Outer's six Inner drops are written again at every return"


@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1"])
def test_a_futures_glue_does_not_grow_with_its_depth(compiler, tmp_path):
    shallow = _ir(compiler, tmp_path, "shallow", chain_run(3))
    deep = _ir(compiler, tmp_path, "deep", chain_run(8))
    assert len(ANY_CALL.findall(_fn_body(shallow, "main"))) == \
        len(ANY_CALL.findall(_fn_body(deep, "main"))), \
        "main's drop of the future walks every nested future"
    assert len(INNER_DROP.findall(shallow)) == len(INNER_DROP.findall(deep)), \
        "each level's Outer glue is written out again"
