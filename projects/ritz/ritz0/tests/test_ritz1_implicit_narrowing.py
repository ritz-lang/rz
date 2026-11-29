#!/usr/bin/env python3
"""ritz1 rejects implicit narrowing exactly where ritz0 does (AGAST #1364, #1446).

#1364 decided (option b) that `let n: i32 = big()`, with `big() -> i64`, is a
compile error and the programmer writes `big() as i32`. #1393 implemented that
in ritz0 with a "provably lossless" exemption (constants that fit, `e & K`
masks, if/match of those). ritz1 kept compiling the narrowing silently, so the
two compilers disagreed about which programs are valid -- and the regression
suite could not see it, because it only feeds ritz1 programs ritz0 accepts.

This test is the differential the regression suite lacks: it feeds BOTH
compilers every case in ritz0's own tables (test_implicit_narrowing.py, the
single source of truth for the rule) and requires the same verdict. Taking
the tables from that file, rather than copying them, means a future change to
the rule cannot silently skip ritz1.
"""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
RITZ_ROOT = HERE.parent
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"

_spec = importlib.util.spec_from_file_location(
    "_ritz0_narrowing_rule", HERE / "tests" / "test_implicit_narrowing.py")
RULE = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RULE)

# Every case in both tables is in the parity run: ritz1 parses the block-form
# if-expression (AGAST #1613, the if_block_* entries) and the inline
# `if c then a else b` form (AGAST #1753, if_bounded_by_comparison and
# if_constant_arms), so no case is held back as unparseable.


def _ritz1(ritz1_bin, tmp_path, body):
    src = tmp_path / "unit.ritz"
    src.write_text(RULE.PRELUDE + body)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    return subprocess.run(
        [str(ritz1_bin), str(src), "-o", str(tmp_path / "unit.ll")],
        cwd=tmp_path, capture_output=True, text=True, env=env, timeout=300)


def _parity_cases(table):
    return sorted(table)


@pytest.mark.integration
@pytest.mark.parametrize("name", _parity_cases(RULE.REJECTED))
def test_ritz1_rejects_what_ritz0_rejects(ritz1_bin, tmp_path, name):
    stmt = RULE.REJECTED[name]
    r = _ritz1(ritz1_bin, tmp_path, RULE._fn(stmt))
    assert r.returncode != 0, (
        f"{name}: ritz1 compiled `{stmt.splitlines()[0]}`, which ritz0 rejects "
        f"as an unprovable implicit narrowing")
    assert "implicit narrowing:" in r.stderr, (
        f"{name}: ritz1 rejected it, but not with the narrowing diagnostic:\n"
        f"{r.stderr[-1500:]}")


@pytest.mark.integration
@pytest.mark.parametrize("name", _parity_cases(RULE.ACCEPTED))
def test_ritz1_accepts_what_ritz0_accepts(ritz1_bin, tmp_path, name):
    """The load-bearing controls: without them, rejecting everything passes."""
    stmt = RULE.ACCEPTED[name]
    r = _ritz1(ritz1_bin, tmp_path, RULE._fn(stmt))
    assert r.returncode == 0, (
        f"{name}: ritz1 rejected `{stmt.splitlines()[0]}`, which ritz0 accepts:\n"
        f"{r.stderr[-1500:]}")
    assert "implicit narrowing" not in r.stderr


@pytest.mark.integration
def test_ritz1_diagnostic_names_both_types_suggests_as_and_is_located(ritz1_bin, tmp_path):
    r = _ritz1(ritz1_bin, tmp_path, RULE._fn("let n: i32 = big()"))
    assert r.returncode != 0
    err = r.stderr
    assert "`n`" in err, err[-1500:]
    assert "`i32`" in err and "`i64`" in err, err[-1500:]
    assert "as i32" in err, err[-1500:]
    assert f"unit.ritz:{RULE.PRELUDE_LINES + 2}:" in err, err[-1500:]


@pytest.mark.integration
def test_ritz1_rejection_writes_no_output(ritz1_bin, tmp_path):
    """A diagnostic that still leaves a .ll behind lets a build link it anyway."""
    r = _ritz1(ritz1_bin, tmp_path, RULE._fn("let n: i32 = big()"))
    assert r.returncode != 0
    assert not (tmp_path / "unit.ll").exists()


