#!/usr/bin/env python3
"""Expected-enum threading through control-flow tails (AGAST #1321).

`_emit_expr_with_expected_enum` forces an unqualified variant constructor
(`Some(x)`) to the enum the context demands. It was only applied to a
function's tail expression *directly*: if the tail was an `if` or a `match`,
the expectation was dropped and every variant constructor in the arm tails
fell back to the global `variant_to_enum` map — which points at whichever
specialization was registered last.

angelo's font.ritz shape: a function returning `Option<GlyphOutline>` whose
tail is a match over a `Result`, with `Some(outline)` inside an inner match
arm. With another `Option<Glyph>` in scope, `Some` resolved to
`Option$Glyph` and construction died with::

    cannot store %"...GlyphOutline" to %"...Glyph"*: mismatching types

The fix threads the expectation through if/match arm tails and block tails,
clearing it at statement boundaries so nested statements do not inherit it.
"""

import os
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration


def _compile(tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    return run_ritz0([str(src), "-o", str(tmp_path / "unit.ll"), "--no-runtime"])


# Two Option payload types. `use_b` sits between `pick` and `main`, so `Option$B`
# is the later registration and the global `Some` binding points at it — module-level type collection means the
# global `Some` binding cannot be trusted inside `pick`; only the expectation
# from `pick`'s return type can pick `Option$A`.
NESTED_ARM_VARIANT = """\
struct A
    x: i32

struct B
    y: i32

fn pick(n: i32) -> Option<A>
    match n
        1 =>
            match n + 1
                2 => Some(A { x: 1 })
                _ => None
        _ => None

fn use_b(n: i32) -> Option<B>
    if n == 1
        return Some(B { y: 2 })
    return None

fn main() -> i32
    match pick(1)
        Some(a) => a.x - 1
        None => 7
"""


def test_variant_in_nested_match_arm_uses_expected_enum(tmp_path):
    """`Some(A{..})` two match levels below the fn tail must build Option$A."""
    result = _compile(tmp_path, NESTED_ARM_VARIANT)
    assert result.returncode == 0, (
        f"variant constructor in nested match arm failed to compile:\n"
        f"{result.stderr}"
    )


# The same shape through an `if` tail instead of a match.
IF_TAIL_VARIANT = """\
struct A
    x: i32

struct B
    y: i32

fn pick(n: i32) -> Option<A>
    if n == 1
        Some(A { x: 1 })
    else
        None

fn use_b(n: i32) -> Option<B>
    if n == 1
        return Some(B { y: 2 })
    return None

fn main() -> i32
    match pick(1)
        Some(a) => a.x - 1
        None => 7
"""


def test_variant_in_if_tail_uses_expected_enum(tmp_path):
    """`Some(A{..})` in an if/else tail must build Option$A."""
    result = _compile(tmp_path, IF_TAIL_VARIANT)
    assert result.returncode == 0, (
        f"variant constructor in if tail failed to compile:\n{result.stderr}"
    )

# Assignment in a match arm goes through `_emit_assign_expr`, not
# `AssignStmt` — the latter already resolved the variant against the target's
# enum, the former did not (font.ritz: `Ok(cmap) => self.cmap = Some(cmap)`).
ASSIGN_IN_ARM = """\
struct A
    x: i32

struct B
    y: i32

struct Holder
    slot: Option<A>

fn fill(h:& Holder, n: i32)
    match n
        1 => h.slot = Some(A { x: 1 })
        _ => h.slot = None

fn use_b(n: i32) -> Option<B>
    if n == 1
        return Some(B { y: 2 })
    return None

fn main() -> i32
    var h = Holder { slot: None }
    fill(@&h, 1)
    match h.slot
        Some(a) => a.x - 1
        None => 7
"""


def test_variant_assigned_in_match_arm_uses_target_enum(tmp_path):
    """`h.slot = Some(A{..})` as an arm body must build the target's enum."""
    result = _compile(tmp_path, ASSIGN_IN_ARM)
    assert result.returncode == 0, (
        f"variant assignment in match arm failed to compile:\n{result.stderr}"
    )


# jamz's app.ritz imports iris's `Effect`, which declares its own
# `None`, and another enum in the closure, which app.ritz doesn't see, declares
# one too. So the import resolver writes a bare `None` as `Effect.None` and
# marks it `bare_carrier` (`_qualify_seen_variants`); an Option slot takes it back as Option's `None`
# (`_slot_carrier_ctor`). The `AssignStmt` path did; the match-arm assignment
# (`Ok(_) => self.fault = None`) did not, and stored an Effect into the
# Option:
#
#     cannot store %"enum...Effect" to %"enum...Option$String"*
EFFECT_MODULE = """\
import hidden_mod { hidden_id }

pub enum Effect
    None
    Close
"""

# Imported by effect_mod only: unit.ritz doesn't see `Hidden`.
HIDDEN_MODULE = """\
pub enum Hidden
    None
    Shown

pub fn hidden_id() -> i32
    1
"""

IMPORTED_NONE_IN_ARM = """\
import effect_mod { Effect }

struct Holder
    slot: Option<i32>
    last: Effect

# The control: the same bare `None` into an Effect slot is Effect's.
fn settle(h:& Holder, n: i32)
    match n
        1 => h.last = None
        _ => h.last = Effect.Close

fn clear(h:& Holder, n: i32) -> Effect
    match n
        1 => h.slot = None
        _ => h.slot = Some(n)
    Effect.Close

fn main() -> i32
    var h = Holder { slot: Some(3), last: Effect.Close }
    clear(@&h, 1)
    settle(@&h, 1)
    match h.slot
        Some(x) => x
        None => 0
"""


def test_imported_enums_none_assigned_in_match_arm_is_options(tmp_path):
    """`h.slot = None` as an arm body, with an imported enum declaring `None`,
    builds the Option slot's `None`, not the imported enum's."""
    (tmp_path / "effect_mod.ritz").write_text(EFFECT_MODULE)
    (tmp_path / "hidden_mod.ritz").write_text(HIDDEN_MODULE)
    src = tmp_path / "unit.ritz"
    src.write_text(IMPORTED_NONE_IN_ARM)
    result = run_ritz0(
        [str(src), "-o", str(tmp_path / "unit.ll"), "--no-runtime"],
        cwd=tmp_path,
        env={**os.environ, "RITZ_PATH": f"{tmp_path}:{RITZ_ROOT}"},
    )
    assert result.returncode == 0, (
        f"imported None assigned in a match arm failed to compile:\n{result.stderr}"
    )


# A typed `var` takes the same expectation a `let` does.
# indium's init_modes.ritz, `var feed: Option<Fd> = match log` with a
# `None` arm, built that `None` through the global map (Option$B here, the
# later registration), and the arms would not merge:
#
#     `feed` is declared `Option$A` but its initialiser has no single value type
VAR_MATCH_NONE_ARM = """\
struct A
    x: i32

struct B
    y: i32

fn some_a(n: i32) -> Option<A>
    Some(A { x: n })

fn pick(n: i32) -> i32
    var got: Option<A> = match n
        1 => some_a(n)
        _ => None
    match got
        Some(a) => a.x - 1
        None => 7

fn use_b(n: i32) -> Option<B>
    if n == 1
        return Some(B { y: 2 })
    return None

fn main() -> i32
    pick(1)
"""


def test_var_match_initialiser_none_arm_uses_annotation(tmp_path):
    """`var got: Option<A> = match .. _ => None` builds Option$A's `None`."""
    result = _compile(tmp_path, VAR_MATCH_NONE_ARM)
    assert result.returncode == 0, (
        f"`None` arm of a typed var's match failed to compile:\n{result.stderr}"
    )