# Shapes ritz0's tables do not cover but ritz1 reaches by a different route:
# its unified i64 value model means the narrowing is decided from Ritz types,
# not from LLVM register widths, so each source of a type gets a case.
RITZ1_EXTRA_REJECTED = {
    "i64_param":          ("let n: i32 = w", "x: i32, o: Order, w: i64"),
    "i64_annotated_local": ("let a: i64 = five()\n    let n: u16 = a", None),
    "u64_call_into_u32":  ("let n: u32 = five() as u64", None),
    "binary_wider_right": ("let n: i32 = x + five()", None),
    "unary_neg_of_i64":   ("let n: i32 = 0 - five()", None),
    # ritz0's table has the negative mask on the RIGHT only; a mask is
    # accepted from either side, so the guard is checked on both.
    "negative_mask_on_left": ("let n: i8 = (0 - 1) & big()", None),
    # The literal arms adopt the i16 arm's type, which is wider than i8.
    "match_i16_arm_into_i8": ("let n: i8 = match o\n"
                              "        Gray => w\n"
                              "        RGB => 1\n"
                              "        BGR => 2", "x: i32, o: Order, w: i16"),
}
# Block-form if-expressions (AGAST #1613), measured against ritz0.  In a
# typed slot a literal arm is the slot's type (AGAST #1445), so it does not
# widen the if past its other arm; an i64 arm still does.  An operand adopts
# its sibling (LARB R21, AGAST #3112): `x + 1` is an i32, so that arm fits.
_IF = "let n: {t} = if x > 0\n        {a}\n    else\n        {b}"
RITZ1_EXTRA_REJECTED.update({
    "if_block_i64_arm":            (_IF.format(t="i32", a="x", b="five()"), None),
    # The i32 arm into a u8: the literal arm being a u8 does not hide it.
    "if_block_literal_arm_into_u8": (_IF.format(t="u8", a="x", b="0"), None),
    # AGAST #4584: unary `-` / `~` carry the slot's width to the merge, but an
    # arm still has to fit: an i64 arm, or a literal arm too wide for the slot.
    "if_under_unary_neg_i64_arm":
        ("let n: i32 = -(if x > 0 then x else five())", None),
    "if_under_unary_neg_wide_literal_arm":
        ("let n: u8 = -(if x > 0 then 300 else 1)", None),
})

# AGAST #1688: shapes ritz1 used to answer NARROW_UNKNOWN for.  Each one in
# both tables: the rejection proves the type is now read, the acceptance that
# it is read right (not merely "wide").  _DECLS goes before the function.
_DECLS = """\
struct In
    v: i64
    w: i32

struct Out
    i: In

struct S
    k: i32

impl S
    fn wide(self: @S) -> i64
        return 5
    fn narrow(self: @S) -> i32
        return 5

var G64: i64 = 0
var G32: i32 = 0

fn opt64() -> Option<i64>
    Some(5)

fn opt32() -> Option<i32>
    Some(5)

"""
_P = "x: i32, o: Order"
_TRY = _DECLS + "fn f() -> Option<i32>\n    let n: {t} = {e}?\n    Some(0)\n"
RITZ1_EXTRA_REJECTED.update({
    # An unannotated local is its initialiser's type, a literal's an i64.
    "unannotated_local_of_i64":     ("let a = big()\n    let n: i32 = a", None),
    "unannotated_local_of_literal": ("var a = 5\n    let n: i32 = a", None),
    "unannotated_local_if_literal_arm": (
        "let a = if x > 0\n        x\n    else\n        0\n    let n: i32 = a", None),
    "index_of_i64_array":  ("var a: [4]i64\n    let n: i32 = a[0]", None),
    "index_through_i64_pointer": ("let n: i32 = p[0]", _P + ", p: *i64"),
    "deref_of_i64_pointer": ("let n: i32 = *p", _P + ", p: *i64"),
    "method_returning_i64": ("let n: i32 = s.wide()", _P + ", s: *S", _DECLS),
    "unwrap_of_i64_option": ("let n: i32 = opt64().unwrap()", None, _DECLS),
    "try_of_i64_option":    _TRY.format(t="i32", e="opt64()"),
    "i64_global":           ("let n: i32 = G64", None, _DECLS),
    "member_two_levels_i64": ("let n: i32 = q.i.v", _P + ", q: *Out", _DECLS),
})
RITZ1_EXTRA_ACCEPTED = {
    # AGAST #4584: `-` and `~` are congruent mod 2**width like `+ - *`, so a
    # merge below them is emitted at the slot's width and its literal arms
    # take it (ritz0 _arith_context_nodes, ritz1 narrow_congs_fit).
    "if_under_unary_neg_literal_arms":
        ("let n: i32 = -(if x > 0 then 1 else 2)", None),
    "if_under_bitnot_literal_arms":
        ("let n: u8 = ~(if x > 0 then 1 else 2)", None),
    "unannotated_local_of_i8": ("let a = 5 as i8\n    let n: i32 = a", None),
    "unannotated_local_match_literal_arm": (
        "let a = match o\n        Gray => x\n        RGB => 0\n        BGR => 1\n"
        "    let n: i32 = a", None),
    "index_of_i32_array":  ("var a: [4]i32\n    let n: i32 = a[0]", None),
    "index_through_u8_pointer": ("let n: u8 = p[0]", _P + ", p: *u8"),
    "deref_of_i32_pointer": ("let n: i32 = *p", _P + ", p: *i32"),
    "method_returning_i32": ("let n: i32 = s.narrow()", _P + ", s: *S", _DECLS),
    "unwrap_of_i32_option": ("let n: i32 = opt32().unwrap()", None, _DECLS),
    "try_of_i32_option":    _TRY.format(t="i32", e="opt32()"),
    "i32_global":           ("let n: i32 = G32", None, _DECLS),
    "member_two_levels_i32": ("let n: i32 = q.i.w", _P + ", q: *Out", _DECLS),

    "if_block_literal_arm":     (_IF.format(t="i32", a="x", b="0"), None),
    "if_block_literal_first":   (_IF.format(t="i32", a="0", b="x"), None),
    "if_block_literal_operand": (_IF.format(t="i32", a="x + 1", b="x"), None),
    "if_block_literal_left_operand": (_IF.format(t="i32", a="1 + x", b="x"), None),
    "shift_count_literal_under_shr": ("let n: u8 = (y << 4) >> 4", "y: u8"),
    # An UNANNOTATED local: ritz1 records it as i64 whatever its initialiser,
    # and ritz0 infers i32 here. A check that trusted ritz1's default would
    # reject valid code -- the false positive this guards against.
    "unannotated_local_of_i32": ("let a = x\n    let n: i32 = a", None),
    "literal_operand_adopts":   ("let n: i32 = x + 1", None),
    "comparison_is_bool":       ("let n: bool = five() > 3", None),
    "same_width_param":         ("let n: i32 = x", None),
    "i8_into_i32":              ("let n: i32 = 5 as i8", None),
    # Found by the matrix (test_issue_symbol_lookup_scaling): a literal match
    # arm takes the type of the other arms in ritz0, it is not an i64.  Both
    # orders, because a fold that met the literals first once got this wrong.
    "match_literal_arm_adopts": ("let n: i32 = match o\n"
                                 "        Gray => x\n"
                                 "        RGB => 0\n"
                                 "        BGR => 1", None),
    "if_block_same_type_arms": (_IF.format(t="i32", a="x", b="SMALL32"), None),
    "if_block_constant_arms":  (_IF.format(t="u8", a="1", b="0"), None),
    # AGAST #4219 (LARB R73): `*` is congruent mod 2**width, so the if below
    # it is still consumed at the slot's width and its literal arm is an i32.
    "if_block_under_congruent_operator":
        ("let n: i32 = 1 + (if x > 0 then x else 0) * x", None),
    "if_block_const_arm":      (_IF.format(t="i32", a="SMALL32", b="x"), None),
    "match_literal_arms_first": ("let n: i32 = match o\n"
                                 "        Gray => 0\n"
                                 "        RGB => 1\n"
                                 "        BGR => x", None),
}


def _extra_body(entry):
    """(stmt, body) of a table entry: `(stmt, params[, decls])`, or a whole
    program after PRELUDE (a `?` needs its own fn's return type)."""
    if isinstance(entry, str):
        return entry, entry
    stmt, params, decls = (tuple(entry) + ("",))[:3]
    return stmt, decls + (RULE._fn(stmt, params) if params else RULE._fn(stmt))


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(RITZ1_EXTRA_REJECTED))
def test_ritz1_extra_shapes_rejected_by_both(ritz1_bin, tmp_path, name):
    stmt, body = _extra_body(RITZ1_EXTRA_REJECTED[name])
    r0 = RULE._compile(tmp_path, body)
    assert r0.returncode != 0 and "implicit narrowing:" in r0.stderr, (
        f"{name}: ritz0 is the oracle and accepted it -- fix the case:\n{r0.stderr[-800:]}")
    r1 = _ritz1(ritz1_bin, tmp_path, body)
    assert r1.returncode != 0 and "implicit narrowing:" in r1.stderr, (
        f"{name}: ritz1 did not reject `{stmt}`:\n{r1.stderr[-1500:]}")


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(RITZ1_EXTRA_ACCEPTED))
def test_ritz1_extra_shapes_accepted_by_both(ritz1_bin, tmp_path, name):
    stmt, body = _extra_body(RITZ1_EXTRA_ACCEPTED[name])
    r0 = RULE._compile(tmp_path, body)
    assert r0.returncode == 0, (
        f"{name}: ritz0 is the oracle and rejected it -- fix the case:\n{r0.stderr[-800:]}")
    r1 = _ritz1(ritz1_bin, tmp_path, body)
    assert r1.returncode == 0, f"{name}: ritz1 rejected `{stmt}`:\n{r1.stderr[-1500:]}"
