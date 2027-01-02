"""
Ritz LLVM IR Emitter using llvmlite

Generates LLVM IR from the AST using llvmlite's IR builder.
This is more robust than hand-writing IR strings.

Note: We generate IR text that uses inline asm for syscalls (no libc).
This requires external `llc` to compile since llvmlite's bundled LLVM
doesn't include the x86 asm parser.
"""

import contextlib
import copy
import hashlib
import os
import sys
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import ClassVar, Dict, Optional, Tuple, List, Union, Sequence, Set, Iterator
from llvmlite import ir
import ritz_ast as rast
from instance_site import add_notes
from monomorph import mangle_generic_name, mangle_type_name, resolve_alias_in
from monomorph_core import (instance_display_name, is_noted_instance, note_instance_display,
                            source_type_name)
from tail_value import arm_diverges, slot_tails, value_gap, value_tails
import array_rules
from qualified_access import module_item_access_removed
from type_slots import CARRIER_NAMES, CARRIER_VARIANTS, bare_variant_name
from variant_fns import variant_fn_name
from builtin_types import (BUILTIN_TYPES, PRIMITIVES, is_builtin_target,
                           target_spelling)
import index_rules
import interp_spec
import deref_rules
import operator_rules
import ref_rules
import let_rules
import bool_rules
import float_rules
import boxed_future
import future_rules
import enum_rules
import binder_names
import type_order
import match_coverage
from match_place import Matched, place_of, write_reaches
from metadata import type_to_string
from async_transform_v2 import (analyze_for_lowering, generate_from, self_await, impl_owners,
                                AsyncStateMachine, UntypedAsyncLocal, AsyncLoweringError,
                                poll_source_outside_async, DeclSigs,
                                PollAbi, AWAITED_FIELD, awaited_type_name, future_type_name, poll_fn_name, async_fn_of_future_type)
from const_eval import ConstEvaluator, ConstEvalError, fold_literal_i64, is_sizeof
from move_checker import MoveChecker, MoveTypes, field_path, path_within, _subst as move_subst
from type_checker import TypeChecker
from typed import EMITTER_READS, typed_of
import module_interface
import main_abi
from main_abi import fn_source_name
from name_resolver import BUILTIN_GENERICS
from emitter import calls, debug_derive, exprs, intrinsics, layout, patterns, slices, stmts
# EmitError and InternalError are defined with the split modules, and were
# `emitter_llvmlite` names before it; keep re-exporting them.
from emitter.common import (EmitError, InternalError, _is_float_lit_operand,
                            qualified_access_removed, UnknownFunction,
                            MEM_BUILTINS, _llvm_callconv, SourceError,
                            MATCH_HAS_NO_VALUE, MatchHasNoValue, NoValue,
                            _PASS_ARM, has_no_value)
# The layout records and the ABI size helper were `emitter_llvmlite` names
# before the split; keep re-exporting them (slice 4).
from emitter.layout import (FieldLayout, StructLayout, StructRegistry,
                            _abi_size_align, _is_laid_out, overlaid_storage)


# `let s: String = "abc"` with no `import ritzlib.string`. ritz1's
# let_check_string_lit (ritz1/src/let_check.ritz) prints these words.
STRING_LIT_NO_IMPORT = ("`String` is not built in: `import ritzlib.string` "
                        "to make one from a string literal")


def _round_int_to_bits(n: int, bits: int) -> int:
    """`n` rounded to `bits` significant bits, half to even: the value an
    integer converts to in a float of that precision, as `sitofp` gives
    (AGAST #3670). `float(n)` alone rounds to 53 bits, so narrowing that to
    f32 rounds twice."""
    mag = abs(n)
    drop = mag.bit_length() - bits
    if drop <= 0:
        return n
    q, r = divmod(mag, 1 << drop)
    half = 1 << (drop - 1)
    if r > half or (r == half and q & 1):
        q += 1
    return (q << drop) if n >= 0 else -(q << drop)


def _source_quote(value: str) -> str:
    """`value` as the "..." literal that writes it: the inverse of the lexer's
    escapes for `"`, `\\`, newline, tab, CR and NUL; every other character,
    non-ASCII included, as itself.  ritz1's let_eprint_source_quote matches."""
    esc = {'"': '\\"', '\\': '\\\\', '\n': '\\n', '\t': '\\t', '\r': '\\r', '\0': '\\0'}
    return '"' + ''.join(esc.get(c, c) for c in value) + '"'


def string_lit_not_string(value: str) -> str:
    """LARB R49 (AGAST #3361, #3393): a "..." literal in a `String` slot.

    A literal is a `StrView`, or a `*u8` in a `*u8` slot, and nothing else
    converts (LANGUAGE_SPEC section 3.5): a `String` allocates, so the source
    asks for one.  ritz1's let_check_string_lit gives the same words."""
    return f"a string literal is not a `String`: write `string_from({_source_quote(value)})`"


class TempPlace(ValueError):
    """A store or `@` reached a call's by-value result, which is no place
    (AGAST #2518). A ValueError, so a route that only tries for an address
    (an auto-borrow) still falls back; whoever asked for the place says
    which error it is, at its own span. `call` is the call."""

    def __init__(self, call: rast.Expr):
        super().__init__("a call's by-value result is no place")
        self.call = call


# A value with no place of its own: a call's result, or the payload `?`
# unwraps from one (`mk()?`). A store into it is lost, and `@` of it lives
# only as long as the call it is lent to (LANGUAGE_SPEC §13).
TEMP_ROOTS = (rast.Call, rast.MethodCall, rast.TryOp)


def temp_root(expr: rast.Expr) -> Optional[rast.Expr]:
    """The temporary at the root of `expr`'s field / index chain (`mk()`
    of `mk().n[1].x`, `mk()?` of `mk()?.x`, or `expr` itself), if there is
    one. Not through `*`."""
    while isinstance(expr, (rast.Field, rast.Index)):
        expr = expr.expr
    return expr if isinstance(expr, TEMP_ROOTS) else None


# A literal is a temporary too: `@` of one is lent to the call it is passed
# straight to, and is refused anywhere else (LANGUAGE_SPEC §13).
LITERAL_TEMPS = (rast.StructLit, rast.ArrayLit, rast.ArrayFill)


def lent_root(expr: rast.Expr) -> Optional[rast.Expr]:
    """The temporary an `@expr` argument lends: temp_root's, or the literal
    `expr` is."""
    return expr if isinstance(expr, LITERAL_TEMPS) else temp_root(expr)


def span_empty_needs_slot(method: str) -> str:
    """`Span.<method>()` in no slot that spells its T (AGAST #2296); ritz1
    prints the same text after `'Span.<method>' `."""
    return (f"'Span.{method}' needs its type argument from the slot it lands in: "
            f"a `-> Span<T>` return, a `let s: Span<T>` or a `Span<T>` parameter")


# ============================================================================
# Large struct returns via sret
# ============================================================================
#
# A function whose return type is a named struct of at least SRET_MIN_BYTES
# is emitted as `define void @f(%T* sret(%T) %"ret.sret", <params>...)`, the
# same ABI ritz1 uses. x86-64 SysV already returns an aggregate
# that large through a hidden pointer in %rdi, so it is ABI-identical to the
# old first-class form: objects built before and after still link.
#
# The emitter keeps working with *logical* signatures (the Ritz parameters
# and the struct return type). Only two places know the physical form:
#
#   * _SretAwareBuilder.call: a call to an sret function passes a slot and
#     yields `load %T, slot`, so every existing consumer still sees a %T.
#   * _SretAwareBuilder.ret: in an sret function, `ret %T v` becomes
#     `store v, ret.sret; ret void`.
#
# Neither of those removes a first-class %T on its own. What does is
# LLVMEmitter._retarget_slot: when the %T goes straight into memory (a `var`
# initialiser, or `return f()`), the call's slot is replaced by the
# destination and the load is deleted. So are the slots a constructor, a
# struct literal and an if/match merge build in. That is what tome_cli needed:
# `var client: TomeClient = client_new()` stored an 8 KB first-class value
# into a debug-declared alloca, and clang -O2 took 6.5 GB to lower it.
# What a StrView or String landing in a `*u8` slot says (LARB R3).
# Neither a literal of either kind reaches here: a
# `"..."` literal is refused at its slot before this ever runs.
_STR_AS_PTR = {
    'StrView': "a StrView is not a `*u8`: write `.ptr` if you know it is NUL-terminated",
    'String': "a String is not a `*u8`: write `s.as_ptr()`",
}

# An initializer that isn't a constant initialiser (LANGUAGE_SPEC §4.3, LARB R60;
# ritz1's words).
_GLOBAL_NON_CONSTANT = ("has a non-constant initializer: a constant initialiser is a "
                        "literal, a const, arithmetic or a cast of those, a unit enum "
                        "variant, or an array or struct literal of them (§4.3)")
_CONST_PAYLOAD_VARIANT = "is a variant with a payload, which isn't a constant initialiser"


@dataclass(frozen=True)
class _ConstSite:
    """Where in a module-level value's initialiser a part is (LARB R60), for
    its errors: `global 'g'`, `const 'C' element 2`, `global 'g' field 'n.k'`."""
    what: str
    element: Optional[int] = None
    path: str = ""

    def field(self, name: str) -> "_ConstSite":
        return replace(self, path=f"{self.path}.{name}" if self.path else name)

    def at(self, index: int) -> "_ConstSite":
        if self.path:  # an array inside a field: `field 'xs[1]'`
            return replace(self, path=f"{self.path}[{index}]")
        return replace(self, element=index)

    def __str__(self) -> str:
        text = self.what
        if self.element is not None:
            text += f" element {self.element}"
        if self.path:
            text += f" field '{self.path}'"
        return text

SRET_MIN_BYTES = 256
# LLVM refuses a byval param whose type is this big or bigger.
BYVAL_MAX_BYTES = 1 << 32

# ============================================================================
# Large by-value struct params via byval
# ============================================================================
#
# A by-value param of a named struct of at least SRET_MIN_BYTES (the same
# _sret_struct_type test) is `%T* byval(%T) align 8`: what clang emits for a C
# `struct T` param on x86-64 SysV, and what ritz1 emits.  Unlike
# sret this IS an ABI change (a first-class aggregate arg is split into one
# scalar per leaf), so both compilers changed together.
#
#   * _new_function: the physical param is a pointer with byval + align 8
#     (the struct's own alignment when more, _byval_align);
#     _fn_param_types still answers the logical %T.
#   * _SretAwareBuilder.call: a %T arg is passed as a pointer to its bytes:
#     the load's own source when nothing since the load can write memory
#     (LLVM copies byval args at the call), else a fresh slot filled by an
#     sret retarget or a pointer-to-pointer copy.
#   * the callee binds the param to the byval pointer itself (the callee owns
#     that copy), so no first-class `store %T %b.arg` is emitted.
BYVAL_ALIGN = 8

# Coverage-guided fuzzing: the edge-counter table a fuzz binary shares with
# its driver. It is a power of two so an edge index is a mask, and fixed on
# every instrumented unit so they all agree on the ABI.
EDGE_TABLE_SIZE = 1 << 16
EDGE_TABLE_MASK = EDGE_TABLE_SIZE - 1

# a large by-value `[N]T` param is `ptr byval([N x T]) align A`
# too, with A the ELEMENT's natural alignment rather than 8.  A byval `align`
# also promises that the pointer the caller passes is that aligned, and a
# `[N]u8` local or global is only 1-aligned.  x86-64 SysV rounds a byval
# stack slot up to 8 regardless, so A changes no stack layout.  ritz1's
# emit_byval_array_attr writes the same A.


# Set (to anything) to have each async fn's future size printed on stderr
# as its object is emitted (LLVMEmitter._report_future_sizes).
FUTURE_SIZES_ENV = "RITZ_FUTURE_SIZES"

# the largest stack frame a fn may have, the default
# `ulimit -s`.  lexis's `main` held its stylesheet and selector map by value
# and compiled to a ~205 GB frame that SIGSEGV'd on entry, in silence.
FRAME_LIMIT_BYTES = 8 * 1024 * 1024


def _fmt_bytes(n: int) -> str:
    """`16777216 bytes (16 MiB)`: exact, then readable."""
    for unit, size in (("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10)):
        if n >= size:
            whole = n / size
            text = f"{whole:.0f}" if n % size == 0 else f"{whole:.1f}"
            return f"{n} bytes ({text} {unit})"
    return f"{n} bytes"


def _slot_noun(name: str) -> str:
    """`` `rules` `` for a local's / param's slot (`rules.addr`, `rules`,
    llvmlite's de-duplicated `rules.addr.1`); a temporary's slot
    (`sret.slot`, `lent.tmp`) has a dotted name of its own."""
    base = re.sub(r"(\.\d+)+$", "", name)
    base = base[:-len(".addr")] if base.endswith(".addr") else base
    if not base or "." in base:
        return "a by-value temporary"
    return f"`{base}`"


def frame_too_large(fn_name: str, fn: ir.Function, limit: int = FRAME_LIMIT_BYTES):
    """The EmitError refusing `fn`'s frame, or None if it fits (AGAST #3738).

    The frame is the sum of the fn's fixed-size allocas: locals, by-value
    params' copies, sret slots and other by-value temporaries.  Each alloca
    carries the span the emitter was at when it was made (`ritz_span`, set by
    _SretAwareBuilder.alloca); the error points at the largest, first-made
    winning a tie.  No opt-out: a deliberately big frame goes on the heap or
    in a static.
    """
    total, largest, largest_size = 0, None, -1
    for block in fn.blocks:
        for instr in block.instructions:
            if not isinstance(instr, ir.AllocaInstr):
                continue
            size = _abi_size_align(instr.allocated_type)[0]
            count = instr.operands[0] if instr.operands else None
            if count is not None:
                if not isinstance(count, ir.Constant):
                    continue   # a runtime count is not a fixed frame
                size *= int(count.constant)
            total += size
            if size > largest_size:
                largest, largest_size = instr, size
    if total <= limit:
        return None
    return EmitError(
        f"fn `{fn_name}` needs a {_fmt_bytes(total)} stack frame, over the "
        f"{_fmt_bytes(limit)} stack; {_slot_noun(largest.name)} here takes "
        f"{_fmt_bytes(largest_size)}: put it on the heap or in a static",
        getattr(largest, 'ritz_span', None))


def _byval_align(ty: ir.Type) -> int:
    """The `align` of a byval param of `ty`: 8 for a struct (#1739), or the
    struct's own alignment when that is more (a struct of `v4i64` is
    32-aligned, and clang gives an over-aligned C struct its type's
    alignment, AGAST #3656); the element's natural alignment for an array
    (#2306)."""
    if isinstance(ty, ir.ArrayType):
        return _abi_size_align(ty)[1]
    return max(BYVAL_ALIGN, _abi_size_align(ty)[1])

# An LLVM parameter list, allowing one level of nested parens for typed
# attributes such as `sret(%T)`. The regexes over `define`/`declare` lines
# used `\([^)]*\)`, which stops inside `sret(`.
_IR_PARAMS = r'\((?:[^()]|\([^()]*\))*\)'

# the `define` line of an ODR definition, split where `comdat`
# goes (after the attributes, before `!dbg` / `{`). llvmlite quotes names.
_ODR_DEFINE = re.compile(
    r'^(define (?:linkonce_odr|weak_odr) [^\n]*?@("[^"]+")' + _IR_PARAMS
    + r'[^\n!{]*?)((?: !dbg !\d+)?(?: \{)?)$', re.M)


_WEAK_DEFINE = re.compile(
    _ODR_DEFINE.pattern.replace('(?:linkonce_odr|weak_odr)', 'weak'), re.M)


def _add_odr_comdats(ir_str: str, coff: bool) -> str:
    """Put every `linkonce_odr` / `weak_odr` *function* in its own comdat, and
    for `coff` every `weak` one.

    A monomorph (and a generated `E__from`, #2160) is defined in every
    object that uses it, for the linker to keep one copy.  On ELF a linkonce
    definition is a weak symbol and that just works.  On COFF (a `*-uefi`
    [[bin]] compiles for x86_64-windows-gnu) one without a comdat lowers to
    a plain weak external, and lld-link reports two of them as a duplicate
    symbol: harland's hwinv, once ritzlib.io and ritzlib.string both
    instantiated Vec<u8>.  Clang gives every C++ inline/template definition
    a same-named `comdat any` on every target; so does this, and ritz1
    (emit_odr_comdat).  The `$name = comdat any` line goes just before the
    define: module-level entities may come in any order.

    Globals are deliberately not matched: a group is matched by name across
    objects, and unrelated modules' globals share names (`g_out`).  See
    ritz1's emit_odr_comdat_start for the SIGSEGV that cost.

    Nor is a `weak` fn (a stdout hook's default) on ELF, which needs no group
    for it.  The ritzunit runner localizes its symbols: were its hook the
    group's kept copy, a test's call to the discarded one would go to 0.
    """
    if coff:
        ir_str = _WEAK_DEFINE.sub(r'$\2 = comdat any\n\1 comdat\3', ir_str)
    def add(m: 're.Match') -> str:
        return f'${m.group(2)} = comdat any\n{m.group(1)} comdat{m.group(3)}'
    return _ODR_DEFINE.sub(add, ir_str)

def _ret_nothing(fn: ir.Function, b: ir.IRBuilder) -> None:
    """End `fn`, which has no result: an importer declares it as `i32`."""
    if isinstance(fn.ftype.return_type, ir.VoidType):
        b.ret_void()
    else:
        b.ret(ir.Constant(fn.ftype.return_type, 0))


# instructions that cannot write memory.  A large-struct
# `store (load src), dst` may become a copy from `src` only when everything
# emitted between the load and the store is one of these.
_NO_WRITE_OPNAMES = frozenset({
    'alloca', 'load', 'getelementptr', 'extractvalue', 'insertvalue',
    'extractelement', 'insertelement', 'select', 'icmp', 'fcmp',
    'bitcast', 'ptrtoint', 'inttoptr', 'trunc', 'zext', 'sext',
    'fptrunc', 'fpext', 'fptoui', 'fptosi', 'uitofp', 'sitofp',
    'add', 'sub', 'mul', 'udiv', 'sdiv', 'urem', 'srem',
    'fadd', 'fsub', 'fmul', 'fdiv', 'frem', 'fneg',
    'and', 'or', 'xor', 'shl', 'lshr', 'ashr',
})


def _cannot_write_memory(inst) -> bool:
    if isinstance(inst, ir.CallInstr):
        # Debug intrinsics only describe variables.
        callee = getattr(inst, 'callee', None)
        return getattr(callee, 'name', '').startswith('llvm.dbg.')
    if isinstance(inst, ir.LoadInstr) and getattr(inst, 'ordering', None):
        return False   # atomic load: an ordering point
    return inst.opname in _NO_WRITE_OPNAMES


def _is_enum_body(ty) -> bool:
    """Is `ty` an enum's identified struct (`enum.<module>.<name>`)?"""
    return isinstance(ty, ir.IdentifiedStructType) and ty.name.startswith("enum.")


def _in_packed_struct(ptr) -> bool:
    """AGAST #1918: does `ptr` address memory inside a `[[packed]]` struct?

    A packed struct (`<{ ... }>`) puts its fields at any byte offset, so a
    `load`/`store` through a field pointer must say `align 1`: with no
    `align` operand LLVM assumes the type's ABI alignment, which is false
    for `p.b: u64` at offset 1, and -O2 may exploit it.

    True when a GEP on the way to `ptr` steps into a packed struct's field,
    directly or via a base pointer that is itself inside one (`o.p.b`,
    `p.inner.x` for a normal Inner inside packed P).  A pointer LOADED from
    memory starts afresh: what it points at has its own alignment.

    An enum's body is packed only so its payload words keep it 1-aligned
    (_set_enum_body): its payload sits after the pad, at the payload's own
    alignment, so a field inside it is addressed as in an unpacked struct.
    """
    while True:
        if isinstance(ptr, ir.CastInstr) and ptr.opname == 'bitcast':
            ptr = ptr.operands[0]
            continue
        if not isinstance(ptr, ir.GEPInstr):
            return False
        ty = ptr.source_etype
        for idx in ptr.operands[2:]:   # operands[1] steps over the base pointer
            if isinstance(ty, ir.BaseStructType):
                if ty.packed and not _is_enum_body(ty):
                    return True
                if not isinstance(idx, ir.Constant):
                    break
                ty = ty.elements[idx.constant]
            elif isinstance(ty, ir.ArrayType):
                ty = ty.element
            else:
                break
        ptr = ptr.operands[0]


# --- volatile and atomic memory builtins (LANGUAGE_SPEC §18.4-§18.5) --------
#
# llvmlite has atomic load/store/rmw/cmpxchg/fence but no
# volatile flag, so volatile accesses are these two subclasses: the same
# instructions, printed with `volatile`.

class _VolatileLoad(ir.LoadInstr):
    def descr(self, buf):
        [val] = self.operands
        a = getattr(self, 'align', None)
        align = f', align {a}' if a is not None else ''
        buf.append(f"load volatile {self.type}, {val.type} {val.get_reference()}"
                   f"{align}{self._stringify_metadata(leading_comma=True)}\n")


class _VolatileStore(ir.StoreInstr):
    def descr(self, buf):
        val, ptr = self.operands
        a = getattr(self, 'align', None)
        align = f', align {a}' if a is not None else ''
        buf.append(f"store volatile {val.type} {val.get_reference()}, {ptr.type} "
                   f"{ptr.get_reference()}{align}"
                   f"{self._stringify_metadata(leading_comma=True)}\n")


# name -> (argument count, atomicrmw op or None). Every one takes a pointer
# to an integer type first; all atomics are sequentially consistent.
class _BuiltSlot:
    """A private entry slot a large value is built in, until its consumer
    takes the value over (_retarget_slot).

    Nothing but the emitted code can name `slot`, and `users` is every
    instruction that does, so moving the value elsewhere is rewriting them."""
    __slots__ = ("slot", "users")

    def __init__(self, slot):
        self.slot = slot
        self.users = []


class _SretAwareBuilder(ir.IRBuilder):
    """IRBuilder that lowers calls to and returns from sret functions."""

    def __init__(self, block, emitter: 'LLVMEmitter'):
        super().__init__(block)
        self._emitter = emitter

    def _insert(self, instr):
        super()._insert(instr)
        em = self._emitter
        if em._built_slots or em._built_values:
            for op in instr.operands:
                built = em._built_slots.get(id(op))
                if built is not None:
                    built.users.append(instr)
                # Read as a first-class value: its load has to stay.
                em._built_values.pop(id(op), None)

    def built_slot(self, ty, name):
        """An entry slot to build a %T in, which `built_value` reads."""
        slot = self._entry_alloca(ty, name)
        em = self._emitter
        if em._sret_struct_type(ty) is not None:
            em._built_slots[id(slot)] = _BuiltSlot(slot)
        return slot

    def built_value(self, slot, name=''):
        """The value built in `slot`: a load, which _retarget_slot can take
        away again while nothing has read it."""
        load = self.load(slot, name=name)
        em = self._emitter
        built = em._built_slots.get(id(slot))
        if built is not None:
            em._built_values[id(load)] = built
        return load

    def store_fresh(self, value, dest):
        """Put `value` in `dest`, building it there when it can be: `dest` is
        storage as _retarget_slot wants it."""
        if not self._emitter._retarget_slot(value, dest):
            self.store(value, dest)

    def store_result(self, value, dest):
        """`store_fresh` of a fn's result into its sret slot, `dest`, where a
        `var` marked `is_result` has built it already."""
        if isinstance(value, ir.LoadInstr) and value.operands[0] is dest:
            return
        self.store_fresh(value, dest)

    def call(self, fn, args, name='', cconv=None, tail=False, fastmath=(),
             attrs=(), arg_attrs=None, byval=None, sret=None):
        # `byval` overrides the {logical index: %T} map, and `sret` the
        # returned-via-sret struct, for an indirect call, whose callee is a
        # bare pointer with no _byval_fns / _sret_fns entry.
        em = self._emitter
        sret_ty = sret if sret is not None else em._sret_type_of(fn)
        if byval is None:
            byval = em._byval_params_of(fn)
        # Callers pass logical args. Only an sret fn called with one arg fewer
        # than it physically takes needs the slot.
        needs_slot = sret_ty is not None and len(args) == len(fn.function_type.args) - 1
        if byval:
            # logical index i is args[i + lead].
            lead = 1 if sret_ty is not None and not needs_slot else 0
            args, arg_attrs = self._byval_args(byval, list(args), dict(arg_attrs or {}), lead)
        if not needs_slot:
            call = super().call(fn, args, name=name, cconv=cconv, tail=tail,
                                fastmath=fastmath, attrs=attrs,
                                arg_attrs=arg_attrs)
            self._set_byval_align(call, byval, 1 if sret_ty is not None else 0)
            return call
        slot = self.built_slot(sret_ty, "sret.slot")
        shifted = {k + 1: v for k, v in (arg_attrs or {}).items()}
        shifted[0] = ('sret',)
        call = super().call(fn, [slot, *args], cconv=cconv, fastmath=fastmath,
                            attrs=attrs, arg_attrs=shifted)
        self._set_byval_align(call, byval, 1)
        return self.built_value(slot, name=name)

    def _byval_args(self, byval, args, arg_attrs, lead):
        """AGAST #1739: pass each large by-value %T arg as a pointer.

        Sources are chosen for every arg before any spill is emitted: a
        spill writes memory, which would hide a later arg's still-valid load
        source from _large_copy_source.
        """
        em = self._emitter
        spills = []
        for i, ty in byval.items():
            j = i + lead
            if j >= len(args):
                continue
            v = args[j]
            arg_attrs[j] = tuple(arg_attrs.get(j, ())) + ('byval',)
            if v.type != ty:
                continue   # already a pointer
            src = None
            if isinstance(v, ir.LoadInstr):
                src = em._large_copy_source(v, v.operands[0], self.block)
            if src is not None:
                # LLVM copies a byval arg at the call; nothing since the load
                # wrote memory, so the bytes at `src` are still the value.
                args[j] = src
            elif self._is_large_load(v):
                # something since the load may have written its
                # source (an enum arg built in an alloca, a later arg's side
                # effect).  Copy into the slot AT the load, not here.
                args[j] = self._snapshot_large_load(v, "byval.tmp")
            else:
                spills.append((j, v, ty))
        for j, v, ty in spills:
            tmp = self._entry_alloca(ty, "byval.tmp")
            self.store_fresh(v, tmp)
            args[j] = tmp
        return args, arg_attrs

    def _is_large_load(self, value) -> bool:
        """`value` is a `load %T` of a struct %T at the sret threshold."""
        return (isinstance(value, ir.LoadInstr)
                and value.parent is not None
                and self._emitter._sret_struct_type(value.type) is not None)

    def _snapshot_large_load(self, load, name):
        """AGAST #3692: a fresh entry slot holding `load`'s value, copied with
        @__ritz_sret_copy right after `load`, so it is the value AT the load
        whatever was written since.  Never a first-class `store %T`."""
        tmp = self._entry_alloca(load.type, name)
        # Insert after the load (possibly in another block), then put this
        # builder back where it was: inserting into its own block before its
        # anchor shifts the anchor's index.
        block, anchor = self.block, self._anchor
        at = block.instructions[anchor] if anchor < len(block.instructions) else None
        self.position_after(load)
        self._emitter._emit_large_copy(self, tmp, load.operands[0], load.type)
        if at is None:
            self.position_at_end(block)
        else:
            self.position_before(at)
        return tmp

    @staticmethod
    def _set_byval_align(call, byval, offset):
        for i, ty in byval.items():
            attrs = call.arg_attributes.get(i + offset)
            if attrs is not None:
                attrs.align = _byval_align(ty)

    def alloca(self, typ, size=None, name=''):
        # remember where in the source each slot came from, so
        # an oversized frame is reported at its largest local / temporary.
        instr = super().alloca(typ, size=size, name=name)
        instr.ritz_span = self._emitter._emit_span
        return instr

    def _entry_alloca(self, ty, name):
        em = self._emitter
        if em.builder is self and em.current_fn is self.function:
            return em._alloca_in_entry_block(ty, name)
        with self.goto_entry_block():
            return self.alloca(ty, name=name)

    def load(self, ptr, name='', align=None, typ=None):
        if align is None and _in_packed_struct(ptr):
            align = 1   #
        return super().load(ptr, name=name, align=align, typ=typ)

    def store(self, value, ptr, align=None):
        """AGAST #1732: copy a large struct pointer-to-pointer.

        `store %T (load %T, src), dst` is a first-class copy that sends
        clang -O2's InstCombine superlinear for a large %T.  When no
        instruction between the load and here can write memory, the bytes
        at `src` are still the loaded value, so copy them directly.  The
        load is left dead; -O2 deletes it before InstCombine sees it.
        """
        src = self._emitter._large_copy_source(value, ptr, self.block)
        if src is None and self._is_large_load(value):
            # Something that may write memory ran since the load (a drop
            # flag, the binding's own copy, a drop in another block): copy
            # the value as it was AT the load, as `ret` does.
            src = self._snapshot_large_load(value, "store.tmp")
        if src is None:
            if align is None and _in_packed_struct(ptr):
                align = 1   #
            return super().store(value, ptr, align=align)
        return self._emitter._emit_large_copy(self, ptr, src, value.type)

    def ret(self, value):
        fn = self.function
        sret_ty = self._emitter._sret_type_of(fn)
        if sret_ty is None:
            return super().ret(value)
        # `return f()`: let f write the caller's sret slot directly.
        self.store_result(value, fn.args[0])
        return self.ret_void()


# Hosted syscall numbers. Linux keeps x86_64's. Harland's are the native
# ABI, group << 8 | index. _start and the weak hooks use the same values.
SYSCALL_WRITE_LINUX = 1
SYSCALL_WRITE_HARLAND = 0x102
SYSCALL_EXIT_LINUX = 60
SYSCALL_EXIT_HARLAND = 0x201

# A buffered print's line capacity: a line this long or
# shorter reaches its fd in one write; a longer one in LINE_CAP-byte writes,
# as ritzlib.fmt.line's LINE_CAP.
LINE_CAP = 256


def defines_body(item: rast.Item, source_file: Optional[str],
                 cached_fn_names: Set[str] = frozenset()) -> bool:
    """Does the .ll for `source_file` emit `item`'s body?

    With separate compilation (source_file set), only items from that file
    have bodies; items from other files are declared (external linkage).
    Not a fn in `cached_fn_names`: its cached IR is spliced in afterwards.
    """
    # `fn ... = extern`: defined in another object, so
    # declared exactly as an imported definition is.
    if getattr(item, 'is_decl', False):
        return False
    # A generated `E.from` (§10.4) is every object's own, as an instance is:
    # two files' enums `E` each generate one, and one symbol
    # for both handed one file's discriminants to the other.
    if getattr(item, 'generated', False) and source_file is not None:
        return getattr(item, 'name', None) not in cached_fn_names
    # If no source file tracking, emit all bodies (legacy behavior)
    if source_file is None:
        return True
    # If item has no source_file set, it's from the main file
    item_source = getattr(item, 'source_file', None)
    if item_source is None:
        return getattr(item, 'name', None) not in cached_fn_names
    return item_source == source_file


def inline_import(item: rast.Item, source_file: Optional[str]) -> bool:
    """Is `item` an imported fn the .ll for `source_file` defines
    available_externally, so -O2 can inline it there?
    (module_interface.inline_import_eligible, AGAST #3585.)"""
    if source_file is None or not isinstance(item, rast.FnDef):
        return False
    if getattr(item, 'source_file', None) in (None, source_file):
        return False
    return module_interface.inline_import_eligible(item)


def emits_definition(item: rast.Item, source_file: Optional[str],
                     cached_fn_names: Set[str] = frozenset()) -> bool:
    """Does the .ll for `source_file` define `item`, its own or an inline import?"""
    return defines_body(item, source_file, cached_fn_names) or inline_import(item, source_file)


# Defined beside the import resolver's other llvmlite-free helpers: the
# resolver's twin-type rename hashes it too, where llvmlite may be absent
# (the builder image).
symbol_file_key = module_interface.symbol_file_key


def debug_source_dir(path: str) -> str | None:
    """DIFile's directory, named the way `cas.file_anchor` names the file's
    checkout (AGAST #4626, #5187): `pkg/<name>/<dir>` for a package
    (docs/PACKAGES.md §3, AGAST #4865), else the directory below the
    repository or workspace root.  Never the absolute one, so the object
    built in any worktree, the builder image's `git archive` and an installed
    copy of a package are the same bytes: `rz install --verify` compares them
    (AGAST #4865) and a reproducible build compares two checkouts (AGAST
    #5187).  A debugger maps a package's path with `set substitute-path
    pkg/<name> <install dir>`.  Outside both, the directory below the
    RITZ_PATH entry holding the file (`ritzlib` below `/share`, AGAST
    #5803), "." for a file directly in it.  None outside all three: the
    caller keeps the absolute directory.
    """
    real = os.path.realpath(path)
    kind, key = module_interface.cas.file_anchor(real)
    if kind in ("pkg", "git"):
        return os.path.dirname(key)
    below = module_interface.search_path_key(real)
    return None if below is None else (os.path.dirname(below) or ".")


class LLVMEmitter(calls.CallEmitter, stmts.StmtEmitter, exprs.ExprEmitter,
                  layout.LayoutEmitter, patterns.PatternEmitter,
                  slices.SliceEmitter, debug_derive.DebugDeriver):
    """
    Emits LLVM IR from a Ritz AST using llvmlite.

    Uses inline asm for syscalls (no libc dependency).
    Output is IR text that must be compiled with external llc.
    """

    def __init__(self, source_file: str = "unknown.ritz", source_dir: str = ".",
                 target: str = 'x86_64-unknown-linux-gnu',
                 target_os: str = 'linux'):
        # Target triple configuration
        self.target = target
        self.target_os = target_os
        # the span new allocas carry (see frame_too_large).
        self._emit_span: Optional[rast.Span] = None
        # The last binary operator's right operand, which a comparison
        # chain's next link takes as its left one (_emit_binop_operands).
        self._chain_operand: Optional[ir.Value] = None
        self.is_freestanding = target.endswith('-none-elf') or '-none-' in target
        # --stack-protector; see _add_stack_protector.
        self.stack_protector = False
        # --no-red-zone; see _add_no_red_zone.
        self.no_red_zone = False
        # ritzlib.sys's stdout hooks this module calls; see _define_stdout_hooks.
        self._stdout_hooks_called = set()

        # LLVM types - integers
        self.i8 = ir.IntType(8)
        self.i16 = ir.IntType(16)
        self.i32 = ir.IntType(32)
        self.i64 = ir.IntType(64)
        self.void = ir.VoidType()
        self.i1 = ir.IntType(1)
        self.i8_ptr = ir.PointerType(self.i8)
        # LLVM types - floats
        self.f32 = ir.FloatType()
        self.f64 = ir.DoubleType()

        self.module: Optional[ir.Module] = None
        self.builder: Optional[ir.IRBuilder] = None
        self.current_fn: Optional[ir.Function] = None
        # (value, its expr, slot type, slot words) of the value being
        # assigned, checked by _convert_type when it truncates that value.
        self._assign_narrowing = None
        # id(phi) -> (phi, its arms before an if/match merge widened them).
        # And id(BinOp or literal arm) -> (width, unsigned) of the assignment /
        # argument / fn-tail slot it feeds (the arm needs the sign).
        self._slot_ctx_widths: Dict[int, Tuple[int, bool]] = {}
        self._int_merges: Dict[int, Tuple[ir.Value, list]] = {}

        # Symbol tables
        self.locals: Dict[str, Tuple[ir.AllocaInstr, ir.Type]] = {}  # name -> (alloca, type)
        self.params: Dict[str, Tuple[ir.Value, ir.Type]] = {}  # name -> (value, type)
        # name -> the slot a large-struct `let` lives in.
        self._let_slots: Dict[str, ir.Value] = {}
        # names whose address the current function takes; a
        # `let` among them gets one slot (see _scan_let_addresses).
        self._let_addr_at: Set[str] = set()
        self._let_addr_nested: Set[str] = set()
        self._let_addr_recv: Dict[str, Set[str]] = {}
        # name -> incoming `*T` of a `name:& T` borrow param.
        # A name is a borrow only while `locals[name]` still holds this
        # pointer (a shadowing `let`/`var` rebinds it to an alloca).
        self._mut_borrow_args: Dict[str, ir.Value] = {}
        # Calls in the tail being emitted that resolved to a procedure:
        # see _reject_missing_tail_value.
        self._procedure_calls: set = set()
        # id -> expression whose value its statement or parent uses:
        # see _reject_procedure_value. Holding the node keeps
        # its id from being reused by a later one.
        self._wanted_values: Dict[int, rast.Expr] = {}
        # every used `match`/`if` arm, for `_emit_method_call`
        # (a method call's callee is known only as it is emitted).
        self._used_arms: Dict[int, rast.Expr] = {}
        # the match / if nodes on the tail of a fn that declares
        # a value. Its arms are not in _used_arms (the tail carve-out), but
        # their merge is returned, so it is used. Nodes are kept alive by the
        # AST, so their ids are not reused.
        self._tail_merge_ids: set = set()
        # LARB R43: the match / if nodes on the tails of a `return`,
        # a fn tail or an argument whose slot is f32 / f64 -> that float
        # type. They merge there as an annotated let's do.
        self._float_slot_ids: Dict[int, ir.Type] = {}
        # name -> SSA value of a small `let` (see _let_place).
        self._let_values: Dict[str, ir.Value] = {}
        # name -> SSA value of a match binding, immutable as a `let` is
        # (LANGUAGE_SPEC §8.2): emitter/patterns.py's _bind_arm_name.
        self._arm_values: Dict[str, ir.Value] = {}
        # name -> (that SSA value, the payload's address) of a match binding
        # whose scrutinee is reached through a reference (_enum_match_slot):
        # `@name` is the payload there, while `name` reads the copy.
        # The third is the match it is from (match_place).
        self._arm_places: Dict[str, Tuple[ir.Value, ir.Value, Matched]] = {}
        # What _emit_arm_place_addr is taking the address of, else None: only
        # then does such a binding resolve to its place.
        self._place_use: Optional[rast.Expr] = None
        self.functions: Dict[str, Tuple[ir.Function, rast.FnDef]] = {}
        self.constants: Dict[str, Tuple[int, ir.Type]] = {}  # name -> (value, type)
        # What a local may not be named: binder_names.module_values.
        self._module_values: Dict[str, str] = {}
        self.const_arrays: Dict[str, Tuple[ir.GlobalVariable, ir.Type]] = {}  # name -> (gvar, type)
        self.const_strviews: Dict[str, ir.GlobalVariable] = {}
        # Array, struct and enum consts, lowered to read-only data (kept in
        # const_arrays) once scalar consts fold, each when first named.
        self._pending_const_data: Dict[str, rast.ConstDef] = {}
        self._lowering_const_data: Set[str] = set()
        # name -> declared Ritz type of a scalar const. The LLVM type in
        # self.constants drops signedness, so without this a `const M: u8 =
        # 200` was widened with sext (200 -> -56) at its use sites.
        self.const_ritz_types: Dict[str, rast.Type] = {}
        self._declared_globals: Set[str] = set()
        # The evaluator over those two maps, built on first use and dropped
        # by `_define_const` whenever either changes.
        self._const_eval: Optional[ConstEvaluator] = None
        self.globals: Dict[str, Tuple[ir.GlobalVariable, ir.Type]] = {}  # name -> (gvar, type)
        self.extern_fns: Dict[str, ir.Function] = {}
        # IR function -> struct type it returns via sret. Keyed by the function
        # object, not its name: a private fn's symbol carries its file,
        # while `fn.name` here was the logical name.
        self._sret_fns: Dict[ir.Function, ir.Type] = {}
        # IR function -> {logical param index: %T} of its large
        # by-value struct params, passed `%T* byval(%T) align 8`.
        self._byval_fns: Dict[ir.Function, Dict[int, ir.Type]] = {}
        # The large values of this function still to be taken over by their
        # consumers: by id() of the slot, and of the load once it is built.
        self._built_slots: Dict[int, _BuiltSlot] = {}
        self._built_values: Dict[int, _BuiltSlot] = {}
        self.struct_types: Dict[str, ir.BaseStructType] = {}  # name -> LLVM struct type
        self.struct_fields: Dict[str, List[Tuple[str, rast.Type]]] = {}  # name -> [(field_name, type)]
        # name -> defining file, for the types the compiler builds itself.
        self.struct_source: Dict[str, str] = {}
        # name -> its declaration's token hash (ritz_ast decl_key).
        self.type_decl_keys: Dict[str, int] = {}
        self._fmt_writer_type_name: Optional[str] = None
        self.ritz_types: Dict[str, rast.Type] = {}  # name -> Ritz AST type (for signedness)

        self.string_counter = 0
        self.simd_expected_type: Optional[rast.Type] = None  # Expected SIMD type for loadu inference
        self.has_returned = False
        self.main_fn_def: Optional[rast.FnDef] = None
        self.in_test_fn = False  # True when emitting a [[test]] function
        # True when emitting a [[test_helper]] function.
        self.in_test_helper = False
        # name -> the FnDef a bare call to that name reaches
        # (first declaration wins, as in _declare_function), for the
        # [[must_use]] check.
        self._fn_defs_by_name: Dict[str, rast.FnDef] = {}
        # id() of each method call whose value is discarded: its callee is
        # known only as _emit_method_call resolves it, which then applies
        # the [[must_use]] check (_reject_discarded_method).
        self._discarded_method_calls: Set[int] = set()
        # id(operand expr) -> its already-emitted value, while
        # _emit_assert lowers `a OP b` (see _emit_expr's first lines), or a
        # `for` reaches its place from one (_for_reached_from).
        self._emitted_operands: Dict[int, ir.Value] = {}
        self._reading_place = 0    # 1 while a `for` finds its place
        # id(value) -> (value, the expression it last came from): `_convert_type`
        # reports where a value was written, and most of its callers don't say.
        self._value_origin: Dict[int, Tuple[ir.Value, rast.Expr]] = {}
        # id(match arm value) -> (value, unsigned), read while the
        # arm's bindings are in scope. The float merge converts the arm after
        # they are gone, and a u32 payload `x` then read as signed.
        self._arm_unsigned: Dict[int, Tuple[ir.Value, bool]] = {}
        # Ids of the tails about to land in a `*u8` slot.
        self._ptr_tails: Set[int] = set()
        # Ids of the matches being emitted whose value nothing reads: their
        # `if` arm bodies join no phi (_emit_unread).
        self._unread_matches: Set[int] = set()
        # id(arithmetic node) -> (bits, unsigned) of the integer
        # slot it lands in directly, or None (_register_slot_arith).
        self._slot_arith: Dict[int, Optional[Tuple[int, bool]]] = {}
        # what the method call being emitted has already
        # evaluated, by id(expr): its receiver and the operands of a place.
        self._evaluated_once: Dict[int, ir.Value] = {}
        # How the `m[k]` an address is being taken of is used (§7.8): "read" for
        # `@`, else a mutable use's spelling. None outside one.
        self._index_use: Optional[str] = None
        self._deref_use_now: Optional[str] = None   # §7.7's use of a place
        self._assert_val_fn: Optional[ir.Function] = None
        self._assert_site_gvars = None
        self._assert_file_consts: Dict[str, ir.Value] = {}
        self.current_fn_def: Optional[rast.FnDef] = None  # Current function being emitted
        self.in_unsafe = False  # True when inside an unsafe block

        # Loop context for break/continue (stack of (continue_block, break_block))
        self.loop_stack: List[Tuple[ir.Block, ir.Block]] = []

        # Scope tracking for automatic Drop (RAII)
        # Each scope is a list of (var_name, alloca, ritz_type, seq) for
        # variables that need Drop. `seq` is the registration order
        # _emit_drop_for_all_scopes merges against pending temporaries'.
        self.drop_scope_stack: List[List[Tuple[str, ir.AllocaInstr, rast.Type, int]]] = []

        # Drop flags for conditional scopes
        # Maps alloca -> flag_alloca (using id() since AllocaInstr is not hashable)
        # The flag is set to 1 when variable is initialized, checked before dropping
        self.drop_flags: Dict[int, ir.AllocaInstr] = {}
        # Per-field drop flags of bindings a field is moved out of (a partial
        # move): id(binding slot) -> {field name: i1 flag}. The
        # binding's drop glue drops such a field only while its flag is set.
        self.field_drop_flags: Dict[int, Dict[str, ir.AllocaInstr]] = {}
        # A `let` of a move-only type has no alloca; its value is spilled to
        # one for the drop. name -> that slot, for clearing its flag on a
        # move.
        self._let_drop_slots: Dict[str, ir.AllocaInstr] = {}
        # Per open drop scope: the _let_drop_slots entries it shadowed.
        self._let_drop_saved: List[List[Tuple[str, Optional[ir.AllocaInstr]]]] = []
        # Per open loop (parallel to loop_stack): len(drop_scope_stack) at
        # the loop, so break/continue drop only the scopes inside it.
        self._loop_drop_depth: List[int] = []
        # Move-only temporaries nobody owns: one frame per
        # statement being emitted (and per loop / `if` condition), each a
        # list of (slot, drop flag, ritz type, seq). The frame drops at its end.
        self._temp_frames: List[List[Tuple[ir.AllocaInstr, ir.AllocaInstr, rast.Type, int]]] = []
        # A `return` drops bindings, `defer`s and pending temporaries
        # together, newest first. They live in two stacks, so
        # each entry carries the sequence number it was registered with;
        # _emit_drop_for_all_scopes merges by it. Per function.
        self._drop_seq = 0
        # `@<call>` passed straight to a call: while its
        # address is taken, the call's value is spilled to a slot rather
        # than refused (TempPlace). One list per call being emitted: the
        # slots lent to it, which drop as soon as it returns.
        self._lending_temp = False
        self._lent_temps: List[List[ir.AllocaInstr]] = []
        # (id of the expr, slot) of the last temporary _own_temporary kept.
        self._last_temp: Optional[Tuple[int, ir.AllocaInstr]] = None
        # Operands of the calls and literals being emitted, by their
        # `operands_key`: the drop flags to clear once one is complete, and the
        # temporaries' slots it then owns (_release_operands).
        self._late_moves: List[Tuple[int, List[ir.AllocaInstr]]] = []
        self._held_operands: List[Tuple[int, ir.Value]] = []
        # Per open loop: len(_temp_frames) at the loop (see _loop_drop_depth).
        self._loop_temp_depth: List[int] = []
        # A `Leave`'s statements, until its jump has dropped its scopes.
        self._after_scope_drops: Sequence[rast.Stmt] = ()

        # Type aliases: name -> Ritz type
        self.type_aliases: Dict[str, rast.Type] = {}

        # Enum types: name -> (LLVM struct type, list of Variant objects)
        # Enum layout: { i8 tag, [max_size x i8] data }
        self.enum_types: Dict[str, Tuple[ir.BaseStructType, List[rast.Variant]]] = {}
        # enum name -> its representation type's name (`i32`)
        # for an `enum E: <int>`.  Such an enum is laid out as `{ iN }`
        # holding the variant's discriminant; one without a repr keeps its
        # `{ i8 }` index tag.
        self.enum_reprs: Dict[str, str] = {}
        # Variant to enum mapping: variant_name -> enum_name
        # Used to resolve variant constructors like Some(x) -> Option_i32
        self.variant_to_enum: Dict[str, str] = {}
        # variant_name -> the non-generic user enums declaring
        # it, each name once (the same enum reached twice through an import
        # cycle is one enum, as in ritz1; ritz0's resolver loads a module once,
        # so the dedupe is defensive).  Two or more make a bare use of the
        # name ambiguous (_check_variant_unambiguous).
        self.variant_declarers: Dict[str, List[str]] = {}

        # Traits: name -> list of method signatures (TraitMethodSig)
        self.traits: Dict[str, List[rast.TraitMethodSig]] = {}
        # Impl blocks: (trait_name, type_name) -> list of method FnDefs
        # trait_name is None for inherent impls
        self.impls: Dict[Tuple[Optional[str], str], List[rast.FnDef]] = {}
        # Method lookup: (type_name, method_name) -> mangled_fn_name
        self.method_lookup: Dict[Tuple[str, str], str] = {}
        # id(method FnDef) -> the symbol _process_impl declared for it:
        # `Span$u8_size` and `Span$i32_size` share one method_lookup key.
        self.impl_method_symbols: Dict[int, str] = {}

        # Debug info state
        self.source_file = source_file
        self.source_dir = source_dir
        self.emit_debug = True  # Emit DWARF debug info (clang handles DWARF5 properly)
        self.di_file = None
        self.di_compile_unit = None
        self.di_subprograms: Dict[str, ir.DIValue] = {}  # fn name -> DISubprogram
        self.current_di_scope = None  # Current DISubprogram for locations
        self.di_types: Dict[str, ir.DIValue] = {}  # type name -> DIBasicType/DICompositeType
        self.di_expression = None  # Empty DIExpression (cached)
        self.dbg_declare_fn = None  # llvm.dbg.declare intrinsic

        # Separate compilation support
        self._current_source_file: Optional[str] = None  # Set in emit_module
        # Fns whose cached IR emit() splices in: no body emitted (per-fn cache).
        self._cached_fn_names: Set[str] = set()
        # Free fns a monomorphised instance calls but this file does not
        # define, by name.  A standalone runtime-linked object defines each
        # one itself, its body from the callee's source, so the .ll links.
        self._instance_callees: Dict[str, rast.FnDef] = {}
        self._emitting_instance: bool = False
        # Callee source file -> its parsed module, for the bodies above.
        self._callee_sources: Dict[str, rast.Module] = {}

        # Struct layout registry (computed field offsets with proper alignment)
        self.struct_registry = StructRegistry()

        # Async function registry: tracks which functions are async
        # Used during await transformation to know when to call foo$poll vs foo
        self.async_functions: Set[str] = set()
        # The async methods among them, by their flattened fn names (§16.4).
        self.async_methods: Set[str] = set()

        # Context for current async function being emitted (if any)
        self.in_async_fn: bool = False

        # SIMD function registry: tracks functions that use SIMD types/intrinsics
        # These functions need alignstack(16) attribute to ensure proper stack alignment
        # for SIMD load/store operations (movaps requires 16-byte aligned addresses)
        self.simd_functions: Set[str] = set()

    def _err(self, message: str, span: Optional[rast.Span] = None) -> SourceError:
        """A source error at `span`, else at the innermost expression or
        statement being emitted (`_emit_span`, AGAST #3738). `raise
        self._err(...)` is every emitter user error's shape (AGAST #1390)."""
        return SourceError(message, span or self._emit_span)

    # Widths of the built-in integer types, for contextual literal typing.
    _INT_TYPE_WIDTHS = {
        'i8': 8, 'u8': 8, 'i16': 16, 'u16': 16, 'i32': 32, 'u32': 32,
        'i64': 64, 'u64': 64,
    }

    # Operators congruent mod 2**width (LARB R73): a value path
    # through them carries the slot's width down to an if / match. `/`, `%`
    # and `>>` are not, nor is a comparison or a logical operator; the
    # wrapping `+%` forms share `op` with `+` and are excluded by
    # `BinOp.wrapping` (they are congruent, but outside R73's list and not
    # expressible in ritz1).
    _CONGRUENT_BINOPS = frozenset({'+', '-', '*', '&', '|', '^', '<<'})
    # The unary operators congruent mod 2**width: negation and
    # bitwise not. ritz1's narrow_congs_fit descends the same two.
    _CONGRUENT_UNOPS = frozenset({'-', '~'})

    def _arith_context_nodes(self, root: rast.Expr) -> set:
        """Ids of the BinOps whose result is consumed at the declared type.

        AGAST #1396. A literal may only adopt the declared width when the
        expression's result is consumed AT that width, because that is what
        makes the narrowing lossless — the existing IR truncates to exactly
        that width, so the high bits are provably discarded.

        `self.expected_ritz_type` alone is too blunt to decide this: it is
        ambient for the whole initialiser and does not narrow as emission
        descends, so it leaks into positions that are consumed at some OTHER
        type. That leak is not hypothetical:

            fn takes64(v: i64) -> u32
            let q: u32 = takes64(x * 1000)        # x: u32

        The multiply feeds an i64 parameter and must happen in 64 bits. Under
        the ambient type alone the literal became u32, the multiply wrapped at
        32 bits, and the wrapped value was then widened — silent data loss.

        So the qualifying set is computed by descending from the declared
        value through arithmetic only. It stops at a Call, an Index, a Field
        or a Cast, because at each of those the value is consumed at a
        position whose type we have not established. It also stops at `>>`
        (AGAST #2360), whose result depends on its left operand's high bits.

        AGAST #1445: it also follows the value TAILS of an if / match (the
        then / else block values, each arm's body, through nested if / match /
        block), since an arm's value is consumed at the if / match's own type,
        which is the slot's. It never enters the condition or the scrutinee,
        and only follows tails reached from the slot itself: an if under an
        operator is consumed by that operator, and narrowing its arms there
        would move the operator to the slot's width ahead of a `/`, `%` or
        `>>`. Inside an arm the rule above applies unchanged. An arm that IS
        an untyped integer literal (`255`, `-128`) is added as well, and
        `_literal_at_slot_width` emits it at the slot's width; otherwise
        `if a < b then a else 255` (a: i32) merged at the literal's i64.

        AGAST #4219 (LARB R73): "below an operator" is refined to "below an
        operator that is not congruent mod 2**width". `x op= v` is
        `x = x op v`, so the ticket's value is a BinOp with the if as its
        operand. Each of `+ - * & | ^ <<` is congruent, so retyping the arms
        at the slot's width cannot change a bit of the value the store keeps;
        an overflow there could not be stored losslessly either (R63 traps).
        The path therefore continues through those operators only, and an
        if / match reached that way has its arms followed as an arm of the
        slot. `/ % >>` and every other operator (comparisons, `&&` / `||`,
        the wrapping `+%` forms) still stop it. A bare literal operand of a
        congruent operator is NOT retyped: only the chains carry the width,
        and the arms of an if / match at their end are 'arm', not 'cong'.

        AGAST #4584: unary `-` and `~` are congruent too, and carry the width
        the same way (`_CONGRUENT_UNOPS`).
        """
        qualifying = set()
        # (node, how it is reached): 'root' for the slot's own value, 'arm'
        # for an if / match tail, 'cong' for a value consumed at the slot's
        # width through congruent operators only, None below any other
        # operator. 'cong' and 'root' / 'arm' all carry the width on through
        # congruent operators; only 'arm' retypes a bare literal.
        stack = [(root, 'root')]
        seen = set()
        while stack:
            node, tail = stack.pop()
            if node is None or id(node) in seen:
                continue
            seen.add(id(node))
            if tail == 'arm' and self._untyped_int_literal(node) is not None:
                qualifying.add(id(node))
                continue
            if tail is not None:
                if isinstance(node, rast.If):
                    stack.append((node.then_block, 'arm'))
                    stack.append((node.else_block, 'arm'))
                    continue
                if isinstance(node, rast.Match):
                    stack.extend((arm.body, 'arm') for arm in node.arms)
                    continue
                if isinstance(node, rast.Block):
                    stack.append((node.expr, tail))
                    continue
            if isinstance(node, rast.BinOp):
                qualifying.add(id(node))
                if node.op == '>>':
                    # the slot's type stops here. `>>` is not
                    # congruent mod 2**width, so its left operand's high bits
                    # come down into the result, and narrowing `(a << 4)` in
                    # `let r: u8 = (a << 4) >> 4` would give that expression
                    # a different value from the one it has anywhere else.
                    # The count is an amount, not a value consumed at the
                    # slot's width, so it is not descended into either.
                    # A `>>` straight on the left, as in `(a >> 1) >> 1`, is
                    # followed: all it can retype is its own literal count,
                    # which never changes a value, and its left operand stops
                    # here in turn.
                    if isinstance(node.left, rast.BinOp) and node.left.op == '>>':
                        stack.append((node.left, None))
                    continue
                congruent = (node.op in self._CONGRUENT_BINOPS
                             and not node.wrapping
                             and tail in ('root', 'arm', 'cong'))
                # only the left operand of `<<` is a value at
                # the slot's width; its right operand is a shift count.
                left_tail = 'cong' if congruent else None
                right_tail = (None if node.op == '<<' else left_tail)
                stack.append((node.left, left_tail))
                stack.append((node.right, right_tail))
            elif isinstance(node, rast.UnaryOp):
                # `-(x + 1)` is still consumed at the declared width.
                # `-` and `~` are congruent mod 2**width like
                # `+ - *` (the low bits of `-v` / `~v` are a function of v's
                # low bits alone), so a value path carries the slot's width
                # through them to an if / match: `let x: i32 = -match c` with
                # literal arms is not an i64 narrowing, as `6 + match c` is
                # not. `!` and the pointer forms (`@`, `*`) stop it.
                congruent = (node.op in self._CONGRUENT_UNOPS
                             and tail in ('root', 'arm', 'cong'))
                stack.append((node.operand, 'cong' if congruent else None))
        return qualifying

    def _literal_at_slot_width(self, expr: rast.Expr) -> Optional[ir.Value]:
        """An if / match arm that is an untyped integer literal, as a constant
        of the slot's integer type, or None to emit it as before.

        AGAST #1445. Only for the literal arms `_arith_context_nodes` marked,
        and only when the value fits the declared type: a literal that does
        not fit keeps its i64 and meets the slot's fit check or #1393's
        narrowing check, as it did. The arms merge at the wider of their
        types, so a literal at the slot's width never narrows its sibling.

        AGAST #4164: an assignment, `op=`, call argument or fn tail names its
        arms in `_slot_ctx_widths` (`_int_slot_context`); a let / var /
        return through `_literal_ctx_nodes` and the declared type.
        """
        value = self._untyped_int_literal(expr)
        if value is None or isinstance(value, bool):
            return None
        slot = self._slot_ctx_widths.get(id(expr))
        if slot is not None:
            want, unsigned = slot
            if want <= 1:
                return None      # a bool slot: `1` there is still an integer
        elif id(expr) in getattr(self, '_literal_ctx_nodes', ()):
            want = self._expected_int_width()
            if want is None:
                return None
            unsigned = self._is_unsigned_type(self.expected_ritz_type)
        else:
            return None
        if not self._int_literal_fits(value, want, unsigned):
            return None
        return ir.Constant(ir.IntType(want), value)

    def _untyped_int_literal(self, expr: rast.Expr) -> Optional[int]:
        """The value of an untyped integer literal, or None.

        `-1` parses as `UnaryOp('-', IntLit)`, so the negated form counts —
        otherwise `x + -1` would keep the i64 round-trip that `x + 1` loses.
        """
        if isinstance(expr, rast.IntLit):
            return expr.value
        if (isinstance(expr, rast.UnaryOp) and expr.op == '-'
                and isinstance(expr.operand, rast.IntLit)):
            return -expr.operand.value
        return None

    def _literal_operand_value(self, expr: rast.Expr) -> Optional[int]:
        """`_untyped_int_literal`, or the value of an all-literal operator
        expression (`0 - 1`, `~63`, `1 << 26`), which is one literal of that
        value (AGAST #4082, `fold_literal_i64`). For the operand rules only:
        R21's sibling type, #1396's slot width and the shapes that read them.
        A folded value that does not fit its sibling is left as it was, an
        i64, never the error a written literal that does not fit is.
        """
        value = self._untyped_int_literal(expr)
        return value if value is not None else fold_literal_i64(expr)

    @contextlib.contextmanager
    def _int_slot_context(self, slot: Optional[rast.Type], value: Optional[rast.Expr]):
        """Emit `value` as consumed at integer slot `slot` (#1444).

        #1396's literal context, which a `let`, `var` and `return` get through
        `expected_ritz_type`, for an assignment and a call argument: `mask =
        mask | (1 << r)` with `mask, r: i32` shifts at i32, as `let m: i32 =
        mask | (1 << r)` does, so the two are held to the same §7.5 rule. Keyed
        by node rather than ambient, so a `let` nested in `value` keeps its own.
        #1445's literal arms come with it (AGAST #4164): `m = if a < b then a
        else 255` merges at i32, as the `let` does.
        """
        width = self._slot_width(slot) if slot is not None and value is not None else None
        if width is None or width >= 64:
            yield
            return
        ctx = (width, self._is_unsigned_type(slot))
        saved = {}
        for node in self._arith_context_nodes(value):
            saved[node] = self._slot_ctx_widths.get(node)
            self._slot_ctx_widths[node] = ctx
        try:
            yield
        finally:
            for node, old in saved.items():
                if old is None:
                    self._slot_ctx_widths.pop(node, None)
                else:
                    self._slot_ctx_widths[node] = old

    def _expected_int_width(self) -> Optional[int]:
        """Width demanded by the declared type currently in context, else None.

        Reads `self.expected_ritz_type`, the existing contextual-type channel
        set by LetStmt/VarStmt/ReturnStmt. None means "no declared type in
        scope", in which case callers must leave behaviour exactly as it was.
        """
        expected = getattr(self, 'expected_ritz_type', None)
        if isinstance(expected, rast.NamedType) and not expected.args:
            return self._INT_TYPE_WIDTHS.get(expected.name)
        return None

    def _int_literal_fits(self, value: int, width: int, unsigned: bool) -> bool:
        """Whether a literal is representable in `width` bits."""
        if unsigned:
            return 0 <= value < (1 << width)
        return -(1 << (width - 1)) <= value < (1 << (width - 1))

    def _literal_takes_operand_type(self, expr: rast.BinOp, left: ir.Value,
                                    right: ir.Value) -> Tuple[ir.Value, ir.Value]:
        """LARB R21 (AGAST #3112): in an arithmetic or bitwise operation an
        untyped integer literal is the other operand's type, as it would be in
        a slot. So with `m: u32`, `m + 1` adds in 32 bits and wraps exactly as
        `m + o` does, and `var n = m + 1` is a u32. Two literals stay `i64`.

        A literal that doesn't fit is an error (`x + 300` with `x: u8`). A
        shift's count has no say in its type (§7.4): a literal count is
        materialised at the left operand's width when it fits, and a literal
        on the left of a shift stays an `i64` (`1 << n`).

        Only a narrow operand (8..32 bits) gives its type: at 64 bits the
        literal already is one, and `_int_shape` reads its signedness.
        Returns the `(left, right)` pair, re-materialised or as given.
        """
        lit_left = self._literal_operand_value(expr.left)
        lit_right = self._literal_operand_value(expr.right)
        if (lit_left is None) == (lit_right is None):
            return left, right
        shift = expr.op in ('<<', '>>')
        if lit_left is not None and shift:
            return left, right
        if lit_left is None:
            lit_val, lit_expr, other, other_expr = lit_right, expr.right, left, expr.left
        else:
            lit_val, lit_expr, other, other_expr = lit_left, expr.left, right, expr.right
        if not isinstance(other.type, ir.IntType) or not 8 <= other.type.width < 64:
            return left, right
        width = other.type.width
        unsigned = self._int_shape(other_expr, True)[1]
        if not self._int_literal_fits(lit_val, width, unsigned):
            # A folded operand that doesn't fit stays the i64 it was.
            if shift or self._untyped_int_literal(lit_expr) is None:
                return left, right
            name = f"{'u' if unsigned else 'i'}{width}"
            raise EmitError(f"`{lit_val}` does not fit in `{name}`",
                            self._value_span(lit_expr))
        const = ir.Constant(ir.IntType(width), lit_val)
        return (const, right) if lit_left is not None else (left, const)

    def _int_literal_takes_float_type(self, expr: rast.BinOp, left: ir.Value,
                                      right: ir.Value) -> Tuple[ir.Value, ir.Value]:
        """AGAST #4285: an integer literal operand (`2`, `-3`, `2 * 3`;
        `_literal_operand_value`) opposite a float operand becomes a constant
        of that float type, as it would in a float slot (§7.5).
        Returns the `(left, right)` pair, re-materialised or as given."""
        for lit_expr, lit, other in ((expr.right, right, left), (expr.left, left, right)):
            if not (self._is_float_type(other.type) and isinstance(lit.type, ir.IntType)):
                continue
            value = self._literal_operand_value(lit_expr)
            if value is not None:
                const = ir.Constant(other.type, float(value))
                if lit_expr is expr.right:
                    right = const
                else:
                    left = const
        return left, right

    def _retype_literal_operand(self, expr: rast.BinOp, left: ir.Value,
                                right: ir.Value):
        """Re-materialise an untyped integer literal at the declared width.

        AGAST #1396. Since LARB R21 (#3112) a literal operand takes its sibling's
        type first (_literal_takes_operand_type), which #1396 had rejected
        because `let big: i64 = x * 1000` (x: u32) then multiplies in 32 bits;
        R21 chose that, as `x * k` with `k: u32` always did. What reaches here
        is what R21 leaves alone: a literal on the left of `<<`, as in
        `let r: u32 = 1 << n` with `n: u32`, takes the declared width.

        The width comes from the DECLARED type in context, and only where the
        sibling is already that width. Narrowing is safe where it applies
        because the existing IR already truncates the result to this exact
        width, so the high bits it computes are provably discarded.

        Returns the adjusted `(left, right)` pair, or None to leave the
        existing widening path untouched.
        """
        # An assignment's or argument's slot (`_int_slot_context`)
        # names its own nodes and width; otherwise the declared type in scope.
        slot = self._slot_ctx_widths.get(id(expr))
        want = slot[0] if slot is not None else None
        if want is None:
            want = self._expected_int_width()
            if want is None:
                return None            # no declared type in scope — change nothing

            # The declared type is ambient; this BinOp must actually be the
            # thing being declared, not something nested inside a call
            # argument or an index that is consumed at a different type. See
            # _arith_context_nodes.
            if id(expr) not in getattr(self, '_literal_ctx_nodes', ()):
                return None

        lit_left = self._literal_operand_value(expr.left)
        lit_right = self._literal_operand_value(expr.right)
        # Exactly one side must be a literal: `x + y` has nothing to re-type
        # and `1 + 2` needs no help from us.
        if (lit_left is None) == (lit_right is None):
            return None

        # A left literal of `>>` is an `i64` (spec §7.4), never the slot's
        # type: `let r: u8 = 64 >> a` is a narrowing, not a u8
        # shift. A literal count may still take the slot's width, because the
        # count's type has no say in the result.
        if expr.op == '>>' and lit_left is not None:
            return None
        if lit_left is None:
            lit_val, other, other_expr = lit_right, left, expr.left
        else:
            lit_val, other, other_expr = lit_left, right, expr.right

        # Only ever narrow, and only to the width the declaration asks for.
        # If the other operand is not already that width, the declaration is
        # asking for something wider (the `let big: i64` case) and the
        # existing widening is the correct answer.
        if not isinstance(other.type, ir.IntType) or other.type.width != want:
            return None
        if want >= 64:
            return None

        unsigned = self._expr_unsigned(other_expr)
        if not self._int_literal_fits(lit_val, want, unsigned):
            # The literal cannot be represented at the declared width. Leave
            # it alone rather than truncating it here; `_check_let_annotation`
            # reports it with a location.
            return None

        const = ir.Constant(ir.IntType(want), lit_val)
        return (const, right) if lit_left is not None else (left, const)

    def _fn_value_type(self, name: str, span) -> Optional[rast.FnType]:
        """AGAST #3034: the `fn(...) -> R` type of the fn `name` as a value.

        A `:& T` param keeps its `T` and is listed in `lent`: the slot is the
        `*T` the fn physically takes (_param_llvm_type), and a call through
        the value borrows a bare place for it as a direct call does. A
        varargs extern has no fn type to give, so it gets none.
        """
        entry = self.functions.get(name)
        if entry is None or getattr(entry[1], 'varargs', False):
            return None
        fn_def = entry[1]
        lent = tuple(i for i, p in enumerate(fn_def.params) if self._takes_place(p))
        return rast.FnType(span, [p.type for p in fn_def.params], fn_def.ret_type,
                           getattr(fn_def, 'callconv', None), lent)

    def _typed_type(self, expr: rast.Expr,
                    within: Optional[rast.FnDef] = None) -> Optional[rast.Type]:
        """`expr`'s type as the typing pass found it (typed.py), or None
        where it found none: an expression it never typed, or `unknown`.
        `within`, if given, is the body being emitted (Typed.type_of)."""
        ty = self.typed.type_of(expr, within=within)
        if isinstance(ty, rast.NamedType) and ty.name == 'unknown' and not ty.args:
            return None
        return ty

    def _expr_unsigned(self, expr: rast.Expr) -> bool:
        """Is `expr` of an unsigned integer type?  The typing pass's answer
        (`_typed_type`), not a rule of the emitter's own (#4067): the kinds it
        used to infer itself, Ident, BinOp, UnaryOp, Field, Index, Call and
        MethodCall, read the table here as CharLit and Cast have since #3555.

        Look it up in the body being emitted first: monomorph shares each
        subtree an instance leaves unchanged, so an unqualified `type_of`
        answers with the last instance's type (Typed.type_of, #3553), and a
        generic helper's `a` is `u8` in one instance and `i32` in another.
        """
        body = getattr(self, 'current_fn_def', None)
        if body is not None:
            ty = self._typed_type(expr, within=body)
            if ty is not None:
                return self._is_unsigned_type(ty)
        return self._is_unsigned_type(self._typed_type(expr))

    def _infer_ritz_type(self, expr: rast.Expr, llvm_val: ir.Value = None) -> Optional[rast.Type]:
        """Infer a Ritz type from an expression, for signedness tracking.

        This mirrors the type checker's inference but is used during emission
        when no explicit type annotation is provided.
        """
        # A block is its tail (an arm a poll delivers on its own).
        if isinstance(expr, rast.Block) and expr.expr is not None:
            return self._infer_ritz_type(expr.expr, llvm_val)
        # `E.V` / `E.V(...)`: an enum value (drop tracking).
        if isinstance(expr, (rast.Field, rast.MethodCall)) and getattr(self, "move_types", None) is not None:
            variant_ty = self.move_types.variant_value_type(
                expr, lambda n: n in self.locals or n in self.params)
            if variant_ty is not None:
                return variant_ty
        if isinstance(expr, rast.MethodCall) and getattr(self, "async_methods", None):
            # A call of an async method is the method's future (§16.4).
            symbol = self._async_method_symbol(expr)
            if symbol is not None:
                return rast.NamedType(expr.span, future_type_name(symbol))
        if isinstance(expr, EMITTER_READS):
            return self._typed_type(expr)
        if isinstance(expr, rast.Await):
            # An ordinary fn's: an async fn's is a field read by now.
            return self.typed.awaited(expr, within=self.current_fn_def)
        if isinstance(expr, rast.Ident):
            # Look up existing type; a local shadows a const of the same name.
            if expr.name in self.ritz_types:
                return self.ritz_types[expr.name]
            if expr.name in self.constants:
                return self.const_ritz_types.get(expr.name)
            # a fn named as a value. Without this an
            # un-annotated `let f = inc` recorded no type, so `f(2)` missed
            # the indirect-call path and was "Unknown function: f".
            if expr.name not in self.locals and expr.name not in self.params:
                return self._fn_value_type(expr.name, expr.span)
            return None
        elif isinstance(expr, rast.BinOp):
            # A comparison is a bool whatever its operands are: typed as its
            # left operand, `{n > 0}` dispatched to `Display for i64` with an
            # `i1` and printed garbage. `and` / `or` need no
            # case: their left operand is already a bool.
            if expr.op in self._ASSERT_CMP_OPS:
                return rast.NamedType(expr.span, 'bool')
            # Other binary ops inherit type from left operand, unless it's a literal
            # that takes the right one's type (LARB R21): `2 * x` is x's.
            if (expr.op in self._INT_ARITH_OPS and expr.op not in ('<<', '>>')
                    and self._literal_operand_value(expr.left) is not None
                    and self._literal_operand_value(expr.right) is None):
                return self._infer_ritz_type(expr.right)
            return self._infer_ritz_type(expr.left)
        elif isinstance(expr, rast.UnaryOp):
            inner_type = self._infer_ritz_type(expr.operand)
            # `@x` is the RERITZ spelling of `&x` (and `@&x` of `&mut x`):
            # without them `let p = @pair` recorded p as a Pair, so
            # `sizeof(p)` was sizeof(Pair).
            if expr.op in ('&', '@') and inner_type:
                return rast.PtrType(expr.span, inner_type, mutable=False, shared=expr.op == '@')
            elif expr.op in ('&mut', '@&') and inner_type:
                return rast.PtrType(expr.span, inner_type, mutable=True,
                                    mut_ref=expr.op == '@&')
            elif expr.op == '*' and inner_type:
                # `*r` of an `@T` / `@&T` is the T it refers to (LARB R9), as for
                # a `*T`: without RefType here `let p = *r` with `r: @*[3]S` kept
                # r's reference type, and `p[i]` was refused as "one value, not a
                # buffer".
                if isinstance(inner_type, (rast.PtrType, rast.RefType)):
                    return inner_type.inner
            return inner_type
        elif isinstance(expr, rast.Call):
            # Look up function return type from self.functions
            if isinstance(expr.func, rast.Ident):
                fn_name = expr.func.name
                # a value-returning memory builtin returns the
                # pointee type of its pointer argument.
                if (fn_name in MEM_BUILTINS and fn_name not in
                        ('volatile_store', 'atomic_store', 'fence') and expr.args):
                    ptr_ty = self._infer_ritz_type(expr.args[0])
                    if isinstance(ptr_ty, (rast.PtrType, rast.RefType)):
                        return ptr_ty.inner
                    return None
                # A call through a parameter or local holding a fn: its type
                # says what the call returns. A local shadows a fn's name.
                callee_type = self.ritz_types.get(fn_name)
                if isinstance(callee_type, rast.FnType):
                    return callee_type.ret
                fn_name = self._call_typed_by(expr, fn_name)
                if fn_name is None:
                    return None
                if fn_name in self.functions:
                    _, fn_def = self.functions[fn_name]
                    return fn_def.ret_type
                # Check for generic instantiation
                for name, (_, fn_def) in self.functions.items():
                    if name.startswith(fn_name + '$'):
                        return fn_def.ret_type
                # A `sizeof(f())` in a constant initializer is measured
                # before any fn is declared.
                fn_def = self._fn_defs_by_name.get(fn_name)
                return fn_def.ret_type if fn_def is not None else None
            # `(s.f)(x)`: a call through a fn value its callee's type names.
            callee_type = resolve_alias_in(self._infer_ritz_type(expr.func), self.type_aliases)
            if isinstance(callee_type, rast.FnType):
                return callee_type.ret
            return None
        elif isinstance(expr, rast.Field):
            # Field access - resolve struct type and return field type
            base_type = self._infer_ritz_type(expr.expr)
            if base_type:
                # Handle pointer to struct: *S.field -> type of S.field
                if isinstance(base_type, rast.PtrType):
                    base_type = base_type.inner
                elif isinstance(base_type, rast.RefType):
                    base_type = base_type.inner
                # A tuple's element: the binding owns it.
                base_type = self.move_types.resolve(base_type)
                if self._array_len_of(expr) is not None:
                    return rast.NamedType(expr.span, 'i64', [])
                if isinstance(base_type, rast.TupleType):
                    index = int(expr.field) if expr.field.isdigit() else len(base_type.elements)
                    return base_type.elements[index] if index < len(base_type.elements) else None
                # Look up field type in struct definition
                if isinstance(base_type, rast.NamedType):
                    struct_name = base_type.name
                    if base_type.args and struct_name not in self.struct_fields:
                        struct_name = mangle_generic_name(base_type.name, base_type.args)
                    if struct_name in self.struct_fields:
                        for fname, ftype in self.struct_fields[struct_name]:
                            if fname == expr.field:
                                return ftype
                        # Not S's own: T's, through `Deref` (§7.7).
                        target = self._deref_target(struct_name)
                        if isinstance(target, rast.NamedType) and target.name in self.struct_fields:
                            for fname, ftype in self.struct_fields[target.name]:
                                if fname == expr.field:
                                    return ftype
            return None
        elif isinstance(expr, rast.Index):
            through = self._index_through(expr)
            if through is not None:
                return self._infer_ritz_type(through)
            if isinstance(expr.index, rast.Range):
                return self._slice_ritz_type(expr.expr)
            base_type = self._infer_ritz_type(expr.expr)
            if base_type:
                # `b[i]` on `b: A` with `type A = [4]u8` is a u8.
                # Unresolved, `A` is a NamedType, the element came back None and
                # the emitter read it signed: 200 compared as -56.
                base_type = resolve_alias_in(base_type, self.type_aliases)
                # A reference to a Vec auto-derefs on index, so
                # `d[i]` on `d: @Vec<T>` is a T, mirroring _emit_index.
                if (isinstance(base_type, rast.RefType)
                        and self._vec_elem_type(base_type.inner) is not None):
                    base_type = base_type.inner
                # `v[i]` on a Vec<T> lowers to vec_get$T, whose LLVM return
                # type (i8/i16/...) carries no signedness. Without the element
                # type here, `v[i] as i64` on a Vec<u8> used sext (200 -> -56)
                # and comparisons/div/shr were signed.
                elem = self._vec_elem_type(base_type)
                if elem is not None:
                    return elem
                if isinstance(base_type, rast.ArrayType):
                    return base_type.inner
                if isinstance(base_type, (rast.PtrType, rast.RefType)):
                    # LARB R9: through a pointer to an array, `p[i]` is
                    # the element, not `[N]T`: else `p[1] = 300` into a `*[3]u8`
                    # would meet no slot and store 44.
                    pointee = resolve_alias_in(base_type.inner, self.type_aliases)
                    if isinstance(pointee, rast.ArrayType):
                        return pointee.inner
                if isinstance(base_type, rast.PtrType):
                    return base_type.inner
            return None
        return None

    @staticmethod
    def _utf8_len(value: str) -> int:
        """The byte length of literal text: what a StrView `len` holds.

        Never Python `len(value)`, which counts code points: "µs" is 3 bytes,
        and sizing it as 2 dropped its last byte (AGAST #1694).
        """
        return len(value.encode('utf-8'))

    def _get_string_constant(self, value: str) -> ir.GlobalVariable:
        """Create a global string constant."""
        name = f".str.{self.string_counter}"
        self.string_counter += 1

        # Create null-terminated byte array
        byte_data = bytearray(value.encode('utf-8')) + bytearray([0])
        arr_type = ir.ArrayType(self.i8, len(byte_data))
        const = ir.Constant(arr_type, byte_data)

        gvar = ir.GlobalVariable(self.module, arr_type, name=name)
        gvar.global_constant = True
        gvar.linkage = "private"
        gvar.initializer = const

        return gvar

    def _refuse_string_literal(self, expr: rast.StringLit):
        """`let` / `var` of type `String` initialised by a "..." literal.

        Refused at the literal (LARB R49).  Until #3393 ritz0 lowered it to
        `string_from_bytes(ptr, len)`, which LANGUAGE_SPEC section 3.5 never
        allowed.  With no `String` in scope the missing import is the first
        mistake, and #3347's words name it.
        """
        if 'String' not in self.struct_types:
            # ritz1's let_check_string_lit gives the same words.
            raise EmitError(STRING_LIT_NO_IMPORT, expr.span)
        raise EmitError(string_lit_not_string(expr.value), expr.span)

    # There is no _emit_span_string_literal (s"..."):
    # bare StringLit emits a StrView (same { ptr, len } shape) via
    # _emit_strview_string_literal below.

    def _emit_strview_string_literal(self, expr: rast.StringLit) -> ir.Value:
        """Emit a StrView from a string literal (RERITZ mode).

        Converts "hello" -> StrView { ptr: @.str.0, len: 5 }
        Zero allocation - static data with compile-time known length.

        In RERITZ mode, "hello" returns a StrView (ptr + len) instead of *u8.
        This provides zero-copy string handling by default.
        """
        # Get the string constant pointer
        gvar = self._get_string_constant(expr.value)
        zero = ir.Constant(self.i64, 0)
        ptr = self.builder.gep(gvar, [zero, zero])

        # Compile-time length
        length = ir.Constant(self.i64, self._utf8_len(expr.value))

        # Get the StrView struct type
        # StrView is: { ptr: *u8, len: i64 }
        if expr.as_span:
            # A `Span<u8>` slot, registered StrView or not.
            strview_type = self._u8_span_struct(expr.span)
        else:
            # StrView is built in: without ritzlib.strview, the built-in one.
            # A bare `{ ptr, len }` here had no struct name, so
            # `let s: Span<u8> = v` from a `v: StrView` slipped every check.
            strview_type = self._ensure_strview_type()

        # Build the StrView struct value
        sv = self.builder.insert_value(ir.Constant(strview_type, ir.Undefined), ptr, 0)
        sv = self.builder.insert_value(sv, length, 1)

        return sv

    def _global_init_const(self, expr: rast.Expr, want_bool: bool) -> int | None:
        """The folded value of the module const `expr` names (AGAST #3702,
        ritz0's half of #1540), or None.

        Only an integer const (`want_bool=False`) or a bool const
        (`want_bool=True`) counts: a float const's value is refused, as
        ritz1 refuses it, and so is any other name (a global, a fn).  Every
        scalar const is folded before a global is emitted, so a later or
        derived const (`const N: i32 = BASE - 4`) is known here."""
        if not isinstance(expr, rast.Ident) or expr.name not in self.constants:
            return None
        value, ty = self.constants[expr.name]
        if not isinstance(ty, ir.IntType) or not isinstance(value, int):
            return None
        if (ty == self.i1) != want_bool:
            return None
        return value

    def _fold_bool_global_init(self, expr: rast.Expr) -> int | None:
        """Fold a `bool` global's initializer to 0/1, or None if it is not
        a `true` / `false` literal, a bool const, or a comparison or
        `and` / `or` of constants, under any number of `not` / `!`."""
        if isinstance(expr, rast.BoolLit):
            return int(expr.value)
        if (bit := self._global_init_const(expr, want_bool=True)) is not None:
            return 1 if bit else 0
        if isinstance(expr, rast.UnaryOp) and expr.op in ('!', 'not'):
            inner = self._fold_bool_global_init(expr.operand)
            return None if inner is None else 1 - inner
        if isinstance(expr, rast.BinOp) and expr.op in self._BOOL_OPS:
            return self._const_evaluator().try_evaluate(expr)
        return None

    def _fold_scalar_global_init(self, expr: rast.Expr) -> tuple | None:
        """Fold a global's initializer as ritz1's global_init_fold does
        (AGAST #3027, #1539, #1540/#3702): an int, char or float literal, an
        integer const, or `null`, under any number of unary `-` (`~` only
        over an integer) and `as` casts.  Returns `('int', n)`,
        `('float', x)` or `('null', None)`, or None if it is not one of
        those.

        Like ritz1, a cast's target is not consulted: the value is written
        in the global's own type.  Binary operators are not folded here,
        though ConstEvaluator could: ritz1 refuses them, and all three
        compilers must agree on that (test_global_init_rejected.py)."""
        if isinstance(expr, (rast.IntLit, rast.CharLit)):
            return ('int', expr.value)
        if (value := self._global_init_const(expr, want_bool=False)) is not None:
            return ('int', value)
        if isinstance(expr, rast.FloatLit):
            return ('float', expr.value)
        if isinstance(expr, rast.NullLit):
            return ('null', None)
        if isinstance(expr, rast.Cast):
            return self._fold_scalar_global_init(expr.expr)
        if isinstance(expr, rast.UnaryOp) and expr.op in ('-', '~'):
            inner = self._fold_scalar_global_init(expr.operand)
            if inner is None or inner[0] == 'null':
                return None
            kind, value = inner
            if expr.op == '-':
                return (kind, -value)
            if kind == 'int':
                return ('int', ~value)
        return None

    def _global_init_constant(self, var_def: rast.VarDef, ty: ir.Type,
                              kind: str, value) -> ir.Constant:
        """The LLVM initializer for a folded `(kind, value)` in a global of
        type `ty`, or a located error when the value does not fit it."""
        span = var_def.value.span
        if kind == 'null':
            if isinstance(ty, ir.PointerType):
                return ir.Constant(ty, None)
            raise self._global_init_error(var_def, "is not a pointer but has a null initializer")
        if ty == self.i1:
            raise EmitError(bool_rules.value_into_bool(
                bool_rules.FLOAT if kind == 'float' else bool_rules.INTEGER), span)
        is_float_ty = isinstance(ty, (ir.FloatType, ir.DoubleType))
        if kind == 'float' and not is_float_ty:
            # ritz1's wording.
            raise self._global_init_error(
                var_def, "is not a float type but has a float initializer")
        if is_float_ty:
            return ir.Constant(ty, float(value))
        if isinstance(ty, ir.PointerType):
            # `N as *T`: the address N; 0 is null (null for
            # every integer would be wrong).
            if value == 0:
                return ir.Constant(ty, None)
            return ir.Constant(ir.IntType(64), value).inttoptr(ty)
        if isinstance(ty, ir.IntType):
            return ir.Constant(ty, value)
        raise self._global_init_error(
            var_def, "has a scalar initializer but is not a scalar type")

    @staticmethod
    def _global_init_error(var_def: rast.VarDef, why: str) -> EmitError:
        """ritz1's wording for a global initializer it cannot lower, located
        at the initializer (AGAST #3027)."""
        return EmitError(f"global '{var_def.name}' {why}", var_def.value.span)

    def _untyped_global_error(self, var_def: rast.VarDef) -> EmitError:
        """`var g = true`: "a global needs a type", at the `=`, naming the
        initializer's type when it has one a declaration could spell."""
        ty = self._infer_ritz_type(var_def.value)
        shown = "T"
        if ty is not None and not (isinstance(ty, rast.NamedType) and ty.name == 'null'):
            shown = self._show_type(ty)
        return EmitError(f"a global needs a type: write `var {var_def.name}: {shown} = ...`",
                         var_def.eq_span or var_def.value.span)

    def _emit_global_var(self, var_def: rast.VarDef) -> None:
        """Emit a module-level mutable variable.

        With separate compilation:
        - Variables from the current source file get definitions (with initializers)
        - Variables from other files get external declarations only (no initializer)

        Linkage rules:
        - pub var: external linkage (visible to linker, can be shared across modules)
        - var (private): internal linkage (hidden from linker, module-local)
        - imported var: external linkage (declaration only, defined elsewhere)
        """
        # Determine the type
        self._literal_into_slot(var_def.type, var_def.value)
        if var_def.type is not None:
            ty = self._ritz_type_to_llvm(var_def.type)
            ritz_ty = var_def.type
        elif var_def.value is not None:
            # LARB R38: a global's type is written where it is
            # declared, never read off its initializer (§4.3).
            raise self._untyped_global_error(var_def)
        else:
            raise self._err(f"Module-level var '{var_def.name}' needs type or initializer", var_def.span)

        # Create the global variable
        gvar = ir.GlobalVariable(self.module, ty, name=var_def.name)

        # Check if this variable is from the current source file or imported.
        # `extern var` is defined in another object even here.
        is_from_current_file = self._should_emit_body(var_def) and not var_def.is_extern

        if is_from_current_file:
            # This is a definition: default (external) linkage, pub or not.
            # Don't set "external" explicitly: LLVM treats that as a
            # declaration without an initializer.  A private var is not
            # internal: a generic fn's instance is emitted in
            # the module that instantiates it, and reads its own file's
            # private globals from there.  Module-level var names are unique
            # across the program (import resolution refuses a duplicate), so
            # the plain name cannot clash; §15.2's visibility is checked at
            # the use, not by the linker.
            pass

            # Set initializer for definitions
            if var_def.value is not None:
                if (folded := self._fold_scalar_global_init(var_def.value)) is not None:
                    # `5`, `-1`, `~0`, `'A'`, `-0.75`, `null`, `4096 as *u8`,
                    # written in the global's own type.
                    gvar.initializer = self._global_init_constant(var_def, ty, *folded)
                elif ty == self.i1 and (bit := self._fold_bool_global_init(var_def.value)) is not None:
                    # `true`, `false`, and `not` of one, as ritz1's
                    # global_init_fold folds them: the i1 0/1 a bool global is.
                    gvar.initializer = ir.Constant(ty, bit)
                elif ty != self.i1 and self._fold_bool_global_init(var_def.value) is not None:
                    # `var g: i32 = true`: bool_rules' message, located at the
                    # initializer, as ritz1 gives it.
                    kind = (bool_rules.POINTER if isinstance(ty, ir.PointerType)
                            else bool_rules.FLOAT if isinstance(ty, (ir.FloatType, ir.DoubleType))
                            else bool_rules.INTEGER)
                    raise EmitError(bool_rules.bool_into_slot(kind), var_def.value.span)
                else:
                    # LARB R60: arithmetic, a float const, an array, fill,
                    # struct or StrView literal, a unit variant (R75), a const.
                    gvar.initializer = self._const_init(
                        var_def.value, ritz_ty, _ConstSite(f"global '{var_def.name}'"))
            else:
                # Zero initialize
                gvar.initializer = ir.Constant(ty, None)  # zeroinitializer
        else:
            # This is an imported variable - external declaration only
            # No initializer, just a reference to a symbol defined elsewhere
            gvar.linkage = "external"
            # No initializer for external declarations

        # Store in lookup table
        self.globals[var_def.name] = (gvar, ty)
        self.ritz_types[var_def.name] = ritz_ty

    # =========================================================================
    # Constant initialisers (LANGUAGE_SPEC §4.3, LARB R60 / R75)
    # =========================================================================
    #
    # One rule for a const's value and a global var's initialiser: a literal
    # (int, float, bool, char, "..."), a const, arithmetic or a cast of
    # constant initialisers, a unit enum variant, or an array or struct
    # literal of them.  `_const_init` lowers one against its declared type to
    # the ir.Constant written into the module; nothing runs before `main`.

    def _const_init(self, expr: rast.Expr, ritz_type: rast.Type,
                    site: _ConstSite) -> ir.Constant:
        """The constant `expr` is in a slot of `ritz_type`, or a located error
        naming `site`."""
        while isinstance(expr, rast.Grouped):
            expr = expr.expr
        ritz_type = self._resolve_const_field_alias(ritz_type)
        llvm_type = self._ritz_type_to_llvm(ritz_type)

        def refuse(why: str):
            raise EmitError(f"{site} {why}", getattr(expr, "span", None))

        if isinstance(expr, rast.Ident) and self._is_const_data(expr.name):
            return self._const_data_value(expr.name, ritz_type, llvm_type, refuse)
        if isinstance(llvm_type, ir.IntType):
            return self._const_init_int(expr, llvm_type, refuse)
        if isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
            value = self._fold_float_init(expr)
            if value is None:
                refuse(_GLOBAL_NON_CONSTANT)
            return ir.Constant(llvm_type, value)
        if isinstance(llvm_type, ir.PointerType):
            if isinstance(expr, rast.NullLit):
                return ir.Constant(llvm_type, None)
            if (isinstance(expr, (rast.StringLit, rast.CStringLit))
                    and llvm_type.pointee == self.i8):
                return self._const_str_ptr(expr.value)
            if isinstance(expr, rast.Cast):
                # `4096 as *u8`: the address; 0 is null.
                addr = self._const_evaluator().try_evaluate(expr.expr)
                if addr is not None:
                    if addr == 0:
                        return ir.Constant(llvm_type, None)
                    return ir.Constant(self.i64, addr).inttoptr(llvm_type)
            refuse("is not a constant pointer (null, a string literal or an address cast)")
        if isinstance(expr, rast.StringLit) and self._is_strview_llvm_type(llvm_type):
            return self._make_const_strview_value(expr.value, "cinit", llvm_type)
        if isinstance(ritz_type, rast.ArrayType) and isinstance(llvm_type, ir.ArrayType):
            return self._const_init_array(expr, ritz_type, llvm_type, site, refuse)
        if isinstance(ritz_type, rast.NamedType) and not ritz_type.args:
            if ritz_type.name in self.enum_types:
                return self._const_init_variant(expr, ritz_type.name, llvm_type, refuse)
            if ritz_type.name in self.struct_fields:
                return self._const_init_struct(expr, ritz_type.name, llvm_type, site, refuse)
        refuse(_GLOBAL_NON_CONSTANT)

    def _const_init_int(self, expr: rast.Expr, llvm_type: ir.IntType, refuse) -> ir.Constant:
        """An integer or bool slot: folded by the const evaluator, so `K * 2 + 1`,
        `(1 + 2) as i64` and `'A' + 1` are constants; wrapped to the width."""
        if llvm_type == self.i1:
            bit = self._fold_bool_global_init(expr)
            if bit is None:
                refuse(_GLOBAL_NON_CONSTANT)
            return ir.Constant(llvm_type, bit)
        if isinstance(expr, rast.BoolLit):
            raise EmitError(bool_rules.bool_into_slot(bool_rules.INTEGER), expr.span)
        try:
            value = self._const_evaluator().evaluate(expr)
        except ConstEvalError:
            if self._fold_float_init(expr) is not None:
                refuse("is not a float type but has a float initializer")
            refuse(_GLOBAL_NON_CONSTANT)
        return ir.Constant(llvm_type, self._wrap_to_int_type(value, llvm_type))

    def _fold_float_init(self, expr: rast.Expr) -> Optional[float]:
        """A float slot's constant, or None: a float or integer literal, a
        numeric const, `-`, `+ - * /` and casts of those.  Each literal is the
        double nearest it, as Python's float() gives (ritz-task-2787)."""
        if isinstance(expr, rast.Grouped):
            return self._fold_float_init(expr.expr)
        if isinstance(expr, rast.FloatLit):
            return float(expr.value)
        if isinstance(expr, (rast.IntLit, rast.CharLit)) and not isinstance(expr.value, bool):
            return float(expr.value)
        if isinstance(expr, rast.Ident) and expr.name in self.constants:
            value, ty = self.constants[expr.name]
            if isinstance(value, bool) or ty == self.i1:
                return None
            return float(value)
        if isinstance(expr, rast.Cast):
            return self._fold_float_init(expr.expr)
        if isinstance(expr, rast.UnaryOp) and expr.op == '-':
            inner = self._fold_float_init(expr.operand)
            return None if inner is None else -inner
        if isinstance(expr, rast.BinOp) and expr.op in ('+', '-', '*', '/'):
            left = self._fold_float_init(expr.left)
            right = self._fold_float_init(expr.right)
            if left is None or right is None:
                return None
            if expr.op == '+':
                return left + right
            if expr.op == '-':
                return left - right
            if expr.op == '*':
                return left * right
            if right == 0.0:
                return None
            return left / right
        if is_sizeof(expr):
            return float(self._sizeof_operand_size(expr))
        return None

    def _const_init_array(self, expr: rast.Expr, ritz_type: rast.ArrayType,
                          llvm_type: ir.ArrayType, site: _ConstSite, refuse) -> ir.Constant:
        """`[a, b, c]` of exactly N constants, or the fill `[v; N]`."""
        count = llvm_type.count
        if isinstance(expr, rast.ArrayLit):
            if len(expr.elements) != count:
                refuse(f"is an array literal of {len(expr.elements)} elements for a "
                       f"{self._show_type(ritz_type)}")
            return ir.Constant(llvm_type, [
                self._const_init(elem, ritz_type.inner, site.at(i))
                for i, elem in enumerate(expr.elements)])
        if isinstance(expr, rast.ArrayFill):
            if expr.count != count:
                refuse(f"is a fill of {expr.count} elements for a {self._show_type(ritz_type)}")
            fill = self._const_init(expr.value, ritz_type.inner, site.at(0))
            return ir.Constant(llvm_type, [fill] * count)
        refuse(_GLOBAL_NON_CONSTANT)

    def _struct_lit_name(self, lit: rast.StructLit) -> str:
        """The struct a literal builds: `Pt { .. }` under `type Pt = P` is a P."""
        target = self._resolve_const_field_alias(rast.NamedType(lit.span, lit.name, []))
        return target.name if isinstance(target, rast.NamedType) else lit.name

    def _const_init_struct(self, expr: rast.Expr, name: str, llvm_type: ir.Type,
                           site: _ConstSite, refuse) -> ir.Constant:
        """`S { f: v, ... }`: every field, each a constant of its own type."""
        if not isinstance(expr, rast.StructLit):
            refuse(_GLOBAL_NON_CONSTANT)
        if self._struct_lit_name(expr) != name:
            refuse(f"is a `{expr.name}` literal for a `{name}`")
        given = dict(expr.fields)
        declared = self.struct_fields[name]
        for field_name, _ in expr.fields:
            if not any(field_name == f for f, _ in declared):
                refuse(f"names field '{field_name}', which `{name}` doesn't have")
        values = []
        for field_name, field_type in declared:
            if field_name not in given:
                refuse(f"has no value for field '{field_name}'")
            values.append(self._const_init(given[field_name], field_type, site.field(field_name)))
        return ir.Constant(llvm_type, values)

    def _const_init_variant(self, expr: rast.Expr, enum_name: str, llvm_type: ir.Type,
                            refuse) -> ir.Constant:
        """A unit variant `E.V` (LARB R75): its tag, the payload bytes zero.
        A variant with a payload is refused, constructed or not."""
        variant, constructed = None, False
        if isinstance(expr, rast.MethodCall) and isinstance(expr.expr, rast.Ident) \
                and expr.expr.name == enum_name:
            variant, constructed = expr.method, True        # `E.V(x)`
        elif isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            variant, constructed = expr.func.name, True     # `V(x)`
        elif (isinstance(expr, rast.Field) and isinstance(expr.expr, rast.Ident)
                and expr.expr.name == enum_name):
            variant = expr.field                            # `E.V`
        elif isinstance(expr, rast.Ident):
            variant = expr.name                             # `V`
            # `E.V` of a payload variant reaches here as its constructor fn,
            # `E__V` (variant_fns.py): name the variant it builds.
            prefix = variant_fn_name(enum_name, "")
            if variant.startswith(prefix) and self._has_enum_variant(enum_name, variant[len(prefix):]):
                variant = variant[len(prefix):]
        if variant is None or not self._has_enum_variant(enum_name, variant):
            refuse(_GLOBAL_NON_CONSTANT)
        if constructed or self._get_enum_variant(enum_name, variant).fields:
            refuse(_CONST_PAYLOAD_VARIANT)
        tag = self._enum_tag_const(enum_name, variant)
        return ir.Constant(llvm_type, [tag] + [ir.Constant(t, None) for t in llvm_type.elements[1:]])

    def _names_enum(self, ty: rast.Type) -> bool:
        """Is `ty` (through any alias) a non-generic enum?"""
        ty = self._resolve_const_field_alias(ty)
        return isinstance(ty, rast.NamedType) and not ty.args and ty.name in self.enum_types

    def _is_const_data(self, name: str) -> bool:
        """Is `name` a const kept as read-only data (a StrView, array, struct
        or enum const), lowered or still pending?"""
        return (name in self.const_strviews or name in self.const_arrays
                or name in self._pending_const_data)

    def _const_data_value(self, name: str, ritz_type: rast.Type, llvm_type: ir.Type,
                          refuse) -> ir.Constant:
        """The value of read-only data const `name` in a slot of `ritz_type`,
        which must be the const's own type."""
        gvar = self._const_data_global(name)
        if (gvar.type.pointee != llvm_type
                or not self._same_array_leaf(self.const_ritz_types[name], ritz_type)):
            refuse(f"names const `{name}`, which is not a `{self._show_type(ritz_type)}`")
        return gvar.initializer

    def _same_array_leaf(self, a: rast.Type, b: rast.Type) -> bool:
        """Do two types of one LLVM shape agree on an array's element type,
        which LLVM's `i32` leaves open between `i32` and `u32`?"""
        def leaf(ty: rast.Type) -> str:
            ty = self._resolve_const_field_alias(ty)
            return leaf(ty.inner) if isinstance(ty, rast.ArrayType) else self._show_type(ty)

        return leaf(a) == leaf(b)

    def _const_data_global(self, name: str) -> ir.GlobalVariable:
        """The read-only global of data const `name`, lowering it now if no
        one has yet: a const may name one declared later."""
        if name in self.const_strviews:
            return self.const_strviews[name]
        if name in self.const_arrays:
            return self.const_arrays[name][0]
        item = self._pending_const_data[name]
        if name in self._lowering_const_data:
            raise EmitError(f"const '{name}': value is not a constant expression "
                            f"(circular definition)", item.value.span)
        self._lowering_const_data.add(name)
        if isinstance(item.value, (rast.ArrayLit, rast.ArrayFill)):
            self._emit_const_array(name, item.type, item.value)
            self._lowering_const_data.discard(name)
            del self._pending_const_data[name]
            return self.const_arrays[name][0]
        value = self._const_init(item.value, item.type, _ConstSite(f"const '{name}'"))
        self._lowering_const_data.discard(name)
        gvar = ir.GlobalVariable(self.module, value.type, name=name)
        gvar.global_constant = True
        gvar.linkage = "internal"
        gvar.initializer = value
        # LARB R60: read-only data like a const array (R48), so every write
        # and `@&` of it, or a place inside it, is refused as one's is.
        self.const_arrays[name] = (gvar, value.type)
        self.ritz_types[name] = item.type
        del self._pending_const_data[name]
        return gvar

    def _refuse_drop_const(self, item) -> None:
        """LARB R60: a const or global `var` of a type with `Drop` is an error
        (§4.3).  Nothing drops it: it lives until the process exits.  A global
        that needs one is a pointer (`var g: *T`), allocated in its init path
        (AGAST #4079)."""
        if not self.move_types.is_move_only(item.type):
            return
        kind = "const" if isinstance(item, rast.ConstDef) else "global"
        raise EmitError(f"{kind} '{item.name}' has type `{self._show_type(item.type)}`, "
                        f"which has Drop: a module-level value is never dropped", item.span)

    def _emit_const_array(self, name: str, ritz_type: rast.Type, value: rast.Expr) -> None:
        """Emit a module-level constant array as a global.

        const SBOX: [256]u8 = [0x63, 0x7c, ...]

        Creates an immutable global array that can be indexed.
        """
        is_strview_array = (
            isinstance(ritz_type, rast.ArrayType)
            and isinstance(ritz_type.inner, rast.NamedType)
            and ritz_type.inner.name == "StrView"
        )
        # Get the LLVM array type
        llvm_type = self._ritz_type_to_llvm(ritz_type)
        if is_strview_array:
            # StrView may not be fully resolved yet when constants are emitted.
            # Rebuild the array type explicitly as [N x StrView].
            if "StrView" in self.struct_types:
                strview_ty = self.struct_types["StrView"]
            else:
                strview_ty = ir.LiteralStructType([self.i8.as_pointer(), self.i64])
            count = ritz_type.size if isinstance(ritz_type.size, int) else 0
            llvm_type = ir.ArrayType(strview_ty, count)
            elem_type = strview_ty
        else:
            if not isinstance(llvm_type, ir.ArrayType):
                # The type as the source spells it, as ritz1
                # says it: LLVM's `i8` is a u8 or an i8.
                raise self._err(f"Const array '{name}' must have array type, "
                                f"got {self._show_type(ritz_type)}", value.span)
            elem_type = llvm_type.element

        # Extract element values
        is_ptr_array = isinstance(elem_type, ir.PointerType)
        # LARB R60 / R75: a float or enum element (`[1.0e1, 0.1]`,
        # `[Color.Red, ...]`) is a constant initialiser like any other.
        shared = (isinstance(ritz_type, rast.ArrayType)
                  and (isinstance(elem_type, (ir.FloatType, ir.DoubleType))
                       or isinstance(elem_type, ir.ArrayType)
                       or self._names_enum(ritz_type.inner)))
        site = _ConstSite(f"const '{name}'")
        if shared and isinstance(value, (rast.ArrayLit, rast.ArrayFill)):
            elements = list(self._const_init(value, ritz_type, site).constant)
        elif isinstance(value, rast.ArrayLit):
            elements = []
            for elem in value.elements:
                if isinstance(elem, rast.StringLit) and is_strview_array:
                    elements.append(self._make_const_strview_value(elem.value, f"{name}.arr", elem_type))
                elif is_ptr_array:
                    elements.append(self._const_ptr_table_elem(name, len(elements), elem, elem_type))
                elif (isinstance(elem, rast.StructLit)
                        and self.struct_types.get(self._struct_lit_name(elem), elem_type) == elem_type):
                    elements.append(self._make_const_struct_value(
                        elem, elem_type, f"{name}.arr", (name, len(elements), "")))
                elif isinstance(elem_type, ir.BaseStructType):
                    elements.append(self._const_init(
                        elem, ritz_type.inner, site.at(len(elements))))
                else:
                    elem_val = self._fold_const_array_elem(name, len(elements), elem, elem_type)
                    elements.append(ir.Constant(elem_type, elem_val))
        elif isinstance(value, rast.ArrayFill):
            if is_strview_array:
                elements = [self._const_init(value.value, ritz_type.inner, site.at(0))] * value.count
            elif is_ptr_array:
                elements = [self._const_ptr_table_elem(name, 0, value.value, elem_type)] * value.count
            elif isinstance(elem_type, ir.BaseStructType):
                # LANGUAGE_SPEC §3.3. Worded as ritz1's
                # const_struct_fill_error, at the fill's value.
                raise EmitError(
                    f"const '{name}': a struct table can't be a fill `[v; N]`: "
                    f"write its elements out",
                    getattr(value.value, "span", None),
                )
            else:
                fill_val = self._fold_const_array_elem(name, 0, value.value, elem_type)
                elements = [ir.Constant(elem_type, fill_val)] * value.count
        else:
            raise self._err(f"Const array '{name}' must be array literal or fill", value.span)

        # Create the constant array value
        const_array = ir.Constant(llvm_type, elements)

        # Create global variable
        gvar = ir.GlobalVariable(self.module, llvm_type, name=name)
        gvar.global_constant = True
        gvar.initializer = const_array
        gvar.linkage = "internal"

        # Store in lookup - array constants are stored in globals, not constants
        # because they need to be addressed for indexing
        self.const_arrays[name] = (gvar, llvm_type)
        self.ritz_types[name] = ritz_type

    def _const_value_from_expr(self, expr: rast.Expr, target_type: ir.Type, name_hint: str) -> ir.Constant:
        """Build a compile-time constant value for globals/const arrays.

        A field of a const array's struct element goes through
        `_const_struct_field` instead (AGAST #3650, #3670).
        """
        if isinstance(expr, rast.IntLit):
            return ir.Constant(target_type, expr.value)
        if isinstance(expr, rast.UnaryOp) and expr.op == '-' and isinstance(expr.operand, rast.IntLit):
            return ir.Constant(target_type, -expr.operand.value)
        if isinstance(expr, rast.BoolLit):
            return ir.Constant(target_type, 1 if expr.value else 0)
        if isinstance(expr, rast.StringLit) and self._is_strview_llvm_type(target_type):
            return self._make_const_strview_value(expr.value, name_hint, target_type)
        if isinstance(expr, rast.StringLit) and target_type == self.i8.as_pointer():
            return self._const_str_ptr(expr.value)
        if isinstance(expr, rast.StructLit):
            return self._make_const_struct_value(expr, target_type, name_hint)
        raise self._err(f"Unsupported const expression for target {target_type}: {expr}", expr.span)

    def _const_ptr_table_elem(self, const_name: str, index: int, elem: rast.Expr,
                              elem_type: ir.PointerType) -> ir.Constant:
        """Element `index` of a `const T: [N]*u8` table (AGAST #1866): a
        `"..."` or `c"..."` points at its NUL-terminated bytes, `null` is null.
        Anything else, the integer 0 included, is an error at the element,
        worded as ritz1's `const_ptr_table_error`."""
        if isinstance(elem, rast.NullLit):
            return ir.Constant(elem_type, None)
        if isinstance(elem, (rast.StringLit, rast.CStringLit)) and elem_type == self.i8.as_pointer():
            return self._const_str_ptr(elem.value)
        raise EmitError(
            f"const '{const_name}' element {index} is not a string literal or null",
            getattr(elem, "span", None),
        )

    def _const_str_ptr(self, value: str) -> ir.Constant:
        """A `*u8` constant for a string literal, NUL-terminated as they all are."""
        zero = ir.Constant(self.i64, 0)
        return self._get_string_constant(value).gep([zero, zero])

    def _fold_const_struct_field(self, expr: rast.Expr, target_type: ir.IntType,
                                 field_of: Tuple[str, int, str]) -> int:
        """Fold integer field `field_of` = (const, element, dotted path) of a const
        array's struct element (AGAST #3650). The value is wrapped to the
        field's width in the signed form, as `_fold_const_array_elem` does, so
        the IR holds an in-range literal rather than leaning on LLVM's parser
        to truncate one."""
        const_name, index, field_name = field_of
        try:
            value = self._const_evaluator().evaluate(expr)
        except ConstEvalError:
            raise EmitError(
                f"const '{const_name}' element {index} field '{field_name}' "
                f"is not a constant integer expression",
                getattr(expr, "span", None),
            ) from None
        return self._wrap_to_int_type(value, target_type)

    def _make_const_struct_value(self, expr: rast.StructLit, target_type: ir.Type, name_hint: str,
                                 element_of: Optional[Tuple[str, int, str]] = None) -> ir.Constant:
        """Create an LLVM constant for a struct literal used in const contexts.

        `element_of` is `(const, element, path)` when the literal is in an
        element of a const array, `path` being the dotted field path to it
        ("" for the element itself); its fields then lower or are refused as
        ritz1's are (`_const_struct_field`).
        """
        struct_name = self._struct_lit_name(expr)
        if struct_name not in self.struct_fields:
            raise self._err(f"Unknown struct in const literal: {expr.name}", expr.span)

        field_exprs = {fname: fexpr for fname, fexpr in expr.fields}
        field_types = self.struct_fields[struct_name]
        field_constants = []
        for field_name, field_ritz_type in field_types:
            if field_name not in field_exprs:
                raise self._err(f"Missing field '{field_name}' in const struct literal {expr.name}", expr.span)
            field_llvm_type = self._ritz_type_to_llvm(field_ritz_type)
            field_expr = field_exprs[field_name]
            hint = f"{name_hint}.{field_name}"
            if element_of is not None:
                const_name, index, path = element_of
                field_of = (const_name, index, f"{path}.{field_name}" if path else field_name)
                field_const = self._const_struct_field(
                    field_expr, field_ritz_type, field_llvm_type, hint, field_of)
            elif isinstance(field_expr, rast.StructLit):
                field_const = self._make_const_struct_value(field_expr, field_llvm_type, hint)
            else:
                field_const = self._const_value_from_expr(field_expr, field_llvm_type, hint)
            field_constants.append(field_const)

        return ir.Constant(target_type, field_constants)

    # The field types a const struct-array element lowers, as ritz1's
    # emit_const_field_value does.
    _CONST_INT_FIELD_TYPES = frozenset(
        ('i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64', 'bool'))

    def _const_struct_field(self, expr: rast.Expr, ritz_type: rast.Type, llvm_type: ir.Type,
                            name_hint: str, field_of: Tuple[str, int, str]) -> ir.Constant:
        """Lower field `field_of` = (const, element, dotted path) of a const
        array's struct element, or raise ritz1's located error (AGAST #3670):

          integer / bool  folded through the const evaluator (#3650)
          pointer         `null`, or `"..."` / `c"..."` into a `*u8` / `*i8`
          f64 / f32       a float or integer literal under any number of `-`
          struct          a nested struct literal, or `"..."` into a StrView
          enum            a unit variant, `E.V` or `V` (LARB R75, AGAST #3673)
          [N]T            an array literal of N elements, each a T field's value
                          (T itself an array for `[N][M]T`, AGAST #4175)
        """
        def refuse(why: str):
            const_name, index, path = field_of
            raise EmitError(f"const '{const_name}' element {index} field '{path}' {why}",
                            getattr(expr, "span", None))

        while isinstance(expr, rast.Grouped):
            expr = expr.expr
        ritz_type = self._resolve_const_field_alias(ritz_type)
        if isinstance(expr, rast.Ident) and self._is_const_data(expr.name):
            return self._const_data_value(expr.name, ritz_type, llvm_type, refuse)
        named = ritz_type.name if isinstance(ritz_type, rast.NamedType) and not ritz_type.args else None
        if named in self._CONST_INT_FIELD_TYPES:
            return ir.Constant(llvm_type, self._fold_const_struct_field(expr, llvm_type, field_of))
        if isinstance(ritz_type, (rast.PtrType, rast.RefType)):
            if isinstance(expr, rast.NullLit):
                return ir.Constant(llvm_type, None)
            inner = ritz_type.inner
            byte_ptr = isinstance(inner, rast.NamedType) and inner.name in ('u8', 'i8') and not inner.args
            if byte_ptr and isinstance(expr, (rast.StringLit, rast.CStringLit)):
                return self._const_str_ptr(expr.value)
            refuse("is not a constant pointer (null or a string literal)")
        if named in ('f64', 'f32'):
            value = self._const_float_literal(expr, named)
            if value is None:
                refuse("is not a float literal or an integer literal")
            return ir.Constant(llvm_type, value)
        if isinstance(expr, rast.StringLit) and self._is_strview_llvm_type(llvm_type):
            return self._make_const_strview_value(expr.value, name_hint, llvm_type)
        if named is not None and named in self.struct_fields:
            if not isinstance(expr, rast.StructLit):
                refuse("is not a struct literal")
            return self._make_const_struct_value(expr, llvm_type, name_hint, field_of)
        if named is not None and self._names_enum(ritz_type):
            def refuse_variant(why: str):
                # _const_init_variant's "non-constant" is, for a field, not
                # one of the enum's variants: ritz1's wording.
                if why == _GLOBAL_NON_CONSTANT:
                    why = f"is not a unit variant of `{named}`"
                refuse(why)
            return self._const_init_variant(expr, named, llvm_type, refuse_variant)
        if isinstance(ritz_type, rast.ArrayType) and isinstance(ritz_type.size, int):
            # Each element lowers as a field of the inner type: for `[N][M]T`
            # that's a `[M]T`, one dimension down.
            if not isinstance(expr, rast.ArrayLit) or len(expr.elements) != ritz_type.size:
                refuse(f"is not an array literal of {ritz_type.size} elements")
            const_name, index, path = field_of
            return ir.Constant(llvm_type, [
                self._const_struct_field(elem, ritz_type.inner, llvm_type.element,
                                         f"{name_hint}.{i}", (const_name, index, f"{path}[{i}]"))
                for i, elem in enumerate(expr.elements)])
        # Anything else ritz1 has no constant form for.
        refuse("has a type ritz1 can't lower in a const "
               "(integer, bool, float, pointer, enum, struct and array fields are)")

    def _resolve_const_field_alias(self, ty: rast.Type) -> rast.Type:
        """A field typed by a `type` alias lowers as its target."""
        if isinstance(ty, rast.NamedType) and not ty.args and ty.name in self.type_aliases:
            return resolve_alias_in(ty, self.type_aliases)
        return ty

    @staticmethod
    def _const_float_literal(expr: rast.Expr, kind: str) -> Optional[float]:
        """The value of a float field's literal (AGAST #3670): a float or an
        integer literal (LANGUAGE_SPEC 7.5) under any number of unary `-`, or
        None for anything else. An f32 value is returned as the double holding
        it, rounded as at run time: a float literal is decimal -> double ->
        float (llvmlite narrows the double), an integer goes straight to float
        as `sitofp` does, so it is rounded here to 24 bits, half to even."""
        neg = False
        while isinstance(expr, rast.UnaryOp) and expr.op == '-':
            neg = not neg
            expr = expr.operand
        if isinstance(expr, rast.FloatLit):
            value = float(expr.value)
        elif isinstance(expr, rast.IntLit) and not isinstance(expr.value, bool):
            n = -expr.value if neg else expr.value
            if kind == 'f32':
                n = _round_int_to_bits(n, 24)
            return float(n)
        else:
            return None
        return -value if neg else value

    def _is_strview_llvm_type(self, ty: ir.Type) -> bool:
        """Heuristic check for StrView-like LLVM struct: { *i8, i64 }."""
        if not isinstance(ty, ir.BaseStructType):
            return False
        elements = ty.elements
        if len(elements) != 2:
            return False
        ptr_ty, len_ty = elements
        return (
            isinstance(ptr_ty, ir.PointerType)
            and ptr_ty.pointee == self.i8
            and len_ty == self.i64
        )

    def _make_const_strview_value(self, value: str, name_hint: str, target_type: Optional[ir.Type] = None) -> ir.Constant:
        """Create a constant StrView value and backing static string global."""
        str_bytes = bytearray(value, 'utf-8') + b'\x00'
        str_type = ir.ArrayType(self.i8, len(str_bytes))
        str_const = ir.Constant(str_type, str_bytes)
        gname = f".str.{name_hint}.{self.string_counter}"
        self.string_counter += 1
        str_gvar = ir.GlobalVariable(self.module, str_type, name=gname)
        str_gvar.global_constant = True
        str_gvar.initializer = str_const
        str_gvar.linkage = "internal"

        str_ptr = str_gvar.bitcast(self.i8.as_pointer())
        if target_type is not None:
            strview_ty = target_type
        elif "StrView" in self.struct_types:
            strview_ty = self.struct_types["StrView"]
        else:
            strview_ty = ir.LiteralStructType([self.i8.as_pointer(), self.i64])
        length_const = ir.Constant(self.i64, len(str_bytes) - 1)
        return ir.Constant(strview_ty, [str_ptr, length_const])

    def _fold_const_array_elem(self, name: str, index: int, expr: rast.Expr,
                               elem_type: ir.Type) -> int:
        """Fold element `index` of const array `name` to an integer.

        AGAST #1568. Elements go through the general const evaluator, so
        `[A + 1, ~0, 'a' as i32]` folds exactly as ritz1's const_fold_int does
        (#1557). Named integer consts from anywhere in the module are visible:
        const arrays are emitted after every scalar const is collected. An
        element that does not fold is a located error, never a silent value.
        """
        try:
            value = self._const_evaluator().evaluate(expr)
        except ConstEvalError as e:
            raise EmitError(
                f"const '{name}': element {index} is not a constant integer "
                f"expression ({e})",
                getattr(expr, "span", None),
            ) from None
        if isinstance(elem_type, ir.IntType):
            # Wrap to the element width, as the runtime arithmetic would,
            # and keep the signed form llvmlite prints.
            value = self._wrap_to_int_type(value, elem_type)
        return value

    def _const_evaluator(self) -> ConstEvaluator:
        """The const evaluator over every folded integer const and the `u64`
        names, shared by every fold until `_define_const` changes them."""
        if self._const_eval is None:
            self._const_eval = ConstEvaluator(self._known_int_consts(),
                                              self._u64_const_names(),
                                              size_of=self._sizeof_operand_size)
        return self._const_eval

    def _define_const(self, name: str, folded: Optional[Tuple[int, ir.Type]] = None,
                      ritz_type: Optional[rast.Type] = None) -> None:
        """Record a scalar const's folded value or declared type; the only
        writer of `constants` and `const_ritz_types`, so the shared evaluator
        never answers from stale maps."""
        if folded is not None:
            self.constants[name] = folded
        if ritz_type is not None:
            self.const_ritz_types[name] = ritz_type
        self._const_eval = None

    def _known_int_consts(self) -> Dict[str, int]:
        """Every folded integer const, by name, for the const evaluator."""
        return {
            cname: cval for cname, (cval, cty) in self.constants.items()
            if isinstance(cval, int) and isinstance(cty, ir.IntType)
        }

    def _known_float_consts(self) -> Dict[str, float]:
        """Every float const known so far, by name, for evaluate_float."""
        return {
            cname: cval for cname, (cval, cty) in self.constants.items()
            if isinstance(cval, (int, float))
            and isinstance(cty, (ir.FloatType, ir.DoubleType))
        }

    def _u64_const_names(self) -> List[str]:
        """The consts declared `u64`, which a fold must not read as signed."""
        return [n for n, t in self.const_ritz_types.items()
                if isinstance(t, rast.NamedType) and t.name == 'u64']

    @staticmethod
    def _wrap_to_int_type(value: int, ty: ir.IntType) -> int:
        """Wrap `value` to `ty`'s width, in the signed form llvmlite prints."""
        bits = ty.width
        value &= (1 << bits) - 1
        if bits > 1 and value >= 1 << (bits - 1):
            value -= 1 << bits
        return value

    def _fold_scalar_consts(self, pending) -> None:
        """Fold every non-literal scalar const into `self.constants`.

        AGAST #2150. `pending` is the `(ConstDef, llvm_type)` list of scalar
        consts whose initializer is an expression (`2 + 3`, `!0xF0`, `K * 2`,
        `-1 as i64`), folded with the same ConstEvaluator as const array
        elements, so the result matches ritz1's const_fold_int (#1502).

        A const may name one declared later, or one that itself names a later
        one, so this folds to a fixpoint: each round folds whatever has all
        its operands known. What is left when a round makes no progress
        (unknown name, a cycle, a call, division by zero, a non-numeric type)
        is a located error for the first such const in source order.
        """
        u64_names = self._u64_const_names()
        while pending:
            evaluator = ConstEvaluator(self._known_int_consts(), u64_names,
                                       self._known_float_consts(),
                                       size_of=self._sizeof_operand_size)
            stuck = []
            for item, ty in pending:
                try:
                    value = evaluator.evaluate(item.value)
                except ConstEvalError:
                    # `96.0 / 72.0`, `PX_PER_IN / 2.54`: folded at f64.
                    if not isinstance(ty, (ir.FloatType, ir.DoubleType)):
                        stuck.append((item, ty))
                        continue
                    try:
                        value = evaluator.evaluate_float(item.value)
                    except ConstEvalError:
                        stuck.append((item, ty))
                        continue
                if isinstance(ty, ir.IntType):
                    value = self._wrap_to_int_type(value, ty)
                    evaluator.add_constant(item.name, value)
                elif not isinstance(ty, (ir.FloatType, ir.DoubleType)):
                    stuck.append((item, ty))
                    continue
                # A float const keeps the integer, as `const F: f64 = 2`
                # does; it is not an operand for other integer consts.
                if not isinstance(ty, ir.IntType):
                    evaluator.float_constants[item.name] = value
                self._define_const(item.name, (value, ty))
            if len(stuck) == len(pending):
                item, ty = stuck[0]
                if not isinstance(ty, (ir.IntType, ir.FloatType, ir.DoubleType)):
                    reason = "only numeric consts may have a computed value"
                else:
                    probe = ConstEvaluator(evaluator.constants, u64_names,
                                           float_constants=evaluator.float_constants,
                                           size_of=self._sizeof_operand_size)
                    try:
                        if isinstance(ty, ir.IntType):
                            probe.evaluate(item.value)
                        else:
                            probe.evaluate_float(item.value)
                        reason = "circular definition"
                    except ConstEvalError as e:
                        reason = str(e)
                raise EmitError(
                    f"const '{item.name}': value is not a constant expression "
                    f"({reason})",
                    getattr(item, "span", None) or getattr(item.value, "span", None),
                )
            pending = stuck

    def _emit_const_strview(self, name: str, value: str) -> None:
        """Emit a module-level constant StrView as a global.

        const MY_STR: StrView = "hello"

        Creates a StrView struct pointing to static string data.
        StrView is { ptr: *u8, len: u64 }
        """
        # First, emit the string data as a global constant
        str_bytes = bytearray(value, 'utf-8') + b'\x00'
        str_type = ir.ArrayType(self.i8, len(str_bytes))
        str_const = ir.Constant(str_type, str_bytes)

        # One name can be emitted more than once in a compile: the file
        # being compiled's own private const, and an imported file's legacy
        # private view of the same name.  Deckard's four
        # private `OBJECTS_DIR` consts hit this, and llvmlite rejected the
        # second identical global name (DuplicatedNameError).  Both names
        # are internal — a reader reaches a const through `const_strviews`
        # by its Ritz name — so suffix them per emit instead of colliding.
        str_gvar = ir.GlobalVariable(
            self.module, str_type, name=f".str.{name}.{self.string_counter}")
        self.string_counter += 1
        str_gvar.global_constant = True
        str_gvar.initializer = str_const
        str_gvar.linkage = "internal"

        # Get pointer to start of string
        zero = ir.Constant(self.i64, 0)
        # Can't use GEP at module level - use bitcast of the global address
        str_ptr = str_gvar.bitcast(self.i8.as_pointer())

        # Get the StrView struct type
        if "StrView" in self.struct_types:
            strview_type = self.struct_types["StrView"]
        else:
            # Create inline literal struct type if StrView not defined
            strview_type = ir.LiteralStructType([self.i8.as_pointer(), self.i64])

        # Create the StrView constant value
        # Note: For global initializers, we need to use constant expressions
        length_const = ir.Constant(self.i64, len(str_bytes) - 1)
        strview_const = ir.Constant(strview_type, [str_ptr, length_const])

        # Create global variable for the StrView
        gvar = ir.GlobalVariable(
            self.module, strview_type, name=f"{name}.{self.string_counter}")
        self.string_counter += 1
        gvar.global_constant = True
        gvar.initializer = strview_const
        gvar.linkage = "internal"

        self.const_strviews[name] = gvar

    @staticmethod
    def _names_strview(ty: rast.Type) -> bool:
        """Is `ty` written `StrView`?"""
        return isinstance(ty, rast.NamedType) and ty.name == "StrView" and not ty.args

    def _alias_const_strviews(self, aliases: List[rast.ConstDef]) -> None:
        """`const B: StrView = A`: B reads A's global.  A may be declared
        later or be such a const itself; a name that is no StrView const is
        refused as any other non-constant initialiser is."""
        pending = list(aliases)
        while pending:
            known = self.const_strviews
            ready = [item for item in pending if item.value.name in known]
            if not ready:
                item = pending[0]
                raise EmitError(f"const '{item.name}' {_GLOBAL_NON_CONSTANT}", item.value.span)
            for item in ready:
                known[item.name] = known[item.value.name]
                pending.remove(item)

    # Module counter for unique naming
    _module_counter = 0

    def _setup_debug_info(self) -> None:
        """Set up DWARF debug info metadata for the module."""
        if not self.emit_debug:
            return

        # Create DIFile - the source file reference
        self.di_file = self.module.add_debug_info('DIFile', {
            'filename': self.source_file,
            'directory': self.source_dir,
        })

        # Create DICompileUnit - describes the compilation
        self.di_compile_unit = self.module.add_debug_info('DICompileUnit', {
            'language': ir.DIToken('DW_LANG_C'),  # No Ritz language ID, use C
            'file': self.di_file,
            'producer': 'ritz0 1.0',
            'runtimeVersion': 0,
            'isOptimized': False,
            'emissionKind': ir.DIToken('FullDebug'),
        }, is_distinct=True)

        # Create the empty types array for subroutine type
        self.di_types_empty = self.module.add_debug_info('DIBasicType', {})

        # Create subroutine type (function signature)
        self.di_subroutine_type = self.module.add_debug_info('DISubroutineType', {
            'types': self.module.add_metadata([]),  # Empty for now
        })

        # Add to llvm.dbg.cu named metadata
        self.module.add_named_metadata('llvm.dbg.cu')
        self.module.get_named_metadata('llvm.dbg.cu').add(self.di_compile_unit)

        # Add module flags for DWARF version
        self.module.add_named_metadata('llvm.module.flags')
        # DWARF version 4
        dwarf_version = self.module.add_metadata([
            ir.Constant(self.i32, 2),  # Behavior: Warning
            ir.MetaDataString(self.module, 'Dwarf Version'),
            ir.Constant(self.i32, 4),
        ])
        self.module.get_named_metadata('llvm.module.flags').add(dwarf_version)

        # Debug Info Version 3
        debug_info_version = self.module.add_metadata([
            ir.Constant(self.i32, 2),  # Behavior: Warning
            ir.MetaDataString(self.module, 'Debug Info Version'),
            ir.Constant(self.i32, 3),
        ])
        self.module.get_named_metadata('llvm.module.flags').add(debug_info_version)

        # Create DIExpression (empty - most common case)
        self.di_expression = self.module.add_debug_info('DIExpression', {})

        # Declare llvm.dbg.declare intrinsic for variable debug info
        metadata_type = ir.MetaDataType()
        dbg_declare_type = ir.FunctionType(ir.VoidType(), [metadata_type, metadata_type, metadata_type])
        self.dbg_declare_fn = ir.Function(self.module, dbg_declare_type, name='llvm.dbg.declare')

        # Pre-create DIBasicType for common primitive types
        self._setup_di_basic_types()

    def _setup_di_basic_types(self) -> None:
        """Create DIBasicType entries for common Ritz types."""
        if not self.emit_debug:
            return

        # Integer types - signed
        for name, size in [('i8', 8), ('i16', 16), ('i32', 32), ('i64', 64)]:
            self.di_types[name] = self.module.add_debug_info('DIBasicType', {
                'name': name,
                'size': size,
                'encoding': ir.DIToken('DW_ATE_signed'),
            })

        # Integer types - unsigned
        for name, size in [('u8', 8), ('u16', 16), ('u32', 32), ('u64', 64)]:
            self.di_types[name] = self.module.add_debug_info('DIBasicType', {
                'name': name,
                'size': size,
                'encoding': ir.DIToken('DW_ATE_unsigned'),
            })

        # Boolean
        self.di_types['bool'] = self.module.add_debug_info('DIBasicType', {
            'name': 'bool',
            'size': 8,  # Ritz bools are 1 byte
            'encoding': ir.DIToken('DW_ATE_boolean'),
        })

    def _get_di_type(self, ritz_type: rast.Type) -> Optional[ir.DIValue]:
        """Get or create DIType for a Ritz type.

        Returns None if debug info is disabled or type cannot be represented.
        """
        if not self.emit_debug or not self.di_file:
            return None

        if isinstance(ritz_type, rast.NamedType):
            type_name = ritz_type.name
            if type_name in self.di_types:
                return self.di_types[type_name]

            # Check if it's a struct type
            layout = self.struct_registry.get_layout(type_name)
            if layout:
                # Create DICompositeType for struct
                # For now, use a simple placeholder - full struct debug info is more complex
                di_type = self.module.add_debug_info('DICompositeType', {
                    'tag': ir.DIToken('DW_TAG_structure_type'),
                    'name': type_name,
                    'file': self.di_file,
                    'size': layout.size * 8,  # Size in bits
                    'align': layout.alignment * 8,  # Align in bits
                })
                self.di_types[type_name] = di_type
                return di_type

            # Unknown named type - return None
            return None

        elif isinstance(ritz_type, rast.PtrType):
            # Pointer type - create DIDerivedType
            inner_di = self._get_di_type(ritz_type.inner)
            ptr_key = f'*{self._type_to_str(ritz_type.inner)}'
            if ptr_key in self.di_types:
                return self.di_types[ptr_key]

            di_type = self.module.add_debug_info('DIDerivedType', {
                'tag': ir.DIToken('DW_TAG_pointer_type'),
                'size': 64,  # 8 bytes on x86_64
                'baseType': inner_di if inner_di else self.di_types.get('u8'),
            })
            self.di_types[ptr_key] = di_type
            return di_type

        elif isinstance(ritz_type, rast.RefType):
            # Reference type - similar to pointer for debug info
            inner_di = self._get_di_type(ritz_type.inner)
            ref_key = f'&{self._type_to_str(ritz_type.inner)}'
            if ref_key in self.di_types:
                return self.di_types[ref_key]

            di_type = self.module.add_debug_info('DIDerivedType', {
                'tag': ir.DIToken('DW_TAG_reference_type'),
                'size': 64,  # 8 bytes on x86_64
                'baseType': inner_di if inner_di else self.di_types.get('u8'),
            })
            self.di_types[ref_key] = di_type
            return di_type

        elif isinstance(ritz_type, rast.ArrayType):
            # Array type
            inner_di = self._get_di_type(ritz_type.inner)
            if not inner_di:
                return None

            array_size = ritz_type.size

            arr_key = f'[{array_size}]{self._type_to_str(ritz_type.inner)}'
            if arr_key in self.di_types:
                return self.di_types[arr_key]

            elem_size, _ = self._ritz_type_size_and_align(ritz_type.inner)
            total_size = elem_size * array_size

            # Create subrange for array dimension
            subrange = self.module.add_debug_info('DISubrange', {
                'count': array_size,
            })

            di_type = self.module.add_debug_info('DICompositeType', {
                'tag': ir.DIToken('DW_TAG_array_type'),
                'size': total_size * 8,  # Size in bits
                'baseType': inner_di,
                'elements': self.module.add_metadata([subrange]),
            })
            self.di_types[arr_key] = di_type
            return di_type

        return None

    def _type_to_str(self, ritz_type: rast.Type) -> str:
        """Get string representation of a Ritz type for debug info keys."""
        if isinstance(ritz_type, rast.NamedType):
            return ritz_type.name
        elif isinstance(ritz_type, rast.PtrType):
            return f'*{self._type_to_str(ritz_type.inner)}'
        elif isinstance(ritz_type, rast.RefType):
            return f'&{self._type_to_str(ritz_type.inner)}'
        elif isinstance(ritz_type, rast.ArrayType):
            return f'[{ritz_type.size}]{self._type_to_str(ritz_type.inner)}'
        return 'unknown'

    def _emit_dbg_declare(self, alloca: ir.AllocaInstr, name: str, ritz_type: rast.Type, line: int) -> None:
        """Emit llvm.dbg.declare for a local variable.

        This associates the alloca with debug info so GDB can display variable values.
        """
        if not self.emit_debug or not self.current_di_scope or not self.dbg_declare_fn:
            return

        di_type = self._get_di_type(ritz_type)
        if not di_type:
            return

        # Create DILocalVariable for this variable
        di_var = self.module.add_debug_info('DILocalVariable', {
            'name': name,
            'scope': self.current_di_scope,
            'file': self.di_file,
            'line': line,
            'type': di_type,
        })

        # Create location for the declare call
        di_loc = self.module.add_debug_info('DILocation', {
            'line': line,
            'column': 1,
            'scope': self.current_di_scope,
        })

        # Save current debug metadata
        old_metadata = self.builder.debug_metadata

        # Set location for the declare call
        self.builder.debug_metadata = di_loc

        # Call llvm.dbg.declare(metadata ptr %alloca, metadata !DILocalVariable, metadata !DIExpression)
        self.builder.call(self.dbg_declare_fn, [alloca, di_var, self.di_expression])

        # Restore previous debug metadata
        self.builder.debug_metadata = old_metadata

    def emit_module(self, module: rast.Module, source_file: Optional[str] = None) -> str:
        """Emit a complete module.

        Args:
            module: The AST module to emit
            source_file: If provided, only emit function bodies for items where
                        item.source_file == source_file. Other functions are
                        declared but not defined, enabling separate compilation.
                        If None, emit all function bodies (legacy behavior).
        """
        self._current_source_file = source_file
        LLVMEmitter._module_counter += 1
        self._module_values = binder_names.module_values(module)

        # Drops need the move checker's marks (Ident.moves_binding: clear the
        # binding's drop flag there) whether or not the caller checked
        # ownership; `--no-check-ownership` skips only errors.
        if not getattr(module, 'moves_annotated', False):
            MoveChecker().check(module)
        self.move_types = MoveTypes(module)
        # Each expression's type, from the typing pass emit() ran on this
        # module (typed.py); the kinds in typed.EMITTER_READS are read here,
        # as is whether a store goes through a reference (LARB R58).
        self.typed = typed_of(module)

        # Transform async functions into state machines (before any emission)
        module = self._transform_async_functions(module)

        # Create a fresh context for each module to avoid struct type conflicts
        ctx = ir.Context()
        self.module = ir.Module(name=f"ritz_module_{LLVMEmitter._module_counter}", context=ctx)
        self.module.triple = self.target

        # For freestanding targets (kernel mode), set module flags:
        # - No stack protector unless --stack-protector (_add_stack_protector)
        # - No red zone (interrupt handlers need predictable stack)
        if self.is_freestanding:
            # Add module-level metadata for freestanding flags
            # These affect code generation when compiled with llc
            # Note: Function-level attributes are more reliable for these
            pass  # Module flags handled via function attributes below

        # Set up debug info
        self._setup_debug_info()

        # First pass: declare all struct and enum types (opaque - names only)
        # This enables forward references and self-references in struct fields
        for item in module.items:
            if isinstance(item, rast.StructDef):
                self._declare_struct(item)
            elif isinstance(item, rast.EnumDef):
                self._declare_enum(item)

        # Alias targets are needed by the struct bodies below: a field typed
        # `*Pair<Id>` (a specialization substituting T = Pair<Id>) must lower
        # to Pair$u32, so the generic-name suffix must already see `Id`.
        for item in module.items:
            if isinstance(item, rast.TypeAlias):
                self.type_aliases[item.name] = item.target

        # Second pass: define struct bodies, then enum bodies.
        #
        # Order matters: an enum's payload buffer is sized from its variant
        # field types, so every struct that can appear as a payload must have
        # a registered layout first. Interleaving them in source order sized
        # e.g. `Option<Span<u8>>` from a still-opaque `Span$u8` (8 bytes
        # instead of 16), silently truncating the payload's length field.
        for item in module.items:
            if isinstance(item, rast.StructDef):
                self._define_struct(item)
        for item in module.items:
            if isinstance(item, rast.EnumDef):
                self._define_enum(item)
        for item in module.items:
            if isinstance(item, rast.StructDef) and item.overlaid:
                self._check_overlaid(item)

        # Process type aliases (must come after struct types)
        for item in module.items:
            if isinstance(item, rast.TypeAlias):
                self._process_type_alias(item)

        if os.environ.get(FUTURE_SIZES_ENV):
            self._report_future_sizes(module, source_file)

        for item in module.items:
            if isinstance(item, rast.FnDef):
                self._fn_defs_by_name.setdefault(item.name, item)

        # Third pass: collect constants, module-level vars, and extern declarations
        const_exprs = []
        strview_aliases = []
        global_vars = []
        for item in module.items:
            if isinstance(item, rast.VarDef) and item.is_let:
                # LARB R60 (§4.3): module-level values are `const` and `var`.
                raise EmitError(f"there is no module-level `let`: declare `const "
                                f"{item.name}` for a value, or `var {item.name}` for a "
                                f"global that changes", item.span)
            if isinstance(item, rast.ConstDef):
                self._refuse_drop_const(item)
            if isinstance(item, rast.ConstDef):
                ty = self._ritz_type_to_llvm(item.type)
                self._define_const(item.name, ritz_type=item.type)
                self._literal_into_slot(item.type, item.value)
                is_float = isinstance(ty, (ir.FloatType, ir.DoubleType))
                if isinstance(item.value, rast.IntLit):
                    if ty == self.i1:
                        raise EmitError(bool_rules.value_into_bool(bool_rules.INTEGER),
                                        item.value.span)
                    self._define_const(item.name, (item.value.value, ty))
                elif is_float and isinstance(item.value, rast.FloatLit):
                    self._define_const(item.name, (item.value.value, ty))
                elif (is_float and isinstance(item.value, rast.UnaryOp) and item.value.op == '-'
                        and isinstance(item.value.operand, rast.FloatLit)):
                    self._define_const(item.name, (-item.value.operand.value, ty))
                elif isinstance(item.value, (rast.ArrayLit, rast.ArrayFill)):
                    self._pending_const_data[item.name] = item
                elif isinstance(item.value, rast.CStringLit) and ty == self.i8.as_pointer():
                    gvar = ir.GlobalVariable(self.module, ty, name=item.name)
                    gvar.global_constant = True
                    gvar.linkage = "internal"
                    gvar.initializer = self._const_str_ptr(item.value.value)
                    self.globals[item.name] = (gvar, ty)
                    self.ritz_types[item.name] = item.type
                elif isinstance(item.value, rast.StringLit) and not is_float:
                    # String constant - emit as global StrView
                    self._emit_const_strview(item.name, item.value.value)
                elif isinstance(item.value, rast.Ident) and self._names_strview(item.type):
                    # `const B: StrView = A` (§4.3): A may come later.
                    strview_aliases.append(item)
                elif isinstance(ty, ir.BaseStructType):
                    # LARB R60 / R75: `const C: P = P { ... }`, `const E: Color =
                    # Color.Blue`: read-only data, lowered once every scalar
                    # const is folded (_const_data_global).
                    self._pending_const_data[item.name] = item
                else:
                    # `-1`, `2 + 3`, `K * 2`, `-1 as i64`, ...: folded once
                    # every literal const is known.
                    const_exprs.append((item, ty))
            elif isinstance(item, rast.VarDef):
                self._refuse_drop_const(item)
                global_vars.append(item)
                if item.type is not None:
                    # Before any initializer is folded: a `sizeof` in one may
                    # measure a global declared after it.
                    self.ritz_types[item.name] = item.type
                    self._declared_globals.add(item.name)
            elif isinstance(item, rast.ExternFn):
                self._declare_extern(item)
        self._fold_scalar_consts(const_exprs)
        self._alias_const_strviews(strview_aliases)
        # After every scalar const is folded, so `var g: i32 = MAX` reads
        # MAX's value even when MAX is declared later or derived,
        # and before the globals, which may name any const (LARB R60).
        for name in list(self._pending_const_data):
            if name in self._pending_const_data:
                self._const_data_global(name)
        for item in global_vars:
            self._emit_global_var(item)

        # Fourth pass: process traits and impl blocks
        # Traits just store method signatures for validation
        # Impl blocks create mangled function names for method dispatch
        for item in module.items:
            if isinstance(item, rast.TraitDef):
                self._process_trait(item)
            elif isinstance(item, rast.ImplBlock):
                self._process_impl(item)

        # Fifth pass: declare all functions (signatures only)
        # This enables forward references - functions can call each other
        # regardless of source order
        for item in module.items:
            if isinstance(item, rast.FnDef):
                self._declare_function(item)
                if item.name == 'main':
                    self.main_fn_def = item

        # Coverage-guided fuzzing: the counter slots must exist
        # before a body increments them.
        if getattr(self, 'edge_counters', False):
            self._declare_edge_counters()

        # Sixth pass: emit all function bodies
        # If source_file is specified, only emit bodies for functions from that file
        for item in module.items:
            if isinstance(item, rast.FnDef):
                if self._should_emit_body(item):
                    self._emit_function_body(item)
                elif self._inline_import(item):
                    self._emit_inline_import(item)

        # Seventh pass: emit all impl block method bodies
        self._emit_impl_methods()

        # Test mode (LANGUAGE_SPEC §17.1): the `[[test]]` table that the
        # ritzunit runner, linked in as `main`, iterates.
        if getattr(self, 'test_mode', False):
            self._emit_test_table(module)

        # Fuzz mode: the `[[fuzz]]` table that the ritzunit
        # fuzz driver, linked in as `main`, iterates.
        if getattr(self, 'fuzz_mode', False):
            self._emit_fuzz_table(module)

        # Bench mode: the `[[bench]]` table that the ritzunit
        # bench driver, linked in as `main`, iterates.
        if getattr(self, 'bench_mode', False):
            self._emit_bench_table(module)

        # Emit _start entry point if we have main and runtime is enabled.
        # In test, fuzz or bench mode `main` belongs to the harness object,
        # so _start is emitted without a local definition.
        if (self.main_fn_def or getattr(self, 'test_mode', False)
                or getattr(self, 'fuzz_mode', False)
                or getattr(self, 'bench_mode', False)) \
                and not getattr(self, 'no_runtime', False):
            self._emit_start_function()

        # The free fns the instances emitted above called, each defined here
        # from its own module's source, so this object links without those
        # modules' objects.
        self._emit_instance_callees()

        # After every fn body: a module's own definition of a hook stands.
        self._define_stdout_hooks()

        # Emit memset if we used the llvm.memset intrinsic (needed for -nostdlib
        # linking).  --no-runtime too: build.py compiles every
        # module that way, and a module with no ritzlib memset in its link
        # failed with `undefined reference to memset`.  The helper is weak, so
        # ritzlib.str's memset or another module's copy coexists with it.
        if hasattr(self, '_memset_fn'):
            self._emit_memset_function()

        # no dead large-aggregate load reaches clang.
        self._drop_dead_large_loads()

        # a struct a fn-type parameter takes by value is defined
        # before the struct holding that fn type, or clang refuses it.
        type_order.order_identified_types(self.module.context)

        if self.stack_protector:
            self._add_stack_protector()
        if self.no_red_zone or self.is_freestanding:
            self._add_no_red_zone()

        # Generate IR string
        ir_str = str(self.module)

        # Post-process IR to add alignstack(16) and "no-builtins" to ALL
        # functions. See _add_alignstack_to_all_functions.
        ir_str = self._add_alignstack_to_all_functions(ir_str)

        # every ODR definition in its own comdat, for COFF.
        ir_str = _add_odr_comdats(ir_str, coff='-windows-' in self.target)

        # functions calling ISA-extension intrinsics declare
        # the CPU features those intrinsics need.
        ir_str = _add_intrinsic_target_features(ir_str)

        # Add header comment
        lines = ir_str.split('\n')
        lines.insert(0, '; Ritz compiled module')
        return '\n'.join(lines)

    def _add_stack_protector(self) -> None:
        """Give every function this module defines LLVM's `sspstrong`
        (--stack-protector, AGAST #2590).

        sspstrong instruments a function with a stack array or an
        address-taken local: the prologue copies a guard value below the
        return address and the epilogue calls `__stack_chk_fail` if it
        changed.  On a `*-none-*` target the guard is the global
        `__stack_chk_guard`, so the program (harland) defines both.

        It has to be in the IR: build.py runs `clang -c` on emitted .ll, and
        clang's -fstack-protector-strong is a frontend flag that never sees
        it (as "no-builtins", see _add_alignstack_to_all_functions).

        A [[naked]] fn is skipped: it has no prologue to store the canary in.
        Declarations are skipped too: the attribute belongs to the body.
        """
        for fn in self.module.functions:
            if fn.is_declaration or 'naked' in fn.attributes:
                continue
            fn.attributes.add('sspstrong')

    def _add_no_red_zone(self) -> None:
        """Give every function this module defines LLVM's `noredzone`
        (--no-red-zone or a freestanding --target, AGAST #4308).

        Without it a leaf function keeps locals in the 128 bytes below %rsp.
        In ring 0 an interrupt taken on the current stack (IST 0) pushes its
        frame there and clobbers them.  It has to be in the IR: clang's
        -mno-red-zone is a frontend flag that has no effect on .ll input, and
        build.py never passes ritz0 the [[bin]]'s triple.

        Every defined function, synthesized ones (_start, the test main,
        async lowerings) included, not just the ones _declare_function
        marks for a freestanding triple.
        """
        for fn in self.module.functions:
            if not fn.is_declaration:
                fn.attributes.add('noredzone')

    def _drop_dead_large_loads(self) -> None:
        """Delete every unused `load %T` of a type at the sret threshold.

        #1732's copy, a byval arg (#1739) and an sret result (#1736) each
        leave the load they replaced behind, dead, for -O2 to delete.  For a
        struct that was cheap; a dead `load [65536 x i8]` still cost clang
        -O2 12 s (0.6 s without it), so they are removed here instead.
        """
        for fn in self.module.functions:
            used = set()
            for block in fn.blocks:
                for inst in block.instructions:
                    for op in inst.operands:
                        used.add(id(op))
                    for val, _ in getattr(inst, 'incomings', ()):
                        used.add(id(val))
            for block in fn.blocks:
                block.instructions[:] = [
                    inst for inst in block.instructions
                    if not (isinstance(inst, ir.LoadInstr) and id(inst) not in used
                            and self._sret_struct_type(inst.type) is not None)]

    def _add_alignstack_to_all_functions(self, ir_str: str) -> str:
        """Add alignstack(16) and "no-builtins" to ALL function definitions.

        alignstack(16): clang's -O2 optimizer can introduce SIMD instructions
        (movaps, etc.) in ANY function, not just those that explicitly use
        SIMD types. These require 16-byte aligned stack addresses. The x86-64
        ABI guarantees 16-byte stack alignment at function entry, and
        alignstack(16) makes LLVM maintain it in prologue/epilogue code. This
        fixes SIGSEGV crashes when SIMD accesses a misaligned stack.

        "no-builtins" (AGAST #1313): Ritz links -nostdlib, so no libc symbol
        can be bound at link time. LLVM's loop-idiom recognizer does not know
        that: at -O2 it rewrites an ordinary byte loop into a call to
        strlen/memcpy/memset/bcmp, so code that never named a libc function
        still references one. zeus's hand-written `while *(s + len) != 0` scan
        became `call @strlen` under clang 21 and failed to link; the same pass
        can rewrite ritzlib's own memcpy loop into a call to memcpy, i.e.
        infinite self-recursion.

        The attribute must live in the IR, not on clang's command line.
        build.py's FREESTANDING_FLAGS (-ffreestanding -fno-builtin) are
        FRONTEND flags, and the compile step is `clang -c foo.ll` on IR we
        already emitted -- the frontend never runs, so it never attaches the
        attributes the IR-level passes consult. Verified: those flags change
        nothing on .ll input (test_build.py pins this). Emitting the
        attribute here makes the IR self-describing, so it holds for every
        consumer regardless of how it is invoked.

        Not on [[naked]] fns, deliberately (AGAST #1326, decision (b)): the
        pattern needs `)` then `{`/`!dbg`, and llvmlite prints `naked
        noinline` in between.  A naked body is asm only by construction
        (_emit_function_body_inner drops every other statement; ritz1's
        emit_naked_fn_body likewise), so loop-idiom has no loop to rewrite,
        and with no prologue alignstack(16) has nothing to align.  ritz1 and
        runtime/*.ll emit their naked fns and `_start` bare for the same
        reason.  ritz0's own `_start` does get both, only because it is a
        plain fn here and made naked later (emit()); either way is harmless.
        If a naked fn ever lowers a non-asm statement, revisit this.
        """
        import re

        # Match function definitions at start of line: define ... @"name"(...) !dbg
        # The pattern must:
        # 1. Start at line beginning with 'define'
        # 2. Have @"funcname"(...) format
        # 3. Not already have alignstack (add_attrs skips adding a second)
        # Pattern: start of line, define, type, @"name"(...), attrs, !dbg or {
        # The parameter list may itself contain parens: `sret(%T)`.
        # Group 2 is the bare attributes llvmlite prints there (sspstrong,
        # noredzone, noinline, ...). The pattern needs no
        # `)` directly before `{`/`!dbg`: else any such attribute made the
        # define silently miss both of ours (with --stack-protector,
        # every function in harland).
        pattern = (r'^(define [^\n]+@"[^"]+"' + _IR_PARAMS
                   + r')((?: [a-z][a-z0-9_]*(?:\(\d+\))?)*)(\s*)(!dbg|\{)')

        def add_attrs(m: 're.Match') -> str:
            attrs = m.group(2).split()
            if 'naked' in attrs:
                return m.group(0)
            extra = '' if any(a.startswith('alignstack') for a in attrs) \
                else ' alignstack(16)'
            return f'{m.group(1)}{m.group(2)}{extra} "no-builtins"{m.group(3)}{m.group(4)}'

        ir_str = re.sub(pattern, add_attrs, ir_str, flags=re.MULTILINE)

        # "no-builtins" on declarations too. The attribute on
        # definitions only covers what a function's body may become; LLVM's
        # InferFunctionAttrs pass recognises a *declaration* by name, through
        # TLI built from the declaration's own attributes. An imported
        # ritzlib `realloc` got libc's allocptr/allockind/noalias, and -O2
        # then elided `realloc(malloc(64), 0)` and folded `== null` to false.
        # Intrinsics (llvm.*) are not library functions and are left alone.
        decl_pattern = (r'^(declare [^\n]+@"(?!llvm\.)[^"]+"' + _IR_PARAMS
                        + r')(?! "no-builtins")')
        ir_str = re.sub(decl_pattern, r'\1 "no-builtins"', ir_str, flags=re.MULTILINE)

        return ir_str

    def _add_simd_alignstack(self, ir_str: str) -> str:
        """Add alignstack(16) attribute to functions that use SIMD.

        NOTE: This is now superseded by _add_alignstack_to_all_functions,
        but kept for reference and potential future selective use.

        SIMD operations (SSE2/AVX) often require 16-byte aligned memory.
        When LLVM's register allocator spills SIMD registers to the stack,
        it uses aligned store instructions (movaps) that require the stack
        to be 16-byte aligned.

        The x86-64 ABI guarantees 16-byte stack alignment at function entry,
        but the red zone (below RSP) may not maintain this alignment.
        Adding alignstack(16) forces the function to realign the stack.

        This fixes SIGSEGV crashes when SIMD values are spilled to stack.
        """
        import re

        for fn_name in self.simd_functions:
            # Match 'define <rettype> @"<fn_name>"(<params>) <attrs> !dbg'
            # We need to insert alignstack(16) before !dbg
            # Pattern: define ... @"fn_name"(...) !dbg
            # Note: fn_name might contain special chars, so we escape it
            escaped_name = re.escape(fn_name)
            pattern = rf'(define [^@]+@"{escaped_name}"\([^)]*\))(\s*)(!dbg)'
            replacement = rf'\1 alignstack(16)\2\3'
            ir_str = re.sub(pattern, replacement, ir_str)

        return ir_str

    def _report_future_sizes(self, module: rast.Module, source_file: Optional[str]) -> None:
        """With `RITZ_FUTURE_SIZES` set: on stderr, one line for the future
        of each async fn this object lays out as its own (the file's async
        fns, and each instance of a generic one it uses), largest first:

            future-size: <bytes> <fn> (<field> <bytes>, ..)

        with its three largest fields.  A future holds by value every local
        kept across an await, and the futures it awaits in one place as large
        as the largest (`__future_K`, each listed at its own size), so a
        caller's size includes its largest callee's."""
        lines = []
        for item in module.items:
            symbol, instance = getattr(item, 'future_of', (None, False))
            if symbol is None:
                continue
            if not instance and source_file is not None and getattr(
                    item, 'source_file', None) not in (None, source_file):
                continue
            llvm = self.struct_types.get(item.name)
            if llvm is None or not _is_laid_out(llvm):
                continue
            held = [(name, ty) for name, ty in item.fields if name != AWAITED_FIELD]
            held += self.struct_fields.get(awaited_type_name(symbol), [])
            fields = sorted(((_abi_size_align(self._ritz_type_to_llvm(ty))[0], name)
                             for name, ty in held), reverse=True)
            biggest = ", ".join(f"{name} {size}" for size, name in fields[:3])
            lines.append((_abi_size_align(llvm)[0], symbol, biggest))
        for size, symbol, biggest in sorted(lines, reverse=True):
            print(f"future-size: {size} {symbol} ({biggest})", file=sys.stderr)

    def _retype_rewritten(self, fn: rast.FnDef, old: rast.Expr, new: rast.Expr) -> None:
        """`new` is `old` as an async fn's poll reads it (a local now a field
        of the future): the typing pass typed `old`, in `fn`'s body, and
        `new` is of that type.  Untyped, a call returning a reference passed
        to an `@T` parameter was spilled and lent as a temporary."""
        ty = self.typed.type_of(old, within=fn)
        if ty is None:
            ty = self.typed.type_of(old)
        if ty is not None:
            self.typed.record(new, ty)

    def _transform_async_functions(self, module: rast.Module) -> rast.Module:
        """Transform async functions into state machine equivalents.

        For each async fn, generates:
        - A Future struct to hold state and locals
        - A constructor function (replaces the original fn)
        - A poll function to advance the state machine

        An async method (LANGUAGE_SPEC §16.4) is an async fn whose first
        parameter is its receiver: its constructor replaces it in its impl,
        under the method's own name, so `recv.m(..)` dispatches as any method
        call and builds the future; the future and the poll are named after
        the method's flattened fn name (`_method_symbol`).

        Also populates self.async_functions registry for await transformation.
        """
        new_items = []

        # A method's symbol carries its type's declaration key, which the
        # declaration passes record after this one.
        for item in module.items:
            if isinstance(item, (rast.StructDef, rast.EnumDef, rast.TypeAlias)):
                self.type_decl_keys[item.name] = item.decl_key

        # Declared fns, for the type of an untyped `let y = f(x)`.
        # Methods and enums too: a poll source's `Option<T>`.
        fn_sigs = DeclSigs.of_module(module)
        fn_sigs.move_only = self.move_types.is_move_only
        fn_sigs.part_type = self._part_of_type
        fn_sigs.retype = self._retype_rewritten

        # First pass: every async fn and async method, by symbol, before any
        # is lowered: an await may name one declared further down.
        found: List[Tuple[rast.Item, rast.FnDef, str]] = []
        for item in module.items:
            if isinstance(item, rast.FnDef) and getattr(item, 'is_async', False):
                self.async_functions.add(item.name)
                found.append((item, item, item.name))
            elif isinstance(item, rast.ImplBlock) and not item.type_params:
                for method in item.methods:
                    if not method.is_async or method.type_params:
                        continue
                    symbol = self._impl_method_symbol(item, method)
                    self.async_functions.add(symbol)
                    self.async_methods.add(symbol)
                    fn_sigs.by_symbol[symbol] = method
                    for owner in impl_owners(item):
                        fn_sigs.async_methods[(owner, method.name)] = symbol
                    found.append((item, method, symbol))

        # Second pass: analyse each, then refuse a future that would hold
        # itself before any layout is asked for.
        analyses: Dict[int, object] = {}
        for _, fn, _ in found:
            # As written: its poll returns a bool, and the body's value its
            # future's result.
            self._reject_missing_tail_value(fn)
            try:
                analyses[id(fn)] = analyze_for_lowering(fn, self.async_functions, fn_sigs)
            except (UntypedAsyncLocal, AsyncLoweringError) as e:
                # A source error, located at the `let` or
                # the await it can't place.
                raise EmitError(str(e), e.span) from None
            except Exception as e:
                raise self._unlowered(fn, e) from e
        # Every future drops what it holds (its `impl Drop`, drop_impl), so
        # each is move-only, a future another holds too.
        self.move_types.add_drop_types(future_type_name(symbol) for _, _, symbol in found)
        cycle = self_await([(symbol, fn.name.split('$', 1)[0], analyses[id(fn)].contains)
                            for _, fn, symbol in found if id(fn) in analyses])
        if cycle is not None:
            raise EmitError(cycle[0], cycle[1])

        def lowered(owner: rast.Item, fn: rast.FnDef, symbol: str) -> AsyncStateMachine:
            """`fn`'s state machine, its items placed as `fn` is: in its
            file, with its visibility, and a generic's instance in each
            object that uses it."""
            try:
                sm = generate_from(analyses[id(fn)], self.async_functions, fn_sigs, symbol)
            except (UntypedAsyncLocal, AsyncLoweringError) as e:
                raise EmitError(str(e), e.span) from None
            except Exception as e:
                raise self._unlowered(fn, e) from e
            # the generated items belong to the async
            # fn's own file.  Without its `source_file` an imported
            # async fn's constructor and poll fn read as this file's
            # and were defined in every importer (duplicate symbols
            # at link); with it they are declared, as any imported fn.
            source = getattr(fn, 'source_file', None)
            if source is None and owner is not fn:
                source = getattr(owner, 'source_file', None)
            sm.future_struct.future_of = (symbol, bool(getattr(fn, 'is_monomorphized', False)))
            drop_fn = sm.drop_impl.methods[0]
            for gen in (*sm.structs(), sm.constructor_fn, sm.poll_fn, sm.drop_impl, drop_fn):
                if source is not None:
                    gen.source_file = source
                gen.is_pub = getattr(fn, 'is_pub', False)
            for gen in (sm.constructor_fn, sm.poll_fn):
                if getattr(fn, 'is_monomorphized', False):
                    gen.is_monomorphized = True
            # Each object that lays the future out defines its own drop, as
            # ritz1 does: two files' private `step` each have a `step$Future`.
            drop_fn.generated = True
            return sm

        symbols = {id(fn): symbol for _, fn, symbol in found}
        for item in module.items:
            if isinstance(item, rast.FnDef) and getattr(item, 'is_async', False):
                sm = lowered(item, item, item.name)
                new_items.extend(sm.structs())
                new_items.append(sm.drop_impl)
                # Special handling for async main: rename constructor, add wrapper
                if item.name == 'main':
                    # Rename constructor: main -> __main_future
                    sm.constructor_fn.name = '__main_future'
                    new_items.append(sm.constructor_fn)
                    new_items.append(sm.poll_fn)

                    # Generate sync main wrapper
                    main_wrapper = self._generate_async_main_wrapper(item.ret_type is not None)
                    new_items.append(main_wrapper)
                else:
                    new_items.append(sm.constructor_fn)
                    new_items.append(sm.poll_fn)
            elif isinstance(item, rast.ImplBlock) and any(id(m) in symbols for m in item.methods):
                # The impl with each async method's constructor in its place.
                impl = copy.copy(item)
                impl.methods = []
                for method in item.methods:
                    if id(method) not in symbols:
                        impl.methods.append(method)
                        continue
                    sm = lowered(item, method, symbols[id(method)])
                    ctor = sm.constructor_fn
                    ctor.attrs = method.attrs
                    for attr in ('symbol_type', 'original_fn_name'):
                        if hasattr(method, attr):
                            setattr(ctor, attr, getattr(method, attr))
                    impl.methods.append(ctor)
                    new_items.extend(sm.structs())
                    new_items.append(sm.drop_impl)
                    new_items.append(sm.poll_fn)
                new_items.append(impl)
            else:
                new_items.append(item)

        new_items += self._box_futures(new_items)

        # Return modified module
        return rast.Module(items=new_items, span=module.span)

    def _box_futures(self, items: List[rast.Item]) -> List[rast.Item]:
        """Give each boxing fn of `items` (boxed_future.py) its body, now that
        the async fn it boxes is lowered; the items those bodies name."""
        structs = {i.name: i for i in items if isinstance(i, rast.StructDef)}
        made: List[rast.Item] = []

        def box(fn: rast.FnDef, symbol: str) -> None:
            head = dict(structs[fn.ret_type.name].fields)['at']
            made.extend(boxed_future.build(fn, symbol, head))

        for item in items:
            if isinstance(item, rast.FnDef) and item.boxes_future and not item.type_params:
                box(item, boxed_future.boxed_call(item).func.name)
            elif isinstance(item, rast.ImplBlock) and not item.type_params:
                by_name = {m.name: m for m in item.methods}
                for method in item.methods:
                    if method.boxes_future:
                        boxed = by_name[boxed_future.boxed_call(method).method]
                        box(method, self._impl_method_symbol(item, boxed))
        return made

    def _part_of_type(self, ty: Optional[rast.Type], name: str) -> Optional[rast.Type]:
        """The type of field `name` of the struct `ty`, or of element `name`
        of the tuple `ty`; None if it has none."""
        ty = self.move_types.resolve(ty)
        if isinstance(ty, rast.TupleType):
            index = int(name) if name.isdigit() else len(ty.elements)
            return ty.elements[index] if index < len(ty.elements) else None
        if not isinstance(ty, rast.NamedType):
            return None
        return dict(self.move_types.struct_fields(ty)).get(name)

    @staticmethod
    def _unlowered(fn: rast.FnDef, error: Exception) -> InternalError:
        """The lowering of the async fn `fn` broke, which is a compiler bug:
        `fn` kept as written would be a plain fn its callers take for a
        future."""
        return InternalError(f"async fn `{fn.name}` could not be lowered: {error}")

    def _generate_async_main_wrapper(self, has_result: bool) -> rast.FnDef:
        """Generate a synchronous main wrapper for async main.

        Generates (LARB R78: the poll answers bool, the value is the future's):
            fn main() -> i32
                var future: main$Future = __main_future()
                while !main$poll(&future)
                    pass
                future.__result                 # 0 for a unit main
        """
        span = rast.Span(0, 0, 0, 0)

        def future():
            return rast.Ident(span=span, name='future')

        future_init = rast.VarStmt(
            span=span, name='future', type=rast.NamedType(span=span, name=future_type_name('main')),
            value=rast.Call(span=span, func=rast.Ident(span=span, name='__main_future'), args=[]))
        poll = rast.Call(span=span, func=rast.Ident(span=span, name=poll_fn_name('main')),
                         args=[rast.UnaryOp(span=span, op='&', operand=future())])
        poll_loop = rast.WhileStmt(
            span=span, cond=rast.UnaryOp(span=span, op='!', operand=poll),
            body=rast.Block(span=span, stmts=[rast.ContinueStmt(span=span)], expr=None))
        result = (PollAbi(span).result_field(future(), span) if has_result
                  else rast.IntLit(span=span, value=0))
        return rast.FnDef(
            span=span,
            name='main',
            params=[],
            ret_type=rast.NamedType(span=span, name='i32'),
            body=rast.Block(span=span, stmts=[future_init, poll_loop], expr=result),
            is_async=False
        )

    def _declare_struct(self, struct_def: rast.StructDef):
        """Declare a struct type (opaque, no body yet).

        This enables forward references - structs can reference each other
        regardless of source order.
        """
        # Store field info for later lookup (legacy - kept for compatibility)
        self.struct_fields[struct_def.name] = struct_def.fields
        self.struct_source[struct_def.name] = getattr(struct_def, 'source_file', None) or ''
        self.type_decl_keys[struct_def.name] = struct_def.decl_key

        # [[packed]] attribute removes alignment padding between fields
        is_packed = struct_def.has_attr('packed')

        # Register in struct registry for layout computation
        self.struct_registry.declare(struct_def.name, struct_def.fields, packed=is_packed,
                                     overlaid=struct_def.overlaid)

        # Create LLVM identified struct type (opaque - no body yet)
        # This ensures structs with the same field layout are distinguishable
        unique_name = f"struct.{self.module.name}.{struct_def.name}"
        struct_type = self.module.context.get_identified_type(unique_name, packed=is_packed)
        self.struct_types[struct_def.name] = struct_type

    def _define_struct(self, struct_def: rast.StructDef):
        """Define a struct type body (after all structs are declared).

        Now that all struct names are registered, we can resolve field types
        including forward references and self-references.

        Also computes and caches the struct layout with proper field offsets
        and alignment in the struct registry.
        """
        struct_type = self.struct_types[struct_def.name]
        if struct_def.overlaid:
            layout = self.struct_registry.compute_layout(struct_def.name, self._ritz_type_size_and_align)
            struct_type.set_body(overlaid_storage(layout.size, layout.alignment))
            return
        field_types = [self._ritz_type_to_llvm(ty) for _, ty in struct_def.fields]
        struct_type.set_body(*field_types)

        # Compute layout with proper alignment
        self.struct_registry.compute_layout(
            struct_def.name,
            self._ritz_type_size_and_align
        )

    def _check_overlaid(self, struct_def: rast.StructDef):
        """An overlaid struct's storage was sized from its fields' Ritz types;
        a field LLVM lays out larger would run past its end."""
        size, align = _abi_size_align(self.struct_types[struct_def.name])
        for name, ty in struct_def.fields:
            field_size, field_align = _abi_size_align(self._ritz_type_to_llvm(ty))
            if field_size > size or field_align > align:
                raise InternalError(f"`{struct_def.name}` is {size} bytes aligned to {align}; its field "
                                    f"`{name}` is {field_size} aligned to {field_align}")

    def _declare_enum(self, enum_def: rast.EnumDef):
        """Declare an enum type (opaque, no body yet).

        Enums are similar to unions but with named variants.
        Layout: { i8 tag, [max_size x i8] data }
        """
        # Create LLVM identified struct type (opaque - no body yet)
        unique_name = f"enum.{self.module.name}.{enum_def.name}"
        enum_type = self.module.context.get_identified_type(unique_name)
        # Store placeholder - will be defined in _define_enum
        self.enum_types[enum_def.name] = (enum_type, enum_def.variants)
        self.type_decl_keys[enum_def.name] = enum_def.decl_key
        repr_ty = enum_def.repr
        if isinstance(repr_ty, rast.NamedType) and not repr_ty.args:
            self.enum_reprs[enum_def.name] = repr_ty.name

        # Register variant names for constructor resolution
        for variant in enum_def.variants:
            self.variant_to_enum[variant.name] = enum_def.name
            # A specialization of a generic enum (`Option$i64`, from
            # monomorph) is no user enum: `Some` / `None` resolve by the
            # expected type, as in ritz1, which skips generic enums too.
            if not enum_def.is_generic() and '$' not in enum_def.name:
                declarers = self.variant_declarers.setdefault(variant.name, [])
                if enum_def.name not in declarers:
                    declarers.append(enum_def.name)

    def _bare_variant_enum(self, name: str) -> str:
        """The enum a bare variant with no expected enum builds.

        The one user enum declaring it, Option / Result aside (LANGUAGE_SPEC
        §10 "Bare variants"), else the last enum to register the name. An
        untyped `let x = Some(5)` has no slot, and the fn's return type is not
        its slot (§4.4): an `Option<i32>` return registers `Option$i32` after
        a user's `enum E` declaring `Some`, so `Some` was the Option in an
        Option-returning fn and E elsewhere. ritz1 takes E (#1797, #2513).
        Two user declarers are #2039's error, raised before this is reached.
        """
        declarers = self.variant_declarers.get(name, ())
        if len(declarers) == 1:
            return declarers[0]
        return self.variant_to_enum[name]

    def _refuse_no_instance(self, expr: rast.Expr) -> None:
        """A bare constructor (`Full(6)`, `Empty`) of a generic user enum
        reaching here has no slot naming an instance of it: those take
        _emit_enum_variant_with_type.  Refuse it at the constructor, as ritz1
        (AGAST #3021, #3128); ritz0 raised `Unknown function: Full`, or built
        whichever `Slot<..>` instance the program had.  `Some(Full(6))` with no
        Option instance to build is refused at its `Full` the same way."""
        while isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            name = expr.func.name
            if name not in ('Some', 'Ok', 'Err') or name in self.variant_to_enum:
                break
            expr = next((a for a in expr.args if isinstance(a, (rast.Call, rast.Ident))), None)
        if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            name = expr.func.name
        elif isinstance(expr, rast.Ident):
            name = expr.name
        else:
            return
        if self.variant_declarers.get(name):
            return  # a concrete enum declaring it builds it (_bare_variant_enum)
        for enum_name, variants in getattr(self, 'generic_types', {}).items():
            if name in variants and enum_name not in ('Option', 'Result'):
                raise EmitError(f"can't infer the `{enum_name}` instance `{name}` builds: "
                                f"give its slot a `{enum_name}<...>` type", expr.span)

    def _check_variant_unambiguous(self, name: str, span: Optional[rast.Span],
                                   slot_enum: Optional[str] = None):
        """Reject a bare variant name two or more user enums declare (AGAST #2039).

        `B` used as a value or a ctor call (`B`, `B()`, `Holds(x)`) when enums
        S and T both declare it is an error wherever it appears, whatever the
        expected type: qualify it (`S.B`).  The diagnostic is ritz1's (#1600),
        naming the two alphabetically-first declaring enums.  Bare match-arm
        patterns are not checked here: they resolve against the scrutinee's
        enum in both compilers.  Nor is a `Some` / `None` / `Ok` / `Err`
        built into a `slot_enum` of the Option / Result declaring it: the
        slot names the carrier, whatever user enums declare the name (AGAST
        #4945, ritz1's users_variant_wins).
        """
        if slot_enum and name in CARRIER_VARIANTS.get(slot_enum.split('$', 1)[0], ()):
            return
        declarers = self.variant_declarers.get(name, ())
        if len(declarers) >= 2:
            # Alphabetical, not declaration order: ritz0 registers imported
            # enums before the module's own, ritz1 the other way round, and
            # both must print the same text.
            a, b = sorted(declarers)[:2]
            raise EmitError(
                f"ambiguous enum variant '{name}': declared by enum '{a}' and "
                f"enum '{b}'; qualify it, e.g. '{a}.{name}'", span)

    def _define_enum(self, enum_def: rast.EnumDef):
        """Define an enum type body (after all types are declared).

        Calculates the max size and alignment needed for variant payloads and creates
        a struct layout with proper alignment for the data field.

        Layout: { i8 tag, [padding x i8], [max_size x i8] data }

        The data field is aligned to the maximum alignment requirement of any variant
        payload. For example, if a variant contains a String (8-byte alignment),
        the data field will be at offset 8, not offset 1.

        For Option<i32>:
            Some(i32) -> needs 4 bytes, 4-byte alignment
            None -> needs 0 bytes
            Result: { i8, [3 x i8] padding, [4 x i8] data } = 8 bytes total

        For Result<String, i32>:
            Ok(String) -> needs 24 bytes, 8-byte alignment
            Err(i32) -> needs 4 bytes, 4-byte alignment
            Result: { i8, [7 x i8] padding, [24 x i8] data } = 32 bytes total
        """
        enum_type, variants = self.enum_types[enum_def.name]
        self._set_enum_body(enum_type, variants, self._enum_tag_type(enum_def.name))

    def _get_enum_data_index(self, enum_name: str) -> int:
        """Get the struct index of the data buffer in an enum.

        Returns 1 if no padding is needed (data follows tag at index 1),
        or 2 if padding is present (tag at 0, padding at 1, data at 2).
        """
        if enum_name not in self.enum_types:
            raise self._err(f"Unknown enum type: {enum_name}")

        enum_type, variants = self.enum_types[enum_name]

        # Calculate max alignment of all variant payloads
        max_align = 1
        has_data = False
        for variant in variants:
            for field_type in variant.fields:
                has_data = True
                _, align = self._ritz_type_size_and_align(field_type)
                max_align = max(max_align, align)

        if not has_data:
            # No data buffer (all unit variants)
            raise InternalError(f"Enum {enum_name} has no data buffer")

        # If max_align > 1, we need padding after the 1-byte tag
        tag_size = 1
        padding_needed = (max_align - (tag_size % max_align)) % max_align

        # Index 0 is tag, index 1 is padding (if present), index 2 (or 1) is data
        return 2 if padding_needed > 0 else 1

    def _enum_tag_type(self, enum_name: str) -> ir.IntType:
        """The LLVM type of an enum's field 0 (AGAST #4574): the repr type
        for an `enum E: <int>`, else the one-byte index tag."""
        repr_name = self.enum_reprs.get(enum_name)
        if repr_name is None:
            return self.i8
        return ir.IntType(int(repr_name[1:]))

    def _enum_tag_signed(self, enum_name: str) -> bool:
        """Is enum_name's stored tag a signed integer (an `iN` repr)?"""
        return self.enum_reprs.get(enum_name, "u")[0] == "i"

    @staticmethod
    def _variant_discriminants(variants) -> List[int]:
        """Each variant's discriminant (§10.4): an explicit `= N`, else the
        previous one + 1, the first 0."""
        discs = []
        for v in variants:
            discs.append(v.discriminant if v.discriminant is not None
                         else (discs[-1] + 1 if discs else 0))
        return discs

    def _get_enum_variant_tag(self, enum_name: str, variant_name: str) -> int:
        """The value an enum variant stores in field 0: its discriminant for
        an enum with a repr type (AGAST #4574), else its declaration index."""
        if enum_name not in self.enum_types:
            raise self._err(f"Unknown enum type: {enum_name}")
        _, variants = self.enum_types[enum_name]
        discs = (self._variant_discriminants(variants)
                 if enum_name in self.enum_reprs else None)
        for i, variant in enumerate(variants):
            if variant.name == variant_name:
                return discs[i] if discs is not None else i
        raise self._err(f"Unknown variant {variant_name} in enum {enum_name}")

    def _enum_tag_const(self, enum_name: str, variant_name: str) -> ir.Constant:
        """Field 0's value for `enum_name.variant_name`, typed to match."""
        tag_ty = self._enum_tag_type(enum_name)
        tag = self._get_enum_variant_tag(enum_name, variant_name)
        return ir.Constant(tag_ty, tag & ((1 << tag_ty.width) - 1))

    def _has_enum_variant(self, enum_name: str, variant_name: str) -> bool:
        """Is `variant_name` a declared variant of `enum_name`?

        A non-raising probe, for the places that must *decide between* two
        emission strategies rather than commit to one. `Enum.name(...)` is
        ambiguous in the grammar between constructing a variant and calling an
        inherent method, and only the enum's variant list can tell them apart.
        """
        if enum_name not in self.enum_types:
            return False
        _, variants = self.enum_types[enum_name]
        return any(variant.name == variant_name for variant in variants)

    def _require_enum_variant(self, enum_name: str, variant_name: str,
                              span: Optional[rast.Span]) -> None:
        """Assert `enum_name` declares `variant_name`, or raise a located error.

        Callers that hold a span use this ahead of the tag/variant lookups so
        the user sees `file:line:column: Unknown variant X in enum Y` instead of
        a `ValueError` unwinding out of the emitter.

        Y is the enum's declared name, `Option` and not the `Option$i64` this
        instantiation mangles to: ritz1 mangles differently, and gives the same
        error (AGAST #2431, test_match_foreign_variant.py).
        """
        if not self._has_enum_variant(enum_name, variant_name):
            declared = enum_name.split("$", 1)[0]
            raise EmitError(
                f"Unknown variant {variant_name} in enum {declared}", span)

    def _get_enum_variant(self, enum_name: str, variant_name: str) -> rast.Variant:
        """Get the Variant object for an enum variant."""
        if enum_name not in self.enum_types:
            raise self._err(f"Unknown enum type: {enum_name}")
        _, variants = self.enum_types[enum_name]
        for variant in variants:
            if variant.name == variant_name:
                return variant
        raise self._err(f"Unknown variant {variant_name} in enum {enum_name}")

    def _emit_enum_variant_constructor(self, variant_name: str, args: List[rast.Expr],
                                       call_span=None) -> ir.Value:
        """Emit code to construct an enum variant value.

        For Some(42):
            1. Get the enum type (Option_i32)
            2. Get Some's tag (its index in the declaration)
            3. Allocate stack space for the enum
            4. Store the tag
            5. Store the payload data
            6. Return the enum value

        For None:
            1. Get the enum type
            2. Get None's tag (its index in the declaration)
            3. Create enum value with just the tag
        """
        enum_name = self._bare_variant_enum(variant_name)
        enum_type, variants = self.enum_types[enum_name]
        tag = self._get_enum_variant_tag(enum_name, variant_name)
        variant = self._get_enum_variant(enum_name, variant_name)
        self._require_payload_count(variant_name, variant, args, call_span)

        # Allocate stack space for the enum
        # in the entry block, so a ctor in a loop body
        # reuses one slot instead of growing the stack every iteration.
        enum_alloca = self.builder.built_slot(enum_type, f"{variant_name}.alloca")

        # Store the tag (index 0)
        tag_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        self.builder.store(self._enum_tag_const(enum_name, variant_name), tag_ptr)

        self._store_variant_payloads(enum_alloca, enum_name, variant_name, variant, args)

        return self.builder.built_value(enum_alloca)

    def _store_variant_payloads(self, enum_alloca: ir.Value, enum_name: str, variant_name: str,
                                variant, args: List[rast.Expr]) -> None:
        """Store each of `args` into its field of `variant`'s payload in `enum_alloca`.

        Offsets come from _enum_variant_field_layout, so construction and the
        match binding in _emit_enum_match agree on where each field lives. A
        payload of another type than its field's is refused at its argument
        (enum_rules.payload_mismatch).
        """
        if not (variant.fields and args):
            return
        data_index = self._get_enum_data_index(enum_name)
        data_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, data_index)])
        field_offsets, _, _ = self._enum_variant_field_layout(variant)
        for i, (field_type, arg) in enumerate(zip(variant.fields, args)):
            llvm_field_type = self._ritz_type_to_llvm(field_type)
            # A large payload is built in its field, so the address comes
            # first. The buffer holds bytes: no more than 8-aligned.
            field_ptr = None
            if (self._sret_struct_type(llvm_field_type) is not None
                    and _abi_size_align(llvm_field_type)[1] <= BYVAL_ALIGN):
                field_ptr = self._enum_field_ptr(enum_alloca, data_index, field_offsets[i],
                                                 llvm_field_type)
            arg_val = self._emit_variant_payload(field_type, arg)
            if field_ptr is not None and arg_val.type == llvm_field_type:
                self.builder.store_fresh(arg_val, field_ptr)
                continue
            # A generic placeholder field (T / E of an unspecialized Result or
            # Option) lowers to i8: the argument's own type keeps the payload
            # (a Vec<u8>, say) whole.
            if (
                isinstance(field_type, rast.NamedType)
                and not field_type.args
                and len(field_type.name) == 1
                and field_type.name.isupper()
                and llvm_field_type == self.i8
                and arg_val.type != self.i8
            ):
                llvm_field_type = arg_val.type

            arg_val = self._convert_type(arg_val, llvm_field_type)   # an i64 literal into i32
            if arg_val.type != llvm_field_type and llvm_field_type == self.i8:
                llvm_field_type = arg_val.type

            field_ptr = self._enum_payload_at(data_ptr, field_offsets[i], llvm_field_type)
            if arg_val.type != llvm_field_type:
                if (isinstance(arg_val.type, ir.LiteralStructType)
                        and isinstance(llvm_field_type, ir.IdentifiedStructType)
                        and arg_val.type.elements == llvm_field_type.elements):
                    # A StrView built before the struct was registered is its
                    # anonymous `{i8*, i64}`: the same layout.
                    field_ptr = self.builder.bitcast(field_ptr, ir.PointerType(arg_val.type))
                else:
                    raise EmitError(
                        enum_rules.payload_mismatch(variant_name,
                                                    self._format_ritz_type(field_type),
                                                    self._llvm_type_display(arg_val.type)),
                        getattr(arg, 'span', None))
            self.builder.store(arg_val, field_ptr)

    def _llvm_type_display(self, ty: ir.Type) -> str:
        """`ty` as a diagnostic spells it: a struct or enum by its Ritz name,
        an integer as LLVM does (`i64`), else LLVM's spelling."""
        return self._named_aggregates().get(ty, str(ty))

    def _emit_variant_payload(self, field_type: 'rast.Type', arg: rast.Expr) -> ir.Value:
        """Emit a variant constructor's payload argument into its slot.

        The payload's declared type is the expected type of the argument (so
        e.g. a `[u8]` payload asks a Vec range-index for a view rather than a
        copy), and an enum-typed slot is the enum a nested constructor builds:
        `Some(Some(6))` in an `Option<Option<i32>>` builds `Option$i32`, not
        whichever Option instance the global variant map registered last
        (AGAST #3020).
        """
        self._literal_into_slot(field_type, arg)
        saved_expected = self.expected_ritz_type
        self.expected_ritz_type = field_type
        try:
            return self._emit_expr_with_expected_enum(arg, self._let_annotation_enum(field_type))
        finally:
            self.expected_ritz_type = saved_expected

    def _variant_ctor_name(self, expr: rast.Expr) -> Optional[Tuple[str, rast.Span]]:
        """The variant `expr` constructs and the span naming it, or None.
        A call `V(..)`, or a unit variant without parens: no local or param
        can be named like one (binder_names, AGAST #2407), so a bare variant
        name is the variant at every expected-type site."""
        if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            if expr.func.name in self.variant_to_enum:
                return expr.func.name, expr.func.span
        elif isinstance(expr, rast.Ident) and expr.name in self.variant_to_enum:
            return expr.name, expr.span
        return None

    def _slot_carrier_ctor(self, expr: rast.Expr, slot_enum: Optional[str]):
        """(name, args, span) of a bare carrier name the import resolver wrote
        qualified (`bare_carrier`: `None` as `E.None`, `Some(x)` as
        `E.Some(x)`), when `slot_enum` is the Option / Result declaring it,
        else None.  That slot builds its own variant, whatever user enums
        declare the name (LANGUAGE_SPEC §10)."""
        if not slot_enum or not getattr(expr, 'bare_carrier', False):
            return None
        if isinstance(expr, rast.Field):
            name, args = expr.field, []
        elif isinstance(expr, rast.MethodCall):
            name, args = expr.method, expr.args
        else:
            return None
        if name not in CARRIER_VARIANTS.get(slot_enum.split('$', 1)[0], ()):
            return None
        return name, args, expr.name_span or expr.span

    def _is_enum_variant_call(self, expr: rast.Expr, slot_enum: Optional[str] = None) -> bool:
        """Check if expression is an enum variant constructor call, built
        into `slot_enum` when it is known (_check_variant_unambiguous)."""
        if self._slot_carrier_ctor(expr, slot_enum) is not None:
            return True
        ctor = self._variant_ctor_name(expr)
        if ctor is None:
            return False
        self._check_variant_unambiguous(*ctor, slot_enum)
        return True

    def _emit_enum_variant_with_type(self, expr: rast.Expr, enum_type_name: str) -> ir.Value:
        """Emit an enum variant constructor with explicit type context.

        This handles cases like `var opt: Option<i64> = Some(42)` where
        we need to construct the variant using the declared type, not
        the first registered enum with that variant name.
        """
        carrier = self._slot_carrier_ctor(expr, enum_type_name)
        if carrier is None and isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            carrier = expr.func.name, expr.args, expr.span
        if carrier is not None:
            name, args, span = carrier
            val = self._emit_enum_variant_constructor_for_type(name, args, enum_type_name, span)
            self._finish_value(expr, val)
            return val
        if isinstance(expr, rast.Ident):
            # Unit variant without parens.  Its span locates a name the
            # slot's enum doesn't declare: `return Block` in an
            # `Option<i32>` fn is refused at `Block`.
            return self._emit_enum_variant_constructor_for_type(expr.name, [], enum_type_name, expr.span)
        else:
            # Fallback to regular expression emission
            return self._emit_expr(expr)

    def _resolve_enum_type_name(self, ty: Optional['rast.Type'], llvm_hint: Optional[ir.Type] = None) -> Optional[str]:
        """Resolve a Ritz type annotation to a concrete enum type name when possible.

        Used when we need to disambiguate which monomorphized enum (e.g.
        Result_Vec_u8_StrView vs Result_i32_StrView) is meant for a variant
        constructor based on the surrounding context (function return type,
        let binding annotation, etc.).
        """
        if llvm_hint is not None:
            for enum_name, (enum_ty, _) in self.enum_types.items():
                if enum_ty == llvm_hint:
                    return enum_name
        if not isinstance(ty, rast.NamedType):
            return None
        if ty.args:
            specialized_name = self._get_specialized_type_name(ty)
            if specialized_name in self.enum_types:
                return specialized_name
        if ty.name in self.enum_types:
            return ty.name
        return None

    def _let_annotation_enum(self, ty: Optional['rast.Type']) -> Optional[str]:
        """The enum specialization a `let` annotation names, else None.

        `Option<f64>` resolves to `Option$f64`, materializing a builtin
        generic specialization that nothing has registered yet (as the `var`
        path does). A non-enum annotation (`i64`, `Foo`) answers None, which
        leaves the initialiser's emission untouched.
        """
        if not isinstance(ty, rast.NamedType):
            return None
        enum_name = self._resolve_enum_type_name(ty)
        if enum_name is None and ty.args:
            enum_name = self._ensure_builtin_generic_specialization(ty)
        if enum_name not in self.enum_types:
            return None
        return enum_name

    def _emit_expr_with_expected_enum(self, expr: rast.Expr, expected_enum_name: Optional[str]) -> ir.Value:
        """Emit expression, forcing enum variant constructors to a specific enum type.

        If the expression is not itself a variant call, the expectation is
        *threaded* through control-flow tails: `_emit_if`, `_emit_enum_match`
        and `_emit_integer_match` re-consult `self._expected_enum_name` for
        their arm/branch tail expressions, and `_emit_block_expr` for its tail.
        `_emit_stmt` clears it, so statements nested inside those tails do not
        inherit an expectation that belongs to the enclosing value position.
        (AGAST #1321: `Some(outline)` two match levels below an
        `Option<GlyphOutline>` fn tail otherwise resolves `Some` through the
        global variant map — whichever specialization registered last.)
        """
        if expected_enum_name and self._is_enum_variant_call(expr, expected_enum_name):
            return self._emit_enum_variant_with_type(expr, expected_enum_name)
        if not expected_enum_name:
            return self._emit_expr(expr)
        saved = getattr(self, '_expected_enum_name', None)
        self._expected_enum_name = expected_enum_name
        try:
            return self._emit_expr(expr)
        finally:
            self._expected_enum_name = saved

    def _emit_value_arg(self, arg: rast.Expr, param_type: Optional['rast.Type'],
                        emit) -> ir.Value:
        """Emit a by-value call argument expecting its PARAMETER's enum.

        AGAST #1577: the expectation is replaced, not inherited. Inside
        `let v: Option<i64> = Some(g(Some(20 as i32)))` the let expects
        `Option$i64`, but g's argument is an `Option<i32>`; a ctor that is the
        argument, or sits in one of its `if`/`match` tails, must be built at
        that. A non-enum parameter expects no enum at all. The outer
        expectation is restored for the argument after this one. `emit(arg)`
        is how the path emits the argument otherwise.
        """
        self._refuse_carrier_in_other_slot(arg, param_type)
        param_enum = self._let_annotation_enum(param_type)
        if param_enum is not None and self._is_enum_variant_call(arg, param_enum):
            return self._emit_enum_variant_with_type(arg, param_enum)
        saved = getattr(self, '_expected_enum_name', None)
        self._expected_enum_name = param_enum
        try:
            return emit(arg)
        finally:
            self._expected_enum_name = saved

    def _emit_return_operand(self, value: rast.Expr) -> ir.Value:
        """Emit a `return` operand, expecting the enum the fn returns.

        The expectation is replaced rather than inherited: a `return` leaves
        whatever value position it sits in, so a `let` initialiser's expected
        enum says nothing about it. Without one a variant resolves through the
        global variant map, which is whichever specialization registered last
        (AGAST #2207).

        Asks the LLVM function being emitted for its return type.
        """
        expected_enum_name = self._resolve_enum_type_name(
            None, self._fn_ret_type(self.current_fn))
        self._literal_into_slot(self.current_fn_def.ret_type, value)
        # LARB R43: a float return marks its literal tails with the LLVM
        # fn's own return type.
        ret_ll = self._fn_ret_type(self.current_fn)
        if isinstance(ret_ll, (ir.FloatType, ir.DoubleType)):
            self._mark_float_tails(ret_ll, value)
        # So is the expected type: `return Span.empty()` in a let's arm takes
        # the fn's T, not the let's.
        saved = self.expected_ritz_type
        self.expected_ritz_type = self.current_fn_def.ret_type
        try:
            return self._emit_expr_with_expected_enum(value, expected_enum_name)
        finally:
            self.expected_ritz_type = saved

    def _emit_enum_variant_constructor_for_type(self, variant_name: str, args: List[rast.Expr], enum_name: str,
                                                call_span=None) -> ir.Value:
        """Emit code to construct an enum variant for a specific enum type.

        This is like _emit_enum_variant_constructor but uses the specified
        enum type rather than looking up variant_to_enum.
        """
        if enum_name not in self.enum_types:
            raise self._err(f"Unknown enum type: {enum_name}")
        if call_span is not None:
            self._require_enum_variant(enum_name, variant_name, call_span)

        enum_type, variants = self.enum_types[enum_name]
        tag = self._get_enum_variant_tag(enum_name, variant_name)
        variant = self._get_enum_variant(enum_name, variant_name)
        self._require_payload_count(variant_name, variant, args, call_span)

        # Allocate stack space for the enum
        # in the entry block, so a ctor in a loop body
        # reuses one slot instead of growing the stack every iteration.
        enum_alloca = self.builder.built_slot(enum_type, f"{variant_name}.alloca")

        # Store the tag (index 0)
        tag_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        self.builder.store(self._enum_tag_const(enum_name, variant_name), tag_ptr)

        self._store_variant_payloads(enum_alloca, enum_name, variant_name, variant, args)

        return self.builder.built_value(enum_alloca)

    def _process_type_alias(self, type_alias: rast.TypeAlias):
        """Record a type alias: it names its target (LANGUAGE_SPEC §3.8)."""
        self.type_aliases[type_alias.name] = type_alias.target
        self.type_decl_keys[type_alias.name] = type_alias.decl_key

    def _process_trait(self, trait_def: rast.TraitDef):
        """Process a trait definition.

        Stores method signatures for validation when checking impl blocks.
        Traits are compile-time only (LANGUAGE_SPEC §12.2): no vtables.
        """
        self.traits[trait_def.name] = trait_def.methods

    def _process_impl(self, impl_block: rast.ImplBlock):
        """Process an impl block.

        For each method in the impl:
        1. Create a mangled function name: Type_method (e.g., Point_print)
        2. Register in method_lookup for dispatch
        3. Declare the function (will be emitted later)
        4. Register the method body for emission

        With monomorphization, method calls are resolved at compile time to direct calls.
        Multiple impl blocks for the same type are merged.
        """
        key = (impl_block.trait_name, impl_block.type_name)
        if key not in self.impls:
            self.impls[key] = []
        self.impls[key].extend(impl_block.methods)

        for method in impl_block.methods:
            mangled_name = self._impl_method_symbol(impl_block, method)
            # A receiver of one instantiation's type is spelled `Span$u8` by
            # inference, so the method is registered under both keys.
            for owner in impl_owners(impl_block):
                self.method_lookup[(owner, method.name)] = mangled_name
            self.impl_method_symbols[id(method)] = mangled_name

            # Create a copy of the method with the mangled name
            # We need to declare and emit it like a regular function
            mangled_method = rast.FnDef(
                span=method.span,
                name=mangled_name,
                params=method.params,
                ret_type=method.ret_type,
                body=method.body,
                attrs=method.attrs,
                type_params=method.type_params,
                is_decl=method.is_decl,
            )
            # Preserve source_file for separate compilation
            if hasattr(method, 'source_file'):
                mangled_method.source_file = method.source_file
            # The method as declared, for its visibility and,
            # when `pub`, its external linkage (_declare_function).
            mangled_method.declared_method = method
            # Declare the mangled function
            self._declare_function(mangled_method)
            # R10 (§5.4): a program may spell a method call as the free
            # `Type_method(receiver, ..)`.  That written name is the method's
            # source symbol; the IR symbol also carries its defining file, so
            # resolve the written name to the same function.
            # An async method has no such spelling: the written name would
            # be its constructor's, which no `await` or refusal knows.
            if '$' not in mangled_name and mangled_name not in self.async_methods:
                base = getattr(method, 'symbol_type', None) or impl_block.type_name
                free_name = f"{base}_{method.name}"
                if free_name != mangled_name:
                    self.functions.setdefault(free_name, self.functions[mangled_name])

    def _impl_method_symbol(self, impl_block: rast.ImplBlock, method: rast.FnDef) -> str:
        """The symbol of `method` of `impl_block`: Type_method, with the type
        declaration's key so two unrelated types of one name keep distinct
        symbols.

        R36's revisit: `impl Display for Span<u8>` names one instantiation.
        Its symbol is the instance's, `Span$u8_eq`, as ritz1 spells it: the
        matrix links ritz0's ritzlib objects into ritz1's programs, and
        `Span_eq` would also clash with a second instantiation's impl in the
        same trait file."""
        impl_type = impl_block.impl_type
        if (not impl_block.type_params
                and isinstance(impl_type, rast.NamedType) and impl_type.args):
            return self._method_symbol(mangle_generic_name(impl_type.name, impl_type.args), method)
        return self._method_symbol(impl_block.type_name, method)

    def _emit_impl_methods(self):
        """Emit all method bodies from impl blocks.

        Called after all function signatures are declared.
        For separate compilation, only emit methods from the current source file.
        """
        for (trait_name, type_name), methods in self.impls.items():
            for method in methods:
                # Check if this method should be emitted in this compilation unit
                if not self._should_emit_body(method):
                    continue

                # The name _process_impl declared (`Span$u8_eq` for a
                # concrete instantiation's trait impl).
                mangled_name = self.impl_method_symbols.get(id(method))
                if mangled_name is None:
                    mangled_name = self.method_lookup.get(
                        (type_name, method.name),
                        self._method_symbol(type_name, method))
                # Create mangled method def for emission
                mangled_method = rast.FnDef(
                    span=method.span,
                    name=mangled_name,
                    params=method.params,
                    ret_type=method.ret_type,
                    body=method.body,
                    attrs=method.attrs,
                    type_params=method.type_params
                )
                # Preserve is_monomorphized for weak linkage
                if getattr(method, 'is_monomorphized', False):
                    mangled_method.is_monomorphized = True
                # A future's drop: every object's own (TrueAsyncGenerator).
                if getattr(method, 'generated', False):
                    mangled_method.generated = True
                # The field paths the move checker saw it move out of a
                # binding: without them no field gets a drop flag, and
                # `return self.v` leaves `self` dropping `v`.
                mangled_method.field_moves = getattr(method, 'field_moves', set())
                mangled_method.declared_method = method
                self._emit_function_body(mangled_method)

    def _get_struct_field_index(self, struct_name: str, field_name: str) -> int:
        """Get the index of a field in a struct.

        Uses the struct registry if layout is computed, otherwise falls back
        to the legacy struct_fields dict.
        """
        # Try struct registry first (preferred - has computed layout)
        layout = self.struct_registry.get_layout(struct_name)
        if layout:
            found = layout.get_field(field_name)
            if found is None:
                raise self._err(f"Unknown field '{field_name}' in struct '{struct_name}'")
            return found.index

        # Fallback to legacy struct_fields dict
        if struct_name not in self.struct_fields:
            raise self._err(f"Unknown struct: {struct_name}")
        for i, (name, _) in enumerate(self.struct_fields[struct_name]):
            if name == field_name:
                return i
        raise self._err(f"Unknown field '{field_name}' in struct '{struct_name}'")

    def _struct_field_ptr(self, ptr: ir.Value, struct_name: str, field: str) -> ir.Value:
        """The address of `field` of the struct `struct_name` at `ptr`.  An
        overlaid struct's fields all start where it does, each of its own type."""
        idx = self._get_struct_field_index(struct_name, field)
        zero = ir.Constant(self.i32, 0)
        layout = self.struct_registry.get_layout(struct_name)
        if layout is not None and layout.overlaid:
            return self.builder.bitcast(ptr, self._ritz_type_to_llvm(layout.fields[idx].ritz_type).as_pointer())
        return self.builder.gep(ptr, [zero, ir.Constant(self.i32, idx)])

    def _get_struct_name_from_type(self, ty: ir.Type) -> Optional[str]:
        """Get the struct name from an LLVM type."""
        for name, struct_ty in self.struct_types.items():
            if ty == struct_ty:
                return name
            # Also check pointer to struct
            if isinstance(ty, ir.PointerType) and ty.pointee == struct_ty:
                return name
        return None

    def _struct_has_field(self, struct_name: str, field_name: str) -> bool:
        """Check if a struct has a given field without raising an exception."""
        layout = self.struct_registry.get_layout(struct_name)
        if layout:
            return any(f.name == field_name for f in layout.fields)
        if struct_name in self.struct_fields:
            return any(name == field_name for name, _ in self.struct_fields[struct_name])
        return False

    # =========================================================================
    # Drop trait / RAII support
    # =========================================================================

    def _type_implements_drop(self, ty: rast.Type) -> bool:
        """Does a binding of this type need dropping? Iff it is move-only:
        it implements Drop or contains a move-only type (LANGUAGE_SPEC
        §13.1); _emit_drop_glue drops the parts (AGAST #2157)."""
        return self.move_types.is_move_only(ty)

    def _get_drop_fn_name(self, ty: rast.Type) -> Optional[str]:
        """Get the mangled drop function name for a type, if it implements Drop."""
        if not isinstance(ty, rast.NamedType):
            return None
        type_name = ty.name
        # The method lookup stores (type_name, method_name) -> mangled_fn_name
        return self.method_lookup.get((type_name, 'drop'))

    # `let` bindings live in self.params (SSA values) and `var`
    # bindings in self.locals (allocas). Neither map is block-scoped, and
    # Ident lookup tries self.locals first, so a `var v` anywhere earlier in
    # the function would hide every later `let v`, including a
    # sibling-branch `let v`:
    #
    #     if c
    #         var v = f()      # self.locals['v'] = %v.addr
    #     else
    #         let v = h()      # self.params['v'] = %h  ... but `v` -> %v.addr
    #
    # The else arm read the then arm's never-stored slot. Inside ritz1 that
    # made every global scalar assignment `store i64 %.N` with %.N undefined.
    # A binding must replace the same-named binding of the OTHER kind too,
    # so the most recent binding wins whichever map it lives in. That is
    # ritz1's rule (find_local_idx: innermost/latest wins), so ritz0 and
    # ritz1 agree.
    def _bind_let(self, name: str, val: ir.Value, ty: ir.Type) -> None:
        """Bind an immutable `let` name, replacing any `var` of that name.

        AGAST #2025: a large struct (the sret test) gets one entry-block
        slot instead of an SSA value, as a byval param does (#1739).  As an
        SSA value, every `@name` re-materialised it with a fresh alloca and a
        first-class `store %T %v`. The #1732 peephole caught that only when
        the producing load sat earlier in the same block, so a borrow in an
        `assert` pass block or a loop body stored the whole struct. At
        100 KB that hung clang -O2.  The slot is filled by retargeting the
        sret call into it, else by a store, which #1732 turns into a copy.
        The name stays immutable: _is_let_slot makes assignment an error.
        """
        if val.type == ty and self._sret_struct_type(ty) is not None:
            slot = self._alloca_in_entry_block(ty, f"{name}.addr")
            self.builder.store_fresh(val, slot)
            self._bind_let_slot(name, slot, ty)
            return
        if val.type == ty and self._let_address_is_taken(name, ty):
            # LARB R9: a binding has one address for as long as
            # it lives. As an SSA value, each `@x` (and each `self: *T`
            # receiver) spilled the `let` to a fresh alloca, so two `@x`
            # differed and a write through a `*T` holding one was lost.
            # Stored here, at the binding, so every later read sees it.
            slot = self._alloca_in_entry_block(ty, f"{name}.addr")
            self.builder.store(val, slot)
            self._bind_let_slot(name, slot, ty)
            return
        self.locals.pop(name, None)
        self.params[name] = (val, ty)
        self._let_values[name] = val

    _ADDR_OPS = ('@', '&', '@&', '&mut')

    @staticmethod
    def _place_root(expr: rast.Expr) -> Optional[str]:
        """The binding a place `x`, `x.f`, `x[i]`, `x.f[i].g` lives in, if any.

        A deref (`*p`, or a pointer base) leaves the binding; that's decided
        by the binding's type at _let_address_is_taken, not here.
        """
        while isinstance(expr, (rast.Field, rast.Index)):
            expr = expr.expr
        return expr.name if isinstance(expr, rast.Ident) else None

    def _scan_let_addresses(self, body) -> None:
        """AGAST #2441: the names whose address a function body takes.

        Taken syntactically over the whole body before
        any of it is emitted, so a `let` read on a loop's later iteration,
        textually before its `@x`, reads the same slot the `@x` names.
        - `@x` / `@&x` of a place rooted at `x`: any `let x`.
        - `x.m()`: a `let x` that m takes by pointer (resolved at the bind).
        - `x.f.m()` / `x[i].m()`: a non-pointer `let x`, whatever m takes.
        """
        at: Set[str] = set()
        nested: Set[str] = set()
        recv: Dict[str, Set[str]] = {}
        stack = [body]
        while stack:
            node = stack.pop()
            if isinstance(node, (list, tuple)):
                stack.extend(node)
                continue
            if not hasattr(node, '__dataclass_fields__'):
                continue
            if isinstance(node, rast.UnaryOp) and node.op in self._ADDR_OPS:
                root = self._place_root(node.operand)
                if root is not None:
                    at.add(root)
            elif isinstance(node, rast.MethodCall):
                if isinstance(node.expr, rast.Ident):
                    recv.setdefault(node.expr.name, set()).add(node.method)
                else:
                    root = self._place_root(node.expr)
                    if root is not None:
                        nested.add(root)
            for f in node.__dataclass_fields__:
                child = getattr(node, f, None)
                if isinstance(child, (list, tuple)) or hasattr(child, '__dataclass_fields__'):
                    stack.append(child)
        self._let_addr_at = at
        self._let_addr_nested = nested
        self._let_addr_recv = recv

    def _let_address_is_taken(self, name: str, ty: ir.Type) -> bool:
        """Does this function take the address of the `let name` of type ty?

        A `let` holding a pointer passed as a receiver passes that pointer,
        so only `@x` of it takes its own address.
        """
        if name in self._let_addr_at:
            return True
        if isinstance(ty, ir.PointerType):
            return False
        if name in self._let_addr_nested:
            return True
        methods = self._let_addr_recv.get(name)
        if not methods:
            return False
        type_name = self._get_struct_name_from_type(ty)
        for method in methods:
            mangled = None
            if type_name is not None:
                mangled = self.method_lookup.get((type_name, method))
            entry = self.functions.get(mangled) if mangled else None
            if entry is None:
                # Unresolved here: one slot costs a load, a copy loses writes.
                return True
            fn, _ = entry
            params = self._fn_param_types(fn)
            if params and isinstance(params[0], ir.PointerType):
                return True
        return False

    def _bind_let_slot(self, name: str, slot: ir.Value, ty: ir.Type) -> None:
        """Bind an immutable `let` name to its #2025 slot (see _bind_let)."""
        self.params.pop(name, None)
        self.locals[name] = (slot, ty)
        self._let_slots[name] = slot

    def _emit_large_let_lit(self, stmt: rast.LetStmt) -> bool:
        """AGAST #2025/#1741: `let b = Big { ... }` builds the literal in the
        let's slot, as a `var` does. Otherwise the literal would go to a
        temporary and then be copied into the slot. False, emitting nothing,
        unless the value is a large struct literal of the annotated type.
        """
        if not isinstance(stmt.value, rast.StructLit):
            return False
        ty = self.struct_types.get(stmt.value.name)
        if ty is None or self._sret_struct_type(ty) is None:
            return False
        if stmt.type is not None and self._ritz_type_to_llvm(stmt.type) != ty:
            return False
        slot = self._alloca_in_entry_block(ty, f"{stmt.name}.addr")
        if not self._emit_large_lit_into(stmt.value, slot):
            slot.parent.instructions.remove(slot)
            return False
        self._bind_let_slot(stmt.name, slot, ty)
        ritz_type = stmt.type or self._infer_ritz_type(stmt.value)
        if ritz_type is not None:
            self.ritz_types[stmt.name] = ritz_type
        self._register_let_drop(stmt.name, slot, ritz_type)
        return True

    def _is_let_slot(self, name: str) -> bool:
        """Is `name`'s current self.locals binding a #2025 `let` slot?

        Compared by slot identity, not name: a later `var`, param or loop
        variable that rebinds `name` in self.locals directly is mutable.
        """
        slot = self._let_slots.get(name)
        return slot is not None and self.locals.get(name, (None, None))[0] is slot

    def _check_let_write(self, target: rast.Expr) -> None:
        """AGAST #2026/#2031: reject a write into a `let`'s storage.

        Called by both AssignStmt (incl. `op=`) and AssignExpr (match arms).
        A whole-binding `x = v` is checked here for every `let`, by identity
        via _let_place: a small `let` is an SSA value in self.params (before
        #2031 it fell through to an uncaught "Unknown variable" ValueError),
        a large one a #2025 slot in self.locals (which AssignExpr silently
        stored into).
        """
        if isinstance(target, rast.Ident):
            if self._let_place(target) is not None:
                raise EmitError(ref_rules.assign_to_immutable(
                    target.name, self._is_arm_binding(target.name)), target.span)
        elif isinstance(target, (rast.Field, rast.Index)):
            place = self._let_place(target, consts=True)
            if place is not None and self._is_const_array_name(place[0]):
                raise EmitError(
                    f"cannot assign through const `{place[0]}`; it is read-only data",
                    target.span)
            if place is not None:
                raise EmitError(ref_rules.assign_through_immutable(
                    place[0], self._is_arm_binding(place[0])), target.span)

    def _check_let_mut_borrow(self, operand: rast.Expr, at: Optional[rast.Span] = None) -> None:
        """AGAST #2026: reject `@&` of a `let` or of a place inside it.

        AGAST #3337: or of a const array, or a place inside it (ritz1's
        let_place_const): it is `internal constant` data.  `at` is an
        explicit `@&`'s own span: both messages are located there (LARB R68,
        AGAST #3924: the smallest wrong expression is the borrow, not its
        operand).  An implicit borrow (no `@&`) is located at its operand.
        """
        place = self._let_place(operand, consts=True)
        if place is not None and self._is_const_array_name(place[0]):
            raise EmitError(
                f"cannot borrow const `{place[0]}` as mutable; it is read-only data",
                at or operand.span)
        if place is not None:
            raise EmitError(ref_rules.immutable_into_mut(
                place[0], self._is_arm_binding(place[0])), at or operand.span)

    @staticmethod
    def _is_mut_borrow_param(param: rast.Param) -> bool:
        """AGAST #2029: does `param` borrow its argument mutably?

        `name:& T` (Borrow.MUTABLE) or `name: @&T` (a mutable RefType).
        Raw `*T` params and shared `@T` / by-value params do not.
        """
        if getattr(param, 'borrow', None) == rast.Borrow.MUTABLE:
            return True
        return isinstance(param.type, rast.RefType) and param.type.mutable

    def _check_let_implicit_mut_borrow(self, arg: rast.Expr, param: rast.Param) -> None:
        """AGAST #2029: reject an implicit `@&` of a `let` at a call site.

        A `self:&` receiver or a `name:& T` / `name: @&T` argument is
        autoborrowed, which is #2026's explicit `@&` in disguise: a small
        `let` was spilled to a temp (the mutation vanished), a #2025 large
        slot passed in place (it stuck). A `let` that *holds* a pointer is
        passed as that pointer, borrowing the pointee, so stays legal.
        """
        if not self._is_mut_borrow_param(param):
            return
        place = self._let_place(arg, consts=True)
        if place is not None and not isinstance(place[1], ir.PointerType):
            self._check_let_mut_borrow(arg)

    @staticmethod
    def _takes_place(param: rast.Param) -> bool:
        """AGAST #2335: is `param` a `name:& T`, which borrows a bare place?"""
        return getattr(param, 'borrow', None) == rast.Borrow.MUTABLE

    def _emit_place_borrow(self, arg: rast.Expr, expected_type: ir.Type,
                           fname: str, argno: int, param: rast.Param) -> ir.Value:
        """AGAST #2335: the pointer `arg` gives a `name:& T` parameter.

        A place of type `T` is borrowed, as if written `@&x`: the language's
        only implicit borrow, for every T, so a `*U` place into `:& *U` gives
        its own address. What isn't a place of `T` passes if it's the pointer
        the parameter is: an `@&T` or a `*T`, whether a place or a call result.
        An rvalue of any other kind is refused: there's nothing for the caller
        to observe. `@x` and `@&x` are as written (the checker refuses `@x`, #2339).

        Decided from LLVM types, which are exact here, and not from inference:
        an Ident holding a `*T` can infer as `T`.
        """
        if isinstance(arg, rast.UnaryOp) and arg.op in ('&', '@', '@&', '&mut'):
            return self._emit_expr(arg)
        fname = fname.partition('$')[0]
        at = arg
        while isinstance(at, (rast.Field, rast.Index)):
            # A slice makes a value, so nothing reached through one is a place.
            if isinstance(at, rast.Index) and isinstance(at.index, rast.Range):
                raise EmitError(
                    f"argument {argno} of `{fname}` has the wrong type: "
                    "a `:&` parameter needs a place to borrow, and this is a temporary",
                    arg.span)
            at = at.expr
        if self._behind_shared_ref(arg):
            raise EmitError(
                f"argument {argno} of `{fname}` has the wrong type: "
                "a `:&` parameter can't borrow through an `@T`, which is read-only",
                arg.span)
        val = self._emit_place_addr(arg, expected_type)
        if val is None:
            val = self._emit_expr(arg)
            if val.type != expected_type or isinstance(arg, (rast.NullLit, rast.CStringLit)):
                raise EmitError(
                    f"argument {argno} of `{fname}` has the wrong type: "
                    "a `:&` parameter needs a place to borrow, and this is a temporary",
                    arg.span)
        # A place fits only if it's exactly a `T`, not a `T` of the same
        # width: with the LLVM types alike, only an integer's sign can differ.
        elif val.type != expected_type or self._sign_misfit(
                self._infer_ritz_type(arg), param.type) is not None:
            raise EmitError(
                f"argument {argno} of `{fname}` has the wrong type: "
                + self._place_misfit(val.type, param, expected_type, arg), arg.span)
        return val

    def _place_misfit(self, got: ir.Type, param: rast.Param, want: ir.Type,
                      arg: rast.Expr) -> str:
        """Why the place `arg`, whose address is an LLVM `got`, doesn't fit
        `param`, a `:&` one taking `want`, in ritz1's words (call_check.ritz
        ca_borrow, ca_array_ref): an `a:& [N]T` names both types."""
        if not isinstance(want.pointee, ir.ArrayType):
            return "this place doesn't hold what the `:&` parameter borrows"
        found = self._held_spelling(arg, got)
        return let_rules.another_struct_argument(
            param.name, f"@&{self._format_ritz_type(param.type)}", found)

    def _pointee_struct(self, ty: Optional[rast.Type]) -> Optional[str]:
        """The user struct a `*S` / `@S` / `@&S` points at, or None when `ty`
        isn't a pointer to a plain (non-generic) struct after aliases."""
        if ty is None:
            return None
        ty = resolve_alias_in(ty, self.type_aliases)
        if not isinstance(ty, (rast.PtrType, rast.RefType)):
            return None
        inner = resolve_alias_in(ty.inner, self.type_aliases)
        if (isinstance(inner, rast.NamedType) and not inner.args
                and inner.name in self.struct_types):
            return inner.name
        return None

    def _check_struct_ptr_arg(self, arg: rast.Expr, param: rast.Param,
                              fname: str, argno: int) -> None:
        """AGAST #1960: a pointer to struct A is no pointer to struct B.

        llvmlite's CallInstr check (#1366) compares LLVM types, so two
        structs with the same fields passed it, and a method, UFCS or static
        call's argument wasn't compared at all. Here the Ritz struct the
        argument points at is compared with the parameter's, by name, as
        ritz1 does (#1948). Only the shapes whose pointee is certain are
        judged: `@x` / `@&x` of a struct place, and a local holding a
        pointer to a struct. A cast (`@a as *B`) is the programmer's call.
        A `p:& *C` takes a place holding a `*C`, not a `*C`: _emit_place_borrow
        judges that.
        """
        if self._takes_place(param):
            return
        want = self._pointee_struct(param.type)
        if want is None:
            return
        if isinstance(arg, rast.UnaryOp) and arg.op in self._ADDR_OPS:
            got = self._pointee_struct(self._infer_ritz_type(arg))
        elif isinstance(arg, rast.Ident) and arg.name in self.ritz_types:
            got = self._pointee_struct(self.ritz_types[arg.name])
        else:
            return
        if got is not None and got != want:
            raise EmitError(
                f"argument {argno} of `{fname.partition('$')[0]}` has the wrong "
                f"type: *{got} != *{want}", arg.span)

    _UNSIGNED = frozenset(('u8', 'u16', 'u32', 'u64'))

    def _sign_misfit(self, got: Optional[rast.Type],
                     want: Optional[rast.Type]) -> Optional[Tuple[str, str]]:
        """`got` and `want` spelled out, when they're alike but for an
        integer's sign; None if they aren't, or either can't be read."""
        if got is None or want is None:
            return None
        got = resolve_alias_in(got, self.type_aliases)
        want = resolve_alias_in(want, self.type_aliases)
        if isinstance(got, (rast.PtrType, rast.RefType)) \
                and isinstance(want, (rast.PtrType, rast.RefType)):
            pair = self._sign_misfit(got.inner, want.inner)
            return None if pair is None else \
                (self._ref_prefix(got) + pair[0], self._ref_prefix(want) + pair[1])
        if isinstance(got, rast.ArrayType) and isinstance(want, rast.ArrayType):
            pair = self._sign_misfit(got.inner, want.inner)
            return None if pair is None else \
                (self._array_prefix(got) + pair[0], self._array_prefix(want) + pair[1])
        if not (isinstance(got, rast.NamedType) and isinstance(want, rast.NamedType)):
            return None
        widths = self._INT_TYPE_WIDTHS
        if got.name in widths and want.name in widths \
                and widths[got.name] == widths[want.name] \
                and (got.name in self._UNSIGNED) != (want.name in self._UNSIGNED):
            return got.name, want.name
        return None

    @staticmethod
    def _ref_prefix(ty: rast.Type) -> str:
        if isinstance(ty, rast.RefType):
            return '@&' if ty.mutable else '@'
        return '*'

    @staticmethod
    def _array_prefix(ty: rast.ArrayType) -> str:
        size = ty.size.value if isinstance(ty.size, rast.IntLit) else ty.size
        return f"[{size}]"

    def _behind_shared_ref(self, value: rast.Expr) -> bool:
        """Is the place `value` an `@T`, or is the nearest indirection on its
        path to the root one? An `@&T` or `*T` nearer than that makes it writable.
        """
        ty = self._infer_ritz_type(value)
        if self._is_shared_ref(ty):
            return True
        at = value
        while True:
            if isinstance(at, (rast.Field, rast.Index)):
                at = at.expr
            elif isinstance(at, rast.UnaryOp) and at.op == '*':
                at = at.operand
                if isinstance(at, rast.BinOp):
                    at = at.left
            else:
                return False
            ty = self._infer_ritz_type(at)
            if isinstance(ty, (rast.RefType, rast.PtrType)):
                return self._is_shared_ref(ty)

    @staticmethod
    def _is_shared_ref(ty: Optional[rast.Type]) -> bool:
        """Is `ty` an `@T`, written or inferred from `@x`?"""
        if isinstance(ty, rast.RefType):
            return not ty.mutable
        return isinstance(ty, rast.PtrType) and ty.shared

    def _emit_place_addr(self, value: rast.Expr, expected_type: ir.Type) -> Optional[ir.Value]:
        """What the place `value` gives a parameter of `expected_type`.

        Its address when it holds what the parameter points at, or else the
        pointer it holds when that's the parameter's type. Anything else comes
        back as it is, for the caller to refuse. None if `value` is no place.
        """
        if not (isinstance(value, (rast.Ident, rast.Field, rast.Index))
                or (isinstance(value, rast.UnaryOp) and value.op == '*')):
            return None
        let_place = self._let_place(value, consts=True)
        if let_place is not None and let_place[1] == expected_type.pointee:
            self._check_let_mut_borrow(value)
        if (isinstance(value, rast.Ident) and value.name not in self.locals
                and value.name in self.params):
            # An `@T` param or a small `let`: an SSA value with no storage of
            # its own. A temporary copy would swallow the write.
            return self.params[value.name][0]
        try:
            addr = self._emit_lvalue_addr(value)
        except ValueError:
            return None
        if isinstance(addr.type, ir.PointerType) and addr.type.pointee == expected_type:
            return self.builder.load(addr)
        return addr

    def _is_const_array_name(self, name: str) -> bool:
        """AGAST #3337: does `name` name a module `const A: [N]T` here?

        A local, param or global of the name is what it names, as in ritz1's
        let_place_const.
        """
        return (name in self.const_arrays and name not in self.locals
                and name not in self.params and name not in self.globals)

    def _let_place(self, expr: rast.Expr,
                   consts: bool = False) -> Optional[Tuple[str, ir.Type]]:
        """AGAST #2026: (let name, LLVM type) if `expr` is a `let`'s storage.

        The binding itself, a by-value field of it or an element of a
        by-value array in it, to any depth. None as soon as the path leaves
        the binding's own storage through a pointer (`let p: *T` then
        `p.x`), since that writes the pointee, not the `let`.

        With `consts`, a const array's read-only data is such a place too
        (AGAST #3337); `_is_const_array_name(name)` tells the two apart.
        """
        if isinstance(expr, rast.Ident):
            # By identity, as _is_let_slot: a fn param or `var` that
            # replaced the `let` of this name is not one. A match binding
            # is immutable as a `let` is (_is_arm_binding).
            name = expr.name
            if consts and self._is_const_array_name(name):
                return name, self.const_arrays[name][1]
            if self._is_let_slot(name):
                return name, self.locals[name][1]
            bound = self.params.get(name)
            if bound is not None and (self._let_values.get(name) is bound[0]
                                      or self._is_arm_binding(name)):
                return name, bound[1]
            return None
        if isinstance(expr, rast.Field):
            base = self._let_place(expr.expr, consts)
            if base is None or not isinstance(base[1], ir.BaseStructType):
                return None
            name, ty = base
            if expr.field.isdigit():
                idx = int(expr.field)
            else:
                struct_name = self._get_struct_name_from_type(ty)
                if not struct_name or not self._struct_has_field(struct_name, expr.field):
                    return None
                idx = self._get_struct_field_index(struct_name, expr.field)
            if idx >= len(ty.elements):
                return None
            return name, ty.elements[idx]
        if isinstance(expr, rast.Index):
            base = self._let_place(expr.expr, consts)
            if base is None or not isinstance(base[1], ir.ArrayType):
                return None
            return base[0], base[1].element
        return None

    def _is_arm_binding(self, name: str) -> bool:
        """Is `name` currently bound by a match pattern (_bind_arm_name)?

        By identity, as _let_place's `let` test: a later `let`, `var` or
        param of the name is not one.
        """
        bound = self.params.get(name)
        return bound is not None and self._arm_values.get(name) is bound[0]

    def _placed_payload(self, name: str) -> Optional[Tuple[ir.Value, ir.Value, Matched]]:
        """The _arm_places entry of the binding of that name in scope."""
        held = self._arm_places.get(name)
        bound = self.params.get(name)
        if held is None or bound is None or bound[0] is not held[0]:
            return None
        return held

    def _arm_place(self, name: str, use: rast.Expr) -> Optional[ir.Value]:
        """The payload `name` is bound to in place, if the binding of that
        name in scope is one: its own address, not a copy's.  None at a `use`
        the arm may have written the place before (match_place), but for a
        move-only payload: the write dropped what its copy holds."""
        held = self._placed_payload(name)
        if held is None:
            return None
        if self._place_written(name, use) and not self.move_types.is_move_only(self.ritz_types.get(name)):
            return None
        return held[1]

    def _place_written(self, name: str, use: rast.Expr) -> bool:
        """The place payload `name` is in, or the one that is in, may have
        been written by `use`."""
        held = self._placed_payload(name)
        while held is not None:
            if write_reaches(held[2], use):
                return True
            place = place_of(held[2].scrutinee)
            held = None if place is None else self._placed_payload(place.root)
        return False

    def _emit_arm_place_addr(self, expr: rast.Expr, rvalue_root: bool = False) -> ir.Value:
        """_emit_lvalue_addr for an address the program takes (`@p.f`, a
        scrutinee's place): a match binding with a place (_arm_place) is
        that place here, where everywhere else it reads its copy."""
        outer = self._place_use
        self._place_use = expr
        try:
            return self._emit_lvalue_addr(expr, rvalue_root=rvalue_root)
        finally:
            self._place_use = outer

    def _bind_var(self, name: str, alloca: ir.Value, ty: ir.Type) -> None:
        """Bind a mutable `var` name, replacing any `let` of that name."""
        self.params.pop(name, None)
        self.locals[name] = (alloca, ty)

    def _push_drop_scope(self):
        """Enter a new scope for Drop tracking."""
        self.drop_scope_stack.append([])
        self._let_drop_saved.append([])

    def _pop_drop_scope(self):
        """Exit the current scope, returning variables that need Drop."""
        if self._let_drop_saved:
            for name, prev in reversed(self._let_drop_saved.pop()):
                if prev is None:
                    self._let_drop_slots.pop(name, None)
                else:
                    self._let_drop_slots[name] = prev
        if self.drop_scope_stack:
            return self.drop_scope_stack.pop()
        return []

    def _leave_drop_scope(self):
        """Close a block's drop scope (LANGUAGE_SPEC §13.6): drop what it
        still owns if control falls off its end, i.e. unless the block
        already left by return/break/continue, which dropped it then."""
        scope = self._pop_drop_scope()
        if scope and not self.builder.block.is_terminated:
            self._emit_drop_for_scope(scope)

    def _set_let_drop_slot(self, name: str, slot: Optional[ir.AllocaInstr]) -> None:
        """Point `name` at a `let` drop slot (None: a binding with no slot),
        restoring the shadowed entry when the current scope closes."""
        if self._let_drop_saved:
            self._let_drop_saved[-1].append((name, self._let_drop_slots.get(name)))
        if slot is None:
            self._let_drop_slots.pop(name, None)
        else:
            self._let_drop_slots[name] = slot

    def _drop_slot_of(self, name: str) -> Optional[ir.Value]:
        """The slot the binding `name` currently refers to is dropped from:
        its alloca, or a `let`'s drop spill slot. None if it has neither."""
        if name in self.locals:
            return self.locals[name][0]
        if name in self.params:
            return self._let_drop_slots.get(name)
        return None

    def _drop_flag_of(self, name: str) -> Optional[ir.AllocaInstr]:
        """The drop flag of the binding `name` currently refers to, if any."""
        slot = self._drop_slot_of(name)
        return self.drop_flags.get(id(slot)) if slot is not None else None

    def _field_flags_of(self, name: str) -> Dict[str, ir.AllocaInstr]:
        """The drop flags of the binding `name`'s moved-out fields, by path."""
        slot = self._drop_slot_of(name)
        return self.field_drop_flags.get(id(slot), {}) if slot is not None else {}

    def _set_field_flag(self, expr: rast.Field, value: int) -> None:
        """Clear (a move out, 0) or set (re-owned by assignment, 1) the drop
        flags of the field `expr` (`b.f.g`) of the binding `b` and of its
        parts, which go and come back with it (AGAST #2171, #2232)."""
        for flag in self._field_flags_within(expr):
            self.builder.store(ir.Constant(self.i1, value), flag)

    def _field_flags_within(self, expr: rast.Field) -> List[ir.AllocaInstr]:
        """The drop flags of the field `expr` of a binding and of its parts."""
        path = field_path(expr)
        if path is None or self.builder.block.is_terminated:
            return []
        return [flag for fpath, flag in self._field_flags_of(path[0]).items()
                if path_within(fpath, path[1])]

    def _place_type(self, place: rast.Expr) -> Optional[rast.Type]:
        """The type of a step of a store's target: the typing pass's.  That
        pass ran on the async fn, not on its poll, so there the type is
        inferred: an untyped step would drop nothing."""
        ty = self.typed.type_of(place) if self.typed is not None else None
        if ty is None and getattr(self.current_fn_def, 'is_async_poll', False):
            ty = self._infer_ritz_type(place)
        return ty

    def _store_reach(self, place: rast.Expr) -> Optional[str]:
        """How the store target `place` is reached, by the nearest indirection
        on its way to a root (LARB R58, §13.6), from the typing pass's types:
        'ref' through an `@&T` (or `@T`) or a `:&` param, 'raw' through a
        `*T` or a Span, whose buffer is one, 'owned' with none (a binding's
        own storage), 'kept' for the storage of a local an async fn's future
        holds, None when a step is untyped or isn't a field, deref or index. An element of a Vec is
        reached as its Vec is, but a Vec that no reference or pointer is on
        the way to gives 'ref' too: its elements are always live, and it
        can't be indexed once it has moved, so no flag is consulted."""
        in_poll = getattr(self.current_fn_def, 'is_async_poll', False)
        in_vec = False
        while True:
            while isinstance(place, rast.Grouped):
                place = place.expr
            if isinstance(place, rast.Ident):
                return 'ref' if in_vec or self._lent_arg(place) is not None else 'owned'
            if isinstance(place, (rast.Field, rast.Index)):
                base = place.expr
            elif isinstance(place, rast.UnaryOp) and place.op == '*':
                base = place.operand
            else:
                return None
            while isinstance(base, rast.Grouped):
                base = base.expr
            if in_poll and isinstance(place, rast.UnaryOp) and isinstance(base, rast.Ident) and base.name == 'self':
                return 'ref' if in_vec else 'kept'
            ty = self._place_type(base)
            if ty is None:
                return None
            ty = resolve_alias_in(ty, self.type_aliases)
            if isinstance(place, rast.Index) and self._is_span(ty):
                return 'raw'
            if isinstance(ty, rast.RefType):
                return 'ref'
            if isinstance(ty, rast.PtrType):
                return 'raw'
            if isinstance(place, rast.Index) and self._owns_its_elements(ty):
                in_vec = True
            if isinstance(place, rast.UnaryOp):
                # `*h` on a `h:& T` borrow of a non-pointer T is `h`.
                if self._lent_arg(base) is None:
                    return None
            place = base

    def _is_span(self, ty: rast.Type) -> bool:
        """`ty` is a Span or a reference to one."""
        if isinstance(ty, rast.RefType):
            ty = resolve_alias_in(ty.inner, self.type_aliases)
        return self._buffer_field_path(ty) == ('ptr',)

    def _owns_its_elements(self, ty: rast.Type) -> bool:
        """`ty` is a Vec that drops its elements: ritzlib's, and not a
        program's own `struct Vec` with no `Drop`."""
        return self._buffer_field_path(ty) == ('data',) and self.move_types.is_move_only(ty)

    def _drop_old_through_ref(self, ptr: ir.Value, ritz_type: rast.Type) -> None:
        """A store through a reference, once v is evaluated and before it is
        stored: drop the old value (§13.6, LARB R58). A mutable borrow refers
        to a live owned value, so there is no flag to consult; one can't be
        moved out of either (the move checker refuses it)."""
        if (self.builder.block.is_terminated
                or not self.move_types.is_move_only(ritz_type)):
            return
        self._emit_drop_glue(ptr, ritz_type)

    def _drop_old_field(self, target: rast.Field, field_ptr: ir.Value,
                        field_type: rast.Type) -> None:
        """`x.f... = v`, once v is evaluated and before it is stored: drop
        what is left of the field's old value (§13.6, AGAST #2173). Through a
        reference it always drops (LARB R58); through a `*T` never (a raw
        write). Otherwise only a field of a binding that owns its value (its
        drop flag is set), and only if the field hasn't been moved out (its
        field flag, AGAST #2171); parts of it that were moved out stay
        undropped (AGAST #2232). A moved parent needs no check: the move
        checker rejects the assignment."""
        if (self.builder.block.is_terminated
                or not self.move_types.is_move_only(field_type)):
            return
        reach = self._store_reach(target)
        if reach == 'ref':
            self._emit_drop_glue(field_ptr, field_type)
            return
        if reach == 'kept':
            self._drop_old_kept(target, field_ptr, field_type)
            return
        if reach == 'raw':
            return
        # Owned (or a step the typing pass left untyped): the binding's drop
        # flag decides, and a pointer or reference binding has none.
        path = field_path(target)
        if path is None:
            return
        name, fpath = path
        slot = self._drop_slot_of(name)
        flag = self.drop_flags.get(id(slot)) if slot is not None else None
        if flag is None:
            return
        cond = self.builder.load(flag)
        flags = self._field_flags_of(name)
        fflag = flags.get(fpath)
        if fflag is not None:
            cond = self.builder.and_(cond, self.builder.load(fflag))
        drop_block = self.current_fn.append_basic_block("drop.old_field")
        cont_block = self.current_fn.append_basic_block("drop.old_field.cont")
        self.builder.cbranch(cond, drop_block, cont_block)
        self.builder.position_at_end(drop_block)
        self._emit_drop_glue(field_ptr, field_type,
                             field_flags=self._flags_below(flags, fpath))
        self.builder.branch(cont_block)
        self.builder.position_at_end(cont_block)

    def _drop_old_kept(self, target: rast.Expr, ptr: ir.Value, ty: rast.Type) -> None:
        """A store into a part of a local an async fn's future holds (§16.5):
        drop the part's old value if the local still owns its value, which
        `target.live_flag` says.  None: the poll doesn't drop the local."""
        live = getattr(target, 'live_flag', None)
        if live is None:
            return
        drop_block = self.current_fn.append_basic_block("drop.old_kept")
        cont_block = self.current_fn.append_basic_block("drop.old_kept.cont")
        self.builder.cbranch(self._emit_expr(live), drop_block, cont_block)
        self.builder.position_at_end(drop_block)
        self._emit_drop_glue(ptr, ty)
        self.builder.branch(cont_block)
        self.builder.position_at_end(cont_block)

    def _drop_old_element(self, target: rast.Index, elem_ptr: ir.Value) -> None:
        """`a[i] = v`, `g[i][j] = v`, `h.a[i] = v`, once v and the index are
        evaluated and before v is stored: drop the element's old value
        (§13.6, LARB R39, AGAST #3376). As for a field (_drop_old_field):
        through a reference, or in a Vec, it always drops (LARB R58), through
        a `*T` never; otherwise only an element of an array a binding owns: its
        drop flag is set and, for `h.a[i]`, `h.a` hasn't been moved out.
        Every element of an owned Drop array holds a value, as such an array
        must be initialised (§3.3)."""
        if self.builder.block.is_terminated:
            return
        elem_type = self._infer_ritz_type(target) or self._place_type(target)
        if not self.move_types.is_move_only(elem_type):
            return
        reach = self._store_reach(target)
        if reach == 'ref':
            self._emit_drop_glue(elem_ptr, elem_type)
            return
        if reach == 'kept':
            self._drop_old_kept(target, elem_ptr, elem_type)
            return
        if reach == 'raw':
            return
        base = target
        while isinstance(base, (rast.Index, rast.Grouped)):
            base = base.expr
        if isinstance(base, rast.Ident):
            name, fpath = base.name, None
        else:
            path = field_path(base)
            if path is None:
                return
            name, fpath = path
        slot = self._drop_slot_of(name)
        flag = self.drop_flags.get(id(slot)) if slot is not None else None
        if flag is None:
            return
        cond = self.builder.load(flag)
        fflag = self._field_flags_of(name).get(fpath) if fpath else None
        if fflag is not None:
            cond = self.builder.and_(cond, self.builder.load(fflag))
        drop_block = self.current_fn.append_basic_block("drop.old_elem")
        cont_block = self.current_fn.append_basic_block("drop.old_elem.cont")
        self.builder.cbranch(cond, drop_block, cont_block)
        self.builder.position_at_end(drop_block)
        self._emit_drop_glue(elem_ptr, elem_type)
        self.builder.branch(cont_block)
        self.builder.position_at_end(cont_block)

    def _assign_tuple_element(self, stmt: rast.AssignStmt, tuple_ptr: ir.Value,
                              val: ir.Value) -> bool:
        """`p.0 = v`, `tuple_ptr` addressing the tuple `p`: store v as element
        0, dropping the old element first, as a struct field is (AGAST #2283).
        False when the target isn't a tuple's element."""
        field = stmt.target.field
        pointee = tuple_ptr.type.pointee
        if not (field.isdigit() and isinstance(pointee, ir.LiteralStructType)
                and int(field) < len(pointee.elements)):
            return False
        idx = int(field)
        elem_ptr = self.builder.gep(tuple_ptr, [ir.Constant(self.i32, 0),
                                                ir.Constant(self.i32, idx)])
        val = self._convert_type(val, pointee.elements[idx], stmt.value)
        elem_type = self._infer_ritz_type(stmt.target)
        if elem_type is not None:
            self._drop_old_field(stmt.target, elem_ptr, elem_type)
        self.builder.store(val, elem_ptr)
        return True

    @staticmethod
    def _flags_below(flags: Dict[str, ir.AllocaInstr],
                     field: str) -> Dict[str, ir.AllocaInstr]:
        """`flags` for the parts of `field`, by their paths below it."""
        return {p[len(field) + 1:]: f for p, f in flags.items()
                if p != field and path_within(p, field)}

    def _note_move(self, expr: rast.Ident) -> None:
        """The move checker marked this use as a move: the binding no longer
        owns its value, so it must not be dropped (§13.6). Clearing its flag
        at run time also covers a move on only some paths."""
        if getattr(expr, 'moves_binding', False):
            flag = self._drop_flag_of(expr.name)
            if flag is None:
                return
            key = getattr(expr, 'moves_late', None)
            if key is None:
                self.builder.store(ir.Constant(self.i1, 0), flag)
            else:
                self._late_moves.append((key, [flag]))

    def _note_field_move(self, expr: rast.Field) -> None:
        """`expr` moves a field out of its binding: the binding's drop must
        skip it, from here or, with a later operand that can exit, from when
        its call or literal is complete."""
        flags = self._field_flags_within(expr)
        key = getattr(expr, 'moves_late', None)
        if key is not None:
            self._late_moves.append((key, flags))
            return
        for flag in flags:
            self.builder.store(ir.Constant(self.i1, 0), flag)

    def _release_operands(self, taker: rast.Expr) -> None:
        """The call or literal `taker` is complete, so it owns its operands
        (move_checker._hold_operands): the bindings they were moved out of no
        longer do, and the ones held as temporaries are no longer ours."""
        key = getattr(taker, 'operands_key', None)
        if key is None:
            return
        for moved_for, flags in self._late_moves:
            if moved_for == key:
                for flag in flags:
                    self.builder.store(ir.Constant(self.i1, 0), flag)
        self._late_moves = [m for m in self._late_moves if m[0] != key]
        done = {id(slot) for held_for, slot in self._held_operands if held_for == key}
        self._held_operands = [h for h in self._held_operands if h[0] != key]
        for frame in self._temp_frames:
            frame[:] = [entry for entry in frame if id(entry[0]) not in done]

    def _finish_value(self, expr: rast.Expr, val: ir.Value) -> Optional[ir.Value]:
        """`expr` is evaluated to `val`: it owns its operands, and gets an
        owner itself if it is a temporary or a held operand. Returns the slot
        that owns it, if any."""
        self._release_operands(expr)
        return self._own_temporary(expr, val)

    def _drop_loop_scopes(self) -> None:
        """break / continue: drop the scopes and temporaries opened inside the
        innermost loop, innermost first as `return` does: an arm binding
        declared after a pending temporary drops before it (AGAST #4387,
        #4592)."""
        tdepth = self._loop_temp_depth[-1] if self._loop_temp_depth else len(self._temp_frames)
        depth = self._loop_drop_depth[-1] if self._loop_drop_depth else len(self.drop_scope_stack)
        self._drop_innermost_first(self.drop_scope_stack[depth:],
                                   self._temp_frames[tdepth:])

    def _register_drop_variable(self, name: str, alloca: ir.AllocaInstr, ritz_type: rast.Type):
        """Register a variable that may need Drop when its scope ends.

        Creates a drop flag (i1 alloca initialized to 0) that gets set to 1
        when the variable is actually initialized. This handles conditional
        initialization correctly - we only drop variables that were actually
        created in this execution path.

        Returns the alloca for use with _mark_drop_variable_initialized.
        """
        if self.drop_scope_stack and self._type_implements_drop(ritz_type):
            flag_alloca = self._new_drop_flag(name)
            # Register both the variable and its flag (key by alloca id, not name)
            self._drop_seq += 1
            self.drop_scope_stack[-1].append((name, alloca, ritz_type, self._drop_seq))
            self.drop_flags[id(alloca)] = flag_alloca
            # A flag per field path the function moves out of a binding of
            # this name; set whenever it is initialised.
            moves = getattr(self.current_fn_def, 'field_moves', None) or ()
            fields = {f: self._new_drop_flag(f"{name}.{f}")
                      for n, f in sorted(moves) if n == name}
            if fields:
                self.field_drop_flags[id(alloca)] = fields
            return True
        return False

    def _new_drop_flag(self, name: str) -> ir.AllocaInstr:
        """An i1 drop flag in the entry block (like all allocas), 0 there."""
        entry_block = self.current_fn.entry_basic_block
        current_block = self.builder.block
        # Insert flag alloca at start of entry block (after other allocas)
        first_non_alloca = None
        for instr in entry_block.instructions:
            if not isinstance(instr, ir.AllocaInstr):
                first_non_alloca = instr
                break
        if first_non_alloca:
            self.builder.position_before(first_non_alloca)
        else:
            self.builder.position_at_end(entry_block)
        # Positioned in the entry block above, so never in a loop.
        flag_alloca = self.builder.alloca(self.i1, name=f"{name}.drop_flag")
        self.builder.store(ir.Constant(self.i1, 0), flag_alloca)
        self.builder.position_at_end(current_block)
        return flag_alloca

    def _own_temporary(self, expr: rast.Expr, val: ir.Value) -> Optional[ir.Value]:
        """A move-only value nobody takes ownership of (the move checker
        marked `expr.drop_temp` with its type) is a temporary: keep a copy
        for the innermost temporary frame to drop (§13.6, AGAST #2161). So is
        an operand held for its call or literal (`expr.hold_type`), until
        _release_operands.
        Returns the slot holding that copy, if there is one."""
        ty = getattr(expr, 'drop_temp', None) or getattr(expr, 'hold_type', None)
        if (ty is None or not self._temp_frames or not self.drop_scope_stack
                or self.current_fn is None or val is None
                or isinstance(val.type, ir.VoidType)
                or self.builder.block.is_terminated):
            return None
        slot = self._alloca_in_entry_block(val.type, "tmp.drop")
        self.builder.store(val, slot)
        self._own_slot(expr, slot, ty)
        return slot

    def _own_slot(self, expr: rast.Expr, slot: ir.Value, ty: rast.Type) -> None:
        """The temporary or held operand `expr`, a `ty`, is in `slot`: the
        innermost temporary frame drops it there."""
        flag = self._new_drop_flag("tmp")
        self.builder.store(ir.Constant(self.i1, 1), flag)
        self.drop_flags[id(slot)] = flag
        # The parts moved out of it where it was made (`f().a`): clear, so
        # its drop skips them.
        moved = sorted(getattr(expr, 'temp_moved', None) or ())
        if moved:
            self.field_drop_flags[id(slot)] = {path: self._new_drop_flag(f"tmp.{path}") for path in moved}
        self._drop_seq += 1
        self._temp_frames[-1].append((slot, flag, ty, self._drop_seq))
        self._last_temp = (id(expr), slot)
        key = getattr(expr, 'held_for', None)
        if key is not None:
            self._held_operands.append((key, slot))

    def _drop_temp_frame(self, frame) -> None:
        """Drop a frame's live temporaries, newest first. Each flag is
        cleared, so a frame left early by return/break and again at its
        end can't drop one twice."""
        for slot, _flag, ty, _seq in reversed(frame):
            self._emit_flagged_drop("tmp", slot, ty, clear_flag=True)

    def _emit_cond_expr(self, expr: rast.Expr) -> ir.Value:
        """A loop or `if` condition: its temporaries drop as soon as it has
        been evaluated, before the branch."""
        self._temp_frames.append([])
        try:
            val = self._emit_expr(expr)
        finally:
            frame = self._temp_frames.pop()
        if frame and not self.builder.block.is_terminated:
            self._drop_temp_frame(frame)
        return val

    def _store_binding(self, name: str, alloca: ir.Value, val: ir.Value) -> None:
        """`name = val` for a local binding. §13.6: drop the old value (if
        the binding still owns one) before storing the new; then the binding
        owns again (AGAST #2157)."""
        entry = next((e for sc in self.drop_scope_stack for e in sc
                      if e[1] is alloca), None)
        if entry is not None:
            self._emit_flagged_drop(name, alloca, entry[2])
        self.builder.store(val, alloca)
        if entry is not None:
            self._mark_drop_variable_initialized(alloca)

    def _register_let_drop(self, name: str, val: ir.Value, ritz_type: Optional[rast.Type]):
        """Register a `let` for its scope-end drop (§13.6, AGAST #2157).

        A let in self.locals (a #2025 large-struct slot) is dropped in place.
        Any other let is an SSA value: it is spilled to an entry-block slot
        that only the drop reads, since the binding is immutable.
        """
        if ritz_type is None or not self._type_implements_drop(ritz_type):
            self._set_let_drop_slot(name, None)
            return
        if self._is_let_slot(name):
            # A let slot: dropped in place, writes through `@x` and all.
            slot = val = self.locals[name][0]
        else:
            slot = self._alloca_in_entry_block(val.type, f"{name}.drop")
            self.builder.store(val, slot)
        if self._register_drop_variable(name, slot, ritz_type):
            self._mark_drop_variable_initialized(slot)
            if slot is not val:
                self._set_let_drop_slot(name, slot)

    def _start_unwritten(self, stmt: rast.VarStmt, alloca: ir.AllocaInstr) -> None:
        """`var x: T` with no initialiser (§13.6, AGAST #4033, #4096). With
        no part written yet, x owns nothing: its drop flag is cleared (again,
        on a later pass round a loop). When the move checker split T into
        parts (`stmt.unwritten_parts`), x owns the rest from here: its flag
        is set, each such part's flag cleared until a store writes it, so
        neither that first store nor x's drop runs glue over stack bytes."""
        flag = self.drop_flags.get(id(alloca))
        if flag is None or self.builder.block.is_terminated:
            return
        parts = getattr(stmt, 'unwritten_parts', None) or ()
        self.builder.store(ir.Constant(self.i1, 1 if parts else 0), flag)
        for fpath, fflag in self.field_drop_flags.get(id(alloca), {}).items():
            self.builder.store(ir.Constant(self.i1, 0 if fpath in parts else 1), fflag)

    def _raw_written(self, cast: rast.Cast) -> None:
        """`@x as *U` of an unwritten x (the move checker's
        `cast.raw_written`: x's name and the parts it wrote, none for x
        whole): x owns its value from here, so its drop flag and those
        parts' are set (§13.6, AGAST #4033)."""
        mark = getattr(cast, 'raw_written', None)
        if mark is None or self.builder.block.is_terminated:
            return
        name, parts = mark
        slot = self._drop_slot_of(name)
        flag = self.drop_flags.get(id(slot)) if slot is not None else None
        if flag is None:
            return
        self.builder.store(ir.Constant(self.i1, 1), flag)
        for fpath, fflag in self._field_flags_of(name).items():
            if fpath in parts:
                self.builder.store(ir.Constant(self.i1, 1), fflag)

    def _mark_drop_variable_initialized(self, alloca: ir.AllocaInstr):
        """Set the drop flag to 1, indicating the variable is now initialized.

        This must be called after the variable is assigned a value.
        """
        alloca_id = id(alloca)
        if alloca_id in self.drop_flags:
            flag_alloca = self.drop_flags[alloca_id]
            self.builder.store(ir.Constant(self.i1, 1), flag_alloca)
        # A new value owns all of its fields again.
        for flag in self.field_drop_flags.get(alloca_id, {}).values():
            self.builder.store(ir.Constant(self.i1, 1), flag)

    # --- sret (see the note above _SretAwareBuilder) -----------

    def _sret_struct_type(self, ret_type: ir.Type) -> Optional[ir.Type]:
        """`ret_type` if a function returning it should do so via sret.

        Named user structs and enums (Result/Option included), as in ritz1;
        builtin aggregates (StrView, Span) keep their ABI.  AGAST
        #2306 / #3181: and a `[N]T` array of at least SRET_MIN_BYTES, which
        is then also a byval param and copied pointer-to-pointer (#1732).

        AGAST #1744: measured by the padded LLVM alloc size, as ritz1's
        get_struct_size_by_name measures it.  For a param this threshold IS
        the ABI (byval vs first-class), so `{[63]i32, u8}` (256 B with tail
        padding, 253 B unpadded) must be byval in both compilers.
        """
        if (isinstance(ret_type, ir.IdentifiedStructType)
                and ret_type.name.startswith(('struct.', 'enum.'))
                and ret_type.elements is not None
                and _abi_size_align(ret_type)[0] >= SRET_MIN_BYTES):
            return ret_type
        if (isinstance(ret_type, ir.ArrayType)
                and _abi_size_align(ret_type)[0] >= SRET_MIN_BYTES):
            return ret_type
        return None

    def _fn_slot_sret_type(self, ty: rast.Type, llvm_ty: ir.Type) -> Optional[ir.Type]:
        """_sret_struct_type for a fn-pointer type's param or return `ty`
        (lowered to `llvm_ty`), measured even while `llvm_ty`, or a type it
        holds by value, has no body.

        Struct bodies are set in source order and before every enum body, so
        a field typed `fn(..) -> E` is lowered while E, or a field of E, may
        still be opaque. An opaque type measures 8 bytes, and the wrong side
        of the threshold gives the field a fn type no named fn fits.  The AST
        size lays the type out on demand, and is the padded size LLVM later
        gives the body."""
        if _is_laid_out(llvm_ty):
            return self._sret_struct_type(llvm_ty)
        by_sret = (isinstance(llvm_ty, ir.ArrayType)
                   or (isinstance(llvm_ty, ir.IdentifiedStructType)
                       and llvm_ty.name.startswith(('struct.', 'enum.'))))
        if by_sret and self._ritz_type_size_and_align(ty)[0] >= SRET_MIN_BYTES:
            return llvm_ty
        return None

    def _sret_type_of(self, fn) -> Optional[ir.Type]:
        """The struct `fn` returns via sret, or None."""
        if not isinstance(fn, ir.Function):
            return None
        return self._sret_fns.get(fn)

    def _new_function(self, name: str, ret_type: ir.Type,
                      param_types: List[ir.Type],
                      callconv: Optional[str] = None) -> ir.Function:
        """Create a user function from its *logical* signature, adding the
        sret parameter when the return type calls for one.

        `callconv` is a `[[callconv]]` value (AGAST #1879); llvmlite gives
        every direct call of the function the same convention."""
        # large by-value struct params become `%T* byval(%T)`.
        byval = {i: t for i, t in enumerate(param_types)
                 if self._sret_struct_type(t) is not None}
        phys_params = [ir.PointerType(t) if i in byval else t
                       for i, t in enumerate(param_types)]
        sret_ty = self._sret_struct_type(ret_type)
        if sret_ty is None:
            fn = ir.Function(self.module, ir.FunctionType(ret_type, phys_params), name=name)
            lead = 0
        else:
            fn_type = ir.FunctionType(self.void, [ir.PointerType(sret_ty), *phys_params])
            fn = ir.Function(self.module, fn_type, name=name)
            fn.args[0].add_attribute('sret')
            fn.args[0].name = 'ret.sret'
            self._sret_fns[fn] = sret_ty
            lead = 1
        for i, ty in byval.items():
            fn.args[i + lead].add_attribute('byval')
            fn.args[i + lead].attributes.align = _byval_align(ty)
        if byval:
            self._byval_fns[fn] = byval
        cc = _llvm_callconv(callconv)
        if cc:
            fn.calling_convention = cc
        return fn

    def _refuse_huge_byval(self, params, param_types: List[ir.Type]) -> None:
        """Refuse a by-value param LLVM can't pass byval (AGAST #3668).

        LLVM's verifier rejects a byval type whose alloc size is 2^32 bytes or
        more ("huge 'byval' arguments are unsupported"), which surfaced as a
        clang backend crash with no source location.  A multi-GiB copy per
        call is never what the source meant, so the refusal names the
        reference to take instead.  ritz1's refuse_huge_byval_params says the
        same words."""
        for p, ty in zip(params, param_types):
            if self._sret_struct_type(ty) is None:
                continue
            size = _abi_size_align(ty)[0]
            if size < BYVAL_MAX_BYTES:
                continue
            t = type_to_string(p.type)
            raise EmitError(
                f"parameter `{p.name}` is {size} bytes, too large to pass by value "
                f"(LLVM's byval limit is 4 GiB); take it by reference: "
                f"`{p.name}: @{t}` or `{p.name}: @&{t}`", p.span)

    def _fn_type_byval(self, fn_type: rast.FnType) -> Dict[int, ir.Type]:
        """Logical param index -> %T for the byval params of a Ritz fn-pointer
        type: what _byval_params_of answers for a named fn (AGAST #1739)."""
        byval = {}
        for i, p in enumerate(fn_type.params):
            if i in fn_type.lent:   # a `:& T` slot is a plain `*T`
                continue
            ty = self._sret_struct_type(self._ritz_type_to_llvm(p))
            if ty is not None:
                self._refuse_huge_fn_type_byval(fn_type, i, ty)
                byval[i] = ty
        return byval

    def _refuse_huge_fn_type_byval(self, fn_type: rast.FnType, i: int, ty: ir.Type) -> None:
        """Refuse a call through a fn type whose by-value param `i` is past
        LLVM's byval limit (AGAST #3690): _refuse_huge_byval's rule and words
        for a fn-pointer type, at the type as written (an alias's `fn(` for a
        call through the alias).  An uncalled fn type is a plain `ptr`."""
        size = _abi_size_align(ty)[0]
        if size < BYVAL_MAX_BYTES:
            return
        t = type_to_string(fn_type.params[i])
        raise EmitError(
            f"parameter #{i + 1} of this fn type is {size} bytes, too large to pass by "
            f"value (LLVM's byval limit is 4 GiB); take it by reference: `@{t}` or `@&{t}`",
            fn_type.span)

    def _fn_type_sret(self, fn_type: rast.FnType) -> Optional[ir.Type]:
        """The struct a Ritz fn-pointer type returns via sret, or None: what
        _sret_type_of answers for a named fn (AGAST #1745)."""
        if fn_type.ret is None:
            return None
        return self._sret_struct_type(self._ritz_type_to_llvm(fn_type.ret))

    def _byval_params_of(self, fn) -> Dict[int, ir.Type]:
        """Logical param index -> %T for `fn`'s byval params (AGAST #1739)."""
        if not isinstance(fn, ir.Function):
            return {}
        return self._byval_fns.get(fn, {})

    def _fn_param_types(self, fn: ir.Function) -> list:
        """`fn`'s logical parameter types (without the sret pointer, and with
        each byval pointer shown as the struct it carries)."""
        args = fn.function_type.args
        params = list(args[1:]) if self._sret_type_of(fn) is not None else list(args)
        for i, ty in self._byval_params_of(fn).items():
            params[i] = ty
        return params

    def _fn_value_args(self, fn: ir.Function) -> list:
        """`fn`'s logical arguments (without the sret pointer)."""
        return list(fn.args[1:]) if self._sret_type_of(fn) is not None else list(fn.args)

    def _fn_ret_type(self, fn: ir.Function) -> ir.Type:
        """`fn`'s logical return type (the struct, for an sret function)."""
        return self._sret_type_of(fn) or fn.function_type.return_type

    # --- large struct copies ----------------------------------

    def _large_copy_source(self, value, ptr, block):
        """The pointer to copy from, if `store value, ptr` is a large copy.

        `value` must be `load %T, src` of a struct %T at the sret threshold,
        emitted earlier in `block`, with only instructions after it that
        cannot write memory, or `src` must be the slot it was built in, which
        nothing else can write.  Returns `src`, or None to store normally.
        """
        if not isinstance(value, ir.LoadInstr):
            return None
        if self._sret_struct_type(value.type) is None:
            return None
        if ptr.type != value.operands[0].type:
            return None
        if id(value) in self._built_values:
            return value.operands[0]
        if value.parent is not block:
            return None
        insts = block.instructions
        try:
            idx = next(i for i in range(len(insts) - 1, -1, -1) if insts[i] is value)
        except StopIteration:
            return None
        if not all(_cannot_write_memory(inst) for inst in insts[idx + 1:]):
            return None
        return value.operands[0]

    def _large_copy_helper(self) -> ir.Function:
        """`internal void @__ritz_sret_copy(i8* d, i8* s, i64 n)`: a byte loop.

        Not llvm.memcpy: at these sizes that lowers to libc memcpy, and Ritz
        links -nostdlib.  Every definition gets "no-builtins" (see
        _add_alignstack_to_functions), so loop-idiom cannot re-form memcpy.
        Same name and body as ritz1's helper; both are internal.
        """
        fn = self.module.globals.get('__ritz_sret_copy')
        if fn is not None:
            return fn
        i8p = ir.IntType(8).as_pointer()
        fn = ir.Function(self.module, ir.FunctionType(self.void, [i8p, i8p, self.i64]),
                         name='__ritz_sret_copy')
        fn.linkage = 'internal'
        d, s, n = fn.args
        d.name, s.name, n.name = 'd', 's', 'n'
        entry = fn.append_basic_block('entry')
        loop = fn.append_basic_block('loop')
        done = fn.append_basic_block('done')
        b = ir.IRBuilder(entry)
        b.cbranch(b.icmp_unsigned('==', n, ir.Constant(self.i64, 0)), done, loop)
        b.position_at_end(loop)
        i = b.phi(self.i64, name='i')
        i.add_incoming(ir.Constant(self.i64, 0), entry)
        c = b.load(b.gep(s, [i]), name='c')
        b.store(c, b.gep(d, [i]))
        i1 = b.add(i, ir.Constant(self.i64, 1), name='i1')
        i.add_incoming(i1, loop)
        b.cbranch(b.icmp_unsigned('<', i1, n), loop, done)
        b.position_at_end(done)
        b.ret_void()
        return fn

    def _emit_large_copy(self, builder, dst, src, ty):
        """Emit `call @__ritz_sret_copy(dst, src, sizeof(ty))` at `builder`."""
        i8p = ir.IntType(8).as_pointer()
        # sizeof via `gep (T* null, 1)`: the exact LLVM alloc size.
        size = ir.Constant(ty.as_pointer(), None).gep(
            [ir.Constant(self.i32, 1)]).ptrtoint(self.i64)
        return ir.IRBuilder.call(builder, self._large_copy_helper(), [
            builder.bitcast(dst, i8p), builder.bitcast(src, i8p), size])

    def _merge_large_struct_arms(self, incoming: list) -> Optional[ir.Value]:
        """AGAST #3696: merge an if/match's large-struct arms through a slot.

        `incoming` is (value, exit_block) per arm; every exit block already
        branches to the merge block, where the builder sits (empty).  A
        `phi %T` of a struct at the sret threshold is a first-class value
        the #1732 copy rewrite cannot see (it is not a load), and it sends
        clang -O2's InstCombine superlinear.  Instead each arm writes one
        entry slot (built there, or copied by @__ritz_sret_copy) and
        the merge yields `load %T, slot`, which a consumer's store copies
        pointer-to-pointer.  Returns None, emitting nothing, for any other
        merge.
        """
        ty = incoming[0][0].type
        if (self._sret_struct_type(ty) is None
                or any(v.type != ty for v, _ in incoming)):
            return None
        b = self.builder
        merge_block = b.block
        slot = b.built_slot(ty, "merge.slot")
        for val, block in incoming:
            b.position_before(block.terminator)
            self._copy_arm_into_slot(val, block, slot)
        b.position_at_end(merge_block)
        return b.built_value(slot, name="merge.val")

    def _copy_arm_into_slot(self, val, block, slot) -> None:
        """Write one arm's large-struct `val` into `slot`, before `block`'s
        branch to the merge (the builder is there).  Never a first-class
        `store %T` of a load or an sret call result."""
        b = self.builder
        if self._retarget_slot(val, slot):
            return
        if b._is_large_load(val):
            insts = block.instructions
            if val.parent is block:
                idx = next(i for i in range(len(insts) - 1, -1, -1) if insts[i] is val)
                if all(_cannot_write_memory(i) for i in insts[idx + 1:-1]):
                    # Nothing since the load wrote memory: copy its source.
                    self._emit_large_copy(b, slot, val.operands[0], val.type)
                    return
            # The source may have been written since the load (or the load
            # sits before the if/match, where every arm's copy would run):
            # snapshot it AT the load into its own slot, then copy here.
            tmp = b._snapshot_large_load(val, "merge.tmp")
            # Its entry alloca leaves the builder at the block's end, past
            # the `br`: copy before the branch again.
            b.position_before(block.terminator)
            self._emit_large_copy(b, slot, tmp, val.type)
            return
        b.store(val, slot)   # e.g. a struct literal, still first-class

    def _retarget_slot(self, value, dest) -> bool:
        """Make what built `value` in a slot of its own build it in `dest`.

        `value` must be a `built_value` nothing has read. Every instruction
        that names its slot then names `dest`, and the load and the slot are
        deleted. No first-class %T is left behind. Returns False, changing
        nothing, otherwise.

        The caller vouches that `dest` is fresh storage: a new `var`'s alloca,
        this function's own sret slot, a field of either. The value is written
        there piece by piece, from before its parts are evaluated, so nothing
        they run may read or write `dest`. `dest` must also dominate all that,
        as an entry alloca does: take a field's address before emitting its
        value.
        """
        built = self._built_values.get(id(value))
        if built is None or dest.type != built.slot.type or _in_packed_struct(dest):
            return False
        del self._built_values[id(value)]
        del self._built_slots[id(built.slot)]
        value.parent.instructions.remove(value)
        built.slot.parent.instructions.remove(built.slot)
        outer = self._built_slots.get(id(dest))
        for user in built.users:
            if user is not value:
                user.replace_usage(built.slot, dest)
                if isinstance(user, ir.GEPInstr):
                    user.pointer = dest   # what llvmlite prints for a GEP
                if outer is not None:
                    outer.users.append(user)
        return True

    def _drop_scopes_and_ret(self, val: ir.Value, exclude_var: Optional[str] = None) -> None:
        """`return val`: drop every scope, then `ret`.

        A value returned through the caller's slot goes there first. No drop
        can reach that slot, and the value is then the last thing emitted,
        so it needs no copy to outlive them."""
        returned = self._sret_type_of(self.current_fn)
        if returned is None or returned != val.type:
            self._emit_drop_for_all_scopes(exclude_var)
            self._emit_after_scope_drops()
            self.builder.ret(val)
            return
        self.builder.store_result(val, self.current_fn.args[0])
        self._emit_drop_for_all_scopes(exclude_var)
        self._emit_after_scope_drops()
        self.builder.ret_void()

    def _alloca_in_entry_block(self, ty: ir.Type, name: str) -> ir.AllocaInstr:
        """Allocate space in the entry block.

        All allocas should be in the entry block so they dominate all uses.
        This is required for mem2reg optimization and for correct drop handling.
        """
        entry_block = self.current_fn.entry_basic_block
        current_block = self.builder.block

        # Find position after existing allocas in entry block
        first_non_alloca = None
        for instr in entry_block.instructions:
            if not isinstance(instr, ir.AllocaInstr):
                first_non_alloca = instr
                break

        if first_non_alloca:
            self.builder.position_before(first_non_alloca)
        else:
            self.builder.position_at_end(entry_block)

        alloca = self.builder.alloca(ty, name=name)

        # Restore position
        self.builder.position_at_end(current_block)
        return alloca

    def _emit_drop_for_scope(self, drop_vars: List[Tuple[str, ir.AllocaInstr, rast.Type, int]],
                              exclude_var: Optional[str] = None):
        """Emit drop calls for variables in reverse declaration order.

        Uses drop flags to conditionally drop only variables that were actually
        initialized in this execution path.

        Args:
            drop_vars: List of (name, alloca, ritz_type, seq) tuples
            exclude_var: Variable name to skip (for return moves)
        """
        # Drop in reverse order (LIFO - last declared, first dropped). A
        # `defer`'s entry sits among them, so it runs in the same order.
        for name, alloca, ritz_type, _seq in reversed(drop_vars):
            if name == self._DEFER_ENTRY:
                self._emit_deferred(*alloca)
                continue
            if exclude_var and name == exclude_var:
                # Skip - this variable is being moved out (returned)
                continue
            self._emit_flagged_drop(name, alloca, ritz_type)

    # The name of a drop-scope entry that is a `defer`, not a binding: no
    # identifier can spell it. Its "alloca" is (DeferStmt, names snapshot).
    _DEFER_ENTRY = "<defer>"
    # The name -> binding maps a deferred statement resolves through.
    _DEFER_NAME_MAPS = ('locals', 'params', '_let_values', '_arm_values', '_arm_places',
                        '_let_drop_slots')

    def _register_defer(self, stmt: rast.DeferStmt) -> None:
        """`defer` (LANGUAGE_SPEC §13.7): nothing is evaluated here. Add an
        entry to the innermost block's drop scope, so the statement runs at
        every exit of that block (fallthrough, return, `?`, break and
        continue all walk the drop scopes), interleaved with its drops in
        reverse source order. The names in scope are snapshotted, so the
        statement means what it would at the `defer` even if a later binding
        shadows one of them."""
        snapshot = {m: dict(getattr(self, m)) for m in self._DEFER_NAME_MAPS}
        self._drop_seq += 1
        self.drop_scope_stack[-1].append(
            (self._DEFER_ENTRY, (stmt, snapshot), None, self._drop_seq))

    def _emit_deferred(self, stmt: rast.DeferStmt, snapshot) -> None:
        """Emit a deferred block at one exit, as its own block (its bindings
        and nested defers end with it)."""
        saved = {m: getattr(self, m) for m in self._DEFER_NAME_MAPS}
        for m, names in snapshot.items():
            setattr(self, m, dict(names))
        try:
            self._push_drop_scope()
            for s in stmt.body.stmts:
                if self._emit_stmt(s) is True or self.builder.block.is_terminated:
                    break
            self._leave_drop_scope()
        finally:
            for m, names in saved.items():
                setattr(self, m, names)

    def _emit_flagged_drop(self, name: str, alloca: ir.Value, ritz_type: rast.Type,
                           clear_flag: bool = False):
        """if (flag) drop(alloca). The flag is 0 until the binding is
        initialised and again once it has been moved from (_note_move).
        `clear_flag` also resets it, for reassignment's drop of the old
        value."""
        flag_alloca = self.drop_flags.get(id(alloca))
        field_flags = self.field_drop_flags.get(id(alloca))
        if flag_alloca is None:
            # No flag (shouldn't happen, but fall back to unconditional)
            self._emit_drop_glue(alloca, ritz_type, field_flags=field_flags)
            return
        flag_val = self.builder.load(flag_alloca, name=f"{name}.flag_check")
        drop_block = self.current_fn.append_basic_block(f"drop.{name}")
        cont_block = self.current_fn.append_basic_block(f"drop.{name}.cont")
        self.builder.cbranch(flag_val, drop_block, cont_block)
        self.builder.position_at_end(drop_block)
        self._emit_drop_glue(alloca, ritz_type, field_flags=field_flags)
        if clear_flag:
            self.builder.store(ir.Constant(self.i1, 0), flag_alloca)
        self.builder.branch(cont_block)
        self.builder.position_at_end(cont_block)

    def _emit_drop_glue(self, ptr: ir.Value, ritz_type: rast.Type,
                        field_flags: Optional[Dict[str, ir.AllocaInstr]] = None):
        """Drop the value at `ptr` (LANGUAGE_SPEC §13.6): its own `drop`
        first, if it has one, then its move-only parts: a struct's fields in
        declaration order (AGAST #2157), the payload of the variant an enum
        holds, an array's elements in index order and a tuple's elements in
        order (AGAST #2161). A struct field or tuple element with a flag in
        `field_flags`, which is keyed by path below `ptr`, drops only while
        that flag is set: it may have been moved out (AGAST #2171, #2232,
        #2244).
        """
        if not self.move_types.is_move_only(ritz_type):
            return
        while (isinstance(ritz_type, rast.NamedType) and not ritz_type.args
               and ritz_type.name in self.move_types.aliases):
            ritz_type = self.move_types.aliases[ritz_type.name]
        if not isinstance(ptr.type, ir.PointerType):
            return
        if isinstance(ritz_type, rast.ArrayType):
            self._emit_array_drop_glue(ptr, ritz_type)
            return
        if isinstance(ritz_type, rast.TupleType):
            if isinstance(ptr.type.pointee, ir.BaseStructType):
                for i, ety in enumerate(ritz_type.elements):
                    if i < len(ptr.type.pointee.elements) and self.move_types.is_move_only(ety):
                        eptr = self.builder.gep(ptr, [ir.Constant(self.i32, 0),
                                                      ir.Constant(self.i32, i)])
                        self._emit_part_drop(eptr, ety, str(i), field_flags)
            return
        drop_fn_name = self._get_drop_fn_name(ritz_type)
        if drop_fn_name and drop_fn_name in self.functions:
            fn, _ = self.functions[drop_fn_name]
            arg = ptr
            want = self._fn_param_types(fn)[0] if self._fn_param_types(fn) else None
            if want is not None and arg.type != want and isinstance(want, ir.PointerType):
                arg = self.builder.bitcast(arg, want)
            self.builder.call(fn, [arg])
        if not isinstance(ritz_type, rast.NamedType):
            return
        enum_entry = self._enum_entry_of_type(ptr.type.pointee)
        if enum_entry is not None:
            self._emit_enum_drop_glue(ptr, ritz_type, enum_entry)
            return
        struct_name = self._get_struct_name_from_type(ptr.type.pointee)
        if struct_name is None:
            return
        for fname, fty in self.move_types.struct_fields(ritz_type):
            if not self.move_types.is_move_only(fty):
                continue
            try:
                idx = self._get_struct_field_index(struct_name, fname)
            except (ValueError, KeyError):
                continue
            fptr = self.builder.gep(ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
            self._emit_part_drop(fptr, fty, fname, field_flags)

    def _emit_part_drop(self, ptr: ir.Value, ritz_type: rast.Type, part: str,
                        field_flags: Optional[Dict[str, ir.AllocaInstr]]):
        """Drop the struct field or tuple element `part` at `ptr`, while its
        flag in `field_flags` (keyed by path from its parent) is set."""
        flag = (field_flags or {}).get(part)
        below = self._flags_below(field_flags or {}, part)
        if flag is None:
            self._emit_drop_glue(ptr, ritz_type, field_flags=below)
            return
        drop_block = self.current_fn.append_basic_block(f"drop.field.{part}")
        cont_block = self.current_fn.append_basic_block(f"drop.field.{part}.cont")
        self.builder.cbranch(self.builder.load(flag), drop_block, cont_block)
        self.builder.position_at_end(drop_block)
        self._emit_drop_glue(ptr, ritz_type, field_flags=below)
        self.builder.branch(cont_block)
        self.builder.position_at_end(cont_block)

    def _emit_array_drop_glue(self, ptr: ir.Value, ritz_type: rast.ArrayType):
        """Drop `[N]T`'s elements in index order, in a loop (N may be large)."""
        if not isinstance(ptr.type.pointee, ir.ArrayType):
            return
        count = ptr.type.pointee.count
        if count == 0:
            return
        pre = self.builder.block
        head = self.current_fn.append_basic_block("drop.arr.head")
        body = self.current_fn.append_basic_block("drop.arr.body")
        done = self.current_fn.append_basic_block("drop.arr.done")
        self.builder.branch(head)
        self.builder.position_at_end(head)
        idx = self.builder.phi(self.i64, name="drop.arr.i")
        idx.add_incoming(ir.Constant(self.i64, 0), pre)
        more = self.builder.icmp_unsigned('<', idx, ir.Constant(self.i64, count))
        self.builder.cbranch(more, body, done)
        self.builder.position_at_end(body)
        eptr = self.builder.gep(ptr, [ir.Constant(self.i64, 0), idx])
        self._emit_drop_glue(eptr, ritz_type.inner)
        idx.add_incoming(self.builder.add(idx, ir.Constant(self.i64, 1)), self.builder.block)
        self.builder.branch(head)
        self.builder.position_at_end(done)

    def _emit_enum_drop_glue(self, ptr: ir.Value, ritz_type: rast.NamedType,
                             enum_entry):
        """Drop the move-only payload of the variant the enum at `ptr`
        holds: a switch on its tag, one case per variant with such a payload."""
        enum_name, variants = enum_entry
        # A specialisation's variants may still name the generic's parameters.
        generic = self.move_types.enums.get(ritz_type.name)
        subst = {}
        if generic is not None and generic.type_params and ritz_type.args:
            subst = dict(zip(generic.type_params, ritz_type.args))
        cases = []
        for tag, variant in enumerate(variants):
            ftys = [move_subst(t, subst) for t in variant.fields]
            if any(self.move_types.is_move_only(t) for t in ftys):
                cases.append((tag, variant, ftys))
        if not cases:
            return
        tag_val = self.builder.load(
            self.builder.gep(ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)]),
            name="drop.enum.tag")
        done = self.current_fn.append_basic_block("drop.enum.done")
        switch = self.builder.switch(tag_val, done)
        data_index = self._get_enum_data_index(enum_name)
        for tag, variant, ftys in cases:
            block = self.current_fn.append_basic_block(f"drop.enum.{variant.name}")
            switch.add_case(ir.Constant(self.i8, tag), block)
            self.builder.position_at_end(block)
            data_ptr = self.builder.gep(ptr, [ir.Constant(self.i32, 0),
                                              ir.Constant(self.i32, data_index)])
            offsets, _, _ = self._enum_variant_field_layout(variant)
            for off, fty in zip(offsets, ftys):
                if not self.move_types.is_move_only(fty):
                    continue
                fptr = self._enum_payload_at(data_ptr, off, self._ritz_type_to_llvm(fty))
                self._emit_drop_glue(fptr, fty)
            self.builder.branch(done)
        self.builder.position_at_end(done)

    def _emit_drop_for_all_scopes(self, exclude_var: Optional[str] = None):
        """Emit drop calls for all scopes (used before return).

        LANGUAGE_SPEC §13.6: a `return` drops what is live innermost first,
        bindings, `defer`s and pending temporaries together, newest first
        (AGAST #4304). They are held in two stacks, so each entry's
        registration sequence number decides: a binding declared after a
        pending temporary drops before it, as in Rust, and the value a
        `return make(1)` is evaluating drops before any binding of the
        enclosing statement. The `defer` entries take their place in the
        same order (§13.7).

        Args:
            exclude_var: Variable name to exclude from dropping (for return moves)
        """
        self._drop_innermost_first(self.drop_scope_stack, self._temp_frames,
                                   exclude_var)

    def _drop_innermost_first(self, scopes, frames,
                              exclude_var: Optional[str] = None) -> None:
        """Drop `scopes`' bindings and `defer`s and `frames`' pending
        temporaries together, newest first by registration sequence (§13.6,
        AGAST #4304): used by `return` (every scope) and `break` / `continue`
        (the scopes inside the loop, AGAST #4592)."""
        entries = [(seq, name, alloca, ritz_type, False)
                   for scope in scopes
                   for name, alloca, ritz_type, seq in scope]
        for frame in frames:
            entries.extend((seq, "tmp", slot, ty, True) for slot, _flag, ty, seq in frame)
        for _seq, name, alloca, ritz_type, is_temp in sorted(entries, key=lambda e: -e[0]):
            if is_temp:
                self._emit_flagged_drop("tmp", alloca, ritz_type, clear_flag=True)
                continue
            if name == self._DEFER_ENTRY:
                self._emit_deferred(*alloca)
                continue
            if exclude_var and name == exclude_var:
                # Skip - this variable is being moved out (returned)
                continue
            self._emit_flagged_drop(name, alloca, ritz_type)

    def _declare_extern(self, extern: rast.ExternFn) -> ir.Function:
        """Declare an external function in the LLVM module, so it can be
        linked with external object files."""
        param_types = [self._param_to_llvm_type(p) for p in extern.params]
        # A procedure has one lowering, extern or defined: the
        # i32 with a dummy return that _declare_function gives `fn f()`. A
        # module whose closure holds both `extern fn f()` (harland's
        # cycle-breaking externs) and `fn f()`'s body takes the first
        # declaration's type, so a `void` extern turned the body's
        # `ret i32 0` into invalid IR. The caller discards the i32, so a C
        # or asm `void` callee is still called correctly. `-> void` is the
        # same procedure: _ret_llvm lowers both spellings.
        ret_type = self._ret_llvm(extern.ret_type)

        fn_type = ir.FunctionType(ret_type, param_types)

        # Actually declare the extern function in the LLVM module
        # This allows linking with external assembly/object files.
        # extern_fns keeps the logical fn_type; the declaration is sret for a
        # large struct return, matching its definition.
        self._refuse_huge_byval(extern.params, param_types)   #
        fn = self._new_function(extern.name, ret_type, param_types, extern.callconv)
        fn.linkage = 'external'

        # Store for later reference - use tuple format (fn, fn_def) like regular functions
        # For extern fns, we use the ExternFn object as the "definition"
        self.extern_fns[extern.name] = (fn_type, extern)
        self.functions[extern.name] = (fn, extern)

        return fn

    def _inline_import(self, item: rast.Item) -> bool:
        """Is `item` an imported fn this module defines available_externally,
        so -O2 can inline it here?  (inline_import, AGAST #3585.)"""
        return inline_import(item, self._current_source_file)

    def _emits_definition(self, item: rast.Item) -> bool:
        """Does this module define `item`, its own or an inline import?"""
        return emits_definition(item, self._current_source_file, self._cached_fn_names)

    def _emit_inline_import(self, fn_def: rast.FnDef) -> None:
        """Define imported `fn_def` `available_externally` (AGAST #3585): a
        body for the optimiser only.  The defining module still emits the
        symbol, so a call -O2 doesn't inline (or -O0) links to that.  No
        debug info: its DISubprogram belongs to the defining module's."""
        self.current_di_scope = None
        fn = self._emit_function_body(fn_def)
        fn.linkage = 'available_externally'

    def _note_instance_callee(self, fn_def: object) -> None:
        """A monomorphised instance calls free `fn_def`; this object defines
        it.

        An instance is emitted in the file that instantiates it, and its
        free calls name what its *defining* module imports -- which the
        consumer need not import, and whose object the consumer's link need
        not contain.  A generic that copies bytes calls `ritzlib.str`'s
        `memcpy`, and the file that instantiates it need not import
        `ritzlib.str`.  So a callee whose body is self-contained
        (module_interface.body_is_self_contained) is defined here too,
        `linkonce_odr` (the defining object's strong copy wins when it is
        linked; a lone .ll still links).  A callee that calls or reads its
        own module's names stays external: its module's object must be
        linked, as for any import.

        Only a standalone runtime-linked compile does this.  A
        `--no-runtime` object and a test, fuzz or bench harness are linked
        with every import's object, so their IR stays lean.
        """
        if (not self._emitting_instance or self.no_runtime
                or self._current_source_file is None
                or self.test_mode or self.fuzz_mode or self.bench_mode
                or not isinstance(fn_def, rast.FnDef)):
            return
        if (getattr(fn_def, 'is_decl', False)
                or getattr(fn_def, 'is_monomorphized', False)
                or getattr(fn_def, 'generated', False)
                or getattr(fn_def, 'is_extern', False)
                or getattr(fn_def, 'is_async', False)
                or fn_def.name.endswith('$poll')):
            return
        source = getattr(fn_def, 'source_file', None)
        if (not source or source.startswith('<')
                or self._same_file(source, self._current_source_file)):
            return
        # An [[inline]] import already has a body here, available_externally.
        if self._inline_import(fn_def) or fn_def.name in self._cached_fn_names:
            return
        self._instance_callees.setdefault(fn_def.name, fn_def)

    @staticmethod
    def _same_file(a: Optional[str], b: Optional[str]) -> bool:
        if not a or not b:
            return False
        return os.path.realpath(a) == os.path.realpath(b)

    def _callee_with_body(self, fn_def: rast.FnDef) -> Optional[rast.FnDef]:
        """`fn_def` with its body, parsed from its source when the interface
        cache stripped it.

        A non-generic, non-inline import arrives as a declaration: its body
        is not in the importer's IR (module_interface).  Whether an entry
        was stripped depends on the interface-cache state, so the callee's
        own source is the one body that is always available.
        """
        body = getattr(fn_def, 'body', None)
        if body is not None and (body.stmts or body.expr is not None):
            return fn_def
        source = getattr(fn_def, 'source_file', None)
        if not source:
            return None
        module = self._callee_sources.get(source)
        if module is None:
            try:
                module = module_interface.parse_source(
                    Path(source).read_text(), source)
            except OSError:
                return None   # gone since the import resolved; the link says so
            self._callee_sources[source] = module
        for item in module.items:
            if not (isinstance(item, rast.FnDef) and item.name == fn_def.name):
                continue
            if getattr(item, 'is_async', False):
                continue   # a state machine, transformed elsewhere
            # Another OS's variant of the same name (import_resolver.target_key
            # keeps one per target; the source parse has them all).
            if (item.get_attr_value('target_os'), item.get_attr_value('target_arch')) \
                    != (fn_def.get_attr_value('target_os'), fn_def.get_attr_value('target_arch')):
                continue
            return item
        return None

    def _emit_instance_callees(self) -> None:
        """Define the free fns recorded by `_note_instance_callee`."""
        was_instance = self._emitting_instance
        self._emitting_instance = False
        try:
            for fn_def in self._instance_callees.values():
                full = self._callee_with_body(fn_def)
                if full is None or not module_interface.body_is_self_contained(full):
                    continue
                fn = self._emit_function_body(full)
                fn.linkage = 'linkonce_odr'
        finally:
            self._emitting_instance = was_instance

    def _should_emit_body(self, item: rast.Item) -> bool:
        """Does this module emit `item`'s body (defines_body)?  Not a fn
        whose cached IR is spliced in afterwards (_cached_fn_names)."""
        return defines_body(item, self._current_source_file, self._cached_fn_names)

    def _check_private_call(self, callee_def, display: str, span) -> None:
        """AGAST #3418 (LARB R45a, #3413): a call to a fn or method declared
        without `pub` in another file is an error at the call (§15.2: an
        import brings in only `pub` items). #3416 made it a warning while
        the corpus was migrated (#3414, #3415, #3417).

        The caller's file is the call's own span, not the fn being emitted:
        a monomorph instance of another file's generic is emitted here but
        its calls are that file's. Not checked: `extern fn` (an ExternFn,
        not a FnDef) and `fn .. = extern` (declarations of a symbol defined
        elsewhere), monomorph instances and compiler-generated fns (no
        declaration of their own to mark), and a callee whose file isn't
        known. A note line gives the declaration: a basename alone is
        ambiguous across packages.

        An async fn's poll fn (`fetch$poll`) has no source position of its
        own (async_transform_v2's dummy span): it is unchecked, so a private
        async fn is refused once, at the call of `fetch` -- its constructor,
        which keeps the declaration's span -- as ritz1 does (#3925)."""
        callee_def = getattr(callee_def, 'declared_method', callee_def)
        if (callee_def is None or span is None
                or not isinstance(callee_def, rast.FnDef)
                or callee_def.is_pub
                or getattr(callee_def, 'is_decl', False)
                or getattr(callee_def, 'is_monomorphized', False)
                or (getattr(callee_def, 'generated', False) and not callee_def.boxes_future)
                or callee_def.span is None
                or not isinstance(callee_def.span.file, str)):
            return
        # An import carries `source_file`; this file's own fns don't, and
        # their span names the file.
        callee_file = (getattr(callee_def, 'source_file', None)
                       or getattr(callee_def.span, 'file', None))
        if (not callee_file or callee_file.startswith('<')
                or not span.file or span.file.startswith('<')):
            return
        if os.path.realpath(callee_file) == os.path.realpath(span.file):
            return
        message = (f"`{display}` is private to "
                   f"{os.path.basename(callee_file)}; mark it `pub` (#3413)")
        decl = callee_def.span
        if not decl.file.startswith('<'):
            message += (f"\n{callee_file}:{decl.line}:{decl.column}: note: "
                        f"`{display}` is declared here")
        raise EmitError(message, span)

    def _declare_function(self, fn_def: rast.FnDef) -> ir.Function:
        """Declare a function (create signature, register in functions dict).

        This is the first pass - declares all functions so they can be called
        from any other function regardless of source order.
        """
        # Skip if already declared (can happen with consolidated modules)
        if fn_def.name in self.functions:
            return self.functions[fn_def.name][0]

        # Build function type - use _param_to_llvm_type for RERITZ Borrow support
        param_types = [self._param_to_llvm_type(p) for p in fn_def.params]
        ret_type = self._ret_llvm(fn_def.ret_type)

        self._refuse_huge_byval(fn_def.params, param_types)   #
        # large struct returns become an sret parameter.
        fn = self._new_function(fn_def.name, ret_type, param_types,
                                fn_def.get_attr_value('callconv'))

        # Set linkage: non-pub functions get internal linkage (not visible to linker)
        # This prevents symbol collisions when linking multiple modules
        # Exception: 'main' always needs external linkage so runtime _start can call it
        # Exception: When no_runtime is set (separate compilation), all functions are external
        #            since other modules may need to call them
        # A `pub` impl method is exported as a `pub fn` is: its copy's
        # `declared_method` holds the visibility.  ritzlib's
        # `impl String` is called from other objects, and ritz1
        # already exports impl methods.
        #
        # in separate compilation a private free fn keeps its
        # external linkage but its symbol carries its defining file (below):
        # two files' private `be16`s are two symbols, not one defined twice.
        # Internal linkage was the tempting fix and is wrong: a generic's
        # instance is emitted in the object of the file that instantiates it,
        # and its body may call its own module's private helper, which is in
        # that module's object.  Moving the symbol keeps the
        # call resolvable.  A method's symbol carries its defining file too
        # (_method_symbol): two unrelated types of one name may
        # both define `m`, and a trait impl's method is called from other
        # objects without `pub` (Drop's drop at another file's scope end).
        is_pub = fn_def.is_pub or getattr(
            getattr(fn_def, 'declared_method', None), 'is_pub', False)
        # An [[export]] fn's symbol is its bare name, `pub` or not (§17.9).
        is_pub = is_pub or fn_def.has_attr('export')
        #
        # a runtime-linked compile (a test file's harness) keeps
        # its own private fns internal, but one it only declares (another
        # file's, called by that file's generic's instance emitted here) is
        # defined by that file's `--no-runtime` object under its file's
        # symbol, so it is declared under that symbol too.
        if getattr(self, 'no_runtime', False):
            if self._private_free(fn_def, is_pub):
                fn.name = self._symbol_name(fn_def)
        elif not is_pub and fn_def.name != 'main' and self._should_emit_body(fn_def):
            fn.linkage = 'internal'
        elif self._private_free(fn_def, is_pub):
            fn.name = self._symbol_name(fn_def)
        # A twin type renamed in this module (`Box__<hash>`,
        # import_resolver._settle_type_twins) keeps its methods' original
        # type name in the symbol; `_process_impl` built it with
        # _method_symbol, which reads `declared_method.symbol_type`.

        # Create DISubprogram for debug info (only for functions we'll define, not declarations)
        if self.emit_debug and self.di_file and self._should_emit_body(fn_def):
            # Get line from span if available
            span = getattr(fn_def, 'span', None)
            line = span.line if span else 1
            di_sp = self.module.add_debug_info('DISubprogram', {
                'name': fn_def.name,
                'file': self.di_file,
                'line': line,
                'scopeLine': line,
                'type': self.di_subroutine_type,
                'isLocal': False,
                'isDefinition': True,
                'unit': self.di_compile_unit,
            }, is_distinct=True)
            self.di_subprograms[fn_def.name] = di_sp
            fn.set_metadata('dbg', di_sp)

        # Add inline attributes if specified.
        # [[naked]] implies noinline (as clang does): the body is asm that does
        # its own `ret`, followed by `unreachable`. Inlined (-O2), that `ret`
        # returns from the caller and the code after the call is deleted as
        # unreachable. Inline hints are ignored on a naked fn.
        if fn_def.has_attr('naked'):
            fn.attributes.add('noinline')
        elif fn_def.has_attr('inline'):
            fn.attributes.add('inlinehint')
        elif fn_def.has_attr('always_inline'):
            fn.attributes.add('alwaysinline')
        elif fn_def.has_attr('noinline'):
            fn.attributes.add('noinline')

        # [[naked]] functions have no prologue/epilogue - useful for interrupt handlers
        # and low-level kernel code that manages its own stack frame
        if fn_def.has_attr('naked'):
            fn.attributes.add('naked')

        # For freestanding targets (kernel mode), disable the red zone:
        # interrupts would clobber it.  The stack protector is off unless
        # --stack-protector asks for it (_add_stack_protector).
        if self.is_freestanding:
            fn.attributes.add('noredzone')

        # Register function so it can be called from any function body
        self.functions[fn_def.name] = (fn, fn_def)
        return fn

    @staticmethod
    def _private_free(fn_def: rast.FnDef, is_pub: bool) -> bool:
        """A private fn of a file, not a method, a generic's instance or a
        generated fn: one whose symbol carries its file (AGAST #1858)."""
        file = getattr(fn_def, 'source_file', None) or ''
        return (not is_pub
                and fn_def.name != 'main'
                and getattr(fn_def, 'declared_method', None) is None
                and not getattr(fn_def, 'generated', False)
                and not getattr(fn_def, 'is_monomorphized', False)
                and not fn_def.is_decl
                and file != '' and not file.startswith('<'))

    @staticmethod
    def _symbol_name(fn_def: rast.FnDef) -> str:
        """A private fn's symbol: its name and its defining file's hash, so
        two files' `be16`s are two symbols (AGAST #1858).  The path is
        resolved, as the file's own compile and every importer see it, and
        hashed relative to its checkout (symbol_file_key, AGAST #4626).

        A fn renamed in this compile keeps the symbol its written name gives
        (`original_fn_name`), so importers, which compute it from the name
        they read, agree (import_resolver._rename_private_fn, #5627)."""
        name = getattr(fn_def, 'original_fn_name', None) or fn_def.name
        digest = hashlib.sha256(
            symbol_file_key(fn_def.source_file).encode()).hexdigest()[:8]
        return f"{name}__{digest}"

    def _method_symbol(self, type_name: str, method: rast.FnDef) -> str:
        """`Type_method`, with the type declaration's hash when the type is
        not a generic instance (AGAST #5484).

        Separate objects of two modules may each define a type of one name
        with a method of one name -- ssh.wire.Writer and ritzlib.fmt.Writer
        both have `len` -- and the two methods are unrelated.  The hash
        keeps their symbols apart.  It is the type declaration's token hash
        (`decl_key`), not its file's: a declaration-only `= extern` header
        reproduces the declaration, so it names the defining module's symbol
        without knowing where that module lives.  A generic instance's name
        already carries its type arguments and its symbol is the one its own
        object defines.  `symbol_type` is the name a renamed twin kept
        (import_resolver._rename_type, AGAST #4609)."""
        base = getattr(method, 'symbol_type', None) or type_name
        if '$' in base:
            return f"{base}_{method.name}"
        key = self.type_decl_keys.get(type_name)
        if not key:
            key = self.type_decl_keys.get(base)
        if not key:
            return f"{base}_{method.name}"
        return f"{base}_{method.name}__{key:016x}"

    def _method_call_name(self, type_name: str, method_name: str) -> str:
        """The symbol a method call `type_name.method_name(..)` names, as
        _process_impl registered it."""
        return self.method_lookup.get(
            (type_name, method_name), f"{type_name}_{method_name}")

    def _set_debug_loc(self, node) -> None:
        """Set debug location on current builder position from AST node.

        If the node has a span with line/column info, creates a DILocation
        and attaches it to subsequent instructions.
        """
        if not self.emit_debug or not self.current_di_scope:
            return

        # Get line/column from span (preferred) or direct attributes (fallback)
        span = getattr(node, 'span', None)
        if span:
            line = span.line
            col = span.column
        else:
            line = getattr(node, 'line', 0)
            col = getattr(node, 'column', 0) or getattr(node, 'col', 0)

        if line > 0:
            di_loc = self.module.add_debug_info('DILocation', {
                'line': line,
                'column': col if col > 0 else 1,
                'scope': self.current_di_scope,
            })
            self.builder.debug_metadata = di_loc

    def _emit_function_body(self, fn_def: rast.FnDef) -> ir.Function:
        """Emit a function body (second pass, after all functions declared).

        `ritz_types` is snapshotted and restored around the body: unlike
        `locals`/`params` (cleared below), it also carries module-level
        entries, so it cannot simply be cleared — but function-local binding
        types must not leak into later functions. A reused name whose fresh
        inference misses would otherwise dispatch against the *previous*
        function's type (AGAST #1321: `let metrics = font.metrics()` in one
        test, `let metrics = font.glyph_metrics(0)` in the next).
        """
        saved_ritz_types = dict(self.ritz_types)
        saved_instance = self._emitting_instance
        self._emit_span = getattr(fn_def, 'span', None)
        try:
            fn = self._emit_function_body_inner(fn_def)
        except EmitError as error:
            # An instance's error names where it was instantiated.
            raise add_notes(error, fn_def)
        finally:
            self.ritz_types = saved_ritz_types
            self._emitting_instance = saved_instance
            self._emit_span = None
        err = frame_too_large(fn_source_name(fn_def), fn)
        if err is not None:
            raise err
        if getattr(self, 'edge_counters', False):
            self._instrument_edge_counters(fn, fn_def)
        return fn

    def _emit_function_body_inner(self, fn_def: rast.FnDef) -> ir.Function:
        fn, _ = self.functions[fn_def.name]
        ret_type = self._ret_llvm(fn_def.ret_type)

        # A generic's instance is emitted in every object that uses it, so
        # each object's copy is its own: internal.  It was
        # linkonce_odr, one copy kept for the program, but its name says
        # only which type *name* it is for: two types `Box` of two files
        # (§15.3) each have a `pick$Box`, and the linker kept one for both.
        if getattr(fn_def, 'is_monomorphized', False):
            fn.linkage = 'internal'
        # A compiler-generated fn (`E.from`, LANGUAGE_SPEC §10.4) is defined
        # in every module that declares or imports E (defines_body): each
        # object's own copy, internal, as an instance's.  It
        # was weak_odr, one body kept for every enum of its name.
        elif getattr(fn_def, 'generated', False):
            fn.linkage = 'internal'

        self.current_fn = fn
        self._emitting_instance = bool(getattr(fn_def, 'is_monomorphized', False))

        # Set current debug scope
        if self.emit_debug and fn_def.name in self.di_subprograms:
            self.current_di_scope = self.di_subprograms[fn_def.name]

        # Create entry block
        block = fn.append_basic_block(name="entry")
        self.builder = _SretAwareBuilder(block, self)

        # Reset state
        self._built_slots.clear()
        self._built_values.clear()
        self.locals.clear()
        self.params.clear()
        self._mut_borrow_args.clear()
        self._let_slots.clear()
        self._let_values.clear()
        self._arm_values.clear()
        self._arm_places.clear()
        # The marks are on nodes an instance shares with every other
        # instance of its generic fn: `T` is f32 in one and i64 in the next.
        self._float_slot_ids.clear()
        self._scan_let_addresses(fn_def.body)
        self.has_returned = False
        self.current_fn_def = fn_def
        self.in_test_fn = fn_def.has_attr('test')
        self.in_test_helper = fn_def.has_attr('test_helper')
        self.drop_scope_stack.clear()  # Clear drop scopes from previous function
        self.drop_flags.clear()  # Clear drop flags from previous function
        self.field_drop_flags.clear()
        self._let_drop_slots.clear()
        self._let_drop_saved.clear()
        self._loop_drop_depth.clear()
        self._loop_temp_depth.clear()
        self._temp_frames.clear()
        self._late_moves.clear()
        self._held_operands.clear()
        self._drop_seq = 0
        self.simd_expected_type = None  # Clear SIMD type context from previous function
        self.expected_ritz_type = None  # Expected Ritz type of the value being emitted
        self._literal_ctx_nodes = set()  # BinOps consumed at that type

        # [[naked]] functions have special semantics:
        # - No prologue/epilogue generated by LLVM
        # - Cannot access parameters through LLVM IR (must use asm directly)
        # - Body must be inline asm followed by unreachable
        if fn_def.has_attr('naked'):
            # For naked functions, emit ONLY the inline asm statements
            # Parameters exist for type-checking but are not usable as LLVM values
            for stmt in fn_def.body.stmts:
                if isinstance(stmt, rast.AsmStmt):
                    self._emit_asm(stmt)
                # Skip other statements - naked functions can only contain asm

            # Naked functions must end with unreachable (the asm must handle return)
            if not self.builder.block.is_terminated:
                self.builder.unreachable()
            return fn

        # Push function-level drop scope
        self._push_drop_scope()

        # Set up parameters - allocate them like locals so they can be mutated
        # Get function line number for parameter debug info
        fn_span = getattr(fn_def, 'span', None)
        fn_line = fn_span.line if fn_span else 1

        byval = self._byval_params_of(fn)
        for idx, (arg, param) in enumerate(zip(self._fn_value_args(fn), fn_def.params)):
            arg.name = f"{param.name}.arg"

            # Check if parameter is a reference type or mutable borrow
            is_mutable_borrow = hasattr(param, 'borrow') and param.borrow == rast.Borrow.MUTABLE
            is_ref_type = isinstance(param.type, rast.RefType)

            if idx in byval:
                # a large by-value struct arrives `byval`: `arg`
                # points at the callee's own copy, so it IS the param's slot.
                # No alloca, and no first-class `store %T %arg`.
                self.locals[param.name] = (arg, byval[idx])
                self.ritz_types[param.name] = param.type
                self._register_drop_variable(param.name, arg, param.type)
                self._mark_drop_variable_initialized(arg)
                self._emit_dbg_declare(arg, param.name, param.type, fn_line)
            elif is_mutable_borrow:
                # :& borrow: arg is *T where T is param.type
                # Store in locals so `x = val` assignments work (load/store through pointer)
                # The arg IS the alloca-like storage (a pointer passed from caller)
                self.locals[param.name] = (arg, arg.type.pointee)
                self._mut_borrow_args[param.name] = arg
                self.ritz_types[param.name] = param.type
                # Don't register for Drop - borrowed values are not owned
                self._emit_dbg_declare(arg, param.name, param.type, fn_line)
            elif is_ref_type:
                # @T or @&T: arg is already *T (pointer), and the TYPE is RefType
                # Store in params so `x` expression returns the pointer value
                self.params[param.name] = (arg, arg.type)
                self.ritz_types[param.name] = param.type
                # Don't register for Drop - borrowed values are not owned
                self._emit_dbg_declare(arg, param.name, param.type, fn_line)
            else:
                # Moved/value parameter: allocate storage like before
                alloca = self.builder.alloca(arg.type, name=param.name)
                self.builder.store(arg, alloca)
                self.locals[param.name] = (alloca, arg.type)
                # Store Ritz type for enum/union detection in match expressions
                self.ritz_types[param.name] = param.type
                # Register parameter for Drop if it has a Drop impl
                self._register_drop_variable(param.name, alloca, param.type)
                # Parameters are always initialized on entry
                self._mark_drop_variable_initialized(alloca)
                # Emit debug info for parameter
                self._emit_dbg_declare(alloca, param.name, param.type, fn_line)

        # Emit body (Block contains stmts and optional trailing expr)
        last_val = None
        for stmt in fn_def.body.stmts:
            result = self._emit_stmt(stmt)
            if result is True:  # Block terminated
                break

        # Handle trailing expression and implicit return
        if not self.has_returned and not self.builder.block.is_terminated:
            self._reject_missing_tail_value(fn_def)
            if fn_def.body.expr:
                # A fn that returns nothing discards its tail.
                if fn_def.ret_type is None:
                    self._reject_discarded_tail(fn_def.body.expr)
                # operands in the tail are consumed even though
                # the tail itself is not treated as one (the tail carve-out,
                # hence consumed=False). The tail is no statement, so
                # `_reject_valueless_if` never sees it.
                offender = self._find_valueless_if(fn_def.body.expr, consumed=False)
                if offender is not None:
                    self._raise_valueless_if(offender, fn_def.body.expr)
                self._record_used_arms(fn_def.body.expr, False)
                if self._declares_value(fn_def):
                    self._tail_merge_ids |= self._float_tail_ids(fn_def.body.expr)
                # Check if we're returning a local variable - it should be moved, not dropped
                exclude_var = None
                # A procedure's tail binding isn't returned: it stays owned
                # and drops with its scope.
                if fn_def.ret_type is not None and isinstance(fn_def.body.expr, rast.Ident):
                    var_name = fn_def.body.expr.name
                    if var_name in self.locals:
                        # This is a local variable being returned - treat as move
                        exclude_var = var_name

                # Set debug location for trailing expression
                self._set_debug_loc(fn_def.body.expr)
                # If the trailing expression is a bare enum variant constructor
                # (e.g. `Ok(data)`), resolve which monomorphized enum the
                # function's return type refers to, so we use the right
                # specialization instead of an arbitrary one from variant_to_enum.
                expected_enum_name = self._resolve_enum_type_name(fn_def.ret_type, ret_type)
                self._procedure_calls = set()
                # The tail's temporaries (and a procedure's tail value, which
                # goes nowhere) drop at the `ret`, before the
                # defers: this frame is registered last, and
                # _emit_drop_for_all_scopes drops what is live newest first
                # (§13.6 then §13.7).  The frame is
                # cleared with the fn's state (`_temp_frames.clear()`).
                self._temp_frames.append([])
                self._literal_into_slot(fn_def.ret_type, fn_def.body.expr)
                self._float_slot(fn_def.ret_type, fn_def.body.expr)
                # the tail lands in the fn's return slot (§13),
                # so `Span.empty()` there takes its T from `-> Span<T>`, as
                # after `return`.  A procedure's tail lands nowhere.
                saved_tail_expected = self.expected_ritz_type
                self.expected_ritz_type = fn_def.ret_type
                try:
                    if (not self._declares_value(fn_def)
                            and isinstance(fn_def.body.expr, (rast.If, rast.Match))):
                        # A procedure's tail if/else or match is a statement.
                        last_val = self._emit_unread(fn_def.body.expr)
                        if last_val is None or has_no_value(last_val):
                            last_val = ir.Constant(self.i32, 0)
                    elif self._is_range_index(fn_def.body.expr):
                        # a Vec slice as a `-> Span<T>` tail is
                        # a view, as after `return`.
                        last_val = self._emit_for_slot(fn_def.body.expr, fn_def.ret_type)
                    else:
                        # the tail is a `return`, so it gets the
                        # literal context a `return` gets: `8 << (k & 3)` in a
                        # `-> i32` fn shifts at i32 either way.
                        with self._int_slot_context(fn_def.ret_type, fn_def.body.expr):
                            last_val = self._emit_into_array_slot(
                                fn_def.body.expr, fn_def.ret_type,
                                lambda tail: self._emit_expr_with_expected_enum(tail, expected_enum_name))
                finally:
                    self.expected_ritz_type = saved_tail_expected
                self._reject_missing_tail_value(
                    fn_def, lambda e: id(e) in self._procedure_calls)
                # every arm of the tail left by `return` (`0 =>
                # return A.V(7)`), so we sit in its dead merge block and the
                # tail's value is the match's dummy `i32 0`.  Converting that
                # to a data-carrying enum emitted `ret i32 0` in a `-> A` fn.
                # Nothing reaches here: end the block as the `elif` below does.
                if self.has_returned and not self.builder.block.is_terminated:
                    self.builder.unreachable()
                    return fn
                # A tail that stopped the program (`unreachable()`) ended
                # its block: there is nothing to return.
                if self.builder.block.is_terminated and last_val is ir.Undefined:
                    return fn
                # A tail that yields no value at all (ir.Undefined): a match
                # used as a statement, whose arms are assignments/`pass`. That
                # is legal ONLY in a procedure, where the tail runs for effect
                # — a fn with a declared return type must actually produce one.
                # Handled here rather than by giving the match a dummy `i32 0`,
                # because only this site knows whether the value is wanted:
                # the dummy made an ill-typed `let v = match ...` in VALUE
                # position compile clean and silently evaluate to 0.
                # A procedure tail is the exception;
                # see test_match_mixed_type_arms.py for both directions.
                if has_no_value(last_val):
                    if fn_def.ret_type is not None and isinstance(last_val, NoValue):
                        raise last_val.why or MatchHasNoValue(last_val.span)  #
                    if fn_def.ret_type is not None:
                        raise EmitError(
                            f"function '{fn_source_name(fn_def)}' declares a return type "
                            f"but its trailing expression produces no value "
                            f"(match arms have irreconcilable types, or are "
                            f"statements)",
                            getattr(fn_def.body.expr, 'span', None))
                    self._emit_drop_for_all_scopes(exclude_var)
                    self.builder.ret(ir.Constant(ret_type, 0))
                    return fn
                if self._declares_value(fn_def):
                    self._reject_enum_as_int(
                        last_val, ret_type, fn_def.ret_type,
                        getattr(fn_def.body.expr, 'span', None))
                    self._reject_struct_as_int(
                        last_val, ret_type, fn_def.ret_type, fn_def.body.expr,
                        getattr(fn_def.body.expr, 'span', None))
                    self._reject_another_struct_return(
                        last_val, ret_type, getattr(fn_def.body.expr, 'span', None))
                    self._check_return_narrowing(
                        fn_def.body.expr, last_val, ret_type, fn_def.ret_type)
                # A procedure's tail is discarded (LANGUAGE_SPEC §5.1, LARB
                # R69): a bool there (a call, or a statement match whose arms
                # store one beside `_ => pass`) isn't converted into the
                # dummy return, which refused it as "bool as an integer".
                if not self._declares_value(fn_def) and last_val.type == self.i1:
                    self._emit_drop_for_all_scopes(exclude_var)
                    self.builder.ret(ir.Constant(ret_type, 0))
                    return fn
                # `-> f64` with tail `p` emitted `ret double %p`.
                self._reject_pointer_into_float(last_val, ret_type, fn_def.body.expr)
                last_val = self._convert_type(last_val, ret_type, fn_def.body.expr)
                # A fn with no declared return type is a procedure: its tail
                # expression is evaluated for effect only. _convert_type
                # silently no-ops on aggregates, so without this check a
                # struct-valued tail (e.g. `self.entries.pop()`) would be emitted
                # as `ret %Struct` in an i32 function — invalid IR.
                if not self._declares_value(fn_def) and last_val.type != ret_type:
                    self._emit_drop_for_all_scopes(exclude_var)
                    self.builder.ret(ir.Constant(ret_type, 0))
                else:
                    # Emit drops before returning (excluding moved variable)
                    self._drop_scopes_and_ret(last_val, exclude_var)
            else:
                # Emit drops before implicit return
                self._emit_drop_for_all_scopes()
                self.builder.ret(self._zero_constant(ret_type))
        elif not self.builder.block.is_terminated:
            # Every path already returned: an `if`/`else` or `match` whose
            # arms all diverge leaves us in its dead merge block, perhaps
            # holding dead statements. Nothing reaches it, but LLVM needs a
            # terminator.
            self.builder.unreachable()

        return fn

    @staticmethod
    def _ends_in_pass(body) -> bool:
        """An arm whose value is the no-op `pass` (AGAST #3491): see _fill_pass_arms."""
        while isinstance(body, rast.Block) and body.expr is not None:
            body = body.expr
        return rast.is_noop_pass(body)

    def _ends_in_procedure_call(self, body) -> bool:
        """An arm whose tail calls a procedure (AGAST #4911): it has no value,
        as a `pass` arm has none.  Its dummy i32 was merged with the other
        arms', so `x => v.push(1)` (a bool) beside `_ => v.clear()` was
        refused as an integer used as bool.  A used one is refused where the
        call resolves (_resolved_to_procedure, #2046), so only a statement
        arm gets here.  Valid once the arm is emitted: the call is recorded
        then."""
        while isinstance(body, rast.Block) and body.expr is not None:
            body = body.expr
        return id(body) in self._procedure_calls

    def _arm_has_no_value(self, body) -> bool:
        """A `pass` arm, a procedure-call arm, or one ending in an `if` with
        no `else` (AGAST #4911: its block's dummy i32 beside a bool arm was
        refused as an integer used as bool): see _fill_pass_arms.  So is one
        ending in an `if`/`else` neither of whose branches has a value (a
        branch of statements only has none), or in a `match` none of whose
        arms has one (AGAST #5029: Buddhafinger's
        `Key.Enter => if p ... run_search(..) else ... if c ...` beside
        `Key.Tab => ed.cmdline.push('\\t')`, a bool).  So is an arm that
        assigns: an assignment is a statement (AGAST #5493: rdb's
        `SetFile => m.file = ..` beside `NegateStmt => m.is_stmt = ..`)."""
        tail = body
        while isinstance(tail, rast.Block) and tail.expr is not None:
            tail = tail.expr
        if isinstance(tail, rast.AssignExpr):
            return True
        if isinstance(tail, rast.If):
            if tail.else_block is None:
                return True
            return (self._branch_has_no_value(tail.then_block)
                    and self._branch_has_no_value(tail.else_block))
        if isinstance(tail, rast.Match) and tail.arms:
            # A statement match: none of its arms has a value either.
            return all(self._arm_has_no_value(arm.body) for arm in tail.arms)
        return self._ends_in_pass(body) or self._ends_in_procedure_call(body)

    def _branch_has_no_value(self, block) -> bool:
        """An `if` branch with no value: statements only, or a tail that
        `_arm_has_no_value` says has none."""
        if isinstance(block, rast.Block) and block.expr is None:
            return True
        return self._arm_has_no_value(block)

    def _fill_pass_arms(self, arm_values: list) -> list:
        """A `pass` arm's dummy takes the other arms' type (AGAST #3491).

        A `pass` arm has no value, so its match is a statement: a used one
        is refused where the `pass` is emitted (PASS_HAS_NO_VALUE).  Its
        dummy was an i32 0, so `_ => pass` beside arms storing a bool (R64's
        fix for `_ => 0`) was refused as an integer used as bool.  Now it's
        the zero of the first other arm's type, and an all-`pass` match keeps
        the i32 0.  The match still has a value of that type, which a
        statement `if` chain around it reads (79_ritzlib_json)."""
        typed = [v for v in arm_values
                 if v is not _PASS_ARM and not has_no_value(v) and hasattr(v, 'type')]
        ty = typed[0].type if typed else self.i32
        return [ir.Constant(ty, None) if v is _PASS_ARM else v for v in arm_values]

    @staticmethod
    def _declares_value(fn_def: Optional[rast.FnDef]) -> bool:
        """`fn_def` has a return type, and it is not spelled `-> void`."""
        return fn_def is not None and LLVMEmitter._ret_is_a_value(fn_def.ret_type)

    @staticmethod
    def _ret_is_a_value(declared: rast.Type | None) -> bool:
        """A return type that yields a value: present, and not `void`.

        Shared by a fn's declaration and a fn-pointer type (AGAST #3286),
        so `fn(i64) -> void` is a procedure exactly as `fn(i64)` is."""
        return declared is not None and not (
            isinstance(declared, rast.NamedType) and declared.name == 'void')

    def _ret_llvm(self, declared: rast.Type | None) -> ir.Type:
        """The LLVM return type of a fn or extern declaring `declared`.

        A procedure (no return type, or `-> void`) is `i32` with a dummy
        return, one lowering for both spellings and both an `extern fn` and
        a definition (AGAST #4625, #4652): `void` alone lowers to `i8`, so
        `extern fn f() -> void` beside `fn f()` mismatched."""
        if not self._ret_is_a_value(declared):
            return self.i32
        return self._ritz_type_to_llvm(declared)

    @staticmethod
    def _is_procedure(fn_def: Optional[rast.FnDef]) -> bool:
        """A fn that yields no value: no return type, or `-> void` (#2246)."""
        return fn_def is not None and not LLVMEmitter._declares_value(fn_def)

    def _resolved_to_procedure(self, call: rast.Expr, name: Optional[str]) -> None:
        """`call` resolved to a procedure, as only its emission can tell.

        Before emission a callee is a name, and the name may be a local fn
        pointer that shadows the fn (AGAST #2246), or a receiver's method
        (#2237). So every check of a procedure call is made here: its value
        used (#2255), a used `match`/`if` arm (#2046, #2256), and a tail,
        through `_procedure_calls` (#1429).
        """
        self._procedure_calls.add(id(call))
        self._reject_procedure_value(call, name)
        if id(call) in self._used_arms:
            self._raise_void_arm(call)

    def _reject_missing_tail_value(self, fn_def: rast.FnDef,
                                   yields_nothing=lambda expr: False) -> None:
        """A fn with a declared return type must not reach its end valueless.

        AGAST #1429. This keys off the declared type and not off the absence
        of a phi: a procedure's tail runs for effect, so ending in a guard or
        an if/else of assignments stays legal there (`-> void` declares no
        value either). Without this check the fallthrough returns a zero the
        source never wrote.

        This runs twice (AGAST #2237). The first pass is before the tail is
        emitted and judges its shape only: no call's callee is known yet. A
        method's receiver may be a local of an arm or a generic value, and a
        name may be a local fn pointer that shadows a procedure (#2246).
        `_resolved_to_procedure` records each call that resolves to a
        procedure, and the second pass, after the tail is emitted, passes
        those as `yields_nothing`.
        """
        if not self._declares_value(fn_def):
            return
        gap = value_gap(fn_def.body, yields_nothing)
        if gap is not None:
            raise EmitError(
                f"function '{fn_source_name(fn_def)}' declares a return type but can "
                f"reach its end without producing a value",
                getattr(gap, 'span', None) or getattr(fn_def, 'span', None))

    def _emit_test_table(self, module: rast.Module) -> None:
        """Emit the `[[test]]` table of LANGUAGE_SPEC §17.1 (AGAST #1868).

            @__ritz_tests       = constant [N x { StrView, i32 ()* }]
            @__ritz_tests_count = constant i64 N
            define { StrView, i32 ()* }* @__ritz_test_table(i64* %count)

        One entry per `[[test]]` function defined in this file, in source
        order. Each name is NUL-terminated (`len` excludes the NUL), so it is
        also a C string. The runner reaches the table through the accessor because Ritz
        has no `extern` data declarations. `run` is always `fn() -> i32`; a
        test whose result is another integer width is called through an
        internal wrapper that maps 0 to 0 and anything else to 1, so a test
        returning 256 cannot pass by truncation.
        """
        tests = []
        for item in module.items:
            if not (isinstance(item, rast.FnDef) and item.has_attr('test')):
                continue
            if getattr(item, 'source_file', None) not in (None, self._current_source_file):
                continue  # declared from an import: not this file's test
            if item.params:
                raise EmitError(
                    f"[[test]] function '{item.name}' must take no parameters", item.span)
            tests.append(item)

        run_ty = ir.FunctionType(self.i32, [])
        strview_ty = self._ensure_strview_type()
        entry_ty = ir.LiteralStructType([strview_ty, run_ty.as_pointer()])

        entries = []
        for i, fn_def in enumerate(tests):
            fn = self.functions[fn_def.name][0]
            ret = fn.function_type.return_type
            if ret == self.i32:
                run = fn
            elif isinstance(ret, (ir.IntType, ir.VoidType)):
                run = ir.Function(self.module, run_ty, name=f"__ritz_test_run.{i}")
                run.linkage = 'internal'
                b = ir.IRBuilder(run.append_basic_block('entry'))
                result = b.call(fn, [])
                if isinstance(ret, ir.VoidType):
                    b.ret(ir.Constant(self.i32, 0))
                else:
                    failed = b.icmp_unsigned('!=', result, ir.Constant(ret, 0))
                    b.ret(b.zext(failed, self.i32))
            else:
                raise EmitError(
                    f"[[test]] function '{fn_def.name}' must return an integer or nothing, "
                    f"not {ret}", fn_def.span)

            # NUL-terminated so `name.ptr` is also a C string; `len` excludes it.
            data = bytearray(fn_def.name.encode('utf-8') + b'\x00')
            name_ty = ir.ArrayType(self.i8, len(data))
            name_g = ir.GlobalVariable(self.module, name_ty, name=f"__ritz_test_name.{i}")
            name_g.linkage = 'private'
            name_g.global_constant = True
            name_g.initializer = ir.Constant(name_ty, data)
            name_ptr = name_g.bitcast(self.i8_ptr)
            entries.append(ir.Constant(entry_ty, [
                ir.Constant(strview_ty, [name_ptr, ir.Constant(self.i64, len(data) - 1)]),
                run,
            ]))

        table_ty = ir.ArrayType(entry_ty, len(entries))
        table = ir.GlobalVariable(self.module, table_ty, name="__ritz_tests")
        table.global_constant = True
        table.initializer = ir.Constant(table_ty, entries)

        count = ir.GlobalVariable(self.module, self.i64, name="__ritz_tests_count")
        count.global_constant = True
        count.initializer = ir.Constant(self.i64, len(entries))

        accessor = ir.Function(
            self.module,
            ir.FunctionType(entry_ty.as_pointer(), [self.i64.as_pointer()]),
            name="__ritz_test_table")
        b = ir.IRBuilder(accessor.append_basic_block('entry'))
        b.store(ir.Constant(self.i64, len(entries)), accessor.args[0])
        b.ret(table.bitcast(entry_ty.as_pointer()))

    def _emit_fuzz_table(self, module: rast.Module) -> None:
        """Emit the `[[fuzz]]` table of a fuzz binary root (AGAST #5230).

            @__ritz_fuzzes       = constant [N x { StrView, i32 ([u8])* }]
            @__ritz_fuzzes_count = constant i64 N
            define { StrView, i32 ([u8])* }* @__ritz_fuzz_table(i64* %count)

        One entry per `[[fuzz]]` function defined in this file, in source
        order. A fuzz function takes exactly one `[u8]` (a `Span<u8>`) and
        returns an integer or nothing; the driver hands it the input bytes.
        As with the test table, the name is NUL-terminated and the accessor
        exists because Ritz has no `extern` data declarations.
        """
        u8 = rast.NamedType(None, 'u8', [])
        span_name = self._ensure_builtin_generic_struct_specialization(
            rast.NamedType(None, 'Span', [u8]))
        span_ty = self.struct_types[span_name]
        run_ty = ir.FunctionType(self.i32, [span_ty])

        targets = []
        for item in module.items:
            if not (isinstance(item, rast.FnDef) and item.has_attr('fuzz')):
                continue
            if getattr(item, 'source_file', None) not in (None, self._current_source_file):
                continue  # declared from an import: not this file's target
            if len(item.params) != 1:
                raise EmitError(
                    f"[[fuzz]] function '{item.name}' must take exactly one parameter, "
                    f"its `[u8]` input", item.span)
            if not self._is_u8_span(item.params[0].type):
                raise EmitError(
                    f"[[fuzz]] function '{item.name}' must take its input as `[u8]`, "
                    f"not {type_to_string(item.params[0].type)}", item.params[0].span)
            targets.append(item)

        strview_ty = self._ensure_strview_type()
        entry_ty = ir.LiteralStructType([strview_ty, run_ty.as_pointer()])
        entries = []
        for i, fn_def in enumerate(targets):
            fn = self.functions[fn_def.name][0]
            ret = fn.function_type.return_type
            if fn.function_type == run_ty:
                run = fn
            elif isinstance(ret, (ir.IntType, ir.VoidType)):
                run = ir.Function(self.module, run_ty, name=f"__ritz_fuzz_run.{i}")
                run.linkage = 'internal'
                b = ir.IRBuilder(run.append_basic_block('entry'))
                result = b.call(fn, [run.args[0]])
                if isinstance(ret, ir.VoidType):
                    b.ret(ir.Constant(self.i32, 0))
                else:
                    failed = b.icmp_unsigned('!=', result, ir.Constant(ret, 0))
                    b.ret(b.zext(failed, self.i32))
            else:
                raise EmitError(
                    f"[[fuzz]] function '{fn_def.name}' must return an integer or "
                    f"nothing, not {ret}", fn_def.span)

            data = bytearray(fn_def.name.encode('utf-8') + b'\x00')
            name_ty = ir.ArrayType(self.i8, len(data))
            name_g = ir.GlobalVariable(self.module, name_ty, name=f"__ritz_fuzz_name.{i}")
            name_g.linkage = 'private'
            name_g.global_constant = True
            name_g.initializer = ir.Constant(name_ty, data)
            name_ptr = name_g.bitcast(self.i8_ptr)
            entries.append(ir.Constant(entry_ty, [
                ir.Constant(strview_ty, [name_ptr, ir.Constant(self.i64, len(data) - 1)]),
                run,
            ]))

        table_ty = ir.ArrayType(entry_ty, len(entries))
        table = ir.GlobalVariable(self.module, table_ty, name="__ritz_fuzzes")
        table.global_constant = True
        table.initializer = ir.Constant(table_ty, entries)

        count = ir.GlobalVariable(self.module, self.i64, name="__ritz_fuzzes_count")
        count.global_constant = True
        count.initializer = ir.Constant(self.i64, len(entries))

        accessor = ir.Function(
            self.module,
            ir.FunctionType(entry_ty.as_pointer(), [self.i64.as_pointer()]),
            name="__ritz_fuzz_table")
        b = ir.IRBuilder(accessor.append_basic_block('entry'))
        b.store(ir.Constant(self.i64, len(entries)), accessor.args[0])
        b.ret(table.bitcast(entry_ty.as_pointer()))

    def _emit_bench_table(self, module: rast.Module) -> None:
        """Emit the `[[bench]]` table of a bench binary root (AGAST #5249).

            @__ritz_benches       = constant [N x { StrView, void (Bencher*)* }]
            @__ritz_benches_count = constant i64 N
            define { StrView, void (Bencher*)* }* @__ritz_bench_table(i64* %count)

        One entry per `[[bench]]` function defined in this file, in source
        order. A bench takes exactly one parameter, `b: @&Bencher`, from
        ritzunit.bench; the driver gives it a fresh Bencher and reads the
        result afterwards. An integer result is ignored through a void
        wrapper, as a wide `[[test]]` gets an i32 one. The accessor exists
        because Ritz has no `extern` data declarations.

        With no benchmarks the table is empty and its entry is typed with a
        pointer to a byte: no row is ever read, so its type never matters.
        """
        benches = []
        for item in module.items:
            if not (isinstance(item, rast.FnDef) and item.has_attr('bench')):
                continue
            if getattr(item, 'source_file', None) not in (None, self._current_source_file):
                continue  # declared from an import: not this file's bench
            if len(item.params) != 1:
                raise EmitError(
                    f"[[bench]] function '{item.name}' must take exactly one "
                    f"parameter, `b: @&Bencher`", item.span)
            param = item.params[0].type
            if not (isinstance(param, rast.RefType) and param.mutable
                    and isinstance(param.inner, rast.NamedType)
                    and param.inner.name == 'Bencher'):
                raise EmitError(
                    f"[[bench]] function '{item.name}' must take `b: @&Bencher`, "
                    f"not {type_to_string(param)}", item.params[0].span)
            fn = self.functions[item.name][0]
            if not isinstance(fn.function_type.return_type,
                              (ir.VoidType, ir.IntType)):
                raise EmitError(
                    f"[[bench]] function '{item.name}' must return nothing or an "
                    f"integer, not {fn.function_type.return_type}", item.span)
            benches.append(item)

        strview_ty = self._ensure_strview_type()
        runs = []
        for i, fn_def in enumerate(benches):
            fn = self.functions[fn_def.name][0]
            ret = fn.function_type.return_type
            if isinstance(ret, ir.VoidType):
                runs.append(fn)
                continue
            # A bench may declare an integer result (a no-annotation `fn` is
            # i32 in this ABI); the driver ignores it. Uniform entries need a
            # void wrapper, as the `[[test]]` table gives a wide test one.
            run = ir.Function(
                self.module,
                ir.FunctionType(self.void, list(fn.function_type.args)),
                name=f"__ritz_bench_run.{i}")
            run.linkage = 'internal'
            b = ir.IRBuilder(run.append_basic_block('entry'))
            b.call(fn, list(run.args))
            b.ret_void()
            runs.append(run)

        run_ty = runs[0].function_type if runs else ir.FunctionType(self.void, [self.i8_ptr])
        for i in range(1, len(runs)):
            if runs[i].function_type != run_ty:
                raise EmitError(
                    f"[[bench]] function '{benches[i].name}' must take one "
                    f"`@&Bencher` and return nothing, like "
                    f"'{benches[0].name}'", benches[i].span)

        entry_ty = ir.LiteralStructType([strview_ty, run_ty.as_pointer()])
        entries = []
        for i, fn_def in enumerate(benches):
            run = runs[i]
            data = bytearray(fn_def.name.encode('utf-8') + b'\x00')
            name_ty = ir.ArrayType(self.i8, len(data))
            name_g = ir.GlobalVariable(self.module, name_ty, name=f"__ritz_bench_name.{i}")
            name_g.linkage = 'private'
            name_g.global_constant = True
            name_g.initializer = ir.Constant(name_ty, data)
            name_ptr = name_g.bitcast(self.i8_ptr)
            entries.append(ir.Constant(entry_ty, [
                ir.Constant(strview_ty, [name_ptr, ir.Constant(self.i64, len(data) - 1)]),
                run,
            ]))

        table_ty = ir.ArrayType(entry_ty, len(entries))
        table = ir.GlobalVariable(self.module, table_ty, name="__ritz_benches")
        table.global_constant = True
        table.initializer = ir.Constant(table_ty, entries)

        count = ir.GlobalVariable(self.module, self.i64, name="__ritz_benches_count")
        count.global_constant = True
        count.initializer = ir.Constant(self.i64, len(entries))

        accessor = ir.Function(
            self.module,
            ir.FunctionType(entry_ty.as_pointer(), [self.i64.as_pointer()]),
            name="__ritz_bench_table")
        b = ir.IRBuilder(accessor.append_basic_block('entry'))
        b.store(ir.Constant(self.i64, len(entries)), accessor.args[0])
        b.ret(table.bitcast(entry_ty.as_pointer()))
    # =========================================================================
    # Coverage-guided fuzzing
    # =========================================================================
    #
    # A fuzz build counts edges: at each basic block's entry it hashes the
    # transition from the previously executed block into a cell of a fixed
    # table and increments that cell. The driver maps the table shared before
    # forking, so a child's increments are visible to the parent after it
    # waits, and resets it before the next execution. The previous-block slot
    # is per-process, not shared: the driver's own instrumented code runs
    # beside the child and must not steer the child's edge hashes.
    #
    # Every instrumented unit refers to the same two slots:
    #
    #     @__ritz_edges_cells = global ptr @scratch      ; *u64, shared table
    #     @__ritz_edges_prev  = global ptr @prev_scratch ; *u64, private
    #
    # The fuzz-mode root (--fuzz-table) defines them and the accessors the
    # driver calls; a dependency compiled with --fuzz-counters declares them
    # external. Table indices are a hash of (unit, function, block), so the
    # map is stable across builds of the same source.

    def _declare_edge_counters(self) -> None:
        """Declare the slots, and define them in the fuzz root.

        Only `cells` is shared with the driver. `enabled` is a process-local
        switch: the driver is never enabled, and its forked child turns it on
        just before running the target, so the driver's own instrumented code
        (waiting for a child, parsing the command line) writes to the private
        `scratch` table instead and cannot pollute the measured edges.
        `prev` is likewise private, so the driver cannot steer the child's
        edge hashes.
        """
        slot_type = self.i64.as_pointer()
        cells = ir.GlobalVariable(self.module, slot_type, name="__ritz_edges_cells")
        prev = ir.GlobalVariable(self.module, slot_type, name="__ritz_edges_prev")
        enabled = ir.GlobalVariable(self.module, self.i8,
                                    name="__ritz_edges_enabled")
        scratch_ty = ir.ArrayType(self.i64, EDGE_TABLE_SIZE)
        scratch = ir.GlobalVariable(self.module, scratch_ty,
                                    name="__ritz_edges_scratch")
        self.edge_cells_global = cells
        self.edge_prev_global = prev
        self.edge_enabled_global = enabled
        self.edge_scratch_global = scratch
        if not getattr(self, 'fuzz_mode', False):
            return
        enabled.initializer = ir.Constant(self.i8, 0)
        scratch.initializer = ir.Constant(scratch_ty, None)
        cells.initializer = scratch.bitcast(slot_type)
        prev_scratch = ir.GlobalVariable(self.module, self.i64,
                                         name="__ritz_edges_prev_scratch")
        prev_scratch.linkage = 'internal'
        prev_scratch.initializer = ir.Constant(self.i64, 0)
        prev.initializer = prev_scratch.bitcast(slot_type)
        install = ir.Function(
            self.module,
            ir.FunctionType(self.i64, [slot_type]),
            name="__ritz_edges_install")
        b = ir.IRBuilder(install.append_basic_block('entry'))
        b.store(install.args[0], cells)
        b.ret(ir.Constant(self.i64, EDGE_TABLE_SIZE))
        reset = ir.Function(
            self.module,
            ir.FunctionType(self.void, []),
            name="__ritz_edges_reset")
        b = ir.IRBuilder(reset.append_basic_block('entry'))
        b.store(ir.Constant(self.i64, 0), prev_scratch)
        b.ret_void()
        child = ir.Function(
            self.module,
            ir.FunctionType(self.void, []),
            name="__ritz_edges_child_begin")
        b = ir.IRBuilder(child.append_basic_block('entry'))
        b.store(ir.Constant(self.i8, 1), enabled)
        b.store(ir.Constant(self.i64, 0), prev_scratch)
        b.ret_void()

    def _edge_id(self, fn_def: rast.FnDef, block_index: int) -> int:
        """A stable 64-bit name for one block: the unit, fn and its ordinal.

        The full path is deliberately absent: a fuzz target is copied into a
        temporary directory before it is compiled, and the same source must
        hash to the same edges in every campaign (a seed replays).
        """
        unit = os.path.basename(self._current_source_file or "unknown.ritz")
        text = f"{unit}:{fn_def.name}:{block_index}".encode("utf-8")
        h = 0xcbf29ce484222325
        for byte in text:
            h ^= byte
            h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
        return h or 1

    def _instrument_edge_counters(self, fn: ir.Function,
                                  fn_def: rast.FnDef) -> None:
        """Increment one edge cell at the top of each block in `fn`."""
        cells = self.edge_cells_global
        prev = self.edge_prev_global
        one = ir.Constant(self.i64, 1)
        mask = ir.Constant(self.i64, EDGE_TABLE_MASK)
        scratch = self.edge_scratch_global.bitcast(self.i64.as_pointer())
        for index, block in enumerate(fn.blocks):
            block_id = self._edge_id(fn_def, index)
            b = ir.IRBuilder(block)
            first = next((inst for inst in block.instructions
                          if not isinstance(inst, ir.PhiInstr)), None)
            if first is not None:
                b.position_before(first)
            # else: an empty block cannot be terminated; nothing to do.
            if first is None:
                continue
            enabled = b.load(self.edge_enabled_global,
                             name="__ritz_edge_enabled")
            on = b.icmp_unsigned('!=', enabled, ir.Constant(self.i8, 0),
                                 name="__ritz_edge_on")
            # A disabled probe (the driver's own process) counts into private
            # scratch memory the campaign never reads.
            cell_base = b.select(on, b.load(cells, name="__ritz_edge_cells"),
                                 scratch, name="__ritz_edge_base")
            prev_slot = b.load(prev, name="__ritz_edge_prev")
            previous = b.load(prev_slot, name="__ritz_edge_previous")
            edge = b.xor(previous, ir.Constant(self.i64, block_id),
                         name="__ritz_edge_id")
            slot_index = b.and_(edge, mask, name="__ritz_edge_index")
            slot = b.gep(cell_base, [slot_index], name="__ritz_edge_slot")
            hits = b.load(slot, name="__ritz_edge_hits")
            b.store(b.add(hits, one, name="__ritz_edge_next"), slot)
            b.store(ir.Constant(self.i64, block_id >> 1), prev_slot)

    def _emit_start_function(self) -> None:
        """Emit the _start entry point for x86_64.

        The syscall numbers vary by target OS. Linux keeps its own
        (exit 60, mmap 9, munmap 11, write 1, getrandom 318). Harland uses
        the native ABI, group << 8 | index: exit 0x201, mmap 0xB01,
        munmap 0xB02, write 0x102, getrandom 0xB05.
        """
        # We need to emit this as raw IR text since llvmlite doesn't support naked functions
        # This will be appended after the module is stringified
        # One entry path (docs/V1_ABI_CLEANUP.md): every `main`
        # is called as `main(argc, argv, envp)`. A user's `fn main() -> i32`
        # ignores the registers (SysV); every other main is reached through
        # the adapter main_abi.py adds.

        # Native Harland numbers are group << 8 | index. Linux keeps its own.
        if self.target_os == 'harland':
            exit_syscall = SYSCALL_EXIT_HARLAND
            mmap_syscall = 0xB01
            munmap_syscall = 0xB02
            write_syscall = SYSCALL_WRITE_HARLAND
            getrandom_syscall = 0xB05
        else:
            exit_syscall = SYSCALL_EXIT_LINUX
            mmap_syscall = 9
            munmap_syscall = 11
            write_syscall = SYSCALL_WRITE_LINUX
            getrandom_syscall = 318

        # Create a void function
        start_type = ir.FunctionType(self.void, [])
        start_fn = ir.Function(self.module, start_type, name="_start")

        # Mark as naked - llvmlite doesn't support this directly
        # We'll need to fix up the IR string later

        block = start_fn.append_basic_block(name="entry")
        builder = ir.IRBuilder(block)

        # Stack layout at _start on Linux:
        #   (%rsp)     = argc
        #   8(%rsp)    = argv[0]
        #   ...          argv[argc] = NULL
        #   ...          envp[0], envp[1], ..., NULL
        # so envp = argv + (argc+1)*8. Harland passes argc/argv/envp in
        # RDI/RSI/RDX already.
        #
        # envp is also stored in `__ritz_envp`, which
        # ritzlib.os.env reads first: /proc/self/environ is closed to a
        # process that isn't dumpable.  Same as the runtime/*.ll shims.
        self._define_ritz_envp()
        self._define_platform_hooks(exit_syscall, mmap_syscall, munmap_syscall,
                                    write_syscall, getrandom_syscall)
        if self.target_os == 'harland':
            load_args = ""
        else:
            load_args = ("    movq (%rsp), %rdi\n"
                         "    leaq 8(%rsp), %rsi\n"
                         "    leaq 8(%rsi,%rdi,8), %rdx\n")
        asm_str = f"""
{load_args}    movq %rdx, __ritz_envp(%rip)
    movq %rdi, %rbx
    movq %rsi, %r12
    movq %rdx, %r13
    andq $$-16, %rsp
    call ritz_platform_stdout_open
    movq %rbx, %rdi
    movq %r12, %rsi
    movq %r13, %rdx
    call main
    movl %eax, %edi
    call ritz_platform_stdout_finish
    movl %eax, %edi
    movq $${exit_syscall}, %rax
    syscall
  """

        # Create inline asm type
        asm_func_ty = ir.FunctionType(self.void, [])
        asm_ir = ir.InlineAsm(asm_func_ty, asm_str,
                              "~{rax},~{rdi},~{rsi},~{rdx},~{rsp},~{rcx},~{r11},~{memory}",
                              side_effect=True)
        builder.call(asm_ir, [])
        builder.unreachable()

    def _define_ritz_envp(self) -> None:
        """Give `__ritz_envp` (AGAST #3737) a weak null definition here.

        `_start` stores the kernel's envp in it.  ritzlib/os/env.ritz defines
        it too, in its own object or, imported, as a declaration in this
        module: a declaration becomes the weak definition and the linker
        keeps os/env's.  A module that already defines it is left alone.
        """
        g = self.module.globals.get("__ritz_envp")
        if g is None:
            g = ir.GlobalVariable(self.module, self.i8_ptr.as_pointer(), name="__ritz_envp")
        elif g.initializer is not None:
            return
        g.linkage = "weak"
        g.initializer = ir.Constant(g.value_type, None)

    def _define_platform_hooks(self, exit_syscall: int, mmap_syscall: int,
                               munmap_syscall: int, write_syscall: int,
                               getrandom_syscall: int) -> None:
        """Weak definitions of ritzlib's core platform hooks (AGAST #4119).

        ritzlib.memory and ritzlib.hashmap declare `extern fn
        ritz_platform_page_map / _page_unmap / _fatal / _random_key` rather
        than import ritzlib.sys, so the core builds freestanding.  ritzlib.sys
        defines them; these weak copies stand in a program that links no sys,
        as the runtime/ritz_start*.ll shims' do.  The five numbers are the
        caller's: Linux's, or Harland's native ABI.  A hook this module
        already defines (sys compiled in, or the program's own) is left alone.
        """
        def syscall(b, *args):
            regs = ["rax", "rdi", "rsi", "rdx", "r10", "r8", "r9"][:len(args)]
            cons = ",".join(["={rax}"] + [f"{{{r}}}" for r in regs]
                            + ["~{rcx}", "~{r11}", "~{memory}"])
            ty = ir.FunctionType(self.i64, [self.i64] * len(args))
            return b.call(ir.InlineAsm(ty, "syscall", cons, side_effect=True), list(args))

        def i64(n):
            return ir.Constant(self.i64, n)

        def hook(name, ret, params):
            fn = self.module.globals.get(name)
            if fn is None:
                fn = ir.Function(self.module, ir.FunctionType(ret, params), name=name)
            elif not fn.is_declaration:
                return None, None
            fn.linkage = "weak"
            return fn, ir.IRBuilder(fn.append_basic_block("entry"))

        fn, b = hook("ritz_platform_page_map", self.i8_ptr, [self.i64])
        if fn is not None:
            r = syscall(b, i64(mmap_syscall), i64(0), fn.args[0], i64(3), i64(0x22), i64(-1), i64(0))
            b.ret(b.inttoptr(r, self.i8_ptr))

        fn, b = hook("ritz_platform_page_unmap", self.i32, [self.i8_ptr, self.i64])
        if fn is not None:
            r = syscall(b, i64(munmap_syscall), b.ptrtoint(fn.args[0], self.i64), fn.args[1])
            b.ret(b.trunc(r, self.i32))

        fn, b = hook("ritz_platform_fatal", self.void, [self.i8_ptr, self.i64, self.i32])
        if fn is not None:
            syscall(b, i64(write_syscall), i64(2), b.ptrtoint(fn.args[0], self.i64), fn.args[1])
            nl = b.alloca(self.i8)
            b.store(ir.Constant(self.i8, 10), nl, align=1)
            syscall(b, i64(write_syscall), i64(2), b.ptrtoint(nl, self.i64), i64(1))
            syscall(b, i64(exit_syscall), b.sext(fn.args[2], self.i64))
            b.unreachable()

        # `_start` opens the stdout buffer before main and finishes it after;
        # without ritzlib.sys there is none, and the status stands.
        fn, b = hook("ritz_platform_stdout_open", self.void, [])
        if fn is not None:
            _ret_nothing(fn, b)
        fn, b = hook("ritz_platform_stdout_finish", self.i32, [self.i32])
        if fn is not None:
            b.ret(fn.args[0])

        fn, b = hook("ritz_platform_random_key", self.i64, [self.i8_ptr, self.i64])
        if fn is not None:
            r = syscall(b, i64(getrandom_syscall), b.ptrtoint(fn.args[0], self.i64), fn.args[1], i64(0))
            b.ret(r)

    def _emit_memset_function(self) -> None:
        """Emit a memset implementation for -nostdlib linking.

        When LLVM lowers the llvm.memset intrinsic, it may emit a call to
        the libc memset function. When linking with -nostdlib, we need to
        provide this symbol ourselves.

        Signature: void *memset(void *dest, int c, size_t n)

        "no-builtins" (#1313) does not make this unnecessary: it stops clang
        synthesising a libc call from a loop, not the backend lowering an
        llvm.memset ritz0 emitted on purpose (test_build.py pins both,
        AGAST #1326).  Weak linkage: every module of a build that fills may
        emit one, and ritzlib.str's strong memset wins over all of them.
        """
        # A memset this module DEFINES (it is ritzlib.str, or has its own)
        # wins.  One it only DECLARES (an import reaching ritzlib.str) is
        # not enough: str's object may be absent from the link, so the
        # declaration gets the weak body, in its own
        # signature (ritzlib's takes the fill byte as u8, not int).
        memset_fn = None
        for gv in self.module.global_values:
            if gv.name == "memset":
                if not gv.is_declaration:
                    return
                memset_fn = gv
        if memset_fn is None:
            # void* memset(void* dest, int c, size_t n)
            memset_ty = ir.FunctionType(
                self.i8.as_pointer(),
                [self.i8.as_pointer(), self.i32, self.i64]
            )
            memset_fn = ir.Function(self.module, memset_ty, name="memset")
        memset_fn.linkage = 'weak'

        entry = memset_fn.append_basic_block("entry")
        loop = memset_fn.append_basic_block("loop")
        done = memset_fn.append_basic_block("done")

        builder = ir.IRBuilder(entry)
        dest, c, n = memset_fn.args

        # The fill byte: c's low 8 bits (it is already i8 in ritzlib's form)
        c_byte = c if c.type == self.i8 else builder.trunc(c, self.i8)

        # Check if n == 0, skip loop
        is_zero = builder.icmp_unsigned("==", n, ir.Constant(self.i64, 0))
        builder.cbranch(is_zero, done, loop)

        # Loop: for i in 0..n: dest[i] = c
        builder = ir.IRBuilder(loop)
        i_phi = builder.phi(self.i64, "i")
        i_phi.add_incoming(ir.Constant(self.i64, 0), entry)

        ptr = builder.gep(dest, [i_phi], inbounds=True)
        builder.store(c_byte, ptr)

        i_next = builder.add(i_phi, ir.Constant(self.i64, 1))
        i_phi.add_incoming(i_next, loop)

        cond = builder.icmp_unsigned("<", i_next, n)
        builder.cbranch(cond, loop, done)

        # Return dest
        builder = ir.IRBuilder(done)
        builder.ret(dest)

    def _emit_compound_assign(self, stmt: rast.AssignStmt) -> Union[bool, ir.Value, None]:
        """`x op= v`, which arrives as `x = x op v`: what the place x depends on
        is evaluated once, and the read and the store both reuse it (AGAST
        #2529).  The parser shares x's node between them, but later passes
        may copy one, so the read's copy is matched to the store's by shape.
        """
        outer = self._evaluated_once
        self._evaluated_once = dict(outer)
        try:
            self._evaluate_compound_place(stmt.target, rast.compound_read(stmt))
            return self._emit_stmt_inner(stmt)
        finally:
            self._evaluated_once = outer

    def _evaluate_compound_place(self, expr: rast.Expr, read: Optional[rast.Expr]) -> None:
        """Evaluate the operands of `x op= v`'s place `expr` that could run
        code, recording each for `read`'s matching node too.

        `_evaluate_place_operands`'s walk, but a name or literal is left to its
        use: neither has an effect, and a literal is typed by its slot.
        """
        if read is not None and type(read) is not type(expr):
            read = None
        if isinstance(expr, rast.Field):
            self._evaluate_compound_place(expr.expr, read.expr if read is not None else None)
        elif isinstance(expr, rast.Index):
            self._evaluate_compound_place(expr.expr, read.expr if read is not None else None)
            # `a[lo..hi]` lowers to a slice: its range isn't a value.
            if not isinstance(expr.index, (rast.Range, rast.Ident, rast.IntLit)):
                self._evaluate_shared(expr.index, read.index if read is not None else None)
        elif isinstance(expr, rast.UnaryOp) and expr.op == '*':
            if not isinstance(expr.operand, rast.Ident):
                self._evaluate_shared(expr.operand, read.operand if read is not None else None)
        elif not isinstance(expr, (rast.Ident, rast.IntLit)):
            self._evaluate_shared(expr, read)

    def _evaluate_shared(self, expr: rast.Expr, twin: Optional[rast.Expr]) -> None:
        """Evaluate `expr` once; `_emit_expr` returns it for `expr` and `twin`."""
        self._evaluate_once(expr)
        if twin is not None and type(twin) is type(expr):
            self._evaluated_once[id(twin)] = self._evaluated_once[id(expr)]

    def _emit_stmt(self, stmt: rast.Stmt) -> Union[bool, ir.Value, None]:
        """Emit a statement, its span the one new allocas carry (#3738)."""
        saved = self._emit_span
        span = getattr(stmt, 'span', None)
        if span is not None:
            self._emit_span = span
        try:
            return self._emit_stmt_spanned(stmt)
        finally:
            self._emit_span = saved

    def _emit_stmt_spanned(self, stmt: rast.Stmt) -> Union[bool, ir.Value, None]:
        """Emit a statement. Returns True if block terminated.

        Clears `_expected_enum_name` for the statement's duration: the
        expectation belongs to the enclosing *value* position (a fn tail or
        arm tail), and statements nested inside such a tail must not inherit
        it (e.g. `let flag = match n ...` inside an arm of an Option-typed
        match). See `_emit_expr_with_expected_enum`.
        """
        saved_expected_enum = getattr(self, '_expected_enum_name', None)
        self._expected_enum_name = None
        # The statement's temporaries drop at its end.
        self._temp_frames.append([])
        try:
            if isinstance(stmt, rast.AssignStmt) and stmt.op is not None:
                result = self._emit_compound_assign(stmt)
            else:
                result = self._emit_stmt_inner(stmt)
            if (isinstance(stmt, rast.AssignStmt)
                    and getattr(stmt.target, 'reowns_field', False)):
                self._set_field_flag(stmt.target, 1)
            reowned = getattr(stmt.target, 'reowns_part', None) if isinstance(stmt, rast.AssignStmt) else None
            if reowned is not None and not self.builder.block.is_terminated:
                # A part of a local an async fn's future holds (§16.5).
                self._emit_stmt(rast.AssignStmt(span=stmt.span, target=reowned,
                                                value=rast.BoolLit(span=stmt.span, value=True)))
            frame = self._temp_frames[-1]
            if frame and self.builder.block is not None and not self.builder.block.is_terminated:
                self._drop_temp_frame(frame)
            return result
        except TempPlace as exc:
            # `mk().x = 1`: the store is lost with the temporary.
            if isinstance(stmt, rast.AssignStmt) and exc.call is temp_root(stmt.target):
                raise EmitError(ref_rules.STORE_INTO_TEMP, stmt.target.span) from None
            raise
        except TypeError as exc:
            # Call-argument mismatches get a location by
            # wrapping `_emit_call`; stores are not covered that way, and stores are
            # where the workspace's remaining anonymous diagnostics come from
            # (`projects/http`, `projects/tempest`). There are 90 distinct
            # `builder.store` call sites in this file, so the location is
            # recovered here — at the innermost statement, which is the
            # tightest span that covers all of them — rather than at each one.
            #
            # Only llvmlite's *store* complaint is converted; anything else
            # re-raises untouched so a genuine emitter bug still surfaces as a
            # traceback instead of being disguised as a user error. An inner
            # frame that already raised EmitError propagates unchanged: it is
            # not a TypeError, so the innermost location wins.
            msg = str(exc)
            if not any(k in msg for k in self._LLVMLITE_STORE_MISMATCH):
                raise
            raise EmitError(
                self._store_mismatch_message(stmt, msg),
                getattr(stmt, 'span', None),
            ) from None
        finally:
            self._temp_frames.pop()
            self._expected_enum_name = saved_expected_enum

    # llvmlite's IRBuilder.store raises TypeError with this text when the
    # value's type does not match the destination pointer's pointee.
    _LLVMLITE_STORE_MISMATCH = ("cannot store",)

    def _store_mismatch_message(self, stmt: rast.Stmt, llvm_msg: str) -> str:
        """llvmlite's store complaint in Ritz's types, naming the assignment
        target if there is one: `cannot assign to `p`: cannot store Other to
        *u8: mismatching types`, as ritz1 says it.  A struct of another type gets #2293's
        words instead (AGAST #3294)."""
        m = re.fullmatch(r"cannot store (.+) to (.+)\*: mismatching types", llvm_msg.strip())
        target = stmt.target if isinstance(stmt, rast.AssignStmt) else None
        value_expr = getattr(stmt, 'value', None)
        if m:
            value = "null" if self._is_null_value(value_expr) else self._type_spelling(
                m.group(1), self._infer_ritz_type(value_expr) if value_expr is not None else None)
            slot = self._type_spelling(
                m.group(2), self._assign_target_ritz_type(target) if target is not None
                else getattr(stmt, 'type', None))
            llvm_msg = f"cannot store {value} to {slot}: mismatching types"
        pair = m and self._another_struct_names(m.group(2), m.group(1))
        if isinstance(target, rast.Ident):
            if pair:
                return let_rules.another_struct_assign(target.name, *pair)
            return f"cannot assign to `{target.name}`: {llvm_msg}"
        if isinstance(target, rast.Field):
            if pair:
                return let_rules.another_struct_field(target.field, *pair)
            return f"cannot assign to field `{target.field}`: {llvm_msg}"
        return llvm_msg

    @staticmethod
    def _is_null_value(expr: Optional[rast.Expr]) -> bool:
        """`null`, or an `if` / `match` whose every arm is."""
        tails = list(value_tails(expr))
        return bool(tails) and all(isinstance(tail, rast.NullLit) for tail in tails)

    def _assign_target_ritz_type(self, target: rast.Expr) -> Optional[rast.Type]:
        """The type of the local, struct field, `*p` or `x[i]` being assigned,
        or None when it isn't known here."""
        if isinstance(target, rast.Ident):
            return self.ritz_types.get(target.name)
        if not isinstance(target, rast.Field):
            return self._infer_ritz_type(target)   # `*p` or `x[i]`
        base = self._infer_ritz_type(target.expr)
        while isinstance(base, (rast.PtrType, rast.RefType)):
            base = base.inner
        if not isinstance(base, rast.NamedType):
            return None
        return dict(self.struct_fields.get(base.name, ())).get(target.field)

    def _named_aggregates(self) -> Dict[ir.Type, str]:
        """{LLVM type: name as a diagnostic spells it} of every struct and
        enum: an enum is a type of its own, as a struct is, so neither is ever
        the other (AGAST #5481)."""
        names = {ty: name for name, (ty, _) in self.enum_types.items()}
        names.update((ty, name) for name, ty in self.struct_types.items())
        return {ty: instance_display_name(name) for ty, name in names.items()}

    def _another_struct_names(self, declared: str, actual: str):
        """(declared, actual) struct names for two LLVM type spellings that are
        known structs of different names, else None (AGAST #3294).  llvmlite's
        store and call complaints are the only record of the two types."""
        by_llvm = {str(ty): name for ty, name in self._named_aggregates().items()}
        want, got = by_llvm.get(declared.strip()), by_llvm.get(actual.strip())
        if want is None or got is None or want == got:
            return None
        return want, got

    def _reject_discarded_must_use(self, expr: Optional[rast.Expr]) -> None:
        """Reject `expr`, whose value is discarded, if it calls a
        `[[must_use]]` fn (LANGUAGE_SPEC §17.8, AGAST #2137).

        `_reject_discarded_tail` passes each expression whose value nobody
        uses (an expression statement, or the tail of a block that is no
        value, LARB R69). ritz1
        prints the same words (ritz1/src/emitter_stmt.ritz
        reject_discarded_must_use).
        """
        if isinstance(expr, rast.MethodCall):
            self._discarded_method_calls.add(id(expr))
            return
        if not isinstance(expr, rast.Call) or not isinstance(expr.func, rast.Ident):
            return
        name = expr.func.name
        if name in self.locals:
            return   # a local fn pointer, not the fn of that name
        # (LANGUAGE_SPEC §16.2): a bare call to an async fn only
        # builds its future.  Dropped, nothing runs -- not even when the body
        # has no await, which is the case that read as "callable synchronously".
        if name in self.async_functions:
            raise EmitError(future_rules.bare_async_fn(name), expr.span)
        fn_def = self._fn_defs_by_name.get(name)
        if fn_def is not None and fn_def.has_attr('must_use'):
            raise EmitError(
                f"result of [[must_use]] {boxed_future.discarded(fn_def, 'fn', name)} is discarded",
                expr.span)

    def _async_method_symbol(self, call: rast.MethodCall) -> Optional[str]:
        """The flattened fn name of the async method whose future `call`
        builds (`recv.m(..)`, or `Type.f(..)` for one with no receiver);
        None when `call` is any other method call."""
        recv = call.expr
        while isinstance(recv, rast.Grouped):
            recv = recv.expr
        if (isinstance(recv, rast.Ident) and recv.name not in self.locals
                and recv.name not in self.params and recv.name not in self.globals):
            owner = recv.name
        else:
            ty = resolve_alias_in(self._infer_ritz_type(recv), self.type_aliases)
            if isinstance(ty, (rast.PtrType, rast.RefType)):
                ty = resolve_alias_in(ty.inner, self.type_aliases)
            if not isinstance(ty, rast.NamedType):
                return None
            owner = mangle_generic_name(ty.name, ty.args) if ty.args else ty.name
        symbol = self.method_lookup.get((owner, call.method))
        return symbol if symbol in self.async_methods else None

    def _reject_discarded_method(self, expr: rast.MethodCall,
                                 fn_def: rast.FnDef) -> None:
        """Reject `expr`, a method call resolved to `fn_def`, if its value
        is discarded and the method is `[[must_use]]` (LANGUAGE_SPEC §17.8).
        ritz1 prints the same words (ritz1/src/must_use.ritz).

        ...or if the method is async (§16.2): the call only builds its
        future, and dropped, none of the method's body runs."""
        if id(expr) not in self._discarded_method_calls:
            return
        if fn_def.name in self.async_methods:
            in_poll = getattr(self.current_fn_def, 'is_async_poll', False)
            raise EmitError(
                future_rules.bare_async_method(
                    expr.method, future_rules.receiver_path(expr.expr, in_poll)), expr.span)
        declared = getattr(fn_def, 'declared_method', None) or fn_def
        if declared.has_attr('must_use'):
            what = boxed_future.discarded(declared, 'method', expr.method)
            raise EmitError(f"result of [[must_use]] {what} is discarded", expr.span)

    def _reject_discarded_tail(self, expr: Optional[rast.Expr]) -> None:
        """`_reject_discarded_must_use` for an expression whose value is
        discarded, and for the tails that value would have come from.

        A block has a value only when it is used as one (LARB R69, AGAST
        #3796): an arm of a statement `match`, a branch of a statement `if`
        and a loop body are never values, so their last line is discarded
        too. Callers pass an expression statement, a void fn's tail or a loop
        body; the statements before a tail are expression statements already.
        """
        if isinstance(expr, rast.Block):
            self._reject_discarded_tail(expr.expr)
        elif isinstance(expr, rast.If):
            self._reject_discarded_tail(expr.then_block)
            self._reject_discarded_tail(expr.else_block)
        elif isinstance(expr, rast.Match):
            for arm in expr.arms:
                self._reject_discarded_tail(arm.body)
        else:
            self._reject_discarded_must_use(expr)

    @staticmethod
    def _stmt_value_roots(stmt: rast.Stmt) -> List[tuple]:
        """`(expr, consumed)` pairs for the valueless-`if` walk of `stmt`.

        `consumed` is True only where the statement itself takes the value:
        the initialiser of `let`/`var`, the right side of an assignment, a
        `return` value, and the conditions/iterables that are evaluated for
        their result. Everything else — an `ExprStmt`, an assignment target,
        a loop or `unsafe` body's tail — is walked with `consumed=False`,
        which still reaches the operands inside it (AGAST #1435) but never
        treats a statement-position `if`/`match` as a value.

        Loop and `unsafe` bodies contribute only their TAIL here: their
        statements pass through `_emit_stmt_inner` one by one and are checked
        there, and their tail is the one expression that does not.
        """
        if isinstance(stmt, (rast.LetStmt, rast.VarStmt, rast.ReturnStmt,
                             rast.LetTupleStmt)):
            return [(stmt.value, True)]
        if isinstance(stmt, rast.AssignStmt):
            return [(stmt.target, False), (stmt.value, True)]
        if isinstance(stmt, rast.ExprStmt):
            return [(stmt.expr, False)]
        if isinstance(stmt, rast.WhileStmt):
            return [(stmt.cond, True), (stmt.body, False)]
        if isinstance(stmt, rast.ForStmt):
            return [(stmt.iter, True), (stmt.body, False)]
        if isinstance(stmt, rast.AssertStmt):
            return [(stmt.condition, True)]
        if isinstance(stmt, rast.UnsafeBlock):
            return [(stmt.body, False)]
        return []

    @staticmethod
    def _operands(expr: rast.Expr) -> List[Optional[rast.Expr]]:
        """Sub-expressions whose value `expr` always consumes (AGAST #1435).

        An operator needs its operands, a call its callee and arguments, an
        index its base and subscript, and so on — whatever statement `expr`
        sits in. Deliberately absent: `Block` (its statements run for effect
        and are checked one by one when emitted) and the result paths of `If`/`Match`,
        which `_find_valueless_if` handles itself because whether THOSE are
        consumed depends on the context.
        """
        if isinstance(expr, rast.BinOp):
            return [expr.left, expr.right]
        if isinstance(expr, rast.UnaryOp):
            return [expr.operand]
        if isinstance(expr, rast.Call):
            return [expr.func, *expr.args]
        if isinstance(expr, rast.MethodCall):
            return [expr.expr, *expr.args]
        if isinstance(expr, rast.Index):
            return [expr.expr, expr.index]
        if isinstance(expr, rast.SliceExpr):
            return [expr.expr, expr.start, expr.end]
        if isinstance(expr, (rast.Field, rast.Cast, rast.TryOp, rast.Await,
                             rast.HeapExpr)):
            return [expr.expr]
        if isinstance(expr, rast.StructLit):
            return [value for _, value in expr.fields]
        if isinstance(expr, (rast.ArrayLit, rast.TupleLit)):
            return list(expr.elements)
        if isinstance(expr, rast.ArrayFill):
            return [expr.value]
        if isinstance(expr, rast.InterpString):
            return list(expr.exprs)
        if isinstance(expr, rast.Range):
            return [expr.start, expr.end]
        if isinstance(expr, rast.ReturnExpr):
            return [expr.value]
        if isinstance(expr, rast.If):
            return [expr.cond]
        if isinstance(expr, rast.Match):
            return [expr.expr, *(arm.guard for arm in expr.arms)]
        return []

    @staticmethod
    def _find_valueless_if(expr: Optional[rast.Expr],
                           consumed: bool = True) -> Optional[rast.If]:
        """The first else-less `if` whose value is used, or None.

        `consumed` says whether the value of `expr` itself is used. When it
        is, an else-less `if` at `expr` is the offender (AGAST #1406), and its
        RESULT paths — `if` arms, block tails, `match` arm bodies — are
        consumed too. When it is not (an expression statement, a procedure's
        tail) those result paths are walked with `consumed=False` as well.

        Operands (`_operands`) are always walked with `consumed=True`: their
        value is used whatever the context (AGAST #1435).

        Never walked: a block's statements. This
        is a syntactic walk called from statement level; it is NOT a check
        inside `_emit_expr`, which is what v4 of #1406 did and why it broke
        angelo. Returning the innermost offender lets the diagnostic point at
        the `if` that actually lacks the `else`.
        """
        find = LLVMEmitter._find_valueless_if
        if expr is None:
            return None
        if isinstance(expr, rast.If) and consumed and expr.else_block is None:
            return expr
        if isinstance(expr, rast.Grouped):
            return find(expr.expr, consumed)
        if isinstance(expr, rast.AssignExpr):
            return find(expr.target, False) or find(expr.value, True)
        for operand in LLVMEmitter._operands(expr):
            found = find(operand, True)
            if found is not None:
                return found
        if isinstance(expr, rast.If):
            return (find(expr.then_block, consumed)
                    or find(expr.else_block, consumed))
        if isinstance(expr, rast.Block):
            return find(expr.expr, consumed)
        if isinstance(expr, rast.Match):
            for arm in expr.arms:
                found = find(arm.body, consumed)
                if found is not None:
                    return found
        return None

    @staticmethod
    def _raise_valueless_if(offender: rast.If, fallback: object) -> None:
        raise EmitError(
            "an `if` with no `else` has no value when its condition is "
            "false, so it cannot be used as a value here; add an `else` "
            "arm",
            getattr(offender, 'span', None) or getattr(fallback, 'span', None),
        )

    def _used_arm_values(self, expr: Optional[rast.Expr], consumed: bool = True,
                         in_arm: bool = False) -> Iterator[rast.Expr]:
        """AGAST #2046: each `match`/`if` arm whose value is used, in order.

        The same walk as `_find_valueless_if`: operands are always consumed,
        and the result paths (`if` arms, block tails, `match` arm bodies)
        inherit `consumed`. `in_arm` is True on a result path, so a node there
        is an arm's value. A nested match/if arm is walked with the same flags,
        so the innermost arm comes too. A diverging arm (`return`) is a
        statement, never a value, and a bare `let x = say(1)` (no arm) is
        `_reject_procedure_value`'s.
        """
        walk = self._used_arm_values
        if expr is None:
            return
        if consumed and in_arm:
            yield expr
        if isinstance(expr, rast.Grouped):
            yield from walk(expr.expr, consumed, in_arm)
            return
        if isinstance(expr, rast.AssignExpr):
            yield from walk(expr.target, False)
            yield from walk(expr.value, True)
            return
        for operand in LLVMEmitter._operands(expr):
            yield from walk(operand, True)
        if isinstance(expr, rast.If):
            yield from walk(expr.then_block, consumed, True)
            yield from walk(expr.else_block, consumed, True)
        elif isinstance(expr, rast.Block):
            yield from walk(expr.expr, consumed, in_arm)
        elif isinstance(expr, rast.Match):
            for arm in expr.arms:
                yield from walk(arm.body, consumed, True)

    def _record_used_arms(self, expr: Optional[rast.Expr], consumed: bool) -> None:
        """AGAST #2046: note each used arm, so one that calls a procedure is
        refused. Its callee is known only once it is emitted: a method's receiver may
        be a local of the arm or a generic (AGAST #2256), and a name may be a
        local fn pointer (#2246). So each used arm is recorded here, for
        `_resolved_to_procedure`.
        """
        for arm in self._used_arm_values(expr, consumed):
            self._used_arms[id(arm)] = arm

    @staticmethod
    def _raise_void_arm(offender: rast.Expr) -> None:
        if isinstance(offender, rast.MethodCall):
            name = offender.method
        else:
            name = offender.func.name.split("$", 1)[0]
        raise EmitError(
            f"this arm calls `{name}`, which returns nothing, so it has no "
            f"value; the `match`/`if` it belongs to is used as a value here",
            getattr(offender, 'span', None),
        )

    def _reject_valueless_if(self, stmt: rast.Stmt) -> None:
        """AGAST #1406/#1435: an else-less `if` has no value to use.

        Checked here, at statement level, because only the statement knows
        whether its expression's value is wanted. Four earlier versions of
        #1406 decided it inside the expression emitter and each rejected live
        code: a procedure ending in a guard, ritzlib/hashmap.ritz:210, two
        tier examples, and angelo's statement-position `match` whose arm ends
        in a guard. None of those shapes consumes the `if`'s value, so none
        is reached from here.

        AGAST #2046: the same roots reject a used `match`/`if` with a
        void-call arm (`_reject_void_arms`).
        """
        for expr, consumed in self._stmt_value_roots(stmt):
            offender = self._find_valueless_if(expr, consumed)
            if offender is not None:
                self._raise_valueless_if(offender, stmt)
            self._record_used_arms(expr, consumed)

    def _expect_returned_value_from(self, expr: Optional[rast.Expr]) -> None:
        """A `return` wants `expr`'s value, unless the fn declares none.

        A procedure hands nothing back, so its `return g()` uses no value.
        """
        if self._declares_value(self.current_fn_def):
            self._want_value_of(expr, True)

    def _want_value_of(self, expr: Optional[rast.Expr], consumed: bool) -> None:
        """AGAST #2260: record which expressions in `expr` have a used value.

        `expr` itself when `consumed`, and its operands always (`_operands`:
        an argument, an operand, a receiver, a condition). The walk follows
        `_find_valueless_if`, but a result path (an `if`/`match` arm, a block
        tail) is never itself marked: a used arm with no value is #2046's
        diagnostic, and a method call there is #2256's. A block's statements
        and lambda bodies are left to their own statements. A `return`'s
        value is wanted only from a fn that declares one.
        """
        want = self._want_value_of
        if expr is None:
            return
        if consumed:
            self._wanted_values[id(expr)] = expr
        if isinstance(expr, rast.Grouped):
            want(expr.expr, consumed)
        elif isinstance(expr, rast.AssignExpr):
            want(expr.target, False)
            want(expr.value, True)
        elif isinstance(expr, rast.ReturnExpr):
            want(expr.value, self._declares_value(self.current_fn_def))
            return
        for operand in LLVMEmitter._operands(expr):
            want(operand, True)
        if isinstance(expr, rast.If):
            want(expr.then_block, False)
            want(expr.else_block, False)
        elif isinstance(expr, rast.Block):
            want(expr.expr, False)
        elif isinstance(expr, rast.Match):
            for arm in expr.arms:
                want(arm.body, False)

    def _want_stmt_values(self, stmt: rast.Stmt) -> None:
        """The values `stmt` uses (AGAST #2255, #2260); see `_want_value_of`."""
        if isinstance(stmt, rast.ReturnStmt):
            self._expect_returned_value_from(stmt.value)
            return
        for expr, consumed in self._stmt_value_roots(stmt):
            self._want_value_of(expr, consumed)

    def _reject_procedure_value(self, call: rast.Expr,
                                name: Optional[str]) -> None:
        """AGAST #2255: `call` resolved to a procedure; is its value wanted?

        A procedure's dummy `i32 0` is not a value, but `return g(n)`,
        `let x = g(n)`, `x = g(n)`, `h(g(n))` and `g(n) + 1` would use it.
        The callers are the places a call resolves, because only those know
        a method's callee and that a name is a local fn pointer. `name` is
        None for a fn pointer that has none (`fs[i](n)`).
        """
        if id(call) in self._wanted_values:
            callee = "this fn pointer" if name is None else f"`{name}`"
            raise EmitError(
                f"{callee} returns nothing, so its call has no value to use "
                f"here",
                getattr(call, 'span', None),
            )

    # ------------------------------------------------------------------
    # format_into(sink, "...")
    # ------------------------------------------------------------------
    #
    # The literal is split exactly as print's (the parser builds the same
    # InterpString), and every piece -- literal text or a formatted value --
    # is appended with one call to `sink.push_bytes(data: Span<u8>)`,
    # resolved the way a method call on the sink's type would be.
    #
    # A value is formatted into a stack buffer by two module-internal
    # helpers, @__ritz_fmt_int and @__ritz_fmt_strlen, which ritz1 defines
    # identically (emitter_print.ritz). print / eprint format integers with
    # the same @__ritz_fmt_int (_format_int_digits) and write
    # the digits with a syscall.

    def _emit_format_into(self, call: rast.Call):
        span = getattr(call, "span", None)
        if len(call.args) != 2:
            raise EmitError(
                "format_into(sink, \"...\") takes two arguments: a pointer to "
                "the buffer and a string literal", span)
        sink_expr, lit = call.args
        if isinstance(lit, rast.CStringLit) and self._has_interp_placeholder(lit.value):
            # As print: a c"..." placeholder would be appended verbatim.
            raise EmitError(
                "`c\"...\"` literals do not interpolate: the placeholder would "
                "be appended verbatim. Use a plain string literal `\"...\"` "
                "here, or `{{` for a literal brace",
                getattr(lit, "span", None) or span)
        if not isinstance(lit, (rast.StringLit, rast.CStringLit, rast.InterpString)):
            raise EmitError(
                "format_into's second argument must be a string literal: "
                "its placeholders are resolved at compile time",
                getattr(lit, "span", None) or span)

        # The sink is evaluated once, before any placeholder.
        push, result_ty = self._format_sink(sink_expr, span)
        slot = done = None
        if result_ty is not None:
            # A Result-returning push_bytes: each push is checked as it is
            # made, and the first Err is the call's value (LANGUAGE_SPEC
            # §2.6). The slot starts as Ok(()): tag 0, zeroed payload.
            slot = self.builder._entry_alloca(result_ty, "fmt.into")
            self.builder.store(ir.Constant(result_ty, None), slot)
            done = self.current_fn.append_basic_block("fmt.into.done")
            unchecked = push

            def push(ptr, length):
                self.builder.store(unchecked(ptr, length), slot)
                tag_ptr = self.builder.gep(slot, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
                is_ok = self.builder.icmp_unsigned(
                    '==', self.builder.load(tag_ptr), ir.Constant(self.i8, 0))
                cont = self.current_fn.append_basic_block("fmt.into.ok")
                self.builder.cbranch(is_ok, cont, done)
                self.builder.position_at_end(cont)

        if isinstance(lit, rast.InterpString):
            self._refuse_format_specs(lit)
            parts, exprs = lit.parts, lit.exprs
        else:
            text = lit.value
            if isinstance(lit, rast.StringLit) and lit.print_value is not None:
                text = lit.print_value   # `{{` -> `{`
            parts, exprs = [text], []

        for i, part in enumerate(parts):
            if part:
                const = self._get_string_constant(part)
                ptr = self.builder.gep(const, [ir.Constant(self.i64, 0), ir.Constant(self.i64, 0)])
                push(ptr, ir.Constant(self.i64, len(part.encode('utf-8'))))
            if i < len(exprs):
                self._emit_format_value(push, exprs[i], span)
        if slot is None:
            return ir.Constant(self.i64, 0)
        self.builder.branch(done)
        self.builder.position_at_end(done)
        return self.builder.load(slot)

    def _format_sink(self, sink_expr: rast.Expr, span):
        """Evaluate the sink; return (push, result_ty).

        push(ptr, len) appends through push_bytes and returns its value;
        result_ty is that value's LLVM type when push_bytes returns a
        Result, else None.
        """
        sink = self._emit_expr(sink_expr)
        if not isinstance(sink.type, ir.PointerType):
            raise EmitError(
                "format_into's sink must be a pointer to the buffer (`@&buf`), "
                "not a value: appending to a copy would be lost", span)
        type_name = self._get_struct_name_from_type(sink.type.pointee)
        mangled = None
        if type_name is not None:
            mangled = self.method_lookup.get((type_name, 'push_bytes'))
        if mangled is None or mangled not in self.functions:
            shown = type_name or str(sink.type.pointee)
            raise EmitError(
                f"format_into: type '{shown}' has no push_bytes(data: Span<u8>) "
                f"method to append through", span)
        fn, fn_def = self.functions[mangled]
        params = list(fn_def.params)
        ptys = self._fn_param_types(fn)
        if len(params) != 2 or not self._is_u8_span(params[1].type):
            raise EmitError(
                f"format_into: '{mangled}' must take (self, data: Span<u8>) "
                f"to be a push_bytes sink", span)
        recv = sink if sink.type == ptys[0] else self.builder.bitcast(sink, ptys[0])

        def push(ptr, length):
            i8ptr = self.i8.as_pointer()
            if ptr.type != i8ptr:
                ptr = self.builder.bitcast(ptr, i8ptr)
            length = self._convert_type(length, self.i64)
            agg = ir.Constant(ptys[1], ir.Undefined)
            agg = self.builder.insert_value(agg, ptr, 0)
            agg = self.builder.insert_value(agg, length, 1)
            return self.builder.call(fn, [recv, agg])
        result_ty = (fn.function_type.return_type
                     if self._is_result_type(fn_def.ret_type) else None)
        return push, result_ty

    @staticmethod
    def _is_result_type(ty) -> bool:
        """True for a Result<T, E> type, generic or already mangled."""
        return isinstance(ty, rast.NamedType) and ty.name.split('$')[0] == 'Result'

    def _format_into_push_fn(self, call: rast.Call) -> str | None:
        """The push_bytes a format_into call appends through, when it
        returns a Result (the call's value is then that Result); else None.
        """
        if len(call.args) != 2:
            return None
        ty = self._infer_ritz_type(call.args[0])
        if ty is None:
            return None
        ty = resolve_alias_in(ty, self.type_aliases)
        if isinstance(ty, (rast.RefType, rast.PtrType)):
            ty = resolve_alias_in(ty.inner, self.type_aliases)
        if not isinstance(ty, rast.NamedType):
            return None
        name = mangle_generic_name(ty.name, ty.args) if ty.args else ty.name
        mangled = self.method_lookup.get((name, 'push_bytes'))
        if mangled is None or mangled not in self.functions:
            return None
        _, fn_def = self.functions[mangled]
        return mangled if self._is_result_type(fn_def.ret_type) else None

    def _emit_format_value(self, push, expr: rast.Expr, span):
        """Append the formatted value of placeholder `expr`."""
        value = self._emit_expr(expr)
        ty = value.type
        # @StrView / *StrView: format the view it points at.
        if isinstance(ty, ir.PointerType) and self._is_strview_llvm_type(ty.pointee):
            value = self.builder.load(value)
            ty = value.type

        if ty == self.i1:
            t = self._get_string_constant("true")
            f = self._get_string_constant("false")
            zero = ir.Constant(self.i64, 0)
            ptr = self.builder.select(value, self.builder.gep(t, [zero, zero]),
                                      self.builder.gep(f, [zero, zero]))
            push(ptr, self.builder.select(value, ir.Constant(self.i64, 4), ir.Constant(self.i64, 5)))
        elif isinstance(ty, ir.IntType):
            push(*self._format_int_digits(value, expr))
        elif self._is_strview_llvm_type(ty):
            push(self.builder.extract_value(value, 0), self.builder.extract_value(value, 1))
        elif isinstance(ty, ir.PointerType):
            ptr = value if ty == self.i8.as_pointer() else self.builder.bitcast(value, self.i8.as_pointer())
            push(ptr, self.builder.call(self._format_strlen_helper(), [ptr]))
        else:
            raise EmitError(
                f"format_into cannot format a value of type {ty}: only integers, "
                f"bool, StrView and pointers have a formatted form",
                getattr(expr, "span", None) or span)

    def _format_int_digits(self, value: ir.Value, expr: rast.Expr, rtype=None):
        """Format integer `value` (placeholder `expr`) into a stack buffer.

        Returns (ptr, len) of its decimal digits. Signedness comes from the
        Ritz type, not the LLVM type (which has none): an unsigned value is
        zero-extended and divided unsigned, so u8 200 is `200` and u64::MAX
        is `18446744073709551615` (AGAST #2128). print, eprint and
        format_into all format integers here. `rtype` names the type when
        there is no expression to infer it from (an auto-derived Debug's
        struct field, #202).
        """
        rt = rtype if rtype is not None else self._infer_ritz_type(expr, value)
        unsigned = isinstance(rt, rast.NamedType) and rt.name in ('u8', 'u16', 'u32', 'u64')
        if value.type.width < 64:
            value = self.builder.zext(value, self.i64) if unsigned else self.builder.sext(value, self.i64)
        elif value.type.width > 64:
            value = self.builder.trunc(value, self.i64)
        buf = self.builder._entry_alloca(ir.ArrayType(self.i8, 24), "fmt.buf")
        base = self.builder.gep(buf, [ir.Constant(self.i64, 0), ir.Constant(self.i64, 0)])
        start = self.builder.call(self._format_int_helper(),
                                  [base, value, ir.Constant(self.i1, 0 if unsigned else 1)])
        return self.builder.gep(base, [start]), self.builder.sub(ir.Constant(self.i64, 20), start)

    def _format_int_helper(self) -> ir.Function:
        """@__ritz_fmt_int(buf, v, signed) -> start.

        Writes v's decimal digits back to front, ending at buf[20], and returns
        the index of the first byte. With `signed` set a negative v gets a
        '-'; its magnitude is 0 - v, which read unsigned is right even for
        i64::MIN. Unsigned values divide unsigned, so u64::MAX is correct.
        """
        name = "__ritz_fmt_int"
        if name in self.module.globals:
            return self.module.globals[name]
        i8p = self.i8.as_pointer()
        fn = ir.Function(self.module, ir.FunctionType(self.i64, [i8p, self.i64, self.i1]), name=name)
        fn.linkage = "internal"
        buf, v, signed = fn.args
        entry = fn.append_basic_block("entry")
        loop = fn.append_basic_block("digit")
        sign = fn.append_basic_block("sign")
        minus = fn.append_basic_block("minus")
        done = fn.append_basic_block("done")
        b = ir.IRBuilder(entry)
        isneg = b.and_(signed, b.icmp_signed('<', v, ir.Constant(self.i64, 0)))
        mag = b.select(isneg, b.sub(ir.Constant(self.i64, 0), v), v)
        b.branch(loop)
        b.position_at_end(loop)
        pos = b.phi(self.i64)
        val = b.phi(self.i64)
        pos.add_incoming(ir.Constant(self.i64, 20), entry)
        val.add_incoming(mag, entry)
        npos = b.sub(pos, ir.Constant(self.i64, 1))
        digit = b.trunc(b.add(b.urem(val, ir.Constant(self.i64, 10)), ir.Constant(self.i64, 48)), self.i8)
        b.store(digit, b.gep(buf, [npos]))
        q = b.udiv(val, ir.Constant(self.i64, 10))
        pos.add_incoming(npos, loop)
        val.add_incoming(q, loop)
        b.cbranch(b.icmp_unsigned('!=', q, ir.Constant(self.i64, 0)), loop, sign)
        b.position_at_end(sign)
        b.cbranch(isneg, minus, done)
        b.position_at_end(minus)
        mpos = b.sub(npos, ir.Constant(self.i64, 1))
        b.store(ir.Constant(self.i8, ord('-')), b.gep(buf, [mpos]))
        b.branch(done)
        b.position_at_end(done)
        start = b.phi(self.i64)
        start.add_incoming(npos, sign)
        start.add_incoming(mpos, minus)
        b.ret(start)
        return fn

    def _fmod_helper(self, fty) -> ir.Function:
        """@__ritz_fmod (double) / @__ritz_fmodf (float): C's fmod, exactly.

        Float `%` can't be `frem`: x86-64 lowers that to a libm fmod call and
        Ritz links no libc (AGAST #3817). Binary long division instead: double
        |y| up to just past |x|, then halve back down to |y|, subtracting where
        it fits (|x| < |y| subtracts nothing). Each subtraction is exact
        (Sterbenz: d <= r < 2d) and so is each halving (it retraces a
        doubling), so the result is fmod's. ritz1 emits the same function
        (emit_fmod_fn, emitter_core.ritz).
        """
        name = "__ritz_fmodf" if isinstance(fty, ir.FloatType) else "__ritz_fmod"
        if name in self.module.globals:
            return self.module.globals[name]
        fn = ir.Function(self.module, ir.FunctionType(fty, [fty, fty]), name=name)
        fn.linkage = "internal"
        x, y = fn.args
        entry, nan, up, down, done = (
            fn.append_basic_block(n) for n in ("entry", "nan", "up", "down", "done"))
        zero = ir.Constant(fty, 0.0)
        b = ir.IRBuilder(entry)
        ax = b.select(b.fcmp_ordered('<', x, zero), b.fneg(x), x)
        ay = b.select(b.fcmp_ordered('<', y, zero), b.fneg(y), y)
        # y == 0, x infinite, or either NaN: NaN (unordered compares are true).
        bad = b.or_(b.fcmp_unordered('==', ay, zero),
                    b.fcmp_unordered('==', ax, ir.Constant(fty, float('inf'))))
        b.cbranch(bad, nan, up)
        b.position_at_end(nan)
        b.ret(ir.Constant(fty, float('nan')))
        b.position_at_end(up)
        t = b.phi(fty)
        t2 = b.fmul(t, ir.Constant(fty, 2.0))
        t.add_incoming(ay, entry)
        t.add_incoming(t2, up)
        b.cbranch(b.fcmp_ordered('<=', t2, ax), up, down)
        b.position_at_end(down)
        r = b.phi(fty)
        d = b.phi(fty)
        r2 = b.select(b.fcmp_ordered('>=', r, d), b.fsub(r, d), r)
        r.add_incoming(ax, up)
        r.add_incoming(r2, down)
        d.add_incoming(t, up)
        d.add_incoming(b.fmul(d, ir.Constant(fty, 0.5)), down)
        b.cbranch(b.fcmp_ordered('>', d, ay), down, done)
        b.position_at_end(done)
        b.ret(b.select(b.fcmp_ordered('<', x, zero), b.fneg(r2), r2))
        return fn

    def _format_strlen_helper(self) -> ir.Function:
        """@__ritz_fmt_strlen(p) -> the length of the NUL-terminated bytes at p."""
        name = "__ritz_fmt_strlen"
        if name in self.module.globals:
            return self.module.globals[name]
        i8p = self.i8.as_pointer()
        fn = ir.Function(self.module, ir.FunctionType(self.i64, [i8p]), name=name)
        fn.linkage = "internal"
        (p,) = fn.args
        entry = fn.append_basic_block("entry")
        scan = fn.append_basic_block("scan")
        done = fn.append_basic_block("done")
        b = ir.IRBuilder(entry)
        b.branch(scan)
        b.position_at_end(scan)
        n = b.phi(self.i64)
        n.add_incoming(ir.Constant(self.i64, 0), entry)
        c = b.load(b.gep(p, [n]))
        n1 = b.add(n, ir.Constant(self.i64, 1))
        n.add_incoming(n1, scan)
        b.cbranch(b.icmp_unsigned('==', c, ir.Constant(self.i8, 0)), done, scan)
        b.position_at_end(done)
        b.ret(n)
        return fn

    def _refuse_format_specs(self, lit: rast.InterpString):
        """AGAST #201/#202: a placeholder's spec is parsed (and an unknown one
        refused by the parser). `?` prints, through Debug; ritz1 gained the
        same dispatch in AGAST #4381. Every other spec (width, radix,
        alignment) is still not printed, so refuse it rather than print the
        value without it."""
        for spec in lit.specs:
            if spec and spec != '?':
                raise EmitError(interp_spec.not_printed_message(spec), lit.span)

    # ------------------------------------------------------------------
    # Display dispatch. `{x}` is `x.show(w)`, where `w` is the
    # implicit stdout Writer, or stderr's for eprint, or the one the
    # program passed to write/writeln. The compiler's primitive formatters
    # remain only as the fallback for a self-contained program that has no
    # ritzlib in scope, so they keep no say over user types.
    # ------------------------------------------------------------------

    def _emit_interp_string_print(self, expr: rast.InterpString, fd: int = 1,
                                  newline: bool = False, writer=None):
        """Emit an interpolated string: literal parts, then each `{expr}`'s
        Display, then a newline for println/writeln.

        `print`/`println` pass fd 1, `eprint`/`eprintln` fd 2 (AGAST #1641,
        #202). `write`/`writeln` pass the program's Writer expression.

        An fd print gathers every piece in a LINE_CAP-byte stack buffer and
        writes once at the end (a longer line in LINE_CAP-byte writes), so a
        concurrent writer can't split the line (AGAST #5054). The Writer
        `write`/`writeln` names keeps writing through that Writer piece by
        piece. Returns the call's Result<(), Errno> (`_print_result`): for an
        fd print, the one write's; for a Writer one, the first piece that
        fails (AGAST #4962).
        """
        self._refuse_format_specs(expr)
        if writer is None:
            sink = {'kind': 'fd', 'fd': fd, 'arg': None, 'line': None}
        else:
            sink = self._fmt_explicit_sink(writer, expr)
        self._fmt_begin_checks(sink)
        for i, part in enumerate(expr.parts):
            if part:
                self._sink_write_const(sink, part)
            if i < len(expr.exprs):
                self._emit_display_value(expr.exprs[i], sink,
                                         expr.specs[i] if i < len(expr.specs) else '')
        if newline:
            self._sink_write_const(sink, "\n")
        return self._fmt_end_checks(sink, getattr(expr, "span", None))

    # ------------------------------------------------------------------
    # A print builtin's value: every piece is checked as it comes back, and
    # the first that fails branches to its kind's tail; nothing after it is
    # written. Three kinds of piece answer three ways, and each has one slot
    # and one tail, so a piece costs a test and a branch and the error is
    # built once per print:
    #
    #   count   the fd line buffer's helpers, and a self-contained program's
    #           own `show`: a count or -errno, through ritzlib.errno's
    #           `errno_check`
    #   shown   ritzlib's `show`: Result<i64, FmtError>, through
    #           ritzlib.fmt's `__fmt_result`
    #   wrote   a Writer's sink: the print's own Result<(), Errno>
    # ------------------------------------------------------------------

    def _fmt_begin_checks(self, sink) -> None:
        """Give `sink` its check state, and an fd sink its line buffer.

        The buffer is made before the first piece, so the literal text and
        every Display method append into the same one (AGAST #5054).
        """
        sink['outcomes'] = {}     # kind -> (slot, tail block)
        if sink['kind'] == 'fd':
            self._fmt_line_begin(sink)

    def _fmt_outcome(self, sink, kind: str, ty: ir.Type):
        """The slot and tail of `kind`, made by its first piece."""
        if kind not in sink['outcomes']:
            sink['outcomes'][kind] = (
                self.builder._entry_alloca(ty, f"fmt.{kind}"),
                self.current_fn.append_basic_block(f"fmt.{kind}.tail"))
        return sink['outcomes'][kind]

    def _fmt_line_state_type(self):
        """`{i64, [256 x i8]}`: the buffered print's position and its bytes."""
        return ir.LiteralStructType([self.i64, ir.ArrayType(self.i8, LINE_CAP)])

    def _fmt_line_begin(self, sink) -> None:
        """A buffered fd print's state, before its first piece."""
        line = self.builder._entry_alloca(self._fmt_line_state_type(), "fmt.line")
        pos = self.builder.gep(
            line, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        self.builder.store(ir.Constant(self.i64, 0), pos)
        sink['line'] = line

    def _fmt_stop_if(self, failed: ir.Value, tail) -> None:
        """Branch to `tail` when `failed`, else carry on with the print."""
        cont = self.current_fn.append_basic_block("fmt.ok")
        self.builder.cbranch(failed, tail, cont)
        self.builder.position_at_end(cont)

    def _fmt_check_count(self, sink, got: ir.Value) -> None:
        """Stop the print at the count `got` if it is negative (an -errno)."""
        got = self._convert_type(got, self.i64)
        slot, tail = self._fmt_outcome(sink, 'count', self.i64)
        self.builder.store(got, slot)
        self._fmt_stop_if(
            self.builder.icmp_signed('<', got, ir.Constant(self.i64, 0)), tail)

    def _fmt_check_own_count(self, sink, got: ir.Value) -> None:
        """_fmt_check_count of a self-contained program's own `show`: an fd
        print writes the text before a refused value, as the shown tail does."""
        if sink['kind'] != 'fd':
            self._fmt_check_count(sink, got)
            return
        got = self._convert_type(got, self.i64)
        slot, tail = self._fmt_outcome(sink, 'count', self.i64)
        self.builder.store(got, slot)
        refused = self.current_fn.append_basic_block("fmt.refused")
        self._fmt_stop_if(
            self.builder.icmp_signed('<', got, ir.Constant(self.i64, 0)), refused)
        cont = self.builder.block
        self.builder.position_at_end(refused)
        self._fmt_flush_line(sink)
        self.builder.branch(tail)
        self.builder.position_at_end(cont)

    def _fmt_check_shown(self, sink, got: ir.Value) -> None:
        """Stop the print at a show's Result `got` if it is an Err (tag 1)."""
        slot, tail = self._fmt_outcome(sink, 'shown', got.type)
        self.builder.store(got, slot)
        self._fmt_stop_if(
            self.builder.icmp_unsigned('!=', self.builder.extract_value(got, 0),
                                       ir.Constant(self.i8, 0)), tail)

    def _fmt_end_checks(self, sink, span) -> ir.Value:
        """The print's value, once every piece is accepted or one has failed:
        an fd print's is its one write's, or a failed show's; a Writer print's
        is a kept answer, which is Ok unless it stopped the print."""
        outcomes = sink['outcomes']
        if sink['kind'] == 'fd':
            slot, end = self._fmt_outcome(sink, 'count', self.i64)
            self.builder.store(self._fmt_flush_line(sink), slot)
        elif 'wrote' in outcomes:
            _, end = outcomes['wrote']
        elif 'shown' in outcomes:
            _, end = outcomes['shown']
        else:
            slot, end = self._fmt_outcome(sink, 'count', self.i64)
            self.builder.store(ir.Constant(self.i64, 0), slot)
        self.builder.branch(end)
        values = []
        for kind, (slot, tail) in outcomes.items():
            self.builder.position_at_end(tail)
            if kind == 'count':
                value = self._print_result(self.builder.load(slot), span)
            elif kind == 'shown':
                if sink['kind'] == 'fd':
                    # A show refused: the text before it is still written.
                    self._fmt_flush_line(sink)
                value = self._emit_shown_result(slot, span)
            else:
                value = self.builder.load(slot)
            values.append((value, self.builder.block))
        if len(values) == 1:
            return values[0][0]
        done = self.current_fn.append_basic_block("fmt.done")
        for _, block in values:
            self.builder.position_at_end(block)
            self.builder.branch(done)
        self.builder.position_at_end(done)
        if 'errno_check' not in self.functions:
            return ir.Constant(self.i64, 0)     # a procedure: no value to read
        merged = self.builder.phi(values[0][0].type, "fmt.result")
        for value, block in values:
            merged.add_incoming(value, block)
        return merged

    def _fmt_flush_line(self, sink) -> ir.Value:
        """Write an fd print's held text; `_fmt_line_flush_fn`'s answer."""
        return self.builder.call(self._fmt_line_flush_fn(),
                                 [sink['line'], ir.Constant(self.i64, sink['fd'])])

    def _emit_shown_result(self, slot, span) -> ir.Value:
        """`__fmt_result(@slot)`: a show's kept Result as the print's."""
        name = self._fmt_local_name("shown")
        self.locals[name] = (slot, slot.type.pointee)
        self.ritz_types[name] = rast.NamedType(
            span, 'Result', [rast.NamedType(span, 'i64', []),
                             rast.NamedType(span, 'FmtError', [])])
        return self._emit_expr(rast.Call(
            span, rast.Ident(span, '__fmt_result'),
            [rast.UnaryOp(span, '@', rast.Ident(span, name))]))

    def _call_typed_by(self, call: rast.Call, fname: str) -> str | None:
        """The fn whose return types `call`, a call of `fname`.

        A local or parameter holding a fn is called ahead of any fn of its
        name (LANGUAGE_SPEC §4.3), so no fn types its call (None): its own
        type does. A print builtin is lowered ahead of any fn of its name
        (emitter/calls.py), so that fn says nothing about it: its value has
        `errno_check`'s type, and format_into's is its sink's push_bytes's
        Result, or none (None). Any other call is
        typed by `fname` itself.
        """
        if isinstance(self.ritz_types.get(fname), rast.FnType):
            return None
        args = call.args
        if fname in ('print', 'eprint'):
            return 'errno_check'
        if (fname in ('println', 'eprintln') and len(args) == 1
                and isinstance(args[0], rast.InterpString)):
            return 'errno_check'
        if (fname in ('write', 'writeln') and len(args) == 2
                and isinstance(args[1], rast.InterpString)):
            return 'errno_check'
        if fname == 'format_into':
            return self._format_into_push_fn(call)
        return fname

    def _print_is_procedure(self, call: rast.Call, fname: str) -> None:
        """No ritzlib.errno: the print builtin `call` has no value to use."""
        if 'errno_check' not in self.functions:
            self._resolved_to_procedure(call, fname)

    def _print_result(self, status: ir.Value, span) -> ir.Value:
        """`errno_check(status)`, the call's Result<(), Errno>.

        A self-contained program without ritzlib.errno has no Errno to build:
        there the call is a procedure, and its callers (emitter/calls.py)
        refuse a use of its value (`_print_is_procedure`).
        """
        if 'errno_check' not in self.functions:
            return status
        name = self._fmt_local_name("status")
        slot = self.builder._entry_alloca(self.i64, "fmt.result")
        self.builder.store(status, slot)
        self.locals[name] = (slot, self.i64)
        self.ritz_types[name] = rast.NamedType(span, 'i64', [])
        return self._emit_expr(rast.Call(span, rast.Ident(span, 'errno_check'),
                                         [rast.Ident(span, name)]))

    def _emit_display_value(self, expr: rast.Expr, sink, spec: str = ''):
        """Write one `{expr[:spec]}` to `sink` through the value's own impl.

        `{x}` is Display::show. `{x:?}` is Debug::show_debug, or the form
        derived from the type's shape (emitter/debug_derive.py).
        The impl wins over the compiler's built-in form; only when there is
        no impl in scope does a primitive use the intrinsic form, and a type
        with neither is a located diagnostic naming the impl to add.
        """
        if spec == '?':
            return self._emit_debug_value(expr, sink)
        value = self._emit_expr(expr)
        type_name, spelling = self._display_type_name(expr, value)
        if type_name and self._display_method(type_name, 'Display', 'show') is not None:
            return self._emit_display_call(expr, value, type_name, 'show', sink)
        got = self._emit_intrinsic_display(value, expr, sink)
        if got is not None:
            return got
        raise EmitError(
            f"type `{spelling}` doesn't implement Display; "
            f"add `impl Display for {spelling}`", getattr(expr, "span", None))

    def _display_type_name(self, expr: rast.Expr, value: ir.Value):
        """The method-dispatch name and source spelling of `expr`'s type.

        `Span<u8>` dispatches as `Span$u8`, `*u8` as `ptr_u8` (its impl
        target), and a reference as the type it refers to. A pointer to
        anything else prints as a pointer, not as a Display of its pointee.
        """
        ty = self._infer_ritz_type(expr, value)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
            if isinstance(ty, rast.RefType):
                ty = resolve_alias_in(ty.inner, self.type_aliases)
            if isinstance(ty, rast.PtrType):
                inner = resolve_alias_in(ty.inner, self.type_aliases)
                if (isinstance(inner, rast.NamedType) and inner.name == 'u8'
                        and not inner.args):
                    return 'ptr_u8', '*u8'
                return None, self._show_type(ty)
            if isinstance(ty, rast.NamedType):
                name = (mangle_generic_name(ty.name, ty.args)
                        if ty.args else ty.name)
                return name, self._show_type(ty)
            return None, self._show_type(ty)
        # No Ritz type on the expression: an LLVM struct still says which
        # impl would apply, but a bare integer's signedness is unknowable
        # here, so it stays with the intrinsic formatter.
        if isinstance(value.type, ir.PointerType) and self._is_strview_llvm_type(value.type.pointee):
            return 'StrView', 'StrView'
        name = self._get_struct_name_from_type(value.type)
        return name, name if name is not None else str(value.type)

    def _display_method(self, type_name: str, trait: str, method: str):
        """The mangled fn for `trait::method` on `type_name`, or None.

        The impls table is the authority: an inherent `show` is not Display.
        A generic instance (`Span$u8`) finds its impl under the template's
        name, where `_process_impl` registered both keys.
        """
        if (type_name, method) not in self.method_lookup:
            return None
        base = type_name.split('$')[0]
        for key in ((trait, type_name), (trait, base)):
            for m in self.impls.get(key, ()):
                if m.name == method:
                    return self.method_lookup[(type_name, method)]
        return None

    def _emit_display_call(self, expr: rast.Expr, value: ir.Value,
                           type_name: str, method: str, sink):
        """Call `value`'s trait method with the sink's Writer."""
        recv = self.builder._entry_alloca(value.type, "fmt.recv")
        self.builder.store(value, recv)
        return self._emit_display_call_at(recv, self._infer_ritz_type(expr, value),
                                          type_name, method, sink,
                                          getattr(expr, "span", None))

    def _emit_display_call_at(self, recv: ir.Value, rtype, type_name: str,
                              method: str, sink, span):
        """Call the trait method of the value at the address `recv`, of the
        Ritz type `rtype` when it is known, with the sink's Writer."""
        recv_name = self._fmt_local_name("recv")
        self.locals[recv_name] = (recv, recv.type.pointee)
        if rtype is not None:
            self.ritz_types[recv_name] = rtype
        arg = self._display_writer_arg(sink, span)
        call = rast.MethodCall(span, rast.Ident(span, recv_name), method, [arg])
        got = self._emit_method_call(call)
        if self._display_returns_result(type_name, method, span):
            self._fmt_check_shown(sink, got)
        else:
            self._fmt_check_own_count(sink, got)
        return got

    def _display_returns_result(self, type_name: str, method: str, span) -> bool:
        """True when `type_name`'s `method` returns a Result (ritzlib's
        Display / Debug), whose failure `__fmt_result` makes the print's.

        A self-contained program's own trait may still return the i64
        count; that is used as it is.
        """
        mangled = self.method_lookup.get((type_name, method))
        entry = self.functions.get(mangled) if mangled else None
        if entry is None:
            return False
        ret = resolve_alias_in(entry[1].ret_type, self.type_aliases) \
            if entry[1].ret_type is not None else None
        if not (isinstance(ret, rast.NamedType)
                and ret.name.split('$')[0] == 'Result'):
            return False
        if '__fmt_result' not in self.functions:
            raise EmitError(
                f"`{type_name}.{method}` returns a Result, so a print needs "
                f"ritzlib.fmt's __fmt_result in scope: import ritzlib.fmt", span)
        return True

    def _field_dispatch_name(self, ftype):
        """The dispatch name and source spelling of a declared field type."""
        if isinstance(ftype, rast.PtrType):
            inner = resolve_alias_in(ftype.inner, self.type_aliases)
            if (isinstance(inner, rast.NamedType) and inner.name == 'u8'
                    and not inner.args):
                return 'ptr_u8', '*u8'
            return None, self._show_type(ftype)
        if isinstance(ftype, rast.NamedType):
            name = (mangle_generic_name(ftype.name, ftype.args)
                    if ftype.args else ftype.name)
            return name, self._show_type(ftype)
        return None, self._show_type(ftype)

    # ------------------------------------------------------------------
    # Sinks: a file descriptor (an implicit print) or the program's Writer.
    # ------------------------------------------------------------------

    FMT_WRITER_FIELDS = ('sink', 'state', 'fd', 'cap', 'len')

    def _fmt_writer_name(self) -> str:
        """The name in this module of ritzlib.fmt.Writer, the type the print
        builtins build (AGAST #5484).

        Another module may bring a type of the same name into the program
        (ssh.wire.Writer), and the twin settler renames one of them; the
        builtin means ritzlib.fmt's, so pick it by its defining file and its
        five fields rather than by the bare name."""
        if self._fmt_writer_type_name is not None:
            return self._fmt_writer_type_name
        want = set(self.FMT_WRITER_FIELDS)
        candidates = [n for n, fields in self.struct_fields.items()
                      if (n == 'Writer' or n.startswith('Writer__'))
                      and len(fields) == 5
                      and {f for f, _ in fields} == want]

        def is_fmt(n: str) -> bool:
            src = self.struct_source.get(n, '').replace('\\', '/')
            return src.endswith('ritzlib/fmt/writer.ritz')

        chosen = next((n for n in candidates if is_fmt(n)), None)
        if chosen is None and candidates:
            chosen = candidates[0]
        self._fmt_writer_type_name = chosen or 'Writer'
        return self._fmt_writer_type_name

    def _fmt_explicit_sink(self, writer_expr: rast.Expr, span):
        """Evaluate write/writeln's Writer expression once."""
        ptr = self._emit_expr(writer_expr)
        wty = self.struct_types.get(self._fmt_writer_name())
        if not (isinstance(ptr.type, ir.PointerType) and ptr.type.pointee == wty):
            raise EmitError(
                "write/writeln needs a Writer as its first argument "
                "(`write(@&w, \"...\")`)", span)
        self._fmt_sink_view_type(span)
        return {'kind': 'writer', 'ptr': ptr, 'arg': None}

    def _fmt_sink_view_type(self, span) -> ir.Type:
        """The StrView the Writer's sink takes: every piece of a print goes
        to it as one view and its Result is the print's, so a sink of any
        other shape is refused here rather than called with the wrong
        arguments or its answer misread."""
        writer_name = self._fmt_writer_name()
        wty = self.struct_types.get(writer_name)
        fields = dict(self.struct_fields.get(writer_name) or [])
        fty = None
        if wty is not None and 'sink' in fields:
            ptr = wty.elements[list(fields).index('sink')]
            if isinstance(ptr, ir.PointerType) and isinstance(ptr.pointee, ir.FunctionType):
                fty = ptr.pointee
        if (fty is None or len(fty.args) != 2
                or not self._is_strview_llvm_type(fty.args[1])
                or not self._is_print_result_type(fields['sink'])):
            raise EmitError(
                "the Writer's sink must be "
                "`fn(@&Writer, StrView) -> Result<(), Errno>`, "
                "as ritzlib.fmt.Writer declares it: a print hands it each "
                "piece as one view", span)
        return fty.args[1]

    def _is_print_result_type(self, fn_type) -> bool:
        """True when `fn_type` returns a print's value, Result<(), Errno>."""
        fn_type = resolve_alias_in(fn_type, self.type_aliases)
        ret = getattr(fn_type, 'ret', None)
        if ret is None:
            return False
        ret = resolve_alias_in(ret, self.type_aliases)
        if not isinstance(ret, rast.NamedType):
            return False
        name = mangle_generic_name(ret.name, ret.args) if ret.args else ret.name
        # A twin of Errno (another module's type of that name) is `Errno__<n>`.
        return name.split('__')[0] == 'Result$unit_Errno'

    def _display_writer_arg(self, sink, span):
        """The AST argument giving the sink's Writer to a Display method."""
        if sink['arg'] is not None:
            return sink['arg']
        if sink['kind'] == 'writer':
            # The evaluated pointer, in an lvalue: a `name:&` argument takes
            # the pointer a place holds (emitter_llvmlite `_emit_place_addr`).
            name = self._fmt_local_name("wptr")
            slot = self.builder._entry_alloca(sink['ptr'].type, "fmt.wptr")
            self.builder.store(sink['ptr'], slot)
            self.locals[name] = (slot, sink['ptr'].type)
            sink['arg'] = rast.Ident(span, name)
        else:
            # The fd sink's buffered Writer, built only when a Display impl
            # is actually called (the intrinsic forms append to the line
            # buffer directly, so a self-contained program needs no Writer).
            sink['arg'] = self._make_fd_writer(sink['fd'], sink['line'], span)
        return sink['arg']

    def _fmt_local_name(self, role: str) -> str:
        """A fresh hidden local for the temporary a print needs."""
        seq = getattr(self, '_fmt_local_seq', 0)
        self._fmt_local_seq = seq + 1
        return f"__ritz_fmt_{role}_{seq}"

    def _make_fd_writer(self, fd: int, line, span):
        """A buffered Writer writing to `fd` through the line buffer `line`.

        Built here rather than by calling ritzlib.fmt's `stdout_writer`, so
        a self-contained program prints without importing a body it would
        have to link. The layout is Writer's: sink, state, fd, cap, len; the
        sink appends to `line` (AGAST #5054), the buffer a single write
        flushes.
        """
        writer_name = self._fmt_writer_name()
        wty = self.struct_types.get(writer_name)
        fields = self.struct_fields.get(writer_name)
        if wty is None or fields is None:
            raise EmitError(
                "printing needs the Writer struct in scope "
                "(ritzlib.fmt.Writer): its Display impls take one", span)
        names = [name for name, _ in fields]
        if len(names) != 5 or set(names) != {'sink', 'state', 'fd', 'cap', 'len'}:
            raise EmitError(
                "the Writer's fields must be `sink, state, fd, cap, len`, "
                "as ritzlib.fmt.Writer declares them", span)
        idx = {name: i for i, name in enumerate(names)}
        self._fmt_sink_view_type(span)
        sink_fn = self._fmt_line_sink_fn(span)
        val = ir.Constant(wty, ir.Undefined)
        val = self.builder.insert_value(val, sink_fn, idx['sink'])
        val = self.builder.insert_value(
            val, self.builder.bitcast(line, self.i8.as_pointer()), idx['state'])
        val = self.builder.insert_value(
            val, ir.Constant(wty.elements[idx['fd']], fd), idx['fd'])
        val = self.builder.insert_value(
            val, ir.Constant(wty.elements[idx['cap']], LINE_CAP), idx['cap'])
        val = self.builder.insert_value(
            val, ir.Constant(wty.elements[idx['len']], 0), idx['len'])
        slot = self.builder._entry_alloca(wty, "fmt.writer")
        self.builder.store(val, slot)
        name = self._fmt_local_name("writer")
        self.locals[name] = (slot, wty)
        return rast.UnaryOp(span, '@&', rast.Ident(span, name))

    def _fmt_line_sink_fn(self, span):
        """@__ritz_fmt_line_sink(w, data): the implicit Writer's sink.

        Reads `w.state` and `w.fd` and appends through `@__ritz_fmt_line_push`,
        so a Display method writes into the same line buffer the literal text
        does (AGAST #5054). A failed write is the sink's Err, by
        ritzlib.errno's `errno_check`, as fd_sink's is.
        """
        name = "__ritz_fmt_line_sink"
        if name in self.module.globals:
            return self.module.globals[name]
        writer_name = self._fmt_writer_name()
        wty = self.struct_types[writer_name]
        view_ty = self._fmt_sink_view_type(span)
        if 'errno_check' not in self.functions:
            raise EmitError(
                "printing through a Writer needs ritzlib.errno's errno_check "
                "in scope: import ritzlib.errno", span)
        check, _ = self.functions['errno_check']
        fn = ir.Function(self.module,
                         ir.FunctionType(check.function_type.return_type,
                                         [wty.as_pointer(), view_ty]),
                         name=name)
        fn.linkage = "internal"
        entry = fn.append_basic_block("entry")
        b = ir.IRBuilder(entry)
        st_ty = self._fmt_line_state_type()
        idx_state = self._get_struct_field_index(writer_name, 'state')
        idx_fd = self._get_struct_field_index(writer_name, 'fd')
        w, view = fn.args
        data = b.extract_value(view, 0)
        length = b.extract_value(view, 1)
        stt = b.bitcast(
            b.load(b.gep(w, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx_state)])),
            st_ty.as_pointer())
        fd = b.sext(b.load(b.gep(w, [ir.Constant(self.i32, 0),
                                     ir.Constant(self.i32, idx_fd)])), self.i64)
        pushed = b.call(self._fmt_line_push_fn(), [stt, fd, data, length])
        b.ret(b.call(check, [pushed]))
        return fn

    def _fmt_line_push_fn(self):
        """@__ritz_fmt_line_push(st, fd, data, len): append to the buffer `st`.

        A byte at a time, flushing the LINE_CAP-byte buffer through
        `@__ritz_fmt_line_flush` when it is full; a flush that fails stops
        the print with its -errno. Returns `len`, or a failed flush's count.
        """
        name = "__ritz_fmt_line_push"
        if name in self.module.globals:
            return self.module.globals[name]
        st_ty = self._fmt_line_state_type()
        fn = ir.Function(self.module,
                         ir.FunctionType(self.i64, [st_ty.as_pointer(), self.i64,
                                                    self.i8.as_pointer(), self.i64]),
                         name=name)
        fn.linkage = "internal"
        entry = fn.append_basic_block("entry")
        loop = fn.append_basic_block("loop")
        body = fn.append_basic_block("body")
        flush_b = fn.append_basic_block("flush")
        put = fn.append_basic_block("put")
        nxt = fn.append_basic_block("next")
        done = fn.append_basic_block("done")
        failed = fn.append_basic_block("failed")
        b = ir.IRBuilder(entry)
        stt, fd, data, length = fn.args
        posp = b.gep(stt, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        bufp = b.gep(stt, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 1),
                           ir.Constant(self.i32, 0)])
        b.branch(loop)
        b.position_at_end(loop)
        i = b.phi(self.i64)
        i.add_incoming(ir.Constant(self.i64, 0), entry)
        b.cbranch(b.icmp_signed('<', i, length), body, done)
        b.position_at_end(body)
        pos = b.load(posp)
        b.cbranch(b.icmp_unsigned('==', pos, ir.Constant(self.i64, LINE_CAP)),
                  flush_b, put)
        b.position_at_end(flush_b)
        fr = b.call(self._fmt_line_flush_fn(), [stt, fd])
        b.cbranch(b.icmp_signed('<', fr, ir.Constant(self.i64, 0)), failed, put)
        b.position_at_end(put)
        pos2 = b.phi(self.i64)
        pos2.add_incoming(pos, body)
        pos2.add_incoming(ir.Constant(self.i64, 0), flush_b)
        off = b.gep(bufp, [pos2])
        b.store(b.load(b.gep(data, [i])), off)
        b.store(b.add(pos2, ir.Constant(self.i64, 1)), posp)
        b.branch(nxt)
        b.position_at_end(nxt)
        i.add_incoming(b.add(i, ir.Constant(self.i64, 1)), nxt)
        b.branch(loop)
        b.position_at_end(done)
        b.ret(length)
        b.position_at_end(failed)
        b.ret(fr)
        return fn

    def _fmt_line_flush_fn(self):
        """@__ritz_fmt_line_flush(st, fd): write `st`'s buffer once, then empty it.

        Returns `_print_write_fn`'s answer. The buffer is empty after a
        failure too, so a later flush of the same print writes nothing.
        """
        name = "__ritz_fmt_line_flush"
        if name in self.module.globals:
            return self.module.globals[name]
        st_ty = self._fmt_line_state_type()
        fn = ir.Function(self.module,
                         ir.FunctionType(self.i64, [st_ty.as_pointer(), self.i64]),
                         name=name)
        fn.linkage = "internal"
        b = ir.IRBuilder(fn.append_basic_block("entry"))
        stt, fd = fn.args
        zero = ir.Constant(self.i32, 0)
        posp = b.gep(stt, [zero, zero])
        bufp = b.gep(stt, [zero, ir.Constant(self.i32, 1), zero])
        pos = b.load(posp)
        b.store(ir.Constant(self.i64, 0), posp)
        b.ret(b.call(self._print_write_fn(), [fd, bufp, pos]))
        return fn

    def _stdout_write_hook(self):
        """ritzlib.sys's `ritz_platform_stdout_write(data, len)`: the buffer."""
        name = "ritz_platform_stdout_write"
        self._stdout_hooks_called.add(name)
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(self.i64, [self.i8.as_pointer(), self.i64]),
            name=name)

    def _emit_stdout_release(self, builder) -> None:
        """Write out what ritzlib.sys's stdout buffer holds, before a hosted
        write to stderr."""
        name = "ritz_platform_stdout_release"
        self._stdout_hooks_called.add(name)
        fn = self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(self.void, []), name=name)
        builder.call(fn, [])

    def _define_stdout_hooks(self) -> None:
        """Weak copies of the two hooks above, for a program that does not
        link ritzlib.sys: a print is written at once, and nothing is held.

        Runs when every fn has its body, so a module that defines a hook
        (ritzlib.sys) keeps its own. One that only declares it gets the copy
        too: importing a module does not link it.
        """
        def undefined(name):
            if name not in self._stdout_hooks_called:
                return None
            fn = self.module.globals[name]
            if not fn.is_declaration:
                return None
            fn.linkage = "weak"
            return fn

        fn = undefined("ritz_platform_stdout_write")
        if fn is not None:
            entry = ir.IRBuilder(fn.append_basic_block("entry"))
            self._write_loop(fn, entry, ir.Constant(self.i64, 1), *fn.args)
        fn = undefined("ritz_platform_stdout_release")
        if fn is not None:
            _ret_nothing(fn, ir.IRBuilder(fn.append_basic_block("entry")))

    def _print_write_fn(self):
        """@__ritz_print_write(fd, data, len): where a print's bytes leave.

        Writes all `len` bytes, retrying a short write. Returns `len`, the
        write's -errno, or -EIO when a write made no progress (ritzlib's
        fd_sink, ritzlib.fmt.line's write_out). In a hosted program stdout's
        go to ritzlib.sys's buffer, which answers the same way, and what it
        holds is written before stderr's.
        """
        name = "__ritz_print_write"
        if name in self.module.globals:
            return self.module.globals[name]
        fn = ir.Function(self.module,
                         ir.FunctionType(self.i64, [self.i64, self.i8.as_pointer(),
                                                    self.i64]),
                         name=name)
        fn.linkage = "internal"
        fd, data, length = fn.args
        b = ir.IRBuilder(fn.append_basic_block("entry"))
        if not getattr(self, "is_freestanding", False):
            buffered = fn.append_basic_block("buffered")
            direct = fn.append_basic_block("direct")
            b.cbranch(b.icmp_signed('==', fd, ir.Constant(self.i64, 1)), buffered, direct)
            b.position_at_end(buffered)
            b.ret(b.call(self._stdout_write_hook(), [data, length]))
            b.position_at_end(direct)
            self._emit_stdout_release(b)
        self._write_loop(fn, b, fd, data, length)
        return fn

    def _write_loop(self, fn, b, fd, data, length) -> None:
        """The rest of `fn` from `b`: write all `length` bytes at `data` to
        `fd`, and return as `__ritz_print_write` does."""
        loop, write_b, wrote, advance, done_b, failed, eio = (
            fn.append_basic_block(role) for role in
            ("loop", "write", "wrote", "advance", "done", "failed", "eio"))
        zero = ir.Constant(self.i64, 0)
        before = b.block
        b.branch(loop)
        b.position_at_end(loop)
        done = b.phi(self.i64)
        done.add_incoming(zero, before)
        b.cbranch(b.icmp_signed('<', done, length), write_b, done_b)
        b.position_at_end(write_b)
        saved = self.builder
        self.builder = b
        try:
            n = self._emit_write_syscall(fd, b.gep(data, [done]), b.sub(length, done))
        finally:
            self.builder = saved
        b.cbranch(b.icmp_signed('<', n, zero), failed, wrote)
        b.position_at_end(wrote)
        b.cbranch(b.icmp_unsigned('==', n, zero), eio, advance)
        b.position_at_end(advance)
        done.add_incoming(b.add(done, n), advance)
        b.branch(loop)
        b.position_at_end(done_b)
        b.ret(length)
        b.position_at_end(failed)
        b.ret(n)
        b.position_at_end(eio)
        b.ret(ir.Constant(self.i64, -5))

    def _sink_write_ptr(self, sink, ptr: ir.Value, length: ir.Value):
        """Write `length` bytes at `ptr`, stopping the print if that fails.
        Returns a value, for the callers that ask whether it was printed."""
        if sink['kind'] == 'fd':
            got = self.builder.call(
                self._fmt_line_push_fn(),
                [sink['line'], ir.Constant(self.i64, sink['fd']), ptr, length])
            self._fmt_check_count(sink, got)
            return got
        write = self._fmt_sink_write_fn()
        _, _, _, out = write.args
        slot, tail = self._fmt_outcome(sink, 'wrote', out.type.pointee)
        failed = self.builder.call(write, [
            sink['ptr'], self.builder.bitcast(ptr, self.i8.as_pointer()),
            length, slot])
        self._fmt_stop_if(failed, tail)
        return failed

    def _fmt_sink_write_fn(self):
        """@__ritz_fmt_sink_write(w, data, len, out): one piece of a Writer
        print, as `Writer.write_str` writes it, without needing the import.

        Hands `w`'s sink the view, keeps its Result in `out`, adds `len` to
        `w.len` (`w.len()` / `w.view()` read it) when it is Ok, and returns
        whether it is an Err (tag 1).
        """
        name = "__ritz_fmt_sink_write"
        if name in self.module.globals:
            return self.module.globals[name]
        writer_name = self._fmt_writer_name()
        wty = self.struct_types[writer_name]
        idx = {n: i for i, (n, _) in enumerate(self.struct_fields[writer_name])}
        sink_ty = wty.elements[idx['sink']].pointee
        view_ty = sink_ty.args[1]
        fn = ir.Function(self.module, ir.FunctionType(
            self.i1, [wty.as_pointer(), self.i8.as_pointer(), self.i64,
                      sink_ty.return_type.as_pointer()]), name=name)
        fn.linkage = "internal"
        fn.attributes.add("noinline")
        w, data, length, out = fn.args
        b = ir.IRBuilder(fn.append_basic_block("entry"))
        accepted = fn.append_basic_block("accepted")
        refused = fn.append_basic_block("refused")

        def field(which: str) -> ir.Value:
            return b.gep(w, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx[which])])

        view = b.insert_value(ir.Constant(view_ty, ir.Undefined),
                              b.bitcast(data, view_ty.elements[0]), 0)
        view = b.insert_value(view, length, 1)
        got = b.call(b.load(field('sink')), [w, view])
        b.store(got, out)
        b.cbranch(b.icmp_unsigned('==', b.extract_value(got, 0), ir.Constant(self.i8, 0)),
                  accepted, refused)
        b.position_at_end(accepted)
        b.store(b.add(b.load(field('len')), length), field('len'))
        b.ret(ir.Constant(self.i1, 0))
        b.position_at_end(refused)
        b.ret(ir.Constant(self.i1, 1))
        return fn

    def _sink_write_const(self, sink, text: str):
        """Write a literal part to `sink`."""
        const = self._get_string_constant(text)
        ptr = self.builder.gep(const, [ir.Constant(self.i64, 0),
                                       ir.Constant(self.i64, 0)])
        return self._sink_write_ptr(sink, ptr, ir.Constant(self.i64, self._utf8_len(text)))

    def _emit_intrinsic_display(self, value: ir.Value, expr: rast.Expr, sink):
        """The compiler's own form of a primitive, or None for other types.

        Handles integers (decimal by Ritz signedness, AGAST #2128), booleans,
        StrView-shaped `{ i8*, i64 }` values (StrView, and the Span$u8 a bare
        "..." produces) and pointers to them, which write their `len` bytes
        (#1641), and other pointers, which print as NUL-terminated strings.
        """
        ty = value.type

        # @StrView / *StrView: print the view it points at.
        if isinstance(ty, ir.PointerType) and self._is_strview_llvm_type(ty.pointee):
            value = self.builder.load(value)
            ty = value.type

        # Integers: decimal by Ritz signedness, via @__ritz_fmt_int.
        if ty in (self.i8, self.i16, self.i32, self.i64):
            ptr, length = self._format_int_digits(value, expr)
            return self._sink_write_ptr(sink, ptr, length)

        # StrView: write exactly `len` bytes from `ptr` (no strlen, so a view
        # into a longer buffer prints only its own bytes).
        elif self._is_strview_llvm_type(ty):
            ptr = self.builder.extract_value(value, 0)
            length = self.builder.extract_value(value, 1)
            return self._sink_write_ptr(sink, ptr, length)

        # Other pointers print the NUL-terminated bytes they point at
        # (LANGUAGE_SPEC "other pointers"; ritz1's fmt_write_cstr). The scan
        # is in bytes whatever the pointee: a `*Point` must not
        # load a whole `%Point` per step and `icmp` it against 0.
        elif isinstance(ty, ir.PointerType):
            if ty.pointee != self.i8:
                value = self.builder.bitcast(value, self.i8.as_pointer())
            return self._emit_sink_cstr(sink, value)

        # Boolean - print "true" or "false"
        elif ty == self.i1:
            true_str = self._get_string_constant("true")
            false_str = self._get_string_constant("false")
            true_ptr = self.builder.gep(true_str, [ir.Constant(self.i64, 0), ir.Constant(self.i64, 0)])
            false_ptr = self.builder.gep(false_str, [ir.Constant(self.i64, 0), ir.Constant(self.i64, 0)])
            ptr = self.builder.select(value, true_ptr, false_ptr)
            length = self.builder.select(value, ir.Constant(self.i64, 4), ir.Constant(self.i64, 5))
            return self._sink_write_ptr(sink, ptr, length)

        elif isinstance(ty, ir.IntType):
            ptr, length = self._format_int_digits(value, expr)
            return self._sink_write_ptr(sink, ptr, length)
        return None

    def _emit_sink_cstr(self, sink, ptr: ir.Value):
        """Write a NUL-terminated string to `sink` using strlen + write."""
        # Calculate length with loop
        len_loop = self.current_fn.append_basic_block("strlen.loop")
        len_body = self.current_fn.append_basic_block("strlen.body")
        len_done = self.current_fn.append_basic_block("strlen.done")

        # Initialize length counter
        len_ptr = self.builder._entry_alloca(self.i64, "strlen.len")  #
        self.builder.store(ir.Constant(self.i64, 0), len_ptr)
        self.builder.branch(len_loop)

        # Loop check: while *(ptr + len) != 0
        self.builder.position_at_end(len_loop)
        curr_len = self.builder.load(len_ptr)
        char_ptr = self.builder.gep(ptr, [curr_len])
        char_val = self.builder.load(char_ptr)
        is_zero = self.builder.icmp_unsigned('==', char_val, ir.Constant(self.i8, 0))
        self.builder.cbranch(is_zero, len_done, len_body)

        # Loop body: increment and continue
        self.builder.position_at_end(len_body)
        curr_len2 = self.builder.load(len_ptr)
        new_len = self.builder.add(curr_len2, ir.Constant(self.i64, 1))
        self.builder.store(new_len, len_ptr)
        self.builder.branch(len_loop)

        # Done: call write
        self.builder.position_at_end(len_done)
        final_len = self.builder.load(len_ptr)
        return self._sink_write_ptr(sink, ptr, final_len)

    def _emit_unsafe_block(self, stmt: rast.UnsafeBlock):
        """Emit an unsafe block.

        Unsafe blocks allow raw pointer operations that would otherwise be
        forbidden. The in_unsafe flag tracks whether we're in such a block.

        Syntax:
            unsafe
                *ptr = value    # Raw pointer deref (write)
                let x = *ptr    # Raw pointer deref (read)
                ptr.cast::<T>() # Raw pointer cast
        """
        # Save previous unsafe state (for nested unsafe blocks)
        prev_unsafe = self.in_unsafe
        self.in_unsafe = True

        try:
            # Emit body statements
            for body_stmt in stmt.body.stmts:
                if self._emit_stmt(body_stmt):
                    break  # Block terminated (return/break/continue)
            # The body's trailing expression, as _emit_while's. It was
            # dropped, so `unsafe` + `if c` + `break` never ran.
            self._emit_discarded_tail(stmt.body.expr)
        finally:
            # Restore previous state
            self.in_unsafe = prev_unsafe

        return False  # Unsafe block doesn't terminate control flow

    # x86_64 register names an asm block's text may use (`%eax`, `%r8d`,
    # ...), by the 64-bit register they are part of (LANGUAGE_SPEC §18.6).
    _ASM_REG_PARTS = {
        'rax': ('rax', 'eax', 'ax', 'al', 'ah'),
        'rcx': ('rcx', 'ecx', 'cx', 'cl', 'ch'),
        'rdx': ('rdx', 'edx', 'dx', 'dl', 'dh'),
        'rbx': ('rbx', 'ebx', 'bx', 'bl', 'bh'),
        'rsp': ('rsp', 'esp', 'sp', 'spl'),
        'rbp': ('rbp', 'ebp', 'bp', 'bpl'),
        'rsi': ('rsi', 'esi', 'si', 'sil'),
        'rdi': ('rdi', 'edi', 'di', 'dil'),
        **{f'r{n}': (f'r{n}', f'r{n}d', f'r{n}w', f'r{n}b') for n in range(8, 16)},
    }
    _ASM_REG_OF = {part: reg for reg, parts in _ASM_REG_PARTS.items() for part in parts}
    _ASM_TEXT_REG = re.compile(r'%([a-z][a-z0-9]*)\b')
    _ASM_OPERAND = re.compile(r'\{\{|\}\}|\{([A-Za-z_][A-Za-z0-9_]*)\}(?=([0-9])?)')

    def _emit_asm(self, stmt: rast.AsmStmt):
        """Emit an `asm` block as one LLVM `call asm sideeffect`, in AT&T
        dialect (LANGUAGE_SPEC §18.6 "Lowering", LARB R50, AGAST #3396).

        Direction is what the clauses declare: an operand only the text names
        is an input.  Constraints are the outputs, `=&r` or `={reg}` when
        pinned; then the inputs, `r` or `{reg}`, each `inout` tied to its
        output by number; then `~{reg}` for each register the text names or
        a `clobber` clause adds (never rsp or rbp, nor one pinned to an
        output: LLVM would drop an inout's tie), and memory, dirflag, fpsr and flags.  The
        template is the text, each `{name}` as `$N` (`${N}` when a digit
        follows) and `$` as `$$`.
        ritz1 emits the same (#3395).  The parser has checked everything
        that needs no types; the operands' scope, type and place are checked
        here.
        """
        target_arch = self.target.split('-', 1)[0]
        if target_arch != stmt.arch:
            raise EmitError(f"asm block is for {stmt.arch}, but the target is {self.target}",
                            stmt.arch_span)

        outputs = [o for o in stmt.operands if o.direction in ('out', 'inout')]
        inputs = [o for o in stmt.operands if o.direction in ('in', 'inout')]
        number = {o.name: i for i, o in enumerate(outputs)}
        for i, o in enumerate(inputs):
            number.setdefault(o.name, len(outputs) + i)

        constraints = []
        output_addrs = []
        output_types = []
        for o in outputs:
            addr = self._asm_output_place(o)
            ty = addr.type.pointee
            self._check_asm_operand_type(o, ty)
            output_addrs.append(addr)
            output_types.append(ty)
            constraints.append(f"={{{o.reg}}}" if o.reg else "=&r")
        input_values = []
        for o in inputs:
            value = self._asm_input_value(o)
            self._check_asm_operand_type(o, value.type)
            input_values.append(value)
            if o.direction == 'inout':
                constraints.append(str(number[o.name]))
            else:
                constraints.append(f"{{{o.reg}}}" if o.reg else "r")

        # Clobbers: registers the text names, then `clobber` clauses, in the
        # registers' encoding order.
        clobbered = set(stmt.clobbers)
        for line, _ in stmt.lines:
            for m in self._ASM_TEXT_REG.finditer(line):
                reg = self._ASM_REG_OF.get(m.group(1))
                if reg:
                    clobbered.add(reg)
        # Never rsp / rbp (as ritz1); nor a register pinned to an output:
        # LLVM would drop an `inout`'s tie to its input.
        clobbered -= {'rsp', 'rbp'} | {o.reg for o in outputs if o.reg}
        constraints += [f"~{{{reg}}}" for reg in self._ASM_REG_PARTS if reg in clobbered]
        constraints += ["~{memory}", "~{dirflag}", "~{fpsr}", "~{flags}"]

        def operand(m):
            if m.group(1) is None:
                return m.group(0)[0]      # `{{` / `}}`: a literal brace
            n = number[m.group(1)]
            return f"${{{n}}}" if m.group(2) else f"${n}"     # `${N}` before a digit
        template = '\n'.join(self._ASM_OPERAND.sub(operand, line.replace('$', '$$'))
                              for line, _ in stmt.lines)
        # llvmlite writes the string as given: escape it for LLVM IR.
        template = ''.join(chr(b) if 32 <= b < 127 and b not in (34, 92) else f"\\{b:02X}"
                           for b in template.encode('utf-8'))

        if not outputs:
            ret_type = self.void
        elif len(outputs) == 1:
            ret_type = output_types[0]
        else:
            ret_type = ir.LiteralStructType(output_types)
        asm_fn_type = ir.FunctionType(ret_type, [v.type for v in input_values])
        asm_val = ir.InlineAsm(asm_fn_type, template, ','.join(constraints), side_effect=True)
        result = self.builder.call(asm_val, input_values)

        # Each output is stored back to its place.
        if len(outputs) == 1:
            self.builder.store(result, output_addrs[0])
        else:
            for i, addr in enumerate(output_addrs):
                self.builder.store(self.builder.extract_value(result, i), addr)
        return None

    def _asm_operand_unknown(self, o: rast.AsmOperand) -> EmitError:
        return EmitError(f"asm operand '{o.name}' is not a local, a parameter or a global", o.span)

    def _asm_output_place(self, o: rast.AsmOperand) -> ir.Value:
        """The address `out`/`inout` operand `o` is stored back to: a local
        other than a `let`, a parameter, or a global `var` (§18.6).  In
        ritz1's words (emitter_asm.ritz)."""
        name = o.name
        word = f"asm '{o.direction}' operand '{name}'"
        if name in self.locals and not self._is_let_slot(name):
            return self.locals[name][0]
        if name in self.locals or name in self.params:
            raise EmitError(f"{word} is a `let` binding, not an assignable place: "
                            "declare it `var`", o.span)
        if name in self.constants or self._is_const_array_name(name):
            raise EmitError(f"{word} is a const, not an assignable place", o.span)
        if name in self.globals:
            return self.globals[name][0]
        raise self._asm_operand_unknown(o)

    def _asm_input_value(self, o: rast.AsmOperand) -> ir.Value:
        """The value of input (or `inout`) operand `o`: a local, a
        parameter, a global or a constant, not a fn or an enum variant."""
        name = o.name
        if not (name in self.locals or name in self.params or name in self.globals
                or name in self.constants):
            raise self._asm_operand_unknown(o)
        return self._emit_expr(rast.Ident(o.span, name))

    def _check_asm_operand_type(self, o: rast.AsmOperand, ty: ir.Type) -> None:
        """An operand is an integer or a pointer; `bool` is an `i1`, which no
        register constraint takes (§18.6)."""
        if isinstance(ty, ir.PointerType) or (isinstance(ty, ir.IntType) and ty.width > 1):
            return
        raise EmitError(f"asm operand '{o.name}' must be an integer or a pointer", o.span)

    def _emit_short_circuit_and(self, expr: rast.BinOp):
        """Emit short-circuit AND: left && right.

        Evaluates left first. If left is false, returns false without
        evaluating right. Only evaluates right if left is true.
        """
        # Evaluate left operand
        left = self._emit_expr(expr.left)

        left_bool = self._require_bool(left, expr.left, f"operand of `{bool_rules.SPELLING.get(expr.op, expr.op)}`")

        # Create blocks
        eval_right_block = self.current_fn.append_basic_block("and.right")
        merge_block = self.current_fn.append_basic_block("and.merge")

        # Remember entry block for phi
        entry_block = self.builder.block

        # If left is false, short-circuit to merge (result is false)
        # If left is true, evaluate right
        self.builder.cbranch(left_bool, eval_right_block, merge_block)

        # Evaluate right operand
        self.builder.position_at_end(eval_right_block)
        right = self._emit_expr(expr.right)

        right_bool = self._require_bool(right, expr.right, f"operand of `{bool_rules.SPELLING.get(expr.op, expr.op)}`")

        right_exit_block = self.builder.block
        self.builder.branch(merge_block)

        # Merge block with phi node
        self.builder.position_at_end(merge_block)
        result = self.builder.phi(self.i1)
        result.add_incoming(ir.Constant(self.i1, 0), entry_block)  # false from short-circuit
        result.add_incoming(right_bool, right_exit_block)          # right result if evaluated

        return result

    def _emit_short_circuit_or(self, expr: rast.BinOp):
        """Emit short-circuit OR: left || right.

        Evaluates left first. If left is true, returns true without
        evaluating right. Only evaluates right if left is false.
        """
        # Evaluate left operand
        left = self._emit_expr(expr.left)

        left_bool = self._require_bool(left, expr.left, f"operand of `{bool_rules.SPELLING.get(expr.op, expr.op)}`")

        # Create blocks
        eval_right_block = self.current_fn.append_basic_block("or.right")
        merge_block = self.current_fn.append_basic_block("or.merge")

        # Remember entry block for phi
        entry_block = self.builder.block

        # If left is true, short-circuit to merge (result is true)
        # If left is false, evaluate right
        self.builder.cbranch(left_bool, merge_block, eval_right_block)

        # Evaluate right operand
        self.builder.position_at_end(eval_right_block)
        right = self._emit_expr(expr.right)

        right_bool = self._require_bool(right, expr.right, f"operand of `{bool_rules.SPELLING.get(expr.op, expr.op)}`")

        right_exit_block = self.builder.block
        self.builder.branch(merge_block)

        # Merge block with phi node
        self.builder.position_at_end(merge_block)
        result = self.builder.phi(self.i1)
        result.add_incoming(ir.Constant(self.i1, 1), entry_block)  # true from short-circuit
        result.add_incoming(right_bool, right_exit_block)          # right result if evaluated

        return result

    def _emit_if(self, if_expr: rast.If, discard: bool = False):
        """Emit an if expression/statement. Returns phi value if if-expr has value, else None.

        `discard`: the if's value goes nowhere (a statement, or a procedure's
        tail), so its arms are not merged and None is returned (AGAST #4070:
        a unit-call arm's dummy i32 beside a struct arm made an i32 phi fed
        the struct, which clang refused).
        """
        cond = self._emit_cond_expr(if_expr.cond)

        self._require_bool(cond, if_expr.cond, "if condition")

        # Create blocks
        then_block = self.current_fn.append_basic_block("if.then")
        else_block = self.current_fn.append_basic_block("if.else") if if_expr.else_block else None
        end_block = self.current_fn.append_basic_block("if.end")

        # Branch
        if else_block:
            self.builder.cbranch(cond, then_block, else_block)
        else:
            self.builder.cbranch(cond, then_block, end_block)

        # Then block
        self.builder.position_at_end(then_block)
        saved_returned = self.has_returned
        self.has_returned = False

        self._push_drop_scope()
        for s in if_expr.then_block.stmts:
            result = self._emit_stmt(s)
            if result is True:
                break

        # Handle trailing expression in then block - capture value for phi
        then_value = None
        if not self.builder.block.is_terminated and if_expr.then_block.expr:
            if isinstance(if_expr.then_block.expr, rast.If):
                then_value = self._emit_if(if_expr.then_block.expr, discard)
            elif discard:
                then_value = self._emit_unread(if_expr.then_block.expr)
            else:
                then_value = self._emit_expr_with_expected_enum(
                    if_expr.then_block.expr,
                    getattr(self, '_expected_enum_name', None))
        self._leave_drop_scope()

        # DON'T branch yet - we may need to add type conversion first
        then_exit_block = self.builder.block  # Remember where we are after then block
        then_returned = self.has_returned
        then_value = self._seal_left_arm(then_value)
        then_terminated = self.builder.block.is_terminated

        # Else block
        else_value = None
        else_exit_block = None
        else_returned = False
        if if_expr.else_block:
            self.builder.position_at_end(else_block)
            self.has_returned = False

            self._push_drop_scope()
            for s in if_expr.else_block.stmts:
                result = self._emit_stmt(s)
                if result is True:
                    break

            # Handle trailing expression in else block - capture value for phi
            if not self.builder.block.is_terminated and if_expr.else_block.expr:
                if isinstance(if_expr.else_block.expr, rast.If):
                    else_value = self._emit_if(if_expr.else_block.expr, discard)
                elif discard:
                    else_value = self._emit_unread(if_expr.else_block.expr)
                else:
                    else_value = self._emit_expr_with_expected_enum(
                        if_expr.else_block.expr,
                        getattr(self, '_expected_enum_name', None))
            self._leave_drop_scope()

            # DON'T branch yet
            else_exit_block = self.builder.block  # Remember where we are after else block
            else_returned = self.has_returned
            else_value = self._seal_left_arm(else_value)
            else_terminated = self.builder.block.is_terminated

        # If both branches have values with different types, convert BEFORE branching
        target_type = None
        # The arms as they were before the merge converted them.
        pre_merge = (then_value, else_value)
        # A discarded if whose arm has no value (a statement
        # match ending the tail `else` of a procedure) merges nothing, so the
        # arms' types are not compared: reading that arm's type was an error.
        # Two valued arms are still compared when discarded, so a clash such
        # as `if c then h() else q()` (f64 vs *u8) is still refused.
        valueless_arm = (has_no_value(then_value) or has_no_value(else_value)
                         or self._ends_in_procedure_call(if_expr.then_block)
                         or self._ends_in_procedure_call(if_expr.else_block))
        # A discarded if whose arms are a bool and something else (a unit
        # call's dummy i32 beside `s.push(c)`) merges nothing either: there
        # is no slot for the bool to land in (ritz1 agrees).
        bool_beside_other = (
            discard and not valueless_arm
            and then_value is not None and else_value is not None
            and then_value.type != else_value.type
            and self.i1 in (then_value.type, else_value.type))
        if (then_value is not None and else_value is not None
                and not (discard and valueless_arm) and not bool_beside_other):
            if then_value.type != else_value.type:
                # A float-annotated initialiser fixes the merge type:
                # by size alone, i64 vs f64 kept the THEN type and `if c then
                # 0 else 1.5` truncated 1.5 to 1.
                float_ty = self._float_merge_type(if_expr)
                arm_types = (then_value.type, else_value.type)
                # Unannotated, an int arm next to a float arm has no merge
                # type: by size, i64 vs f64 kept the THEN type and truncated
                # 1.5 to 1.
                if float_ty is None:
                    self._reject_mixed_int_float_arms(if_expr, arm_types)
                    # unannotated, by size `then 1.5 else p` merged
                    # at i8* too: a float arm makes it a float merge.
                    self._reject_pointer_beside_float([
                        (then_value, if_expr.then_block.expr),
                        (else_value, if_expr.else_block.expr)])
                else:
                    # by size, `then p else 1.5` merged at i8*.
                    self._reject_pointer_into_float(
                        then_value, float_ty, if_expr.then_block.expr)
                    self._reject_pointer_into_float(
                        else_value, float_ty, if_expr.else_block.expr)
                # All-int arms convert too, each on its own: merged
                # at i64 first, `if c then k else 1` (k: i32) was refused
                # as a lossy i64 -> f64.
                if (float_ty is not None
                        and all(self._is_float_arm_convertible(t)
                                for t in arm_types)):
                    target_type = float_ty
                # An f32 arm next to a float-literal arm merges at f32: the
                # literal takes the other side's width (§7.5), so `if d > 0.0
                # then x / d else 0.0` (x: f32) stays an f32.
                elif (then_value.type == self.f32
                        and isinstance(else_value.type, ir.DoubleType)
                        and self._float_literal_only(if_expr.else_block)):
                    target_type = self.f32
                elif (else_value.type == self.f32
                        and isinstance(then_value.type, ir.DoubleType)
                        and self._float_literal_only(if_expr.then_block)):
                    target_type = self.f32
                # `@a` of two arrays of different lengths into a Span slot:
                # each arm becomes its own span, so each keeps its length.
                elif self._span_of_array_arms(arm_types):
                    target_type = self._ritz_type_to_llvm(self.expected_ritz_type)
                # Pick the larger type
                elif self._type_size(else_value.type) > self._type_size(then_value.type):
                    target_type = else_value.type
                else:
                    target_type = then_value.type

                # Convert then value if needed (while still in else block, go back to then)
                if then_value.type != target_type and not then_terminated:
                    self.builder.position_at_end(then_exit_block)
                    then_value = self._convert_type(then_value, target_type)
                    then_exit_block = self.builder.block

                # Convert else value if needed
                if else_value.type != target_type and not else_terminated:
                    self.builder.position_at_end(else_exit_block)
                    else_value = self._convert_type(else_value, target_type)
                    else_exit_block = self.builder.block
            else:
                # Types are already the same
                target_type = then_value.type

        # NOW add the branches
        if not then_terminated:
            self.builder.position_at_end(then_exit_block)
            self.builder.branch(end_block)

        if else_exit_block and not else_terminated:
            self.builder.position_at_end(else_exit_block)
            self.builder.branch(end_block)

        # Position at end block
        self.builder.position_at_end(end_block)

        # Restore has_returned
        self.has_returned = saved_returned or (then_returned and else_returned)
        if discard:
            return None

        # Create phi node if both branches have values
        if then_value is not None and else_value is not None:
            merged = self._merge_large_struct_arms(
                [(then_value, then_exit_block), (else_value, else_exit_block)])
            if merged is not None:
                return merged
            phi = self.builder.phi(then_value.type)  # Types should match now after conversion
            phi.add_incoming(then_value, then_exit_block)
            phi.add_incoming(else_value, else_exit_block)
            self._note_int_merge(phi, pre_merge)
            return phi

        # One arm diverged (return/break/continue) and the other has a value:
        # end_block's only predecessor is the surviving arm, so
        # its value dominates the use. Returning None here bound 0 instead.
        if if_expr.else_block:
            if then_value is not None and else_value is None and else_terminated:
                return then_value
            if else_value is not None and then_value is None and then_terminated:
                return else_value

        return None

    def _span_of_array_arms(self, arm_types) -> bool:
        """True when an if lands in a Span slot and an arm is a pointer to an
        array: merged as pointers, the arms would share one array length."""
        expected = self.expected_ritz_type
        return (isinstance(expected, rast.NamedType)
                and (expected.name == 'Span' or expected.name.startswith('Span$'))
                and any(isinstance(t, ir.PointerType) and isinstance(t.pointee, ir.ArrayType)
                        for t in arm_types))

    def _emit_unread(self, expr: rast.Expr):
        """Emit `expr`, whose value nothing reads.  An `if` in that place,
        or one that is an arm body of a `match` there, or a block's last
        line there, joins no phi: its arms needn't agree on a type."""
        if isinstance(expr, rast.If):
            return self._emit_if(expr, discard=True)
        if isinstance(expr, rast.Block):
            return self._emit_block_expr(expr, unread=True)
        if not isinstance(expr, rast.Match):
            return self._emit_expr(expr)
        self._unread_matches.add(id(expr))
        try:
            return self._emit_expr(expr)
        finally:
            self._unread_matches.discard(id(expr))

    def _emit_arm_body(self, match: rast.Match, body: rast.Expr):
        """A match arm's value; no value when nothing reads the match's."""
        if id(match) in self._unread_matches:
            value = self._emit_unread(body)
            return ir.Undefined if value is None else value
        return self._emit_expr_with_expected_enum(
            body, getattr(self, '_expected_enum_name', None))

    def _seal_left_arm(self, value):
        """An if arm's value, or None if the arm left on every path.

        A nested match or if/else each of whose arms returns sets
        has_returned but leaves its merge block open, holding a dummy value
        no path reaches.  That block ends in `unreachable` here, so the arm
        merges as a diverged one, not as an `i32 0` beside the other arm's
        struct in the if's phi.  An arm that stopped the program (a call to
        `unreachable`) ends its block and has no value either.
        """
        if self.builder.block.is_terminated and value is ir.Undefined:
            return None
        if not self.has_returned or self.builder.block.is_terminated:
            return value
        self.builder.unreachable()
        return None

    def _emit_discarded_tail(self, tail: rast.Expr | None) -> None:
        """A `while` / `for` / `unsafe` body's trailing expression, if the
        body reaches it.  Its value is discarded (AGAST #3749) and, like a
        statement's, its temporaries drop at its end, once per iteration in
        a loop (§13.6): left in the loop statement's frame, each slot dropped
        once, after the loop, and an arm's call leaked on every other
        iteration (AGAST #4592)."""
        if self.builder.block.is_terminated or tail is None:
            return
        self._temp_frames.append([])
        try:
            self._emit_unread(tail)
        finally:
            frame = self._temp_frames.pop()
        if frame and not self.builder.block.is_terminated:
            self._drop_temp_frame(frame)

    def _emit_while(self, stmt: rast.WhileStmt) -> None:
        """Emit a while loop."""
        cond_block = self.current_fn.append_basic_block("while.cond")
        body_block = self.current_fn.append_basic_block("while.body")
        end_block = self.current_fn.append_basic_block("while.end")

        # Push loop context for break/continue
        self.loop_stack.append((cond_block, end_block))
        self._loop_drop_depth.append(len(self.drop_scope_stack))
        self._loop_temp_depth.append(len(self._temp_frames))

        # Jump to condition
        self.builder.branch(cond_block)

        # Condition
        self.builder.position_at_end(cond_block)
        cond = self._emit_cond_expr(stmt.cond)
        self._require_bool(cond, stmt.cond, "while condition")
        self.builder.cbranch(cond, body_block, end_block)

        # Body
        self.builder.position_at_end(body_block)
        saved_returned = self.has_returned
        self.has_returned = False

        self._push_drop_scope()
        for s in stmt.body.stmts:
            result = self._emit_stmt(s)
            if result is True:
                break

        self._emit_discarded_tail(stmt.body.expr)
        self._leave_drop_scope()

        if not self.builder.block.is_terminated:
            self.builder.branch(cond_block)

        self.has_returned = saved_returned

        # Pop loop context
        self.loop_stack.pop()
        self._loop_drop_depth.pop()
        self._loop_temp_depth.pop()

        # End
        self.builder.position_at_end(end_block)
        return None

    def _emit_for(self, stmt: rast.ForStmt) -> None:
        """Emit a for loop.

        Desugars `for x in start..end` to:
            var x = start
            while x < end:   # (or <= for inclusive)
                body
                x = x + 1
        """
        # Normalize parser edge-cases (e.g. `for i in 0..n - 1` parses as
        # BinOp('-', Range(0..n), 1); `for i in 0..n as usize` parses as
        # BinOp('as', Range(0..n), usize)).
        iter_expr = self._normalize_for_iter_expr(stmt.iter)

        # Support both range loops and iterable loops (arrays/Vec-like values).
        if not isinstance(iter_expr, rast.Range):
            return self._emit_for_iterable(stmt)

        range_expr = iter_expr
        if range_expr.start is None or range_expr.end is None:
            raise NotImplementedError("for loop requires both start and end in range")

        # Emit start and end values
        start_val = self._emit_expr(range_expr.start)
        end_val = self._emit_expr(range_expr.end)

        # Determine the type of the loop variable
        # If start is 0 (default i64) but end is a different int type, use end's type
        # This handles common case: for i in 0..count where count is i32
        loop_ty = start_val.type
        if start_val.type != end_val.type:
            # an untyped literal bound takes the other bound's
            # type when it fits, as a binary operator's literal operand does
            # (LARB R21): `for i in 1..n` with `n: i32` binds `i: i32`, as
            # `0..n` always did. One that doesn't fit widens, as below.
            adopted = self._for_literal_bound_type(range_expr, start_val, end_val)
            if adopted is not None:
                loop_ty, start_val, end_val = adopted
            else:
                # Otherwise widen the narrower bound to the larger type, by its
                # own Ritz type as binary operators do: a u32
                # start of 3000000000 zero-extends; an i32 of -3 sign-extends.
                # The narrower bound is under 64 bits, hence `narrowed`.
                if self._type_size(start_val.type) > self._type_size(end_val.type):
                    loop_ty = start_val.type
                    end_val = self._widen_for_bound(range_expr.end, end_val, loop_ty)
                else:
                    loop_ty = end_val.type
                    start_val = self._widen_for_bound(range_expr.start, start_val, loop_ty)

        # Create the loop variable (allocate in entry block to prevent stack leaks in nested loops)
        loop_var = self._alloca_in_entry_block(loop_ty, stmt.var)
        self.builder.store(start_val, loop_var)

        # the range compares unsigned when a bound is
        # unsigned, and the loop variable has that same type in the body, so
        # `j / 2` with `j = 1 << 63` is a udiv. Decided once, from the bounds
        # as they read before `j` is bound, so the two can't disagree.
        unsigned = self._for_range_unsigned(range_expr, loop_ty)

        # Add to local vars scope
        self.locals[stmt.var] = (loop_var, loop_ty)
        # Always set, signed too: a stale entry from an earlier `for j` over
        # u64 bounds would otherwise make this `j` unsigned.
        if isinstance(loop_ty, ir.IntType):
            prefix = 'u' if unsigned else 'i'
            self.ritz_types[stmt.var] = rast.NamedType(
                None, f"{prefix}{loop_ty.width}", [])
        else:
            self.ritz_types.pop(stmt.var, None)

        # Create basic blocks
        cond_block = self.current_fn.append_basic_block("for.cond")
        body_block = self.current_fn.append_basic_block("for.body")
        incr_block = self.current_fn.append_basic_block("for.incr")
        end_block = self.current_fn.append_basic_block("for.end")

        # Push loop context for break/continue
        # continue goes to increment block, break goes to end block
        self.loop_stack.append((incr_block, end_block))
        self._loop_drop_depth.append(len(self.drop_scope_stack))
        self._loop_temp_depth.append(len(self._temp_frames))

        # Jump to condition
        self.builder.branch(cond_block)

        # Condition block
        self.builder.position_at_end(cond_block)
        current_val = self.builder.load(loop_var)

        # Compare: x < end (or x <= end for inclusive), signed by `unsigned`.
        cmp_op = '<=' if range_expr.inclusive else '<'
        if unsigned:
            cond = self.builder.icmp_unsigned(cmp_op, current_val, end_val)
        else:
            cond = self.builder.icmp_signed(cmp_op, current_val, end_val)

        self.builder.cbranch(cond, body_block, end_block)

        # Body block
        self.builder.position_at_end(body_block)
        saved_returned = self.has_returned
        self.has_returned = False

        self._push_drop_scope()
        for s in stmt.body.stmts:
            result = self._emit_stmt(s)
            if result is True:
                break

        self._emit_discarded_tail(stmt.body.expr)
        self._leave_drop_scope()

        # Jump to increment if not terminated
        if not self.builder.block.is_terminated:
            self.builder.branch(incr_block)

        self.has_returned = saved_returned

        # Increment block
        self.builder.position_at_end(incr_block)
        current_val = self.builder.load(loop_var)
        incremented = self.builder.add(current_val, ir.Constant(loop_ty, 1))
        self.builder.store(incremented, loop_var)
        self.builder.branch(cond_block)

        # Pop loop context
        self.loop_stack.pop()
        self._loop_drop_depth.pop()
        self._loop_temp_depth.pop()

        # End block
        self.builder.position_at_end(end_block)
        return None

    def _normalize_for_iter_expr(self, expr: rast.Expr) -> rast.Expr:
        """Normalize parser edge-cases so range loops still lower as ranges.

        Handles:
        - `for i in 0..n as usize` parsed as BinOp('as', Range(...), usize)
        - `for i in 0..n - 1`      parsed as BinOp('-', Range(0..n), 1)
        - `for i in (0..n) as ty`  parsed as Cast(Range(...), ty)
        """
        if isinstance(expr, rast.Range):
            return expr

        if isinstance(expr, rast.BinOp):
            # Unwrap trailing casts over a range.
            if expr.op == 'as' and isinstance(expr.left, rast.Range):
                return expr.left
            if expr.op == 'as':
                normalized_left = self._normalize_for_iter_expr(expr.left)
                if isinstance(normalized_left, rast.Range):
                    return normalized_left

            # `for i in 0..n - 1` -> Range(0, BinOp('-', n, 1))
            if isinstance(expr.left, rast.Range):
                left_range = expr.left
                adjusted_end = rast.BinOp(expr.span, expr.op, left_range.end, expr.right)
                return rast.Range(left_range.span, left_range.start, adjusted_end, left_range.inclusive)

        if isinstance(expr, rast.Cast):
            normalized_inner = self._normalize_for_iter_expr(expr.expr)
            if isinstance(normalized_inner, rast.Range):
                return normalized_inner

        return expr

    def _emit_for_iterable(self, stmt: rast.ForStmt) -> None:
        """Emit `for x in iterable` loops for arrays and Vec-like values.

        Desugars `for x in iterable` to indexed iteration:
            var idx: i64 = 0
            while idx < len(iterable):
                let x = iterable[idx]
                body
                idx = idx + 1

        The iterable is evaluated once, and a place is walked where it is:
        the loop sees what its body writes (§6.3, AGAST #2387), and reads
        `len` and `data` on every pass. Only an rvalue gets a slot.
        """
        iter_kind = None
        elem_ty = None
        arr_ptr = None
        arr_len = None
        vec_ptr = None

        # Special-case bare identifiers that don't materialize through
        # `_emit_expr` (const arrays, global arrays, locals storing arrays).
        # Locals first, as every other read: binder_names keeps a
        # local from taking a global's name, so the order can't change what is
        # read, but an order unique to this path is a trap.
        iter_val = None
        if isinstance(stmt.iter, rast.Ident):
            name = stmt.iter.name
            found = (self.locals.get(name) or self.const_arrays.get(name)
                     or self.globals.get(name))
            if found is not None and isinstance(found[1], ir.ArrayType):
                iter_kind = "array_ptr"
                arr_ptr, ty = found
                elem_ty = ty.element
                arr_len = ty.count

        if iter_kind is None:
            iter_val = self._emit_for_iter_value(stmt.iter)

            if isinstance(iter_val.type, ir.ArrayType):
                iter_kind = "array"
                elem_ty = iter_val.type.element
                arr_ptr = self._alloca_in_entry_block(iter_val.type, "for.arr")
                self.builder.store(iter_val, arr_ptr)
                arr_len = iter_val.type.count
            elif isinstance(iter_val.type, ir.PointerType) and isinstance(iter_val.type.pointee, ir.ArrayType):
                iter_kind = "array_ptr"
                elem_ty = iter_val.type.pointee.element
                arr_ptr = iter_val
                arr_len = iter_val.type.pointee.count
            else:
                vec_candidate_ptr = None
                if isinstance(iter_val.type, ir.PointerType) and isinstance(iter_val.type.pointee, ir.BaseStructType):
                    vec_candidate_ptr = iter_val
                elif isinstance(iter_val.type, ir.BaseStructType):
                    temp_vec = self._alloca_in_entry_block(iter_val.type, "for.vec")
                    self.builder.store(iter_val, temp_vec)
                    vec_candidate_ptr = temp_vec

                if vec_candidate_ptr is not None:
                    src_elems = vec_candidate_ptr.type.pointee.elements
                    if (
                        len(src_elems) >= 2
                        and isinstance(src_elems[0], ir.PointerType)
                        and isinstance(src_elems[1], ir.IntType)
                    ):
                        iter_kind = "vec_like"
                        vec_ptr = vec_candidate_ptr
                        elem_ty = src_elems[0].pointee

        if iter_kind is None or elem_ty is None:
            # A user error, located at the iterable: `b.ptr` on a
            # `Box<H>` is the Box's own `*H` (LARB R17), and a `*H` is no
            # iterable.  A bare NotImplementedError escaped as a traceback.
            iter_ty_repr = ("null" if isinstance(stmt.iter, rast.NullLit)
                            else self._held_spelling(stmt.iter, iter_val.type))
            raise EmitError(
                f"for loop iterable not supported: a value of type `{iter_ty_repr}` is not "
                "an array, a pointer to one, or a `{ptr, len}` header such as a Vec",
                stmt.iter.span)

        idx_var = self._alloca_in_entry_block(self.i64, f"{stmt.var}.idx")
        self.builder.store(ir.Constant(self.i64, 0), idx_var)

        cond_block = self.current_fn.append_basic_block("for.iter.cond")
        body_block = self.current_fn.append_basic_block("for.iter.body")
        incr_block = self.current_fn.append_basic_block("for.iter.incr")
        end_block = self.current_fn.append_basic_block("for.iter.end")

        self.loop_stack.append((incr_block, end_block))
        self._loop_drop_depth.append(len(self.drop_scope_stack))
        self._loop_temp_depth.append(len(self._temp_frames))
        self.builder.branch(cond_block)

        prev_param = self.params.get(stmt.var)
        # the element binding is a `let`, so it must also hide
        # a same-named `var` for the body, and give it back afterwards.
        prev_local = self.locals.get(stmt.var)
        prev_ritz = self.ritz_types.get(stmt.var) if stmt.var in self.ritz_types else None

        self.builder.position_at_end(cond_block)
        idx_val = self.builder.load(idx_var)
        if iter_kind in ("array", "array_ptr"):
            len_val = ir.Constant(self.i64, arr_len)
        else:
            len_ptr = self.builder.gep(vec_ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 1)])
            len_raw = self.builder.load(len_ptr)
            len_val = len_raw if len_raw.type == self.i64 else self._convert_type(len_raw, self.i64)
        cond = self.builder.icmp_unsigned('<', idx_val, len_val)
        self.builder.cbranch(cond, body_block, end_block)

        self.builder.position_at_end(body_block)
        saved_returned = self.has_returned
        self.has_returned = False

        idx_val = self.builder.load(idx_var)
        if iter_kind in ("array", "array_ptr"):
            elem_ptr = self.builder.gep(arr_ptr, [ir.Constant(self.i32, 0), idx_val])
            elem_val = self.builder.load(elem_ptr)
        else:
            # The element in place, `*(v.data + i)`: never the
            # by-value `Vec<T>.get`, whose body is refused for a move-only T.
            data_ptr_ptr = self.builder.gep(vec_ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
            data_ptr = self.builder.load(data_ptr_ptr)
            elem_ptr = self.builder.gep(data_ptr, [idx_val])
            elem_val = self.builder.load(elem_ptr)

        self._bind_let(stmt.var, elem_val, elem_val.type)
        # the binding's Ritz type, for signedness. Without it a
        # u8 element widened with sext: `b as i32` was -56 for 200.
        elem_ritz = self._for_elem_ritz_type(stmt.iter, iter_kind, vec_ptr, elem_ty)
        if elem_ritz is not None:
            self.ritz_types[stmt.var] = elem_ritz
        else:
            self.ritz_types.pop(stmt.var, None)
        self._push_drop_scope()
        for s in stmt.body.stmts:
            result = self._emit_stmt(s)
            if result is True:
                break

        self._emit_discarded_tail(stmt.body.expr)
        self._leave_drop_scope()

        if not self.builder.block.is_terminated:
            self.builder.branch(incr_block)

        self.has_returned = saved_returned

        self.builder.position_at_end(incr_block)
        idx_val = self.builder.load(idx_var)
        next_idx = self.builder.add(idx_val, ir.Constant(self.i64, 1))
        self.builder.store(next_idx, idx_var)
        self.builder.branch(cond_block)

        self.loop_stack.pop()
        self._loop_drop_depth.pop()
        self._loop_temp_depth.pop()
        if prev_param is None:
            self.params.pop(stmt.var, None)
        else:
            self.params[stmt.var] = prev_param
        if prev_local is not None:
            self.locals[stmt.var] = prev_local
        if prev_ritz is None:
            self.ritz_types.pop(stmt.var, None)
        else:
            self.ritz_types[stmt.var] = prev_ritz

        self.builder.position_at_end(end_block)
        return None

    def _for_range_unsigned(self, range_expr: rast.Range, loop_ty: ir.Type) -> bool:
        """Is `for j in a..b` unsigned? It is when a bound is, by binary `<`'s
        rule (_operands_unsigned, #2361), so `for j in 0..big` with
        `big: u64 = 1 << 63` runs (#1636) and `-3..2` stays signed. This one
        answer picks the compare and `j`'s type in the body (#3328).

        At 64 bits only a u64 bound counts (LANGUAGE_SPEC §6.3, AGAST #4261):
        `-1..m` with `m: u32` widens to an i64 and compares signed, as an
        i64 and a u32 operand of `<` do. ritz1's for_range_unsigned."""
        narrowed = isinstance(loop_ty, ir.IntType) and loop_ty.width < 64
        for bound in (range_expr.start, range_expr.end):
            bits, unsigned = self._int_shape(bound, narrowed)
            if unsigned and (narrowed or bits == 64):
                return True
        return False

    def _for_literal_bound_type(self, range_expr: rast.Range, start_val: ir.Value,
                                end_val: ir.Value):
        """AGAST #4080: `(loop_ty, start, end)` when exactly one bound of
        `range_expr` is an untyped integer literal that fits the other's
        integer type, the literal re-materialised at that type; else None.

        The literal's fit is judged by the other bound's signedness, so
        `-1..n` with `n: u32` doesn't fit and widens to i64 as before. `0`
        fits every integer type, so `0..n` keeps the type it always had.
        """
        lit_start = self._untyped_int_literal(range_expr.start)
        lit_end = self._untyped_int_literal(range_expr.end)
        if (lit_start is None) == (lit_end is None):
            return None
        if lit_start is not None:
            lit_val, other, other_expr = lit_start, end_val, range_expr.end
        else:
            lit_val, other, other_expr = lit_end, start_val, range_expr.start
        if not isinstance(other.type, ir.IntType):
            return None
        width = other.type.width
        if lit_val != 0:
            unsigned = self._int_shape(other_expr, width < 64)[1]
            if not self._int_literal_fits(lit_val, width, unsigned):
                return None
        const = ir.Constant(other.type, lit_val)
        if lit_start is not None:
            return other.type, const, end_val
        return other.type, start_val, const

    def _widen_for_bound(self, bound: rast.Expr, val: ir.Value, ty: ir.Type) -> ir.Value:
        """The narrower bound `val` of a mixed-width range, widened to `ty` by
        its Ritz type: zext when unsigned, sext otherwise (AGAST #3327)."""
        if self._int_shape(bound, True)[1]:
            return self.builder.zext(val, ty)
        return self.builder.sext(val, ty)

    def _for_elem_ritz_type(self, it: rast.Expr, iter_kind: str, vec_ptr,
                            elem_ty: ir.Type) -> Optional[rast.Type]:
        """The Ritz type of what `for x in it` binds x to, if known (AGAST #2406).

        An array's is its element type.  A header's is what its `data` field,
        the first, points at: Vec<T>, Span<T> and StrView alike.  A type that
        doesn't lower to the element read is dropped, never guessed at.
        """
        found = None
        if iter_kind in ("array", "array_ptr"):
            arr = self._infer_ritz_type(it)
            while isinstance(arr, (rast.PtrType, rast.RefType)):
                arr = arr.inner
            if isinstance(arr, rast.ArrayType):
                found = arr.inner
        elif vec_ptr is not None:
            name = self._get_struct_name_from_type(vec_ptr.type.pointee)
            fields = self.struct_fields.get(name) if name else None
            if fields and isinstance(fields[0][1], (rast.PtrType, rast.RefType)):
                found = fields[0][1].inner
        if found is None:
            return None
        try:
            if self._ritz_type_to_llvm(found) != elem_ty:
                return None
        except ValueError:  # an unknown type: say nothing, as before
            return None
        return found

    def _held_spelling(self, expr: rast.Expr, got: ir.Type) -> str:
        """The type of `expr`, which was emitted as a `got`: its value, or the
        address of the place that holds it."""
        ty = self._infer_ritz_type(expr)
        if ty is not None and isinstance(got, ir.PointerType) \
                and self._ritz_type_to_llvm(ty) == got.pointee:
            got = got.pointee
        return self._type_spelling(str(got), ty)

    def _emit_for_iter_value(self, it: rast.Expr) -> ir.Value:
        """What a `for` walks: a pointer to the array or header `it` names, if
        that's in storage, and otherwise its value (AGAST #2387)."""
        parent, root = None, it
        while (isinstance(root, rast.Field)
               or (isinstance(root, rast.Index) and not isinstance(root.index, rast.Range))):
            parent, root = root, root.expr
        if isinstance(it, rast.Field) and self._array_len_of(it) is not None:
            return self._emit_expr(it)   # the integer N, which has no storage
        if isinstance(root, rast.UnaryOp) and root.op == '*':
            return self._for_place(it)
        if isinstance(root, rast.Ident):
            if self._for_root_has_storage(root.name, parent is None):
                return self._for_place(it)
            if (isinstance(parent, rast.Field) and not self._names_a_value(root.name)
                    and parent.field in self.globals):
                return self._for_reached_from(it, parent, self.globals[parent.field][0])  # `m.G`
            return self._emit_expr(it)
        if parent is None:
            return self._emit_expr(it)
        return self._for_reached_from(it, root, self._emit_expr(root))

    def _for_reached_from(self, it: rast.Expr, start: rast.Expr, val: ir.Value) -> ir.Value:
        """_emit_for_iter_value for `it`, reached from `start`, already emitted
        as `val`, which decides it: `mkp().a` is behind a pointer, so a place,
        and `mk().a` is a value nothing else can reach. The LLVM type is exact,
        and inference can't always say.
        """
        self._emitted_operands = {id(start): val}
        try:
            if isinstance(val.type, ir.PointerType):
                return self._for_place(it)
            return self._emit_expr(it)
        finally:
            self._emitted_operands = {}

    def _for_root_has_storage(self, name: str, bare: bool) -> bool:
        """Does `name`, at the root of a `for` iterable, lead to storage?

        A `let` held as an SSA value doesn't, and nothing can write to it. A
        reference param is a pointer: `h.a` reaches through it, but it's its
        own value when `bare`. Locals come first, then params, as in _emit_expr.
        """
        if name in self.locals:
            return True
        if name in self.params:
            return not bare and isinstance(self.params[name][1], ir.PointerType)
        return name in self.globals

    def _for_place(self, it: rast.Expr) -> ir.Value:
        """The storage of the place `it`, or the pointer it holds. Moves as
        `_emit_expr` would: the checker has a by-value iterable moved in."""
        if isinstance(it, rast.Ident):
            self._note_move(it)
        elif isinstance(it, rast.Field) and getattr(it, 'moves_field', False):
            self._note_field_move(it)
        self._reading_place = 1
        try:
            addr = self._emit_lvalue_addr(it)
        finally:
            self._reading_place = 0
        if isinstance(addr.type.pointee, (ir.ArrayType, ir.BaseStructType)):
            return addr
        return self.builder.load(addr)

    # comparison operators a failing assert reports both sides of.
    _ASSERT_CMP_OPS = ('==', '!=', '<', '<=', '>', '>=')
    _BOOL_OPS = _ASSERT_CMP_OPS + ('and', 'or', '&&', '||')

    # __ritz_assert_val's `kind` argument. ritz1 passes the same numbers.
    _ASSERT_SIGNED, _ASSERT_UNSIGNED, _ASSERT_PTR, _ASSERT_BOOL = 0, 1, 2, 3

    def _emit_assert(self, stmt: rast.AssertStmt) -> None:
        """Emit `assert cond[, "message"]` (LANGUAGE_SPEC §17.1, §19.2).

        Legal only in a [[test]] or [[test_helper]] fn. On failure it writes
        to stderr and exits with status 1:

            <file>:<line>: assertion failed[: <message> | : left OP right]
              left:  <value>         } when cond is `a OP b` over integers,
              right: <value>         } bools or pointers (AGAST #1869)
              in helper <fn> at <file>:<line>   } in a [[test_helper]] fn

        In a helper, <file>:<line> is the call site the running [[test]] fn
        recorded (_record_assert_site) — the line that identifies the failing
        test — or the assert's own location if no test has recorded one.
        """
        fn_name = fn_source_name(self.current_fn_def) if self.current_fn_def else "unknown"
        if not (self.in_test_fn or self.in_test_helper):
            raise EmitError(
                "assert is only allowed in [[test]] and [[test_helper]] "
                f"functions, not in '{fn_name}'",
                stmt.span,
            )

        own_loc = ""
        if stmt.span is not None:
            own_loc = f"{self._assert_basename(stmt.span.file)}:{stmt.span.line}"

        # `a OP b`: evaluate each operand once, then lower the comparison
        # through the ordinary BinOp path (signedness, literal re-typing,
        # null and enum handling) with those values substituted.
        operands = None
        cond_expr = stmt.condition
        if isinstance(cond_expr, rast.BinOp) and cond_expr.op in self._ASSERT_CMP_OPS:
            lv = self._emit_expr(cond_expr.left)
            rv = self._emit_expr(cond_expr.right)
            lk = self._assert_value_kind(lv, cond_expr.left)
            rk = self._assert_value_kind(rv, cond_expr.right)
            # One bool side makes both bool: ritz1 cannot tell `true` from
            # `1`, so it decides the same way (emit_assert_stmt).
            if self._ASSERT_BOOL in (lk, rk) and None not in (lk, rk):
                lk = rk = self._ASSERT_BOOL
            self._emitted_operands = {id(cond_expr.left): lv, id(cond_expr.right): rv}
            try:
                cond = self._emit_expr(cond_expr)
            finally:
                self._emitted_operands = {}
            if lk is not None and rk is not None:
                operands = ((lv, lk), (rv, rk))
        else:
            cond = self._emit_expr(cond_expr)

        self._require_bool(cond, cond_expr, "assert condition")

        pass_block = self.current_fn.append_basic_block("assert.pass")
        fail_block = self.current_fn.append_basic_block("assert.fail")
        self.builder.cbranch(cond, pass_block, fail_block)
        self.builder.position_at_end(fail_block)

        head = "assertion failed"
        if stmt.message:
            head += f": {stmt.message}"
        elif operands is not None:
            head += f": left {cond_expr.op} right"

        if getattr(self, "is_freestanding", False):
            # A kernel has no exit syscall and no fd 2: the
            # head line at the assert's own location goes to
            # ritz_platform_fatal, which adds the newline, in one call.  The
            # operand values and a helper's call site, which take a write
            # each, are a hosted report's.
            text = (f"{own_loc}: " if own_loc else "") + head
            buf = self._get_string_constant(text)
            zero = ir.Constant(self.i64, 0)
            self._emit_platform_fatal_stop(
                self.builder.gep(buf, [zero, zero]),
                ir.Constant(self.i64, len(text.encode("utf-8"))))
            self.builder.position_at_end(pass_block)
            return None
        head += "\n"

        self._emit_stdout_release(self.builder)
        if self.in_test_helper:
            # The test's call site if one was recorded, else our own.
            file_g, len_g, line_g = self._assert_site_globals()
            site_line = self.builder.load(line_g)
            has_site = self.builder.icmp_signed('!=', site_line, ir.Constant(self.i64, 0))
            site_bb = self.current_fn.append_basic_block("assert.site")
            own_bb = self.current_fn.append_basic_block("assert.own")
            head_bb = self.current_fn.append_basic_block("assert.head")
            self.builder.cbranch(has_site, site_bb, own_bb)
            self.builder.position_at_end(site_bb)
            self._emit_write_syscall(ir.Constant(self.i64, 2), self.builder.load(file_g),
                                     self.builder.load(len_g))
            self._assert_write_text(":")
            self._assert_write_value(site_line, self._ASSERT_SIGNED)
            self._assert_write_text(": ")
            self.builder.branch(head_bb)
            self.builder.position_at_end(own_bb)
            self._assert_write_text(f"{own_loc}: " if own_loc else "")
            self.builder.branch(head_bb)
            self.builder.position_at_end(head_bb)
            self._assert_write_text(head)
        else:
            self._assert_write_text((f"{own_loc}: " if own_loc else "") + head)

        if operands is not None:
            (lv, lk), (rv, rk) = operands
            self._assert_write_text("  left:  ")
            self._assert_write_value(lv, lk)
            self._assert_write_text("\n  right: ")
            self._assert_write_value(rv, rk)
            self._assert_write_text("\n")

        if self.in_test_helper:
            self._assert_write_text(f"  in helper {fn_name} at {own_loc or '?'}\n")

        # Hosted _exit(1): Linux 60, Harland 0x201.
        asm_ty = ir.FunctionType(self.i64, [self.i64, self.i64])
        asm_ir = ir.InlineAsm(asm_ty, "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}",
                              side_effect=True)
        self.builder.call(asm_ir, [ir.Constant(self.i64, self._hosted_exit_nr()),
                                   ir.Constant(self.i64, 1)])
        self.builder.unreachable()

        self.builder.position_at_end(pass_block)
        return None

    @staticmethod
    def _assert_basename(path: Optional[str]) -> str:
        """The file part of an assert location: the basename is enough."""
        path = path or "?"
        return path.rsplit("/", 1)[-1]

    def _assert_value_kind(self, value: ir.Value, expr: rast.Expr) -> Optional[int]:
        """How a failing assert prints `value`, or None if it cannot."""
        if isinstance(value.type, ir.IntType):
            if value.type.width == 1:
                return self._ASSERT_BOOL
            if self._expr_unsigned(expr):
                return self._ASSERT_UNSIGNED
            return self._ASSERT_SIGNED
        if isinstance(value.type, ir.PointerType):
            return self._ASSERT_PTR
        return None

    def _assert_write_text(self, text: str) -> None:
        """write(2, text) for a compile-time string."""
        if not text:
            return
        g = self._get_string_constant(text)
        zero = ir.Constant(self.i64, 0)
        self._emit_write_syscall(ir.Constant(self.i64, 2), self.builder.gep(g, [zero, zero]),
                                 ir.Constant(self.i64, len(text.encode("utf-8"))))

    def _assert_write_value(self, value: ir.Value, kind: int) -> None:
        """Print `value` to stderr via __ritz_assert_val."""
        if isinstance(value.type, ir.PointerType):
            value = self.builder.ptrtoint(value, self.i64)
        elif value.type != self.i64:
            if kind == self._ASSERT_SIGNED:
                value = self.builder.sext(value, self.i64)
            else:
                value = self.builder.zext(value, self.i64)
        self.builder.call(self._get_assert_val_fn(), [value, ir.Constant(self.i64, kind)])

    def _assert_site_globals(self):
        """The call site a [[test]] fn records for its helpers' asserts.

        `weak` so every module that names them shares one copy at link time
        — a helper is usually in another module than the test calling it.
        ritz1 defines the same three symbols.
        """
        if self._assert_site_gvars is None:
            def weak(name, ty, init):
                g = self.module.globals.get(name)
                if g is None:
                    g = ir.GlobalVariable(self.module, ty, name=name)
                    g.linkage = "weak"
                    g.initializer = init
                return g
            i8p = self.i8.as_pointer()
            self._assert_site_gvars = (
                weak("__ritz_assert_site_file", i8p, ir.Constant(i8p, None)),
                weak("__ritz_assert_site_file_len", self.i64, ir.Constant(self.i64, 0)),
                weak("__ritz_assert_site_line", self.i64, ir.Constant(self.i64, 0)),
            )
        return self._assert_site_gvars

    def _record_assert_site(self, call: rast.Expr) -> None:
        """In a [[test]] fn, note the location of a call about to be made.

        A [[test_helper]] reached through it reports this location when an
        assert fails. Helpers do not record, so through any depth of helpers
        the reported line stays the test's.
        """
        if not self.in_test_fn or call.span is None or self.builder is None:
            return
        if self.builder.block is None or self.builder.block.is_terminated:
            return
        name = self._assert_basename(call.span.file)
        ptr = self._assert_file_consts.get(name)
        if ptr is None:
            g = self._get_string_constant(name)
            zero = ir.Constant(self.i32, 0)
            ptr = g.gep([zero, zero])
            self._assert_file_consts[name] = ptr
        file_g, len_g, line_g = self._assert_site_globals()
        self.builder.store(ptr, file_g)
        self.builder.store(ir.Constant(self.i64, len(name.encode("utf-8"))), len_g)
        self.builder.store(ir.Constant(self.i64, call.span.line), line_g)

    def _get_assert_val_fn(self) -> ir.Function:
        """`internal void @__ritz_assert_val(i64 v, i64 kind)`: print v to fd 2.

        kind 0 signed decimal, 1 unsigned decimal, 2 pointer as 0x-hex,
        3 bool as true/false. Digits are taken from the unsigned magnitude,
        so i64::MIN prints exactly. ritz1 emits the same function as text
        (emitter_print.ritz emit_assert_helpers).
        """
        if self._assert_val_fn is not None:
            return self._assert_val_fn
        i64, i8 = self.i64, self.i8
        fn = ir.Function(self.module, ir.FunctionType(ir.VoidType(), [i64, i64]),
                         name="__ritz_assert_val")
        fn.linkage = "internal"
        v, kind = fn.args
        c = lambda n: ir.Constant(i64, n)  # noqa: E731
        entry = fn.append_basic_block("entry")
        boolbb = fn.append_basic_block("bool")
        numbb = fn.append_basic_block("num")
        loop = fn.append_basic_block("digit")
        done = fn.append_basic_block("done")
        b = ir.IRBuilder(entry)
        write_ty = ir.FunctionType(i64, [i64, i64, i64, i64])
        write = ir.InlineAsm(write_ty, "syscall",
                             "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}",
                             side_effect=True)
        buf = b.alloca(ir.ArrayType(i8, 24))
        end = b.gep(buf, [c(0), c(24)])
        b.cbranch(b.icmp_unsigned('==', kind, c(3)), boolbb, numbb)

        b.position_at_end(boolbb)
        t = b.icmp_unsigned('!=', v, c(0))
        tg, fg = self._get_string_constant("true"), self._get_string_constant("false")
        tp = b.ptrtoint(b.gep(tg, [c(0), c(0)]), i64)
        fp = b.ptrtoint(b.gep(fg, [c(0), c(0)]), i64)
        b.call(write, [c(self._hosted_write_nr()), c(2), b.select(t, tp, fp),
                       b.select(t, c(4), c(5))])
        b.ret_void()

        b.position_at_end(numbb)
        neg = b.and_(b.icmp_unsigned('==', kind, c(0)), b.icmp_signed('<', v, c(0)))
        mag = b.select(neg, b.sub(c(0), v), v)
        is_hex = b.icmp_unsigned('==', kind, c(2))
        base = b.select(is_hex, c(16), c(10))
        b.branch(loop)

        b.position_at_end(loop)
        p = b.phi(i8.as_pointer())
        val = b.phi(i64)
        d = b.urem(val, base)
        ch = b.select(b.icmp_unsigned('<', d, c(10)), b.add(d, c(48)), b.add(d, c(87)))
        np_ = b.gep(p, [c(-1)])
        b.store(b.trunc(ch, i8), np_)
        q = b.udiv(val, base)
        p.add_incoming(end, numbb)
        p.add_incoming(np_, loop)
        val.add_incoming(mag, numbb)
        val.add_incoming(q, loop)
        b.cbranch(b.icmp_unsigned('!=', q, c(0)), loop, done)

        # At most 20 digits + "0x" + "-" = 23 bytes: the unconditional
        # stores below stay inside the 24-byte buffer.
        b.position_at_end(done)
        x_at = b.gep(np_, [c(-1)])
        b.store(ir.Constant(i8, ord('x')), x_at)
        zero_at = b.gep(np_, [c(-2)])
        b.store(ir.Constant(i8, ord('0')), zero_at)
        p3 = b.select(is_hex, zero_at, np_)
        minus_at = b.gep(p3, [c(-1)])
        b.store(ir.Constant(i8, ord('-')), minus_at)
        p4 = b.select(neg, minus_at, p3)
        p4i = b.ptrtoint(p4, i64)
        b.call(write, [c(self._hosted_write_nr()), c(2), p4i,
                       b.sub(b.ptrtoint(end, i64), p4i)])
        b.ret_void()
        self._assert_val_fn = fn
        return fn

    def _index_traits(self, type_name: str) -> Set[str]:
        """Which of `Index`, `IndexMut` and `IndexSet` `type_name` implements."""
        return {trait for trait, ty in self.impls
                if ty == type_name and trait in index_rules.TRAITS}

    def _struct_index_base(self, expr: rast.Index) -> Optional[tuple]:
        """`(M, base, through, traits)` when `expr` is `m[k]` on a struct M that
        isn't built in (LANGUAGE_SPEC §7.8, AGAST #1635), else None.

        `through` is True when `base` is an `@M`, `@&M` or `*M` that `[]` sees
        through: the receiver is `base` itself. A pointer to a struct with none of
        the traits is left alone: a `*M` is a raw buffer, and the paths below
        refuse an `@M` as one value.
        """
        if isinstance(expr.index, rast.Range):
            return None
        base = expr.expr
        while isinstance(base, rast.Grouped):
            base = base.expr
        ty = self._infer_ritz_type(base)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        through = isinstance(ty, (rast.PtrType, rast.RefType))
        if through:
            ty = resolve_alias_in(ty.inner, self.type_aliases)
        if not isinstance(ty, rast.NamedType) or ty.args:
            return None
        if ty.name not in self.struct_types or self._buffer_field_path(ty) is not None:
            return None
        traits = self._index_traits(ty.name)
        if through and not traits:
            return None
        return ty.name, base, through, traits

    def _struct_index_call(self, expr: rast.Index, method: str,
                           extra: Optional[List[rast.Expr]] = None) -> Optional[rast.Call]:
        """`M_<method>(recv, k, *extra)` for `m[k]` on a struct, with no checks."""
        info = self._struct_index_base(expr)
        if info is None:
            return None
        name, base, through, _ = info
        span = expr.span
        if through:
            recv = base
        else:
            recv = rast.UnaryOp(span, '@' if method == 'index' else '@&', base)
        return rast.Call(span, rast.Ident(span, self._method_call_name(name, method)),
                         [recv, expr.index] + list(extra or []))

    def _struct_index(self, expr: rast.Index, use: str) -> Optional[rast.UnaryOp]:
        """`m[k]` on a struct as the place it means (§7.8): `*M_index(@m, k)` for
        `use` "read", else `*M_index_mut(@&m, k)`. `use` spells a mutable use for
        its error (`@&m[k]`, `m[k] op= x`, `m[k].f = x`). None when `m` isn't
        such a struct; a located error, at the `[`, when M lacks the trait.
        """
        info = self._struct_index_base(expr)
        if info is None:
            return None
        name, _, _, traits = info
        where = expr.bracket or expr.span
        # `Pair$i64` is `Pair<i64>` in the source.
        refused = index_rules.message(traits, self._show_type(name), use)
        if refused is not None:
            raise EmitError(refused, where)
        mutable = use != "read"
        call = self._struct_index_call(expr, 'index_mut' if mutable else 'index')
        return rast.UnaryOp(expr.span, '*', call)

    def _emit_struct_index_assign(self, stmt) -> bool:
        """`m[k] = v` and `m[k] op= x` on a struct (§7.8). False if `m` isn't one.

        `m[k] = v` is `M_index_set(@&m, k, v)`, or a store through `index_mut`
        without `IndexSet`. The parser spells `m[k] op= x` as `m[k] = m[k] op x`
        and records `op`; that's one `index_mut` call, whose place the read and
        the store share (AGAST #2529).
        """
        target = stmt.target
        if self._struct_index_base(target) is None:
            return False
        value = stmt.value
        if rast.compound_read(stmt) is not None:
            place = self._struct_index(target, "m[k] op= x")
            self._store_compound(stmt, self._emit_expr(place.operand), self._infer_ritz_type(place))
            return True
        name, _, _, traits = self._struct_index_base(target)
        refused = index_rules.message(traits, self._show_type(name), "assign")
        if refused is not None:
            raise EmitError(refused, target.bracket or target.span)
        if "IndexSet" in traits:
            # A write through an `@M` was refused already (§3.2, TypeChecker).
            self._emit_expr(self._struct_index_call(target, 'index_set', [value]))
            return True
        place = self._struct_index(target, "m[k] = v")
        self._literal_into_slot(self._infer_ritz_type(place), value)
        # `*index_mut(@&m, k) = v`: `m`, `k` and `index_mut`, then `v`, as any
        # `*f() = v` (LARB R61).
        ptr = self._emit_expr(place.operand)
        val = self._convert_type(self._emit_expr(value), ptr.type.pointee, value)
        self._drop_old_through_ref(ptr, self._infer_ritz_type(place))
        self.builder.store(val, ptr)
        return True

    # -- `.` through `Deref` / `DerefMut` (LANGUAGE_SPEC §7.7, LARB R17) --
    #
    # `s.f` is S's own field first. Otherwise, when S implements `Deref`, it's
    # T's field through the trait: `(*S_deref(@s)).f` for a shared use and
    # `(*S_deref_mut(@&s)).f` for a mutable one, a place in every position.
    # One step only. `use` says which: "read" (a read, `@`, a `self: @T` call),
    # "assign" (a store at or inside `s.f`), "compound" (`s.f op= v`),
    # "addr_mut" (`@&s.f`, a `:&` argument) or "method:<m>" (a mutating call).

    def _deref_traits(self, type_name: str) -> Set[str]:
        """Which of `Deref` and `DerefMut` `type_name` implements."""
        return {trait for trait, ty in self.impls
                if ty == type_name and trait in deref_rules.TRAITS}

    def _deref_target(self, type_name: str, trait: str = 'Deref') -> Optional[rast.Type]:
        """The T `impl Deref for S` (or `DerefMut`) reaches: its method's `@T`."""
        method = 'deref' if trait == 'Deref' else 'deref_mut'
        for m in self.impls.get((trait, type_name), []):
            if m.name == method and isinstance(m.ret_type, (rast.RefType, rast.PtrType)):
                return resolve_alias_in(m.ret_type.inner, self.type_aliases)
        return None

    def _show_type(self, ty) -> str:
        """`ty` (a type, or a monomorphised name) as the source spells it."""
        if isinstance(ty, rast.Type) and not isinstance(ty, rast.NamedType):
            return source_type_name(ty)
        if isinstance(ty, rast.NamedType) and ty.args:
            return f"{ty.name}<{', '.join(self._show_type(a) for a in ty.args)}>"
        name = ty.name if isinstance(ty, rast.NamedType) else ty
        if is_noted_instance(name):
            return source_type_name(name)
        arities = getattr(self, '_generic_arity', {})
        return deref_rules.display(name, lambda head: arities.get(head, 0))

    @staticmethod
    def _spelled(expr: rast.Expr) -> str:
        """`expr` as written, when it's a name or a chain of fields of one."""
        while isinstance(expr, rast.Grouped):
            expr = expr.expr
        if isinstance(expr, rast.Ident):
            return expr.name
        if isinstance(expr, rast.Field):
            return f"{LLVMEmitter._spelled(expr.expr)}.{expr.field}"
        return "s"

    def _deref_base(self, expr: rast.Field) -> Optional[tuple]:
        """`(S, base, through)` when `expr` is `s.f`, s is a struct S (or a
        pointer or reference to one, which §7.7 sees through first) and S has
        no own field `f`; else None. `through` is True when `base` is that
        pointer or reference: it's the receiver itself. A numbered field is
        a tuple's element only: `h.0` of a struct S is S's lack of a field `0`,
        refused as any other (AGAST #3233), never a positional read."""
        base = expr.expr
        while isinstance(base, rast.Grouped):
            base = base.expr
        ty = self._infer_ritz_type(base)
        if ty is None:
            return None
        ty = resolve_alias_in(ty, self.type_aliases)
        through = isinstance(ty, (rast.PtrType, rast.RefType))
        if through:
            ty = resolve_alias_in(ty.inner, self.type_aliases)
        if not isinstance(ty, rast.NamedType):
            return None
        # A global keeps its type as written: `Wrap<H>` is `Wrap$H`.
        name = mangle_generic_name(ty.name, ty.args) if ty.args else ty.name
        if name not in self.struct_fields or self._struct_has_field(name, expr.field):
            return None
        return name, base, through

    def _deref_hint(self, expr: rast.Field, name: str) -> Optional[str]:
        """`w.ptr.k` when S has a `*T` field whose T has `k` (rule 5(a)'s hint:
        chosen by the struct's shape, not its name)."""
        for fname, ftype in self.struct_fields.get(name, []):
            ftype = resolve_alias_in(ftype, self.type_aliases)
            if isinstance(ftype, rast.PtrType):
                inner = resolve_alias_in(ftype.inner, self.type_aliases)
                if isinstance(inner, rast.NamedType) and self._struct_has_field(inner.name, expr.field):
                    return f"{self._spelled(expr.expr)}.{fname}.{expr.field}"
        return None

    def _deref_use_spelling(self, expr: rast.Field, use: str) -> str:
        place = f"{self._spelled(expr.expr)}.{expr.field}"
        if use == "compound":
            return f"{place} op= …"
        if use == "addr_mut":
            return f"@&{place}"
        if use.startswith("method:"):
            return f"{place}.{use[len('method:'):]}()"
        return f"{place} = …"

    def _deref_member_target(self, name: str, member: str, where, is_method: bool):
        """T, for a member `member` S lacks: rule 5(a) or 5(b) when T (or a
        struct without `Deref`) has none either."""
        traits = self._deref_traits(name)
        target = self._deref_target(name) if 'Deref' in traits else None
        if target is None:
            return None, traits
        if isinstance(target, rast.NamedType):
            if is_method and (target.name, member) in self.method_lookup:
                return target, traits
            if not is_method and self._struct_has_field(target.name, member):
                return target, traits
        if is_method:
            return None, traits
        raise EmitError(deref_rules.neither_has(self._show_type(name), self._show_type(target),
                                                member), where)

    def _deref_field(self, expr: rast.Field, use: str = "read") -> Optional[rast.Field]:
        """`s.f` through S's `Deref` / `DerefMut`, as the place it means; None
        when `f` is S's own (or s isn't a struct). The located errors of rule 5
        when neither S nor what it derefs to has `f`."""
        info = self._deref_base(expr)
        if info is None:
            return None
        name, base, through = info
        where = expr.name_span or expr.span
        target, traits = self._deref_member_target(name, expr.field, where, False)
        if target is None:
            raise EmitError(deref_rules.no_field(self._show_type(name), expr.field,
                                                 self._deref_hint(expr, name)), where)
        return self._through_deref(expr, name, base, through, traits, use, where)

    def _through_deref(self, expr, name, base, through, traits, use, where):
        """`(*S_deref(@s))` or `(*S_deref_mut(@&s))` for `use`, as `expr`'s new
        base: a Field of it for a Field, the receiver for a MethodCall."""
        mutable = use != "read"
        if mutable and 'DerefMut' not in traits:
            raise EmitError(deref_rules.needs_deref_mut(
                self._deref_use_spelling(expr if isinstance(expr, rast.Field)
                                         else rast.Field(expr.span, expr.expr, expr.method), use),
                self._show_type(name)), where)
        method = 'deref_mut' if mutable else 'deref'
        span = expr.span
        recv = base if through else rast.UnaryOp(span, '@&' if mutable else '@', base)
        call = rast.Call(span, rast.Ident(span, self._method_call_name(name, method)), [recv])
        inner = rast.UnaryOp(span, '*', call)
        if isinstance(expr, rast.Field):
            return rast.Field(span, inner, expr.field, expr.name_span)
        return inner

    def _has_deref_step(self, place: rast.Expr) -> bool:
        """Does `place` (fields and indexes) take a step through `Deref`, or
        name a field neither a struct nor its target has (rule 5)?"""
        while True:
            if isinstance(place, rast.Grouped):
                place = place.expr
            elif isinstance(place, rast.Field):
                if self._deref_base(place) is not None:
                    return True
                place = place.expr
            elif isinstance(place, rast.Index):
                place = place.expr
            else:
                return False

    # The reference _store_compound binds: no source name has a `$`.
    _COMPOUND_PLACE = '$place'

    def _store_compound(self, stmt: rast.AssignStmt, ptr: ir.Value,
                        place_type: Optional[rast.Type]) -> None:
        """`x op= v` with x's place already evaluated, at `ptr`: the read and the
        store share it.  A struct's operator (§7.13) is lent the place itself."""
        value = stmt.value
        outer = self._evaluated_once
        self._evaluated_once = dict(outer)
        name = self._COMPOUND_PLACE
        outer_place = self.params.get(name), self.ritz_types.get(name)
        try:
            if isinstance(value, rast.MethodCall):
                self.params[name] = (ptr, ptr.type)
                self.ritz_types[name] = rast.RefType(stmt.span, place_type, mutable=True)
                value = copy.copy(value)
                value.expr = rast.UnaryOp(stmt.span, '*', rast.Ident(stmt.span, name))
            else:
                self._evaluated_once[id(value.left)] = self.builder.load(ptr)
            val = self._emit_expr(value)
        finally:
            self._evaluated_once = outer
            for table, was in zip((self.params, self.ritz_types), outer_place):
                if was is None:
                    table.pop(name, None)
                else:
                    table[name] = was
        val = self._convert_type(val, ptr.type.pointee, value)
        if place_type is not None:
            self._drop_old_through_ref(ptr, place_type)
        self.builder.store(val, ptr)

    def _emit_deref_assign(self, stmt) -> bool:
        """`s.f = v`, `s.f[i] = v`, `s.f.g = v` and their `op=` through
        `deref_mut` (§7.7). False when the target takes no step through `Deref`.

        The parser spells `x op= v` as `x = x op v` and records `op`; the read
        shares the store's place, so `deref_mut` runs once (AGAST #2529)."""
        target = stmt.target
        if not isinstance(target, (rast.Field, rast.Index)) or not self._has_deref_step(target):
            return False
        value = stmt.value
        compound = rast.compound_read(stmt) is not None

        def place():
            outer = self._deref_use_now
            self._deref_use_now = "compound" if compound else "assign"
            try:
                return self._emit_lvalue_addr(target)
            finally:
                self._deref_use_now = outer

        if compound:
            self._store_compound(stmt, place(), self._infer_ritz_type(target))
            return True
        # The place (and its `deref_mut`), then `v`: LARB R61.
        target_enum, target_slot = self._assign_target_types(stmt)
        self._literal_into_slot(target_slot, value)
        ptr = place()
        val = self._emit_assign_value(stmt, target_enum, target_slot)
        self.builder.store(self._convert_type(val, ptr.type.pointee, value), ptr)
        return True

    def _deref_use(self, rvalue_root: bool = False) -> str:
        """The use of a place `_emit_lvalue_addr` is asked for (see above)."""
        # A `for` walks its place: a read (`for x in s.f`).
        if (rvalue_root or self._reading_place or self._index_use == "read"
                or self._deref_use_now == "read"):
            return "read"
        return self._deref_use_now or "assign"

    def _index_through(self, expr: rast.Index) -> Optional[rast.UnaryOp]:
        """`p[i]` as the place it means, when `p` sees through to a buffer: `p` a
        `*T`, `@T` or `@&T` and T a Vec, Span or String (AGAST #2440, LARB R9).
        `(*p)[i]` is the same place. The answer is `*(p.data + i)`, which every
        position (read, store, `+=`, `@`, `@&`, `.f`) already lowers at stride T.

        The value itself is the same place (#2442): `v[i]` on a Vec, Span or String
        is `*(v.data + i)`. So is an element that is one, or points at one:
        `v[i][j]` is `*(v[i].data + j)`.

        Bases other than a name or an element are #2329's, and an array behind a
        pointer is #2330's. None leaves `expr` to the paths below: a `*T` over anything else
        is a raw buffer, `*(p + i)`.

        A reference to anything else is a located error, since it's one T. Every
        index comes through here, so this is the one place that says so.

        A struct that implements `Index` (§7.8) reads through it: `*M_index(@m, k)`.
        A store or a mutable use is caught before it gets here.
        """
        place = self._struct_index(expr, "read")
        if place is not None:
            return place
        base = expr.expr
        while isinstance(base, rast.Grouped):
            base = base.expr
        deref = isinstance(base, rast.UnaryOp) and base.op == '*'
        root = base.operand if deref else base
        if deref:
            self._refuse_deref_of_value(base)
            # `(*p)[i]` with `*p` a scalar, `p: *i32` or `p:& *i32`:
            # nothing to index, as `n[1]`.  A struct `*p` was _struct_index's.
            # The emitter raised a bare ValueError ("Cannot index type: i32").
            pointee = self._infer_ritz_type(base)
            if pointee is not None:
                pointee = resolve_alias_in(pointee, self.type_aliases)
            if (isinstance(pointee, rast.NamedType) and pointee.name in index_rules.SCALARS
                    and not isinstance(expr.index, rast.Range)):
                raise EmitError(index_rules.needs_index(pointee.name), expr.bracket or expr.span)
        # A name, or an element that is itself a Vec: `v[i][j]`, `p[i][j]`.
        if not isinstance(root, (rast.Ident, rast.Index)):
            return self._index_through_pointer_value(expr, root, deref)
        ty = self._infer_ritz_type(root)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        # An element that is a scalar has nothing to index, and nor does a
        # scalar name, `n[1]`.  One that is a struct was _struct_index's, above.
        if (not deref and isinstance(ty, rast.NamedType)
                and ty.name in index_rules.SCALARS and not isinstance(expr.index, rast.Range)):
            raise EmitError(index_rules.needs_index(ty.name), expr.bracket or expr.span)
        # The value itself, `v[i]` on a Vec, Span or String local: the same place,
        # `*(v.data + i)`, as through a pointer to it.  A slice keeps its own.
        # So does a value whose struct this module never declared, the bare
        # `{ ptr, i64 }` of `s.as_bytes()`: `.ptr` can't name a field of it.
        if not deref:
            path = self._buffer_field_path(ty)
            if path is not None and self._type_to_name_suffix(ty) in self.struct_types:
                if isinstance(expr.index, rast.Range):
                    return None
                return self._buffer_element(expr, root, path)
        if not isinstance(ty, (rast.PtrType, rast.RefType)):
            return None
        inner = resolve_alias_in(ty.inner, self.type_aliases)
        path = self._buffer_field_path(inner)
        # One level out, `(*q)[i]` with `q` a `**Vec<T>`, `@*Vec<T>` or `@&*Vec<T>`:
        # `*q` is the pointer to the Vec, so the place is `*((*q).data + i)`.
        if (path is None and deref and isinstance(inner, (rast.PtrType, rast.RefType))
                and not isinstance(expr.index, rast.Range)):
            outer = self._buffer_field_path(resolve_alias_in(inner.inner, self.type_aliases))
            if outer is not None:
                return self._buffer_element(expr, base, outer)
        if path is None:
            # `let p = @x` is an `@T` too, and `let p = @&x` an `@&T`: PtrType's
            # shared and mut_ref are how that shows.
            is_ref = isinstance(ty, rast.RefType) or ty.shared or ty.mut_ref
            if is_ref and not deref and not isinstance(inner, rast.ArrayType):
                raise EmitError(array_rules.NOT_A_BUFFER, expr.span)
            # An element that's a `*T` over anything else is a raw buffer (R9):
            # `pv[i][j]` is the place `*(pv[i] + j)`, which every position lowers
            # at stride T with `pv[i]` evaluated once (as ritz1 does).
            if (not deref and isinstance(root, rast.Index)
                    and not isinstance(inner, rast.ArrayType)
                    and not isinstance(expr.index, rast.Range)):
                return rast.UnaryOp(expr.span, '*',
                                    rast.BinOp(expr.span, '+', root, expr.index))
            # An element that's a `*[N]T` points at one array (R9): `pg[i][j]`
            # and `(*pg[i])[j]` are element j of it at stride T, the place
            # `*((pg[i] as *T) + j)`, with `pg[i]` evaluated once, as above.
            # `*p` is a place, so `(*p)[i]` over a `*[N]T`, `@[N]T` or `@&[N]T` is
            # `p[i]`, the same place `*((p as *T) + i)` (LARB R9).
            if ((deref or isinstance(root, rast.Index)) and isinstance(inner, rast.ArrayType)
                    and not isinstance(expr.index, rast.Range)):
                elem = rast.PtrType(expr.span, inner.inner, mutable=False)
                return rast.UnaryOp(expr.span, '*', rast.BinOp(
                    expr.span, '+', rast.Cast(expr.span, root, elem), expr.index))
            return None
        if isinstance(expr.index, rast.Range):
            return None
        return self._buffer_element(expr, root, path)

    def _index_through_pointer_value(self, expr: rast.Index, root: rast.Expr,
                                     deref: bool) -> Optional[rast.UnaryOp]:
        """`f()[i]`, `h.get()[i]` or `w.p[i]`: any other base whose value is a
        `*T`, `@T` or `@&T` to a Vec, Span or String sees through to its buffer,
        `*(base.data + i)`, as a name of that type does (AGAST #3816).

        These fell to _emit_index_core's general path, which stepped the pointer
        by whole Vecs: `h.get()[0]` on a `-> @Vec<P>` was the Vec itself, and
        `.a` then met "Unknown field 'a' in struct 'Vec$P'".  The base is
        evaluated once, by the `+`.  A slice, `(*e)[i]`, and every other type are
        left to the paths that already handle them.

        `(*e)[i]` over a `*[N]T`, `@[N]T` or `@&[N]T` is `e[i]`, the place
        `*((e as *T) + i)`, as `(*p)[i]` on a name is (LARB R9, #2331): `*e`
        was loaded as a whole array, which nothing could index, and `(*s.p)[i]`
        and `(*f())[i]` crashed with "Cannot index type" (AGAST #4123).
        """
        if isinstance(expr.index, rast.Range):
            return None
        ty = self._infer_ritz_type(root)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        if not isinstance(ty, (rast.PtrType, rast.RefType)):
            return None
        if deref:
            inner = resolve_alias_in(ty.inner, self.type_aliases)
            if not isinstance(inner, rast.ArrayType):
                return None
            elem = rast.PtrType(expr.span, inner.inner, mutable=False)
            return rast.UnaryOp(expr.span, '*', rast.BinOp(
                expr.span, '+', rast.Cast(expr.span, root, elem), expr.index))
        path = self._buffer_field_path(resolve_alias_in(ty.inner, self.type_aliases))
        if path is None:
            return None
        return self._buffer_element(expr, root, path)

    def _refuse_deref_of_value(self, deref: rast.UnaryOp) -> None:
        """`(*v)[i]` with `v` a Vec, Span, String or struct by value: a located
        error (AGAST #2452).  The paths below took `*v`'s operand for a pointer,
        and raised a Python AttributeError.  A borrow that reads as its referent
        (`h:& T`, #2045) is a pointer underneath, and is left alone.
        """
        operand = deref.operand
        while isinstance(operand, rast.Grouped):
            operand = operand.expr
        ty = self._infer_ritz_type(operand)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        if not isinstance(ty, rast.NamedType):
            return
        if ty.name not in self.struct_types and self._buffer_field_path(ty) is None:
            return
        if self._borrow_referent_slot(operand) is not None:
            return
        raise EmitError(array_rules.NOT_A_POINTER, deref.span)

    def _slice_base(self, base: rast.Expr) -> rast.Expr:
        """What `base[lo..hi]` slices: `*p` when `base` sees through, a `*T`,
        `@T` or `@&T` with T a Vec, Span or String (AGAST #2448, LARB R9 rule
        2), so `p[lo..hi]` is `(*p)[lo..hi]`.  The slice paths take the
        struct's address from `_emit_lvalue_addr`, which for a name `p` or a
        field `h.p` (AGAST #3823) is the pointer's own slot, a `Vec**`.
        Anything else is sliced as it stands.
        """
        if isinstance(base, rast.UnaryOp) and base.op == '*':
            return base
        ty = self._infer_ritz_type(base)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        if not isinstance(ty, (rast.PtrType, rast.RefType)):
            return base
        if self._buffer_field_path(resolve_alias_in(ty.inner, self.type_aliases)) is None:
            return base
        return rast.UnaryOp(base.span, '*', base)

    @staticmethod
    def _buffer_element(expr: rast.Index, root: rast.Expr, path: tuple) -> rast.UnaryOp:
        """`*(root.data + i)` for `expr`, `root[i]`, along `path` to the elements."""
        place: rast.Expr = root
        for field in path:
            place = rast.Field(expr.span, place, field)
        return rast.UnaryOp(expr.span, '*', rast.BinOp(expr.span, '+', place, expr.index))

    @staticmethod
    def _buffer_field_path(ty: Optional[rast.Type]) -> Optional[tuple]:
        """The fields from a Vec, Span or String to its element pointer, else None."""
        if not isinstance(ty, rast.NamedType):
            return None
        if ty.name == 'Vec' or ty.name.startswith('Vec$'):
            return ('data',)
        if ty.name == 'Span' or ty.name.startswith('Span$'):
            return ('ptr',)
        if ty.name == 'String':
            return ('data', 'data')
        return None

    def _emit_index(self, expr: rast.Index) -> ir.Value:
        """Emit an indexing operation: base[index].

        What _spill_call_root evaluates is recorded only until this returns.
        """
        outer = self._evaluated_once
        self._evaluated_once = dict(outer)
        try:
            return self._emit_index_core(expr)
        finally:
            self._evaluated_once = outer

    def _emit_index_core(self, expr: rast.Index) -> ir.Value:
        through = self._index_through(expr)
        if through is not None:
            return self._emit_expr(through)

        # Range index: `a[start..end]` lowers to a slice operation.
        if isinstance(expr.index, rast.Range):
            return self._emit_slice(rast.SliceExpr(
                span=expr.span,
                expr=expr.expr,
                start=expr.index.start,
                end=expr.index.end,
                inclusive=expr.index.inclusive,
            ))

        # LARB R61: base, then index.  A call base (`arr()[idx(1)]`,
        # `b.arr()[idx(1)]`) runs first; every route below re-emits it and
        # gets this value back.
        if isinstance(expr.expr, (rast.Call, rast.MethodCall)):
            self._evaluate_once(expr.expr)
        index = self._emit_index_value(expr.index)

        # Special handling for identifiers that are arrays
        if isinstance(expr.expr, rast.Ident):
            name = expr.expr.name
            if name in self.locals:
                alloca, ty = self.locals[name]
                if isinstance(ty, ir.ArrayType):
                    # Array type - use two-level GEP [0, index] on the alloca
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(alloca, [zero, index])
                    return self.builder.load(ptr)
            elif name in self.params:
                # let binding - array value is SSA (not alloca)
                # Need to extract element using extractvalue
                val, ty = self.params[name]
                if isinstance(ty, ir.ArrayType):
                    # For fixed-size arrays from let bindings, we need to
                    # store temporarily to extract by dynamic index
                    # (extractvalue requires constant index)
                    alloca = self._alloca_in_entry_block(ty, f"{name}.tmp")
                    self.builder.store(val, alloca)
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(alloca, [zero, index])
                    return self.builder.load(ptr)
            elif name in self.const_arrays:
                # Const array - use two-level GEP [0, index] on the global
                gvar, ty = self.const_arrays[name]
                if isinstance(ty, ir.ArrayType):
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(gvar, [zero, index])
                    return self.builder.load(ptr)
            elif name in self.globals:
                gvar, ty = self.globals[name]
                if isinstance(ty, ir.ArrayType):
                    # Global array - use two-level GEP [0, index] on the global
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(gvar, [zero, index])
                    return self.builder.load(ptr)

        # Special handling for struct field that is an array (e.g., buf.data[0])
        if isinstance(expr.expr, rast.Field):
            # Get the address of the array field, then index into it
            field_addr = self._emit_lvalue_addr(expr.expr, rvalue_root=True)
            if isinstance(field_addr.type, ir.PointerType):
                pointee = field_addr.type.pointee
                if isinstance(pointee, ir.ArrayType):
                    # GEP with [0, index] to get element address
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(field_addr, [zero, index])
                    return self.builder.load(ptr)

        # Special handling for nested array indexing (e.g., arr[i][j] where arr is [N][M]T)
        if isinstance(expr.expr, rast.Index):
            # Get pointer to inner array element using lvalue_addr
            inner_addr = self._emit_lvalue_addr(expr.expr, rvalue_root=True)
            if isinstance(inner_addr.type, ir.PointerType):
                pointee = inner_addr.type.pointee
                if isinstance(pointee, ir.ArrayType):
                    # Inner is array - GEP with [0, index] to get element address
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(inner_addr, [zero, index])
                    return self.builder.load(ptr)

        # A String's `s[i]` is `String.get(@s, i)`.  A Vec's `v[i]` is the
        # element in place, below.
        if isinstance(expr.expr, rast.Ident):
            name = expr.expr.name
            if name in self.ritz_types:
                base_ritz_type = self.ritz_types[name]
                if isinstance(base_ritz_type, rast.NamedType):
                    type_name = base_ritz_type.name

                    # Handle String indexing: s[i] -> String_get(&s, i)
                    # (the free `string_get` is gone; resolve the
                    # impl method the way every other method call does.)
                    if type_name == 'String':
                        fn_name = self.method_lookup.get(('String', 'get'))
                        if fn_name is None or fn_name not in self.functions:
                            raise self._err("String indexing requires `impl String` "
                                            "with `get` to be defined "
                                            "(import ritzlib.string)")

                        fn, _ = self.functions[fn_name]
                        # Get pointer to string
                        str_ptr = self._emit_lvalue_addr(expr.expr)
                        # Ensure index is i64
                        if index.type != self.i64:
                            index = self.builder.sext(index, self.i64)
                        return self.builder.call(fn, [str_ptr, index])

        # `v[i]` on a Vec, `s.entries[i]` or `mk()[i]`: the element in place,
        # `*(v.data + i)`.  An index is a place (LANGUAGE_SPEC, "`[]` sees
        # through one level"): it never calls the by-value `Vec<T>.get`, whose
        # body is refused for a move-only T, so `v[i].f` on a Vec of move-only
        # elements failed inside gvec.ritz.  The move checker
        # refuses a by-value read of a move-only element at the program's `[]`.
        inferred_base_type = self._infer_ritz_type(expr.expr)
        if isinstance(inferred_base_type, rast.NamedType):
            inferred_name = inferred_base_type.name
            if inferred_name.startswith('Vec$') or inferred_name == 'Vec':
                if inferred_name.startswith('Vec$'):
                    elem_type_name = inferred_name[4:]
                elif inferred_base_type.args:
                    elem_type_name = self._type_to_name_suffix(inferred_base_type.args[0])
                else:
                    elem_type_name = None
                if elem_type_name:
                    try:
                        vec_ptr = self._emit_lvalue_addr(expr.expr)
                    except ValueError:
                        vec_val = self._emit_expr(expr.expr)
                        vec_tmp = self._alloca_in_entry_block(vec_val.type, "vec.tmp")
                        self.builder.store(vec_val, vec_tmp)
                        vec_ptr = vec_tmp
                    if index.type != self.i64:
                        if isinstance(index.type, ir.IntType) and index.type.width < 64:
                            index = self.builder.sext(index, self.i64)
                        elif isinstance(index.type, ir.IntType) and index.type.width > 64:
                            index = self.builder.trunc(index, self.i64)
                    data_field_idx = self._get_struct_field_index(f"Vec${elem_type_name}", 'data')
                    data_ptr_ptr = self.builder.gep(
                        vec_ptr,
                        [ir.Constant(self.i32, 0), ir.Constant(self.i32, data_field_idx)],
                    )
                    data_ptr = self.builder.load(data_ptr_ptr)
                    elem_ptr = self.builder.gep(data_ptr, [index])
                    return self.builder.load(elem_ptr)

        # Span<T> indexing sugar: s[i] -> *(s.ptr + i).
        if isinstance(inferred_base_type, rast.NamedType):
            is_span = (
                inferred_base_type.name == 'Span'
                or inferred_base_type.name.startswith('Span$')
            )
            if is_span:
                span_val = self._emit_expr(expr.expr)
                if isinstance(span_val.type, ir.PointerType):
                    span_val = self.builder.load(span_val)
                span_ptr = self.builder.extract_value(span_val, 0)
                if index.type != self.i64:
                    if isinstance(index.type, ir.IntType) and index.type.width < 64:
                        index = self.builder.sext(index, self.i64)
                    elif isinstance(index.type, ir.IntType) and index.type.width > 64:
                        index = self.builder.trunc(index, self.i64)
                elem_ptr = self.builder.gep(span_ptr, [index])
                return self.builder.load(elem_ptr)

        # General case
        base = self._emit_expr(expr.expr)

        # Shape-based Span indexing fallback: `{ *T, i64 }[i]`.
        # Catches Span values whose Ritz type wasn't registered (e.g. result of
        # s.as_bytes() bound to a `let`).
        if isinstance(base.type, ir.BaseStructType):
            elems = base.type.elements
            if (len(elems) == 2
                    and isinstance(elems[0], ir.PointerType)
                    and isinstance(elems[1], ir.IntType)):
                span_ptr = self.builder.extract_value(base, 0)
                if index.type != self.i64:
                    if isinstance(index.type, ir.IntType) and index.type.width < 64:
                        index = self.builder.sext(index, self.i64)
                    elif isinstance(index.type, ir.IntType) and index.type.width > 64:
                        index = self.builder.trunc(index, self.i64)
                elem_ptr = self.builder.gep(span_ptr, [index])
                return self.builder.load(elem_ptr)
            # Shape-based Vec indexing fallback: `{ *T, i64, ... }[i]`.
            if (len(elems) >= 3
                    and isinstance(elems[0], ir.PointerType)
                    and isinstance(elems[1], ir.IntType)):
                data_ptr = self.builder.extract_value(base, 0)
                if index.type != self.i64:
                    if isinstance(index.type, ir.IntType) and index.type.width < 64:
                        index = self.builder.sext(index, self.i64)
                    elif isinstance(index.type, ir.IntType) and index.type.width > 64:
                        index = self.builder.trunc(index, self.i64)
                elem_ptr = self.builder.gep(data_ptr, [index])
                return self.builder.load(elem_ptr)

        # The array a call returns (`mka()[1]`): read from a
        # spill, as a `let` array is above.
        if isinstance(base.type, ir.ArrayType) and isinstance(
                expr.expr, (rast.Call, rast.MethodCall)):
            slot = self._alloca_in_entry_block(base.type, "arr.val")
            self.builder.store(base, slot)
            base = slot

        # Get element type
        if isinstance(base.type, ir.PointerType):
            pointee = base.type.pointee
            if isinstance(pointee, ir.ArrayType):
                # Pointer to array - need two-level GEP [0, index]
                zero = ir.Constant(self.i32, 0)
                # Ensure index is i32 for GEP consistency
                if isinstance(index.type, ir.IntType) and index.type.width != 32:
                    if index.type.width < 32:
                        index = self.builder.sext(index, self.i32)
                    else:
                        index = self.builder.trunc(index, self.i32)
                ptr = self.builder.gep(base, [zero, index])
                return self.builder.load(ptr)
            else:
                # Pointer to element - single-level GEP [index]
                ptr = self.builder.gep(base, [index])
                return self.builder.load(ptr)
        else:
            raise self._cannot_index(base, expr.expr)

    def _cannot_index(self, base: ir.Value, target: rast.Expr) -> SourceError:
        """The error for indexing `base`, the value of `target`, which has no
        elements to reach: a whole array here is a value (`(*a)[1]` of an
        `a:& [N]T`), as ritz1 says; anything else is named by its Ritz type."""
        if isinstance(base.type, ir.ArrayType):
            return SourceError(array_rules.WHOLE_ARRAY_NOT_A_VALUE, target.span)
        spelled = self._type_spelling(str(base.type), self._infer_ritz_type(target))
        return self._err(f"Cannot index type: {spelled}")

    def _slice_ritz_type(self, base: rast.Expr) -> Optional[rast.Type]:
        """The type of `base[lo..hi]`, as _emit_slice builds it (AGAST #2451).

        A slice of a Vec is a Vec (a Span where one is expected), of a Span a
        Span and of a String a String.  It was inferred as the element type, so
        `let t = v[1..3]` bound `t` as an `i32` and `t[1]` couldn't index it.
        """
        base_type = self._infer_ritz_type(base)
        while isinstance(base_type, (rast.PtrType, rast.RefType)):
            base_type = base_type.inner
        if not isinstance(base_type, rast.NamedType):
            return None
        name = base_type.name
        if name == 'Vec' or name.startswith('Vec$'):
            if self._expects_span():
                elem = self._vec_element_ritz_type(base_type, name)
                return rast.NamedType(base_type.span, 'Span', [elem])
            return base_type
        if name == 'String' and self._expects_span():
            return rast.NamedType(base_type.span, 'Span', [rast.NamedType(base_type.span, 'u8', [])])
        if name in ('Span', 'String') or name.startswith('Span$'):
            return base_type
        return None

    def _emit_slice(self, expr: rast.SliceExpr) -> ir.Value:
        """Emit a slice operation: a[start:end].

        This is zero-cost syntax sugar that translates to method/function calls:
        - String: s[1:5] → s.slice(1, 5)
        - Vec<T>: v[1:5] → vec_slice_T(&v, 1, 5)

        For missing bounds:
        - [:end] → slice(0, end)
        - [start:] → slice(start, len)
        - [:] → clone()

        Through a pointer or reference, a name's or a field's, both forms
        slice what it points at (_slice_base).
        """
        expr = rast.SliceExpr(expr.span, self._slice_base(expr.expr), expr.start, expr.end,
                              expr.inclusive)
        # Determine the type of the base expression
        if isinstance(expr.expr, rast.Ident):
            name = expr.expr.name
            if name in self.ritz_types:
                base_ritz_type = self.ritz_types[name]
                if isinstance(base_ritz_type, rast.NamedType):
                    type_name = base_ritz_type.name

                    # Handle String slicing
                    if type_name == 'String':
                        if self._expects_span():
                            return self._emit_string_span_slice(expr)
                        return self._emit_string_slice(expr)

                    # Handle Vec<T> slicing. A range index over a Vec copies
                    # (`vec_slice<T>`) unless the context asks for a view.
                    if type_name.startswith('Vec$') or type_name == 'Vec':
                        if self._expects_span():
                            return self._emit_vec_span_slice(expr, base_ritz_type, type_name)
                        return self._emit_vec_slice(expr, type_name, base_ritz_type)

                    # Handle Span<T> slicing: s[a..b] returns a sub-span.
                    if type_name.startswith('Span$') or type_name == 'Span':
                        return self._emit_span_slice(expr)

        # Non-identifier receivers (e.g. `self.data[a..b]`, parameters, call
        # results): fall back to the inferred Ritz type.  Through one pointer
        # or reference only (R9 rule 5): behind a `**Vec` is a pointer, and
        # stripping every level handed vec_slice the `*Vec`.
        base_type = self._infer_ritz_type(expr.expr)
        inferred = base_type
        if isinstance(inferred, (rast.PtrType, rast.RefType)):
            inferred = inferred.inner
        if isinstance(inferred, rast.NamedType):
            if inferred.name == 'Span' or inferred.name.startswith('Span$'):
                return self._emit_span_slice(expr)
            if inferred.name == 'String':
                if self._expects_span():
                    return self._emit_string_span_slice(expr)
                return self._emit_string_slice(expr)
            if inferred.name == 'Vec' or inferred.name.startswith('Vec$'):
                if self._expects_span():
                    return self._emit_vec_span_slice(expr, inferred, inferred.name)
                return self._emit_vec_slice(expr, inferred.name, inferred)

        raise self._slice_refusal(expr, base_type)

    def _slice_refusal(self, expr: rast.Expr, base_type: Optional[rast.Type]) -> EmitError:
        """`expr` (`x[lo..hi]`) refused: located, worded as ritz1 words it (AGAST #2521).

        An element of a `[N]*T` is a `*T`, but ritz1 names it for what it is,
        and so does this (AGAST #3088).
        """
        what = self._unsliceable(base_type, self.struct_types)
        if (isinstance(expr.expr, rast.Index) and not isinstance(expr.expr.index, rast.Range)
                and self._is_pointer_array(self._infer_ritz_type(expr.expr.expr))):
            what = "an element of an array of pointers"
        hint = array_rules.ARRAY_POINTER_SLICE_HINT if what == "a pointer to an array" else ""
        return EmitError(f"{what} can't be sliced (only String, Vec and Span can){hint}", expr.span)

    @staticmethod
    def _is_pointer_array(ty: Optional[rast.Type]) -> bool:
        return (isinstance(ty, rast.ArrayType)
                and isinstance(ty.inner, (rast.PtrType, rast.RefType)))

    @staticmethod
    def _unsliceable(base_type: Optional[rast.Type], structs) -> str:
        """What a refused slice's base is, as the refusal names it.

        A named type is "a struct" only if it is one (`structs`, by name); an
        `i32` field and the like are "this", as ritz1 words them (AGAST #3146).
        """
        pointers = (rast.PtrType, rast.RefType)
        if isinstance(base_type, rast.ArrayType):
            return "an array"
        if isinstance(base_type, pointers):
            if isinstance(base_type.inner, rast.ArrayType):
                return "a pointer to an array"
            if isinstance(base_type.inner, pointers):
                return "a pointer to a pointer"
            return "a pointer"
        if isinstance(base_type, rast.NamedType) and base_type.name in structs:
            return "a struct"
        return "this"

    def _emit_span_slice(self, expr: rast.SliceExpr, clamp: bool = False) -> ir.Value:
        """Emit span slice: `s[a..b]` -> `Span<T> { ptr + a, b - a }`.

        Zero-copy sub-view over an existing Span, bounds-checked; `clamp`
        (the `.slice(a, b)` method) clamps the bounds instead.
        """
        span_val = self._emit_expr(expr.expr)
        if isinstance(span_val.type, ir.PointerType):
            span_val = self.builder.load(span_val)
        span_type = span_val.type
        base_ptr = self.builder.extract_value(span_val, 0)
        base_len = self.builder.extract_value(span_val, 1)
        if base_len.type != self.i64:
            base_len = self._convert_type(base_len, self.i64)

        if clamp:
            start, end = self._clamped_slice_bounds(
                self._slice_bound(expr.start), self._slice_bound(expr.end), base_len)
        else:
            start, end = self._slice_bounds(expr, lambda: base_len)

        new_ptr = self.builder.gep(base_ptr, [start])
        new_len = self.builder.sub(end, start)
        out = self.builder.insert_value(ir.Constant(span_type, ir.Undefined), new_ptr, 0)
        out = self.builder.insert_value(out, new_len, 1)
        return out

    def _emit_string_slice(self, expr: rast.SliceExpr) -> ir.Value:
        """Emit string slice: s[1:5] → String_slice(&s, 1, 5)."""
        # the free fns are gone; use the impl methods.
        fn_name = self.method_lookup.get(('String', 'slice'))
        if fn_name is None or fn_name not in self.functions:
            raise self._err("String slicing requires `impl String` with `slice` "
                            "to be defined (import ritzlib.string)")

        fn, _ = self.functions[fn_name]
        str_ptr = self._emit_lvalue_addr(expr.expr)
        start, end = self._slice_bounds(expr, lambda: self._slice_base_len(
            self.builder.gep(str_ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])))
        return self.builder.call(fn, [str_ptr, start, end])

    def _emit_vec_slice(self, expr: rast.SliceExpr, type_name: str,
                        base_ritz_type: rast.NamedType) -> ir.Value:
        """Emit vec slice: v[1:5] → vec_slice_T(&v, 1, 5)."""
        # Get element type from Vec$T name
        if type_name.startswith('Vec$'):
            elem_type_name = type_name[4:]  # Strip "Vec$"
        elif base_ritz_type.args:
            # An unmangled `Vec<T>`, as a built-in Option's `Some(x)` binds it:
            # spell T as monomorph mangled vec_slice<T>.
            elem_type_name = mangle_type_name(base_ritz_type.args[0])
        else:
            raise self._err("Vec type without element type")

        # the free `vec_slice` / `vec_len` are gone; resolve the
        # impl methods the way every other method call does.
        fn_name = self.method_lookup.get((f"Vec${elem_type_name}", 'slice'))
        if fn_name is None or fn_name not in self.functions:
            raise self._err("Vec slicing requires `impl Vec<T>` with `slice` "
                            "to be defined (import ritzlib.gvec)")

        fn, _ = self.functions[fn_name]
        vec_ptr = self._emit_lvalue_addr(expr.expr)
        start, end = self._slice_bounds(expr, lambda: self._slice_base_len(vec_ptr))
        return self.builder.call(fn, [vec_ptr, start, end])

    def _emit_string_span_slice(self, expr: rast.SliceExpr) -> ir.Value:
        """`s[a..b]` on a String where a Span is expected: a view of its bytes,
        the `data` Vec it holds (LANGUAGE_SPEC §3.4, AGAST #4837)."""
        zero = ir.Constant(self.i32, 0)
        bytes_vec = self.builder.gep(self._emit_lvalue_addr(expr.expr), [zero, zero])
        u8 = rast.NamedType(expr.span, 'u8', [])
        return self._emit_vec_span_slice(expr, rast.NamedType(expr.span, 'Vec', [u8]), 'Vec',
                                         vec_ptr=bytes_vec)

    def _emit_vec_span_slice(self, expr: rast.SliceExpr,
                             base_ritz_type: rast.NamedType,
                             type_name: str, vec_ptr: Optional[ir.Value] = None) -> ir.Value:
        """Emit `v[a..b]` on a Vec<T> as a zero-copy `Span<T>` view.

        `v[a..b]` normally produces an owned `Vec<T>` copy (`vec_slice<T>`).
        When the surrounding context asks for a span - `let s: Span<u8> = v[a..b]`,
        or a `[u8]` payload/return - copying would be wrong twice over: the
        shapes differ, and the caller asked for a view of `v`, not a clone.
        `vec_ptr` is the Vec's address, when it isn't `expr.expr`'s.
        """
        elem_ty = self._vec_element_ritz_type(base_ritz_type, type_name)

        if vec_ptr is None:
            vec_ptr = self._emit_lvalue_addr(expr.expr)
        zero = ir.Constant(self.i32, 0)
        data_ptr = self.builder.load(
            self.builder.gep(vec_ptr, [zero, ir.Constant(self.i32, 0)]))
        vec_len = self._slice_base_len(vec_ptr)
        start, end = self._slice_bounds(expr, lambda: vec_len)

        span_ty = self._ritz_type_to_llvm(
            rast.NamedType(expr.span, 'Span', [elem_ty]))
        new_ptr = self.builder.gep(data_ptr, [start])
        new_len = self.builder.sub(end, start)
        out = self.builder.insert_value(ir.Constant(span_ty, ir.Undefined), new_ptr, 0)
        return self.builder.insert_value(out, new_len, 1)

    def _slice_base_len(self, vec_ptr: ir.Value) -> ir.Value:
        """The `len` of the Vec at `vec_ptr` (a String's is its `data`'s), an i64."""
        zero = ir.Constant(self.i32, 0)
        n = self.builder.load(self.builder.gep(vec_ptr, [zero, ir.Constant(self.i32, 1)]))
        return n if n.type == self.i64 else self._convert_type(n, self.i64)

    def _vec_element_ritz_type(self, base_ritz_type: rast.NamedType,
                               type_name: str) -> rast.Type:
        """Recover the element type of a Vec, mangled (`Vec$u8`) or not."""
        if base_ritz_type.args:
            return base_ritz_type.args[0]
        if type_name.startswith('Vec$'):
            return rast.NamedType(base_ritz_type.span, type_name[4:], [])
        raise self._err("Vec type without element type")

    @staticmethod
    def _is_range_index(expr: rast.Expr) -> bool:
        """`v[lo..hi]`: a slice, whose shape its slot decides."""
        return (isinstance(expr, (rast.Index, rast.SliceExpr))
                and (isinstance(expr, rast.SliceExpr) or isinstance(expr.index, rast.Range)))

    def _has_range_index_tail(self, expr: rast.Expr) -> bool:
        """`expr` is `v[lo..hi]`, or an `if` / `match` one of whose arms gives one."""
        return any(self._is_range_index(tail) for tail in value_tails(expr))

    def _emit_for_slot(self, expr: rast.Expr, slot: Optional[rast.Type]) -> ir.Value:
        """Emit `expr` into a `slot`-typed place, whose type it may take: a Vec
        slice into a Span slot is a view (_expects_span), as for a Span let
        (AGAST #2877), and `Cell.mk()` is on the slot's instance."""
        saved = self.expected_ritz_type
        self.expected_ritz_type = slot
        try:
            return self._emit_expr(expr)
        finally:
            self.expected_ritz_type = saved

    def _expects_span(self) -> bool:
        """True when the value being emitted is required to be a Span."""
        expected = self.expected_ritz_type
        while isinstance(expected, (rast.PtrType, rast.RefType)):
            expected = expected.inner
        return (isinstance(expected, rast.NamedType)
                and (expected.name == 'Span' or expected.name.startswith('Span$')))

    def _emit_struct_lit(self, expr: rast.StructLit) -> ir.Value:
        """Emit a struct literal: MyStruct { field: value, ... }."""
        struct_name = expr.name
        if struct_name not in self.struct_types:
            raise self._err(f"Unknown struct: {struct_name}")

        struct_type = self.struct_types[struct_name]
        field_info = self.struct_fields[struct_name]

        # Build a list of field values in order
        field_values = {}
        for name, val_expr in expr.fields:
            field_values[name] = self._emit_expr(val_expr)

        # Create the struct value
        values = []
        for field_name, field_type in field_info:
            if field_name in field_values:
                val = field_values[field_name]
                llvm_type = self._ritz_type_to_llvm(field_type)
                val = self._convert_type(val, llvm_type)
                values.append(val)
            else:
                raise self._err(f"Missing field {field_name} in struct literal")

        # Create struct aggregate
        result = ir.Constant(struct_type, ir.Undefined)
        for i, val in enumerate(values):
            result = self.builder.insert_value(result, val, i)

        return result

    def _emit_array_lit(self, expr: rast.ArrayLit) -> ir.Value:
        """Emit an array literal: [a, b, c]."""
        if not expr.elements:
            # `let a: [0]u8 = []` - an empty literal carries no element type of
            # its own, so it is only meaningful against a declared array type.
            expected = self._expected_array()
            if isinstance(expected, rast.ArrayType):
                return ir.Constant(self._ritz_type_to_llvm(expected), None)
            raise self._err(
                "Empty array literal needs a declared array type "
                "(e.g. `let a: [0]u8 = []`)")

        # Emit all elements and infer type from first element. Each element
        # lands in the element type, not the array's.
        saved_expected = self.expected_ritz_type
        expected = self._expected_array()
        element_type = expected.inner if isinstance(expected, rast.ArrayType) else None
        # a constructor element builds the element's enum, as a
        # typed `let` does. Variant names are global, so without this
        # `[Some(5), None]` into `[2]Option<i32>` built whichever Option
        # registered last (`Option$i64`) and llvmlite refused the insert.
        element_enum = self._let_annotation_enum(element_type)
        saved_ctx = getattr(self, '_literal_ctx_nodes', set())
        values = []
        for element in expr.elements:
            self.expected_ritz_type = element_type
            if element_type is not None:
                self._literal_ctx_nodes = self._arith_context_nodes(element)
            try:
                values.append(self._emit_expr_with_expected_enum(element, element_enum))
            finally:
                self.expected_ritz_type = saved_expected
                self._literal_ctx_nodes = saved_ctx
        elem_type = values[0].type

        # A declared array type wins over inference: `let b: [4]u8 = [1, 2]`
        # must produce [4 x i8], not [2 x i64]. Without this the literal kept
        # its own shape and every later use of the binding silently mismatched.
        declared_count = None
        if isinstance(expected, rast.ArrayType):
            elem_type = self._ritz_type_to_llvm(expected.inner)
            declared_count = expected.size
            if isinstance(declared_count, int) and len(values) > declared_count:
                raise self._err(
                    f"Array literal has {len(values)} elements but the declared "
                    f"type holds {declared_count}")

        # Convert all values to same type
        converted = []
        for element, val in zip(expr.elements, values):
            if element_type is not None:
                self._check_element_narrowing(element, val.type, elem_type, element_type)
            converted.append(self._convert_type(val, elem_type, element))
        # an element no conversion brings to the element type
        # (a struct beside an integer) is refused at itself; llvmlite's
        # insert_value would raise a TypeError traceback with no position.
        for i, (element, val) in enumerate(zip(expr.elements, converted)):
            if val.type != elem_type:
                raise self._err(f"array literal element {i} is not the array's "
                                "element type", element.span)

        # Create array type
        count = declared_count if isinstance(declared_count, int) else len(converted)
        arr_type = ir.ArrayType(elem_type, count)

        # Build array aggregate
        result = ir.Constant(arr_type, ir.Undefined)
        for i, val in enumerate(converted):
            result = self.builder.insert_value(result, val, i)

        return result

    def _emit_array_fill(self, expr: rast.ArrayFill) -> ir.Value:
        """Emit an array fill expression: [value; count].

        Creates an array with `count` copies of `value`.

        Optimizations:
        - For zero fills: Use LLVM zeroinitializer (O(1) IR)
        - For small arrays (N <= 64): Use insertvalue chain
        - For large arrays: Use memset for byte fills, or store loop for others
        """
        if expr.count <= 0:
            raise self._err("Array fill count must be positive")

        # Emit the value once. Like a literal, a fill takes its element type
        # from the slot: `[0; 16]` into `[16]u8` is a [16 x i8] (LARB R5).
        saved_expected = self.expected_ritz_type
        expected = self._expected_array()
        if isinstance(expected, rast.ArrayType):
            self.expected_ritz_type = expected.inner
        try:
            emitted = self._emit_expr_with_expected_enum(
                expr.value, self._fill_element_enum(expected))
        finally:
            self.expected_ritz_type = saved_expected
        val = emitted
        if isinstance(expected, rast.ArrayType):
            declared_elem = self._ritz_type_to_llvm(expected.inner)
            self._check_element_narrowing(expr.value, val.type, declared_elem, expected.inner)
            val = self._convert_type(val, declared_elem, expr.value)
            if val.type != declared_elem:
                raise EmitError(array_rules.ELEMENT_MISMATCH, expr.span)
        elem_type = val.type

        # Create array type
        arr_type = ir.ArrayType(elem_type, expr.count)

        # Optimization: Check if this is a zero fill. Converting a constant
        # makes an instruction of it, so ask what was emitted.
        is_zero_fill = self._is_zero_constant(emitted)

        # For small arrays, we can use zeroinitializer or insertvalue chain
        if expr.count <= 64:
            if is_zero_fill:
                # Use zeroinitializer for small zero fills
                return ir.Constant(arr_type, None)
            # Use insertvalue chain for small arrays (generates N instructions but N is small)
            result = ir.Constant(arr_type, ir.Undefined)
            for i in range(expr.count):
                result = self.builder.insert_value(result, val, i)
            return result

        # For large arrays, allocate on stack and use memset/loop.
        # We can't use zeroinitializer for large arrays because:
        # 1. `store [65536 x i32] zeroinitializer, ptr` causes LLVM SelectionDAG to crash
        # 2. Even if it didn't crash, it would generate a huge store operation
        # Instead, we allocate and use memset which generates efficient code.
        arr_alloca = self.builder._entry_alloca(arr_type, "fill.arr")  #

        if is_zero_fill:
            # Use memset to zero the array (efficient O(1) IR)
            ptr = self.builder.bitcast(arr_alloca, self.i8.as_pointer())
            elem_size = self._sizeof_type(elem_type)
            total_bytes = elem_size * expr.count
            byte_val = ir.Constant(self.i8, 0)
            count = ir.Constant(self.i64, total_bytes)
            self._emit_memset(ptr, byte_val, count)
        else:
            # Get element size
            elem_size = self._sizeof_type(elem_type)

            # For single-byte fills, use memset
            if elem_size == 1 and isinstance(emitted, ir.Constant) and isinstance(val.type, ir.IntType):
                # memset(ptr, val, count)
                ptr = self.builder.bitcast(arr_alloca, self.i8.as_pointer())
                byte_val = val
                if byte_val.type != self.i8:
                    # A bool (i1) fill is 1 byte too: widen it.
                    byte_val = (self.builder.zext(val, self.i8) if val.type.width < 8
                                else self.builder.trunc(val, self.i8))
                count = ir.Constant(self.i64, expr.count)
                self._emit_memset(ptr, byte_val, count)
            else:
                # For multi-byte fills or non-constant values, use a store loop
                # Generate: for i in 0..count: arr[i] = val
                self._emit_fill_loop(arr_alloca, arr_type, val, expr.count)

        # Load and return the filled array
        return self.builder.load(arr_alloca)

    def _emit_tuple_lit(self, expr: rast.TupleLit) -> ir.Value:
        """Emit a tuple literal: (a, b, c).

        Tuples are anonymous struct types in LLVM: { T1, T2, ... }
        """
        if not expr.elements:
            # Empty tuple (unit type): return empty struct
            return ir.Constant(ir.LiteralStructType([]), ir.Undefined)

        # Emit all elements; an array literal among them takes its element
        # type from the tuple's slot.
        slot = self._expected_slot()
        parts = (slot.elements if isinstance(slot, rast.TupleType)
                 and len(slot.elements) == len(expr.elements) else [None] * len(expr.elements))
        values = [self._emit_into_array_slot(e, part) for e, part in zip(expr.elements, parts)]

        # Create struct type from element types
        elem_types = [val.type for val in values]
        struct_type = ir.LiteralStructType(elem_types)

        # Build struct aggregate using insertvalue
        result = ir.Constant(struct_type, ir.Undefined)
        for i, val in enumerate(values):
            result = self.builder.insert_value(result, val, i)

        return result

    def _fill_element_enum(self, declared: Optional[rast.Type]) -> Optional[str]:
        """The enum a fill's value is built at, from the array type it fills.

        As for an array literal's elements: `[None; N]` into `[N]Option<i64>`
        is Option$i64's None, not the variant of whichever enum declared a
        `None` first.  None when the element is no enum.
        """
        if isinstance(declared, rast.ArrayType):
            return self._let_annotation_enum(declared.inner)
        return None

    def _emit_array_fill_to_alloca(self, expr: rast.ArrayFill, alloca: ir.AllocaInstr,
                                    target_type: ir.Type,
                                    declared: Optional[rast.Type] = None) -> None:
        """Emit array fill directly to an existing alloca.

        This is an optimization for large array fills assigned to variables.
        Instead of:
            1. Create temp alloca
            2. Fill temp
            3. Load temp (huge value!)
            4. Store to target (huge value!)
        We do:
            1. Fill target alloca directly

        This avoids the massive load/store that crashes LLVM SelectionDAG.
        """
        # Emit the fill value
        val = self._emit_expr_with_expected_enum(expr.value, self._fill_element_enum(declared))
        is_zero_fill = self._is_zero_constant(val)

        # Get target element type
        if isinstance(target_type, ir.ArrayType):
            target_elem_type = target_type.element
            if isinstance(declared, rast.ArrayType):
                self._check_element_narrowing(expr.value, val.type, target_elem_type,
                                              declared.inner)
        else:
            # Should be array type, but fall back to value type if not
            target_elem_type = val.type

        # Convert value to target element type if needed
        if val.type != target_elem_type:
            val = self._convert_type(val, target_elem_type)

        if is_zero_fill:
            # Use memset for zero fills (efficient O(1) IR)
            ptr = self.builder.bitcast(alloca, self.i8.as_pointer())
            elem_size = self._sizeof_type(target_elem_type)
            total_bytes = elem_size * expr.count
            byte_val = ir.Constant(self.i8, 0)
            count = ir.Constant(self.i64, total_bytes)
            self._emit_memset(ptr, byte_val, count)
        else:
            elem_size = self._sizeof_type(target_elem_type)
            # For single-byte fills, use memset
            if elem_size == 1 and isinstance(val, ir.Constant) and isinstance(val.type, ir.IntType):
                ptr = self.builder.bitcast(alloca, self.i8.as_pointer())
                byte_val = val
                if byte_val.type != self.i8:
                    # A bool (i1) fill is 1 byte too: widen it.
                    byte_val = (self.builder.zext(val, self.i8) if val.type.width < 8
                                else self.builder.trunc(val, self.i8))
                count = ir.Constant(self.i64, expr.count)
                self._emit_memset(ptr, byte_val, count)
            else:
                # Use fill loop for multi-byte non-zero fills
                arr_type = ir.ArrayType(target_elem_type, expr.count)
                self._emit_fill_loop(alloca, arr_type, val, expr.count)

    def _is_zero_constant(self, val: ir.Value) -> bool:
        """Check if a value is a compile-time zero constant."""
        if not isinstance(val, ir.Constant):
            return False

        # Check for integer zero
        if isinstance(val.type, ir.IntType):
            return val.constant == 0

        # Check for float zero
        if isinstance(val.type, (ir.FloatType, ir.DoubleType)):
            return val.constant == 0.0

        # Check for null pointer
        if isinstance(val.type, ir.PointerType):
            return val.constant is None

        return False

    def _refuse_reference_arithmetic(self, expr: rast.BinOp, left: ir.Value, right: ir.Value) -> None:
        """AGAST #3037, LARB R16: `+` / `-` with an `@T` / `@&T` pointer operand
        whose T isn't an array.  A reference names one value, so the next one was
        never lent; `(p as *T) + 1` is the way out.  The row walk on `@[N]T` /
        `@&[N]T` stays legal (§7.8, R18).  `+=` / `-=` arrive here desugared.
        A local of an un-annotated `let p = @x` / `@&x` (or a copy) is an `@T` /
        `@&T` too, inferred as a PtrType marked shared / mut_ref (LARB R20,
        AGAST #3106).  An `@a[0] + n` operand itself isn't a let: it steps."""
        for operand, value in ((expr.left, left), (expr.right, right)):
            if not isinstance(value.type, ir.PointerType):
                continue
            ty = self._infer_ritz_type(operand)
            if (isinstance(ty, rast.RefType)
                    or (isinstance(operand, rast.Ident) and isinstance(ty, rast.PtrType)
                        and (ty.shared or ty.mut_ref))) and (
                    not isinstance(resolve_alias_in(ty.inner, self.type_aliases), rast.ArrayType)):
                raise EmitError(array_rules.ref_arith(expr.op, type_to_string(ty.inner)), expr.span)

    def _refuse_pointer_operand(self, expr: rast.BinOp, left: ir.Value, right: ir.Value) -> None:
        """AGAST #4657: a pointer operand an arithmetic operator has no meaning
        for (LANGUAGE_SPEC §7.1): only `*T ± int`, `int + *T` and `*T - *T`
        step or measure.  The typing pass's words, at the operand, before
        llvmlite's unlocated "Operands must be the same type"."""
        lp = isinstance(left.type, ir.PointerType)
        rp = isinstance(right.type, ir.PointerType)
        if not (lp or rp):
            return
        op = expr.op
        if op in ('+', '-') and lp and isinstance(right.type, ir.IntType):
            return
        if op == '+' and rp and isinstance(left.type, ir.IntType):
            return
        if op == '-' and lp and rp:
            return  # a distance, or _pointer_difference's mixed-pointee refusal
        side = expr.left if lp else expr.right
        ty = ((self._typed_type(side, within=self.current_fn_def) if self.typed is not None else None)
              or self._infer_ritz_type(side))
        if isinstance(ty, rast.RefType):  # the spec's spelling, as the typing pass's
            shown = ("@&" if ty.mutable else "@") + type_to_string(ty.inner)
        else:
            shown = type_to_string(ty) if ty is not None else str((left if lp else right).type)
        raise EmitError(f"arithmetic operator requires numeric type, got {shown}", side.span)

    def _pointer_difference(self, left: ir.Value, right: ir.Value, expr: rast.Expr) -> ir.Value:
        """`left - right` on two pointers: their distance in elements, an i64.

        The stride is `gep null, 1`, the one `p + n` steps by, so padding is
        counted the way LLVM lays the type out.  Both must point at the same
        type; otherwise there is no element to count in.
        """
        if left.type != right.type:
            raise EmitError(
                f"pointer difference needs two pointers to the same type, got "
                f"`{left.type}` and `{right.type}`", expr.span)
        diff = self.builder.sub(self.builder.ptrtoint(left, self.i64),
                                self.builder.ptrtoint(right, self.i64))
        stride = ir.Constant(left.type, None).gep([ir.Constant(self.i64, 1)]).ptrtoint(self.i64)
        return self.builder.sdiv(diff, stride)

    def _emit_memset(self, ptr: ir.Value, byte_val: ir.Value, count: ir.Value) -> None:
        """Emit a call to llvm.memset intrinsic."""
        # Declare memset if not already done
        if not hasattr(self, '_memset_fn'):
            # llvm.memset.p0i8.i64(i8* dest, i8 val, i64 len, i1 isvolatile)
            memset_ty = ir.FunctionType(self.void, [
                self.i8.as_pointer(),  # dest
                self.i8,               # val
                self.i64,              # len
                self.i1                # isvolatile
            ])
            self._memset_fn = ir.Function(self.module, memset_ty, name="llvm.memset.p0i8.i64")

        is_volatile = ir.Constant(self.i1, 0)
        self.builder.call(self._memset_fn, [ptr, byte_val, count, is_volatile])

    def _emit_fill_loop(self, arr_alloca: ir.Value, arr_type: ir.ArrayType,
                        val: ir.Value, count: int) -> None:
        """Emit a loop to fill an array with a value.

        Generates:
            for (i64 i = 0; i < count; i++) {
                arr[i] = val;
            }
        """
        # Create basic blocks
        loop_header = self.builder.append_basic_block("fill_header")
        loop_body = self.builder.append_basic_block("fill_body")
        loop_end = self.builder.append_basic_block("fill_end")

        # Initialize counter
        counter_alloca = self.builder._entry_alloca(self.i64, "fill.i")  #
        self.builder.store(ir.Constant(self.i64, 0), counter_alloca)
        self.builder.branch(loop_header)

        # Loop header: check if i < count
        self.builder.position_at_end(loop_header)
        i = self.builder.load(counter_alloca)
        cond = self.builder.icmp_signed('<', i, ir.Constant(self.i64, count))
        self.builder.cbranch(cond, loop_body, loop_end)

        # Loop body: arr[i] = val; i++
        self.builder.position_at_end(loop_body)
        i = self.builder.load(counter_alloca)
        elem_ptr = self.builder.gep(arr_alloca, [ir.Constant(self.i32, 0), i])
        self.builder.store(val, elem_ptr)
        next_i = self.builder.add(i, ir.Constant(self.i64, 1))
        self.builder.store(next_i, counter_alloca)
        self.builder.branch(loop_header)

        # Continue after loop
        self.builder.position_at_end(loop_end)

    def _try_vec_lvalue_base(self, expr: rast.Expr,
                             rvalue_root: bool = False) -> Optional[ir.Value]:
        """Address of `expr` when it denotes a Vec<T> or Span<T>, else None.

        Both keep their element pointer in field 0 (`data`, `ptr`), which the
        callers load.  A Span is a view, so a store through `h.s[i]` lands in
        what it views (AGAST #3707: a Span field fell to the general case and
        raised "Cannot index type").  A Vec in a call's temporary owns its
        elements, so its TempPlace stands; a Span field of one is only read.
        `rvalue_root` is _emit_lvalue_addr's.
        """
        ritz_type = self._infer_ritz_type(expr)
        while isinstance(ritz_type, (rast.PtrType, rast.RefType)):
            ritz_type = ritz_type.inner
        if not isinstance(ritz_type, rast.NamedType):
            return None
        if self._buffer_field_path(ritz_type) not in (('data',), ('ptr',)):
            return None
        try:
            addr = self._emit_lvalue_addr(
                expr, rvalue_root or (isinstance(expr, rast.Field) and self._span_by_value(expr)))
        except TempPlace:
            if isinstance(expr, TEMP_ROOTS) and self._span_by_value(expr):
                return None
            raise
        except ValueError:
            return None
        if (isinstance(addr.type, ir.PointerType)
                and isinstance(addr.type.pointee, ir.BaseStructType)):
            return addr
        return None

    def _buffer_by_value(self, expr: rast.Expr) -> bool:
        """Whether `expr` is a Vec<T> or Span<T> value, not a pointer to one."""
        ritz_type = self._infer_ritz_type(expr)
        return (isinstance(ritz_type, rast.NamedType)
                and self._buffer_field_path(ritz_type) in (('data',), ('ptr',)))

    def _span_by_value(self, expr: rast.Expr) -> bool:
        """Whether `expr` is a Span<T> value, not a pointer to one."""
        ritz_type = self._infer_ritz_type(expr)
        return (isinstance(ritz_type, rast.NamedType)
                and self._buffer_field_path(ritz_type) == ('ptr',))

    def _emit_lvalue_addr(self, expr: rast.Expr, rvalue_root: bool = False) -> ir.Value:
        """
        Get the address of an lvalue expression (for assignment purposes).
        Returns a pointer to the storage location, not the loaded value.

        `rvalue_root` is for a read (`mk().m[1]`, AGAST #2428): a call at the
        root of a field/index chain is spilled to a slot, as a local holding
        its value would be. A store or `@` never passes it, so those still
        refuse a call's value.
        """
        if self._reading_place and id(expr) in self._emitted_operands:
            return self._emitted_operands[id(expr)]    # `mkp()` of `mkp().a`
        if isinstance(expr, rast.Ident):
            name = expr.name
            if name in self.locals:
                alloca, _ = self.locals[name]
                return alloca
            elif name in self.globals:
                gvar, _ = self.globals[name]
                return gvar
            elif self._place_use is not None and (at := self._arm_place(name, self._place_use)) is not None:
                return at
            elif name in self.params:
                # For params/let bindings that are SSA values, create a temp alloca
                # This allows borrowing of immutable bindings (for RERITZ @ and call-site borrows)
                val, ty = self.params[name]
                temp_alloca = self.builder._entry_alloca(ty, f"{name}.addr")  #
                self.builder.store(val, temp_alloca)
                return temp_alloca
            elif self._is_const_array_name(name):
                # LARB R48: a const array's place is its read-only global.
                # Every write and `@&` of it is refused before emission,
                # so this address is only ever read through.
                return self.const_arrays[name][0]
            else:
                raise self._err(f"Unknown variable: {name}")
        elif isinstance(expr, rast.UnaryOp) and expr.op == '*':
            # *ptr -> return ptr itself
            ptr = self._emit_expr(expr.operand)
            # `*c` of `c:& C` reads as `c`: it's that place, not a pointee.
            if (not isinstance(ptr.type, ir.PointerType)
                    and isinstance(expr.operand, rast.Ident)
                    and expr.operand.name in self._mut_borrow_args):
                return self._mut_borrow_args[expr.operand.name]
            return ptr
        elif isinstance(expr, rast.Index):
            # A struct's `m[k]` (§7.8): a read through `index`; `@&`, a field
            # store and other mutable uses through `index_mut`.
            use = "read" if rvalue_root else (self._index_use or "@&m[k]")
            place = self._struct_index(expr, use)
            if place is not None:
                return self._emit_expr(place.operand)
            through = self._index_through(expr)
            if through is not None:
                if not rvalue_root and not self._lending_temp:
                    self._refuse_part_of_temp(expr)
                return self._emit_expr(through.operand)
            # `@x[lo..hi]` is no element.  A String, Vec or Span
            # slice is a new value with no place; anything else isn't sliced.
            if isinstance(expr.index, rast.Range):
                if self._slice_ritz_type(expr.expr) is not None:
                    raise EmitError("can't take the address of a slice", expr.span)
                raise self._slice_refusal(expr, self._infer_ritz_type(expr.expr))
            # arr[i] -> GEP to element.  Each route addresses the base
            # first, then emits the index (index_of), as the AssignStmt
            # Index arm does: LARB R61.
            def index_of():
                return self._emit_index_value(expr.index)

            if isinstance(expr.expr, rast.Ident):
                name = expr.expr.name
                if name in self.locals:
                    alloca, ty = self.locals[name]
                    if isinstance(ty, ir.ArrayType):
                        zero = ir.Constant(self.i32, 0)
                        return self.builder.gep(alloca, [zero, index_of()])
                elif name in self.globals:
                    gvar, ty = self.globals[name]
                    if isinstance(ty, ir.ArrayType):
                        # Global array - use two-level GEP [0, index] on the global
                        zero = ir.Constant(self.i32, 0)
                        return self.builder.gep(gvar, [zero, index_of()])
                elif self._is_const_array_name(name):
                    # `PS[1].get()` lends the element read-only
                    # (`self: @P`), and `@PS[i]` is an `@P` (LARB R48). Every
                    # mutable use of a const element is refused before
                    # emission, so this address is only ever read
                    # through.
                    gvar, ty = self.const_arrays[name]
                    zero = ir.Constant(self.i32, 0)
                    return self.builder.gep(gvar, [zero, index_of()])
                elif name in self.params and rvalue_root:
                    # a let-bound array is an SSA value (`let g =
                    # h.m`, `m: [2][3]i32`).  The row `g[i]` of `g[i][j]` is
                    # read through a spilled copy, as _emit_index_core reads
                    # a 1-D `g[i]`; "Cannot index type" was raised here.
                    val, ty = self.params[name]
                    if isinstance(ty, ir.ArrayType):
                        slot = self._alloca_in_entry_block(ty, f"{name}.tmp")
                        self.builder.store(val, slot)
                        zero = ir.Constant(self.i32, 0)
                        return self.builder.gep(slot, [zero, index_of()])
            # Handle struct field that is an array (e.g., buf.data[0] = x)
            # `mk().q[i]`, `q` a pointer, is no element of the temporary: it
            # takes the pointer route below.
            # A Vec or Span field is addressed below, once: emitting it here
            # as well would run a call at its root twice.
            if (isinstance(expr.expr, rast.Field) and not self._buffer_by_value(expr.expr)
                    and (rvalue_root or not self._through_temp_pointer(expr.expr))):
                field_addr = self._emit_lvalue_addr(expr.expr, rvalue_root)
                if isinstance(field_addr.type, ir.PointerType):
                    pointee = field_addr.type.pointee
                    if isinstance(pointee, ir.ArrayType):
                        zero = ir.Constant(self.i32, 0)
                        return self.builder.gep(field_addr, [zero, index_of()])
            # Handle nested array indexing (e.g., arr[i][j] where arr is [N][M]T)
            if isinstance(expr.expr, rast.Index):
                inner_addr = self._emit_lvalue_addr(expr.expr, rvalue_root)
                if isinstance(inner_addr.type, ir.PointerType):
                    pointee = inner_addr.type.pointee
                    if isinstance(pointee, ir.ArrayType):
                        # Inner is array - GEP with [0, index] to get element
                        zero = ir.Constant(self.i32, 0)
                        return self.builder.gep(inner_addr, [zero, index_of()])
                    else:
                        # Inner is pointer to element - GEP with [index]
                        return self.builder.gep(inner_addr, [index_of()])
            # Vec<T> element as an lvalue (`v[i] = x`, `@v[i]`): the element
            # lives in the Vec's heap buffer, so take the address out of the
            # data pointer rather than the { ptr, len, cap } value.
            vec_addr = self._try_vec_lvalue_base(expr.expr, rvalue_root)
            if vec_addr is not None:
                zero = ir.Constant(self.i32, 0)
                data_ptr = self.builder.load(
                    self.builder.gep(vec_addr, [zero, ir.Constant(self.i32, 0)]))
                index = index_of()
                if index.type != self.i64:
                    index = self._convert_type(index, self.i64)
                return self.builder.gep(data_ptr, [index])

            base = self._emit_expr(expr.expr)
            index = index_of()
            if isinstance(base.type, ir.ArrayType) and isinstance(expr.expr, TEMP_ROOTS):
                # `mka()[1]`, an array returned by value: a read spills it,
                # as `mk().n[1]` does; a store or `@` is into a
                # temporary, as for a field of one.
                if rvalue_root:
                    self._evaluated_once[id(expr.expr)] = base
                    slot = self._alloca_in_entry_block(base.type, "call.val")
                    self.builder.store(base, slot)
                    base = slot
                elif self._lending_temp:
                    base = self._lend_temp_slot(expr.expr, base)
                else:
                    raise TempPlace(expr.expr)
            if (isinstance(base.type, ir.BaseStructType)
                    and self._span_by_value(expr.expr)):
                # `mks()[i].get()`: a Span returned by value has no place, but
                # its element is in the buffer it views, at `ptr` + i. A store
                # or a lasting `@` is refused as for any call's temporary.
                if (isinstance(expr.expr, TEMP_ROOTS) and not rvalue_root
                        and not self._lending_temp):
                    raise TempPlace(expr.expr)
                if index.type != self.i64:
                    index = self._convert_type(index, self.i64)
                return self.builder.gep(self.builder.extract_value(base, 0), [index])
            if isinstance(base.type, ir.PointerType):
                if isinstance(base.type.pointee, ir.ArrayType):
                    # LARB R9: `p[i]` on a `*[N]T`, `@[N]T` or `@&[N]T`
                    # is element i at stride T, as _emit_index_core reads it.  GEP
                    # [i] would stride `[N]T`: `@p[1]` is past the end, and a store
                    # would take a whole `[N]T`.
                    return self.builder.gep(base, [ir.Constant(self.i32, 0), index])
                return self.builder.gep(base, [index])
            raise self._cannot_index(base, expr.expr)
        elif isinstance(expr, rast.Field):
            # A field S doesn't have, through S's `Deref` / `DerefMut` (§7.7).
            derefed = self._deref_field(expr, self._deref_use(rvalue_root))
            if derefed is not None:
                return self._emit_lvalue_addr(derefed, rvalue_root)
            # struct.field -> GEP to field. An `@T` param is the struct's
            # address: it has no slot, and doesn't need one (a loop would
            # repeat it).
            if isinstance(expr.expr, rast.Ident):
                name = expr.expr.name
                if name not in self.locals and name in self.params:
                    ptr_val, ptr_ty = self.params[name]
                    if isinstance(ptr_ty, ir.PointerType):
                        return self._field_addr(ptr_val, expr.field)
            if not rvalue_root and self._through_temp_pointer(expr.expr):
                # `mk().p.a`, `p` a pointer: the place is what `p` points at,
                # not in the temporary, so `p` is only read.
                return self._field_addr(self._emit_lvalue_addr(expr.expr, True),
                                        expr.field)
            if isinstance(expr.expr, rast.Index) and self._index_use is None:
                # `m[k].f = x` on a struct is a mutable use (§7.8).
                self._index_use = "m[k].f = x"
                try:
                    root = self._emit_lvalue_addr(expr.expr, rvalue_root)
                finally:
                    self._index_use = None
                return self._field_addr(root, expr.field)
            if not rvalue_root and isinstance(expr.expr, TEMP_ROOTS):
                # a field of a `*S` call's result is a place,
                # `sp(@s).arr[2] = 5`: the call yields the struct's address.
                # A struct returned by value has none to store into.
                base = self._emit_expr(expr.expr)
                if not isinstance(base.type, ir.PointerType):
                    if not self._lending_temp:
                        raise TempPlace(expr.expr)
                    base = self._lend_temp_slot(expr.expr, base)
                return self._field_addr(base, expr.field)
            return self._field_addr(self._emit_lvalue_addr(expr.expr, rvalue_root),
                                    expr.field)
        elif rvalue_root and isinstance(expr, TEMP_ROOTS):
            return self._spill_call_root(expr)
        elif isinstance(expr, TEMP_ROOTS):
            # A call's value: a store into it is lost, and an `@` of it
            # outlives it unless it's lent to a call.
            if not self._lending_temp:
                raise TempPlace(expr)
            val = self._emit_expr(expr)
            if isinstance(val.type, ir.PointerType):
                return val
            return self._lend_temp_slot(expr, val)
        elif isinstance(expr, rast.Cast):
            # `(p as @&S).arr[i] = v` / `(p as *S).arr[i] = v`.
            # A cast to a pointer or reference is the address of what it
            # points at, so its value is the base's place.  A cast to a
            # non-pointer is a value with no place.
            val = self._emit_expr(expr)
            if isinstance(val.type, ir.PointerType):
                return val
            raise self._err(f"Cannot get address of a cast to {val.type}")
        elif isinstance(expr, rast.BinOp):
            # `(p + i).x`: pointer arithmetic is the address of the element
            # it lands on, as a pointer cast's is. Any other arithmetic is
            # a value with no place.
            val = self._emit_expr(expr)
            if isinstance(val.type, ir.PointerType):
                return val
            raise self._err(f"Cannot get address of arithmetic yielding {val.type}")
        else:
            raise self._err(f"Cannot get address of: {type(expr)}")

    _ADDR_OPS_ALL = ('&', '@', '&mut', '@&')

    def _through_temp_pointer(self, expr: rast.Expr) -> bool:
        """`expr` is a field or element of a call's value (`mk().p`) that
        holds a pointer or reference: a place behind it is no part of the
        temporary, so a store or `@` there is fine (AGAST #2518)."""
        if not isinstance(expr, (rast.Field, rast.Index)) or temp_root(expr) is None:
            return False
        return isinstance(self._infer_ritz_type(expr), (rast.PtrType, rast.RefType))

    def _emit_lending_call(self, expr: rast.Expr, emit) -> ir.Value:
        """`emit(expr)`, a call. An `@<call>` passed straight to it lends it
        a temporary that drops as soon as it returns (AGAST #3050)."""
        lends = False
        for arg in expr.args:
            if (isinstance(arg, rast.UnaryOp) and arg.op in self._ADDR_OPS_ALL
                    and lent_root(arg.operand) is not None):
                arg.lent_arg = True
                lends = True
        if not lends:
            return emit(expr)
        self._refuse_lent_into_reference(expr)
        self._lent_temps.append([])
        try:
            val = emit(expr)
        finally:
            slots = self._lent_temps.pop()
        self._drop_lent_temps(slots)
        return val

    def _refuse_lent_into_reference(self, call: rast.Expr) -> None:
        """A call whose result is or holds a reference can't take a lent
        temporary: it drops as the call returns, so `id(@make(5)).id` would
        read a dropped value (Aaron's ruling on AGAST #3215). Refused at the
        first lent argument, even when the result points elsewhere."""
        if getattr(call, 'operator', None) is not None:
            return      # its result is owned (§7.13)
        if not self.move_types.holds_reference(self._infer_ritz_type(call)):
            return
        for arg in call.args:
            # `@mkp()` of a `*R` call is the place it points at: no temporary.
            if getattr(arg, 'lent_arg', False) and not isinstance(
                    self._infer_ritz_type(lent_root(arg.operand)), (rast.PtrType, rast.RefType)):
                raise EmitError(ref_rules.lent_temp_escapes(ref_rules.render_lent(arg)), arg.span)

    def _emit_lent_literal(self, lit: rast.Expr) -> ir.Value:
        """A literal lent to a call; one lent to a `[T]` slot is the `[N]T`
        the type checker gave it (`slot_type`, LANGUAGE_SPEC §3.4)."""
        slot_type = getattr(lit, 'slot_type', None)
        if slot_type is None:
            return self._emit_expr(lit)
        self._literal_into_slot(slot_type, lit)
        saved = self.expected_ritz_type
        self.expected_ritz_type = slot_type
        try:
            return self._emit_expr(lit)
        finally:
            self.expected_ritz_type = saved

    def _lend_temp_slot(self, call: rast.Expr, val: ir.Value) -> ir.Value:
        """The slot holding `val`, the value of `call`, for an `@<call>`
        argument (AGAST #3050). A move-only value is lent from the slot its
        drop reads, so what an `@&` callee writes is what drops, and that
        slot drops as soon as the call it's lent to returns."""
        last = self._last_temp
        # The same node in another instantiation is another slot.
        if (last is not None and last[0] == id(call)
                and last[1].parent.parent is self.builder.function):
            slot = last[1]
            if self._lent_temps:
                self._lent_temps[-1].append(slot)
            return slot
        slot = self._alloca_in_entry_block(val.type, "lent.tmp")
        self.builder.store(val, slot)
        return slot

    def _drop_lent_temps(self, slots: List[ir.AllocaInstr]) -> None:
        """Drop the temporaries lent to a call that has just returned, newest
        first. Their flags clear, so their statement's end won't again."""
        if not slots or self.builder.block is None or self.builder.block.is_terminated:
            return
        entries = {id(slot): (slot, ty) for frame in self._temp_frames
                   for slot, _flag, ty, _seq in frame}
        for slot in reversed(slots):
            if id(slot) in entries:
                self._emit_flagged_drop("tmp", slot, entries[id(slot)][1], clear_flag=True)

    def _spill_call_root(self, expr: rast.Expr) -> ir.Value:
        """A slot holding the value of the call `expr`, the root of a read
        like `mk().m[1]` (AGAST #2428), as a local holding it would be: a
        `*R` result is reached through, as from a `*R` local.

        The call is evaluated once: `_emit_expr` hands back a value a `for`
        already emitted, and what this emits is recorded for the rest of the
        `_emit_index`, so a later route that re-emits it gets the same value.
        """
        val = self._emit_expr(expr)
        self._evaluated_once[id(expr)] = val
        slot = self._alloca_in_entry_block(val.type, "call.val")
        self.builder.store(val, slot)
        return slot

    def _field_addr(self, ptr: ir.Value, field: str) -> ir.Value:
        """The address of `field` of the struct or tuple `ptr` reaches.

        It goes through every pointer level (§5.4, #2398): `@p.c.y` with
        `p: ***W` is `W.c`'s `y`, and `@q.0` with `q: **(i32, T)` the tuple's
        first element; a field is never a pointer's. A field through `Deref`
        is rewritten before it gets here (_deref_field): this only goes
        through pointers.
        """
        ptr = self._through_pointers(ptr)
        zero = ir.Constant(self.i32, 0)
        pointee = ptr.type.pointee if isinstance(ptr.type, ir.PointerType) else None
        if isinstance(pointee, ir.LiteralStructType) and field.isdigit():
            # A tuple's element: `@p.0`, `@q.0` with `q: *(..)` or `@(..)`,
            # or `p.0.m()` lending self.
            return self.builder.gep(ptr, [zero, ir.Constant(self.i32, int(field))])
        struct_name = (self._get_struct_name_from_type(pointee)
                       if isinstance(pointee, ir.BaseStructType) else None)
        if not struct_name:
            raise self._err(f"Cannot access field on type: {self._type_spelling(str(ptr.type))}")
        return self._struct_field_ptr(ptr, struct_name, field)

    def _emit_await(self, await_expr: rast.Await) -> ir.Value:
        """Emit an await expression.

        Behavior depends on context:
        1. Inside async fn: Handled by async_transform, should not reach here
        2. Outside async fn: Generate poll loop for async function calls

        Anything else is a poll source, refused here: only an async fn can
        suspend while it is Pending (AGAST #4558).
        """
        inner_expr = await_expr.expr
        while isinstance(inner_expr, rast.Grouped):
            inner_expr = inner_expr.expr

        # Check if this is a call to an async function
        if isinstance(inner_expr, rast.Call) and isinstance(inner_expr.func, rast.Ident):
            fn_name = inner_expr.func.name
            if fn_name in self.async_functions:
                # Async function call outside async context - generate poll loop
                return self._emit_await_poll_loop(fn_name, inner_expr)

        # An async method's call (§16.4): the call builds the method's
        # future, with the receiver lent as any method call lends it, and
        # the future is driven here to its end.
        if isinstance(inner_expr, rast.MethodCall):
            symbol = self._async_method_symbol(inner_expr)
            if symbol is not None:
                future = self._emit_expr(inner_expr)
                slot = self.builder._entry_alloca(
                    self.struct_types[future_type_name(symbol)], "future")
                # The constructor writes the slot: one copy of the future.
                self.builder.store_fresh(future, slot)
                return self._emit_poll_until_ready(symbol, slot)

        # A held future (`var p = f(args)`, LARB R79): poll it in place until
        # it answers true (at once, if it has finished), then read its result.
        held = self._held_future_fn(inner_expr)
        if held is not None:
            return self._emit_poll_until_ready(held, self._emit_lvalue_addr(inner_expr))

        # Anything else is a poll source, which only an async fn
        # can await: it may be Pending, and nothing here can suspend.
        raise EmitError(poll_source_outside_async(), await_expr.span)

    def _emit_await_poll_loop(self, fn_name: str, call: rast.Call) -> ir.Value:
        """Generate a poll loop for awaiting an async function outside async context.

        Equivalent to (LARB R78: the poll answers bool, the value is the
        future's `__result`):
            var future = fn_name(args)
            while !fn_name$poll(&future)
                pass
            future.__result                     # i32 0 for a unit fn
        """
        future_ty_name = future_type_name(fn_name)
        poll_ty_name = poll_fn_name(fn_name)

        # Get LLVM types
        future_llvm_type = self.struct_types.get(future_ty_name)
        if future_llvm_type is None:
            raise InternalError(f"Unknown Future type: {future_ty_name}")

        # Get the poll function
        if poll_ty_name not in self.functions:
            raise InternalError(f"Unknown poll function: {poll_ty_name}")
        poll_fn, _ = self.functions[poll_ty_name]

        # Get the constructor function
        if fn_name not in self.functions:
            raise InternalError(f"Unknown async function: {fn_name}")
        constructor_fn, constructor_def = self.functions[fn_name]

        # The arguments as a direct call of the constructor passes them: a
        # `name:& T` param lends its place, where converting
        # the value made an `inttoptr` of it.
        emit_args = self._emit_user_call_args(call, fn_name, constructor_fn, constructor_def)

        # Create the future: var future = fn_name(args)
        future_alloca = self.builder._entry_alloca(future_llvm_type, "future")  #
        future_val = self.builder.call(constructor_fn, emit_args, name="future_init")
        # The constructor writes the slot: one copy of the future.
        self.builder.store_fresh(future_val, future_alloca)
        # The future has its arguments now, as a call's callee does.
        self._release_operands(call)
        return self._emit_poll_until_ready(fn_name, future_alloca)

    def _held_future_fn(self, expr: rast.Expr) -> Optional[str]:
        """The async fn whose future the local `expr` holds, or None."""
        if not isinstance(expr, rast.Ident):
            return None
        ty = self._infer_ritz_type(expr)
        if not isinstance(ty, rast.NamedType) or ty.args:
            return None
        fn_name = async_fn_of_future_type(ty.name)
        return fn_name if fn_name in self.async_functions else None

    def _emit_future_poll(self, call: rast.Call) -> ir.Value:
        """`future_poll(f)`: load the poll fn from the first field of `f`'s
        header (async_transform_v2.PollAbi.header) and call it on `f`."""
        if len(call.args) != 1:
            raise EmitError(f"`{future_rules.POLL}` takes one argument, an `@&Future`", call.span)
        fut = self._emit_expr(call.args[0])
        if not isinstance(fut.type, ir.PointerType):
            raise EmitError(f"`{future_rules.POLL}` takes an `@&Future`", call.args[0].span)
        poll_type = ir.FunctionType(self.i1, [self.i8.as_pointer()])
        slot = self.builder.bitcast(fut, poll_type.as_pointer().as_pointer())
        poll = self.builder.load(slot, name="future_poll_fn")
        return self.builder.call(poll, [self.builder.bitcast(fut, self.i8.as_pointer())], name="future_ready")

    def _emit_poll_until_ready(self, fn_name: str, future_ptr: ir.Value) -> ir.Value:
        """Poll `fn_name`'s future at `future_ptr` until true, then its
        result (i32 0 for a unit fn)."""
        future_ty_name = future_type_name(fn_name)
        poll_fn, _ = self.functions[poll_fn_name(fn_name)]

        # Create loop blocks
        loop_block = self.current_fn.append_basic_block("poll_loop")
        done_block = self.current_fn.append_basic_block("poll_done")

        # Jump to loop
        self.builder.branch(loop_block)

        # Poll loop body
        self.builder.position_at_end(loop_block)

        # Call poll: ready = fn_name$poll(&future)
        ready = self.builder.call(poll_fn, [future_ptr], name="poll_ready")
        is_ready = self.builder.icmp_unsigned('!=', ready, ir.Constant(ready.type, 0), name="is_ready")
        self.builder.cbranch(is_ready, done_block, loop_block)

        # Done: the value is the future's result field; a unit fn has none.
        self.builder.position_at_end(done_block)
        if PollAbi.RESULT not in [name for name, _ in self.struct_fields.get(future_ty_name, [])]:
            return ir.Constant(self.i32, 0)
        idx = self._get_struct_field_index(future_ty_name, PollAbi.RESULT)
        result_ptr = self.builder.gep(future_ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
        return self.builder.load(result_ptr, name="await_result")

    def _emit_heap_expr(self, heap_expr: rast.HeapExpr) -> ir.Value:
        """Emit a heap expression: heap expr.

        Compiles to inline heap allocation:
            1. Evaluate expression to get value
            2. malloc(sizeof(T))
            3. Store value at allocated address
            4. Return *T pointer to heap memory

        The heap keyword provides syntactic sugar for heap allocation:
            let p = heap 42
            // allocates i64 on heap, returns *i64
        """
        # Emit the inner expression
        inner_val = self._emit_expr(heap_expr.expr)
        llvm_type = inner_val.type

        # The exact alloc size, padding included: `gep (T* null, 1)`.  The
        # unpadded _type_size_bytes malloc'd 10 bytes for a 24-byte
        # `{u8, i64, u8}` and the store overran the block.
        size_val = ir.Constant(llvm_type.as_pointer(), None).gep(
            [ir.Constant(self.i32, 1)]).ptrtoint(self.i64)

        # Call malloc - look in functions first, then extern_fns
        malloc_fn = None
        if "malloc" in self.functions:
            malloc_fn, _ = self.functions["malloc"]
        elif "malloc" in self.extern_fns:
            malloc_fn_type, _ = self.extern_fns["malloc"]
            # Declare the function if not already in module
            malloc_fn = self.module.globals.get("malloc")
            if malloc_fn is None:
                malloc_fn = ir.Function(self.module, ir.FunctionType(
                    ir.PointerType(ir.IntType(8)), [self.i64]), name="malloc")
        if malloc_fn is None:
            raise self._err("heap requires ritzlib.memory (malloc not found)")
        raw_ptr = self.builder.call(malloc_fn, [size_val], name="heap_ptr")

        # Cast to *T
        ptr_type = ir.PointerType(llvm_type)
        typed_ptr = self.builder.bitcast(raw_ptr, ptr_type, name="typed_ptr")

        # Store the value
        self.builder.store(inner_val, typed_ptr)

        # Return the typed pointer directly
        # Usage: let p = heap 42  // p is *i64
        #        *p = 100        // modify value
        #        free(p as *u8)  // manual cleanup
        return typed_ptr

    def _emit_continue_expr(self, expr: rast.ContinueExpr) -> ir.Value:
        """Emit continue as an expression (for use in match arms).

        Branches to the loop continue target and returns an undefined value
        (since we're diverging, the value is never used).
        """
        if not self.loop_stack:
            raise RuntimeError("continue expression outside of loop")
        continue_block, _ = self.loop_stack[-1]
        self._drop_loop_scopes()
        self.builder.branch(continue_block)
        # Return an undefined value - this is never used since we branched
        return ir.Undefined

    def _emit_break_expr(self, expr: rast.BreakExpr) -> ir.Value:
        """Emit break as an expression (for use in match arms).

        Branches to the loop break target and returns an undefined value
        (since we're diverging, the value is never used).
        """
        if not self.loop_stack:
            raise RuntimeError("break expression outside of loop")
        _, break_block = self.loop_stack[-1]
        self._drop_loop_scopes()
        self.builder.branch(break_block)
        # Return an undefined value - this is never used since we branched
        return ir.Undefined

    def _emit_return_expr(self, expr: rast.ReturnExpr) -> ir.Value:
        """Emit return as an expression (for use in match arms).

        Emits the return instruction and returns an undefined value
        (since we're diverging, the value is never used).
        """
        ret_type = self._fn_ret_type(self.current_fn)
        if expr.value is not None:
            self._expect_returned_value_from(expr.value)
            ret_val = self._emit_return_operand(expr.value)
            ret_ritz = self.current_fn_def.ret_type if self.current_fn_def else None
            ret_span = getattr(expr.value, 'span', None) or getattr(expr, 'span', None)
            self._reject_enum_as_int(ret_val, ret_type, ret_ritz, ret_span)
            self._reject_struct_as_int(ret_val, ret_type, ret_ritz, expr.value, ret_span)
            self._reject_another_struct_return(ret_val, ret_type, getattr(expr, 'span', None) or ret_span)
            self._check_return_narrowing(expr.value, ret_val, ret_type, ret_ritz)
            self._reject_pointer_into_float(ret_val, ret_type, expr.value)  #
            ret_val = self._convert_type(ret_val, ret_type)
            self._drop_scopes_and_ret(ret_val)
        else:
            self._emit_drop_for_all_scopes()
            if ret_type == self.void:
                self.builder.ret_void()
            else:
                self.builder.ret(self._zero_constant(ret_type))
        # Return an undefined value - this is never used since we returned
        return ir.Undefined

    def _emit_block_expr(self, block: rast.Block, unread: bool = False) -> ir.Value:
        """Emit a block expression: { stmts; expr }.

        Evaluates all statements and returns the value of the final expression.
        Used for multiline match arms and other block contexts.  When nothing
        reads the block's value (`unread`), its last line is emitted as
        `_emit_unread` emits it, and its value, if any, is still returned.
        """
        self._push_drop_scope()
        # Emit all statements
        for stmt in block.stmts:
            if self._emit_stmt(stmt) is True:
                break

        # Emit and return the final expression (threading any expected enum
        # from the enclosing value position through the block tail)
        result = ir.Undefined  # Void block
        if block.expr is not None and not self.builder.block.is_terminated:
            if unread:
                result = self._emit_unread(block.expr)
                if result is None:
                    result = ir.Undefined
            else:
                result = self._emit_expr_with_expected_enum(
                    block.expr, getattr(self, '_expected_enum_name', None))
        self._leave_drop_scope()
        return result

    def _emit_assign_expr(self, expr: rast.AssignExpr) -> ir.Value:
        """Emit an assignment expression: target = value.

        Used for side-effect assignments in match arms:
            Some(x) => self.field = x

        Returns the assigned value.
        """
        try:
            return self._emit_assign_expr_core(expr)
        except TempPlace as exc:
            if exc.call is temp_root(expr.target):     #
                raise EmitError(ref_rules.STORE_INTO_TEMP, expr.target.span) from None
            raise

    def _emit_assign_expr_core(self, expr: rast.AssignExpr) -> ir.Value:
        """_emit_assign_expr, which locates a store into a call's value."""
        self._check_let_write(expr.target)
        # `self.field = Some(v)` must build the variant for the *target's*
        # enum, exactly as the AssignStmt path does — variant names are
        # global, so `Some` otherwise resolves to whichever Option was
        # specialized last (font.ritz: `Ok(cmap) => self.cmap = Some(cmap)`
        # built an Option$Glyph).  A bare `None` the import resolver wrote
        # `E.None` (`bare_carrier`) is the target's too, where that is an
        # Option (jamz: `Ok(_) => self.fault = None` beside iris's
        # `Effect.None` stored an Effect).
        target_ritz_type = None
        ctor = self._variant_ctor_name(expr.value)
        if ctor is not None or getattr(expr.value, 'bare_carrier', False):
            target_ritz_type = self._infer_ritz_type(expr.target)
            while isinstance(target_ritz_type, (rast.PtrType, rast.RefType)):
                target_ritz_type = target_ritz_type.inner
        target_enum = None
        if isinstance(target_ritz_type, rast.NamedType):
            target_enum = self._resolve_enum_type_name(target_ritz_type)
            if target_enum is None and target_ritz_type.args:
                target_enum = self._ensure_builtin_generic_specialization(
                    target_ritz_type)
        if ctor is not None:
            self._check_variant_unambiguous(*ctor, target_enum)
        target_slot = self._infer_ritz_type(expr.target)
        self._literal_into_slot(target_slot, expr.value)
        # LARB R61 (§13.6): the place is addressed before `v` is emitted:
        # `a[i] = v`, `f().x = v`, `*f() = v`.
        ptr = (None if isinstance(expr.target, rast.Ident)
               else self._emit_lvalue_addr(expr.target))
        if target_enum is not None:
            val = self._emit_enum_variant_with_type(expr.value, target_enum)
        else:
            with self._int_slot_context(target_slot, expr.value):
                val = self._emit_expr(expr.value)
        self._reject_enum_assign(expr.target, val, getattr(expr, 'span', None))
        self._expect_assign_narrowing(expr.target, expr.value, val)

        # Handle different target types (similar to AssignStmt handling)
        if isinstance(expr.target, rast.Ident):
            name = expr.target.name
            if name in self.locals:
                alloca, ty = self.locals[name]
                val = self._convert_type(val, ty)
                self._store_binding(name, alloca, val)
            elif name in self.globals:
                gvar, ty = self.globals[name]
                val = self._convert_type(val, ty)
                self.builder.store(val, gvar)
            else:
                raise self._err(f"Unknown variable: {name}")

        else:
            # For field access, index, dereference: addressed above.
            target_ty = ptr.type.pointee
            val = self._convert_type(val, target_ty)
            live = getattr(expr, 'live_flag', None)
            if live is None:
                self._drop_old_at(expr.target, ptr)
                self.builder.store(val, ptr)
            else:
                self._store_owned_local(live, ptr, target_slot, val, expr)

        return val

    def _drop_old_at(self, target: rast.Expr, ptr: ir.Value) -> None:
        """An assignment expression's store (a match arm's `a[i] = v`,
        `h.t = v`, `*r = v`), once the place and v are evaluated: drop the old
        value as the statement form does (§13.6, LARB R39/R58, AGAST #3583)."""
        if isinstance(target, rast.Index):
            self._drop_old_element(target, ptr)
        elif isinstance(target, rast.Field):
            field_type = self._infer_ritz_type(target)
            if field_type is not None:
                self._drop_old_field(target, ptr, field_type)
        elif (isinstance(target, rast.UnaryOp) and target.op == '*'
              and self._store_reach(target) == 'ref'):
            slot_type = self._place_type(target)
            if slot_type is not None:
                self._drop_old_through_ref(ptr, slot_type)

    def _lent_arg(self, expr: rast.Expr) -> Optional[ir.Value]:
        """The incoming `*T` if `expr` names a `h:& T` param, or None once a
        later binding has shadowed it."""
        if not isinstance(expr, rast.Ident):
            return None
        arg = self._mut_borrow_args.get(expr.name)
        if arg is None or expr.name not in self.locals:
            return None
        return arg if self.locals[expr.name][0] is arg else None

    def _borrow_referent_slot(self, expr: rast.Expr) -> Optional[ir.Value]:
        """AGAST #2045: the incoming `*T` if `expr` names a `h:& T` borrow.

        Only for a non-pointer `T`: there `h` already reads as the referent,
        so `*h` is `h` and `@*h` is the borrow's pointer. For `h:& *U`, `h`
        reads as a `*U` and `*h` / `@*h` take the ordinary pointer path.
        None once a later binding has shadowed the param.
        """
        arg = self._lent_arg(expr)
        if arg is None or isinstance(arg.type.pointee, ir.PointerType):
            return None
        return arg

    def _assign_slot(self, stmt: rast.AssignStmt) -> Optional[rast.Type]:
        """What `stmt` stores into, when it stores a literal that needs to
        know. Anything else has its type already."""
        if not any(isinstance(tail, (rast.ArrayLit, rast.ArrayFill, rast.TupleLit))
                   for tail in value_tails(stmt.value)):
            return None
        slot = self._infer_ritz_type(stmt.target)
        # `*p` infers as `p` when `p` is a reference, not a pointer.
        if (isinstance(slot, rast.RefType) and isinstance(stmt.target, rast.UnaryOp)
                and stmt.target.op == '*'):
            return slot.inner
        return slot

    def _expected_slot(self) -> Optional[rast.Type]:
        """The slot the value being emitted lands in, through any alias."""
        return resolve_alias_in(self.expected_ritz_type, self.type_aliases)

    def _expected_array(self) -> Optional[rast.ArrayType]:
        """The array slot the literal being emitted lands in, if it has one."""
        slot = self._expected_slot()
        return slot if isinstance(slot, rast.ArrayType) else None

    def _emit_into_array_slot(self, value: rast.Expr, slot: Optional[rast.Type],
                              emit=None) -> ir.Value:
        """Emit `value`; an array literal among its tails takes its element
        type from `slot`, and nothing else converts (LARB R5). A literal that
        is the whole value keeps its own length, so the wrong length is still
        refused. `emit` is how to emit it, if not `_emit_expr`."""
        emit = emit or self._emit_expr
        slot = resolve_alias_in(slot, self.type_aliases) if slot is not None else None
        if not isinstance(slot, (rast.ArrayType, rast.TupleType)) or not any(
                isinstance(tail, (rast.ArrayLit, rast.ArrayFill, rast.TupleLit))
                for tail in value_tails(value)):
            return emit(value)
        saved = self.expected_ritz_type
        if isinstance(value, rast.ArrayLit) and isinstance(slot, rast.ArrayType):
            slot = replace(slot, size=len(value.elements))
        self.expected_ritz_type = slot
        try:
            return emit(value)
        finally:
            self.expected_ritz_type = saved

    def _literal_into_slot(self, slot: Optional[rast.Type],
                           value: Optional[rast.Expr], fit: bool = True) -> None:
        """A literal has no fixed type until a slot gives it one (LARB R3).

        A bare `"..."` is always a `StrView` (AGAST #4694): it never takes
        `*u8` from a `*u8` slot, wherever that slot is, so a string literal
        reaching one is refused here, at the literal, with the same words
        ritz1 uses. `c"..."` is the only literal `*u8` fills a `*u8` slot
        with. With `fit`, a literal that can't be the slot's type is an error
        too; a cast passes False, since `300 as u8` says it means to
        truncate.
        """
        if slot is None or value is None:
            return
        resolve = lambda ty: resolve_alias_in(ty, self.type_aliases)
        for tail, tail_slot in slot_tails(slot, value, resolve):
            wants_ptr = self._is_u8_ptr(tail_slot)
            if isinstance(tail, rast.StringLit):
                if wants_ptr:
                    self._refuse_strview_literal_as_ptr(tail)
                # a `Span<u8>` in a `Span<u8>` slot, so the
                # answer does not hang on whether StrView is registered.
                tail.as_span = self._is_u8_span(tail_slot)
            elif isinstance(tail, rast.CStringLit) and fit:
                # a `c"..."` is a bare `*u8` with no length, so a
                # `{ ptr, len }` slot read garbage (`.len` was 120).
                self._refuse_cstring_in_view(tail, tail_slot)
            elif fit:
                self._refuse_carrier_in_other_slot(tail, tail_slot)
            if wants_ptr:
                self._ptr_tails.add(id(tail))
            elif fit:
                self._check_literal_fits(tail, tail_slot)
            if fit:
                # A cast (fit=False) isn't a slot: `(m + 1) as i64` is R21's u32.
                self._register_slot_arith(tail, tail_slot)

    # the operators that run in a wider slot's type. `& | ^` can't
    # wrap, but are followed so a sum below them doesn't either; `>>` and `~`
    # read their operand's high bits at its own type, so they stop the walk.
    _SLOT_ARITH_OPS = ('+', '-', '*', '/', '%', '<<', '&', '|', '^')

    def _register_slot_arith(self, value: rast.Expr, slot: Optional[rast.Type]) -> None:
        """Record the integer slot each arithmetic node of `value` lands in.

        AGAST #3225 (Aaron: "silent widening is ok, just not silent wrapping").
        An integer operation used directly in a WIDER integer slot (a typed
        let/var, `=`, `op=`, return, argument, field, element) is computed in
        the slot's type: `let big: i64 = x * 1000` with `x: u32` is an i64
        multiply, each operand widened by its own signedness. Directly means
        through `_SLOT_ARITH_OPS` and unary `-` only; a call, index, cast,
        `>>` or `~` consumes its operand at the operand's own type (R21).

        Every node reached is (re)written, `None` for a non-integer slot, so a
        node emitted again under another slot (a generic's instance) never
        keeps a stale width. _widen_into_slot reads the map.
        """
        slot = resolve_alias_in(slot, self.type_aliases) if slot is not None else None
        shape = None
        if isinstance(slot, rast.NamedType) and not slot.args:
            bits = self._INT_TYPE_WIDTHS.get(slot.name)
            if bits is not None:
                shape = (bits, self._is_unsigned_type(slot))
        stack = [value]
        while stack:
            node = stack.pop()
            if isinstance(node, rast.Grouped):
                stack.append(node.expr)
            elif isinstance(node, rast.BinOp) and node.wrapping:
                # `+%` asked to wrap at its operand type (LARB R63): the
                # slot doesn't widen it, or anything below it, as for a cast.
                self._slot_arith[id(node)] = None
            elif isinstance(node, rast.BinOp) and node.op in self._SLOT_ARITH_OPS:
                self._slot_arith[id(node)] = shape
                stack.append(node.left)
                if node.op != '<<':        # a shift's count has no say (§7.4)
                    stack.append(node.right)
            elif isinstance(node, rast.UnaryOp) and node.op == '-':
                self._slot_arith[id(node)] = shape
                stack.append(node.operand)

    def _wider_slot(self, expr: rast.Expr) -> Optional[Tuple[int, bool]]:
        """`(bits, unsigned)` of the slot `expr` runs in, when it's wider than
        `expr`'s own integer type (AGAST #3225); else None."""
        shape = self._slot_arith.get(id(expr))
        if shape is None or shape[0] <= self._int_shape(expr, True)[0]:
            return None
        return shape

    def _widen_to(self, operand: rast.Expr, val: ir.Value, bits: int) -> ir.Value:
        """`val` widened to `bits` by its own signedness. A literal took its
        sibling's type (R21) and fits it, so it is just its value."""
        if not isinstance(val.type, ir.IntType) or not 1 < val.type.width < bits:
            return val
        lit = self._literal_operand_value(operand)
        if lit is not None:
            return ir.Constant(ir.IntType(bits), lit)
        if self._int_shape(operand, True)[1]:
            return self.builder.zext(val, ir.IntType(bits))
        return self.builder.sext(val, ir.IntType(bits))

    @staticmethod
    def _is_u8_ptr(ty: Optional[rast.Type]) -> bool:
        return (isinstance(ty, rast.PtrType) and isinstance(ty.inner, rast.NamedType)
                and ty.inner.name == 'u8')

    @staticmethod
    def _is_u8_span(ty: Optional[rast.Type]) -> bool:
        """`Span<u8>`, or the `Span$u8` the monomorphizer renamed it to."""
        if not isinstance(ty, rast.NamedType):
            return False
        if ty.name == 'Span$u8' and not ty.args:
            return True
        return (ty.name == 'Span' and len(ty.args) == 1
                and isinstance(ty.args[0], rast.NamedType)
                and ty.args[0].name == 'u8' and not ty.args[0].args)

    def _u8_span_struct(self, span) -> ir.Type:
        """The `Span$u8` struct: ritzlib.span's instance, else the built-in."""
        name = self._ensure_builtin_generic_struct_specialization(
            rast.NamedType(span, 'Span', [rast.NamedType(span, 'u8', [])]))
        return self.struct_types[name]

    def _refuse_strview_literal_as_ptr(self, tail: rast.StringLit) -> None:
        """A bare `"..."` is a `StrView`, never a `*u8` (AGAST #4694, S-TEXT-1):
        a `*u8` slot takes `c"..."` (C interop only) or a `StrView` API.
        ritz1's lit_into_ptr refuses with the same words."""
        raise EmitError(
            'a string literal is a `StrView`; a `*u8` slot takes `c"..."` '
            '(C interop only) — or use a `StrView` API (S-TEXT-1)',
            self._value_span(tail))

    def _refuse_cstring_in_view(self, tail: rast.CStringLit,
                                slot: Optional[rast.Type]) -> None:
        """A `c"..."` doesn't fit a `Span<u8>` or a StrView slot (R62, #3440)."""
        if self._is_u8_span(slot):
            name = "Span<u8>"
        elif isinstance(slot, rast.NamedType) and slot.name == "StrView" and not slot.args:
            name = "StrView"
        else:
            return
        raise EmitError(f'a `c"..."` literal is a `*u8`, not a `{name}`: '
                        f'write a plain `"..."` literal', self._value_span(tail))

    def _refuse_carrier_in_other_slot(self, tail: rast.Expr,
                                      slot: Optional[rast.Type]) -> None:
        """`Some(v)`, `None`, `Ok(v)` and `Err(v)` build the Option or Result
        their slot names.  A number, a struct or a pointer names none,
        and resolving the constructor anyway would name whichever instance the
        program happens to have."""
        if getattr(tail, 'bare_carrier', False):
            return
        name = bare_variant_name(tail)
        if name not in CARRIER_NAMES or self.variant_declarers.get(name):
            return
        while isinstance(slot, rast.RefType):
            slot = resolve_alias_in(slot.inner, self.type_aliases)
        if isinstance(slot, rast.PtrType):
            raise EmitError(enum_rules.NO_ENUM_CONTEXT, self._value_span(tail))
        if not isinstance(slot, rast.NamedType):
            return
        struct = self._get_specialized_type_name(slot) if slot.args else slot.name
        if slot.name in PRIMITIVES or struct in self.struct_types:
            raise EmitError(enum_rules.NO_ENUM_CONTEXT, self._value_span(tail))

    def _check_literal_fits(self, tail: rast.Expr, slot: rast.Type) -> None:
        """A literal that can't be `slot` is an error wherever it is (#2341)."""
        if not isinstance(slot, rast.NamedType) or slot.args:
            return
        width = self._INT_TYPE_WIDTHS.get(slot.name)
        if width is None:
            return
        if isinstance(tail, rast.StringLit):
            raise EmitError(f"a string literal does not fit in `{slot.name}`",
                            self._value_span(tail))
        value = self._untyped_int_literal(tail)
        if value is not None and not self._int_literal_fits(
                value, width, self._is_unsigned_type(slot)):
            raise EmitError(f"`{value}` does not fit in `{slot.name}`",
                            self._value_span(tail))

    def _emit_addr_of_temp(self, expr: rast.UnaryOp) -> ir.Value:
        """`@` / `@&` of a call's value, or of a field or element in it.
        Passed straight to a call, it lends that call a temporary (AGAST
        #3050); anywhere else it would outlive it (#2518). A call returning
        `*R` gives the place it points at, which `@` may take anywhere."""
        outer = self._lending_temp
        self._lending_temp = getattr(expr, 'lent_arg', False)
        try:
            if isinstance(expr.operand, TEMP_ROOTS):
                val = self._emit_expr(expr.operand)
                if isinstance(val.type, ir.PointerType):
                    return val      # as before: `@` of a pointer call is it
                if not self._lending_temp:
                    raise TempPlace(expr.operand)
                return self._lend_temp_slot(expr.operand, val)
            mutable = expr.op in ('&mut', '@&')
            outer_use, outer_deref = self._index_use, self._deref_use_now
            self._index_use = "@&m[k]" if mutable else "read"
            self._deref_use_now = "addr_mut" if mutable else None
            try:
                return self._emit_lvalue_addr(expr.operand)
            finally:
                self._index_use, self._deref_use_now = outer_use, outer_deref
        except TempPlace:
            raise EmitError(ref_rules.ADDR_OF_TEMP, expr.span) from None
        finally:
            self._lending_temp = outer

    def _emit_unary(self, expr: rast.UnaryOp) -> ir.Value:
        """Emit a unary operation: -x, !x, *x, @x, @&x."""
        # Handle address-of operators: @, @&
        # RERITZ syntax: @ = immutable ref, @& = mutable ref
        # Legacy & and &mut are still accepted here for backward compat with existing AST
        # All map to the same LLVM IR: taking a pointer to the operand
        if expr.op in ('&', '@', '&mut', '@&'):
            if temp_root(expr.operand) is not None:
                return self._emit_addr_of_temp(expr)
            if expr.op in ('&mut', '@&'):
                self._check_let_mut_borrow(expr.operand, expr.span)
            if isinstance(expr.operand, (rast.Index, rast.Field)):
                # `@m[k]` reads a struct through `index`, `@&m[k]` through
                # `index_mut` (§7.8); a `.f` on it is the same use.
                outer = self._index_use
                outer_deref = self._deref_use_now
                self._index_use = "read" if expr.op in ('&', '@') else "@&m[k]"
                self._deref_use_now = None if expr.op in ('&', '@') else "addr_mut"
                try:
                    return self._emit_arm_place_addr(expr.operand)
                finally:
                    self._index_use = outer
                    self._deref_use_now = outer_deref
            if isinstance(expr.operand, rast.Ident):
                name = expr.operand.name
                if name in self.locals:
                    alloca, _ = self.locals[name]
                    return alloca  # Return the alloca pointer
                elif name in self.globals:
                    gvar, _ = self.globals[name]
                    return gvar  # Return the global variable pointer
                elif (at := self._arm_place(name, expr.operand)) is not None:
                    return at
                elif name in self.params:
                    # For params/let bindings that are SSA values, create a temp alloca
                    # This allows taking address of immutable bindings (for @ operator in RERITZ)
                    val, ty = self.params[name]
                    temp_alloca = self.builder._entry_alloca(ty, f"{name}.addr")  #
                    self.builder.store(val, temp_alloca)
                    return temp_alloca
                elif self._is_const_array_name(name):
                    # LARB R48: `@A` is `@[N]T` into the read-only table.
                    return self._emit_lvalue_addr(expr.operand)
                elif name in self.constants:
                    # LARB R48: a const scalar is inlined; it has no storage.
                    raise EmitError(ref_rules.CONST_SCALAR_ADDR.format(name), expr.span)
                else:
                    raise self._err(f"Unknown variable: {name}")
            elif isinstance(expr.operand, rast.Index):
                # For &arr[i] or &arr[i][j], use _emit_lvalue_addr which handles all cases
                # including nested array indexing
                return self._emit_lvalue_addr(expr.operand)
            elif isinstance(expr.operand, rast.Field):
                # For &struct.field, use _emit_lvalue_addr to get the field's address
                return self._emit_lvalue_addr(expr.operand)
            elif isinstance(expr.operand, rast.UnaryOp) and expr.operand.op == '*':
                # `@*e` / `@&*e` is the pointer `e` itself, not
                # the value loaded through it. For a `h:& T` borrow, `*h` is
                # the referent and its address is the incoming pointer.
                inner = expr.operand.operand
                slot = self._borrow_referent_slot(inner)
                if slot is not None:
                    return slot
                ptr = self._emit_expr(inner)
                if not isinstance(ptr.type, ir.PointerType):
                    raise EmitError(array_rules.NOT_A_POINTER, expr.operand.span)  #
                return ptr
            else:
                # Any other operand is a value: a pointer is its own address,
                # a literal passed straight to a call is lent from a slot
                # (`f(@[x])`, `f(@S { .. })`), and anything else
                # (`@(a + 1)`) has none.
                if isinstance(expr.operand, LITERAL_TEMPS):
                    if not getattr(expr, 'lent_arg', False):
                        raise EmitError(ref_rules.ADDR_OF_LIT_TEMP, expr.span)
                    return self._lend_temp_slot(expr.operand, self._emit_lent_literal(expr.operand))
                operand = self._emit_expr(expr.operand)
                if isinstance(operand.type, ir.PointerType):
                    return operand
                raise EmitError(ref_rules.ADDR_OF_VALUE, expr.span)

        operand = self._emit_expr(expr.operand)
        if expr.op in ('-', '~'):
            self._reject_struct_value(expr.op, operand, expr.operand, unary=True)

        if expr.op == '-':
            if operand.type == self.i1:
                raise EmitError(bool_rules.operand_is_bool('-', 'a number'),
                                self._value_span(expr.operand))
            # Negation
            if isinstance(operand.type, ir.IntType):
                # `let w: i64 = -k` (k: i32) negates in the slot.
                wider_slot = self._wider_slot(expr)
                if wider_slot is not None:
                    operand = self._widen_to(expr.operand, operand, wider_slot[0])
                return self.builder.neg(operand)
            else:
                return self.builder.fneg(operand)

        elif expr.op in ('!', 'not'):
            self._require_bool(operand, expr.operand, f"operand of `{bool_rules.SPELLING.get(expr.op, expr.op)}`")
            return self.builder.not_(operand)

        elif expr.op == '*':
            # Dereference
            if self._borrow_referent_slot(expr.operand) is not None:
                # `h:& T` already reads as the referent `T`;
                # the borrow is the pointer, so `*h` is `h`.
                return operand
            if isinstance(operand.type, ir.PointerType):
                return self.builder.load(operand)
            else:
                raise EmitError(array_rules.NOT_A_POINTER, expr.span)  #

        elif expr.op == '~':
            # Bitwise NOT: ~x = xor x, -1
            if operand.type == self.i1:
                raise EmitError(bool_rules.operand_is_bool('~', bool_rules.INTEGER),
                                self._value_span(expr.operand))
            all_ones = ir.Constant(operand.type, -1)
            return self.builder.xor(operand, all_ones)

        else:
            raise InternalError(f"Unknown unary operator: {expr.op}")

    def _emit_struct_lit(self, expr: rast.StructLit) -> ir.Value:
        """Emit a struct literal: MyStruct { field1: value1, field2: value2 }."""
        struct_type, field_defs = self._struct_lit_layout(expr)

        # a large literal is built field-by-field in memory and
        # yields `load %T, slot`, which its consumer turns into an sret
        # store, a pointer-to-pointer copy or a byval pointer.  An
        # insertvalue chain of a 22 KB %T timed clang -O2 out.
        if self._sret_struct_type(struct_type) is not None:
            slot = self.builder.built_slot(struct_type, "lit.tmp")
            self._emit_struct_lit_into(expr, slot)
            return self.builder.built_value(slot)

        # Build an array of field values in the correct order
        field_values = [None] * len(field_defs)

        # Fill in the field values as provided in the struct literal
        for idx, field_expr in self._struct_lit_field_indices(expr, field_defs):
            field_name, expected_type = field_defs[idx]
            field_values[idx] = self._emit_struct_lit_field(
                field_expr, expected_type, field_name, expr.name)

        # Zero-initialize any fields not provided in the struct literal
        for i, val in enumerate(field_values):
            if val is None:
                _, field_type = field_defs[i]
                llvm_type = self._ritz_type_to_llvm(field_type)
                field_values[i] = self._zero_constant(llvm_type)

        # Build struct using insert_value
        # Start with undef then insert each field
        result = ir.Constant(struct_type, ir.Undefined)
        for i, val in enumerate(field_values):
            result = self.builder.insert_value(result, val, i)

        return result

    def _emit_struct_lit_field(self, field_expr: rast.Expr, expected_type: rast.Type,
                               field_name: str, struct_name: str) -> ir.Value:
        """One struct literal initialiser, converted to its field's type."""
        self._literal_into_slot(expected_type, field_expr)
        # `S { opt: None }` must build the variant for *this field's* enum:
        # variant names are global, so `None`/`Some` would otherwise pick
        # whichever Option specialization was registered last.
        field_enum = None
        ctor = self._variant_ctor_name(field_expr)
        if ctor is not None and isinstance(expected_type, rast.NamedType):
            field_enum = self._resolve_enum_type_name(expected_type)
            if field_enum is None and expected_type.args:
                field_enum = self._ensure_builtin_generic_specialization(expected_type)
        if ctor is not None:
            self._check_variant_unambiguous(*ctor, field_enum)
        if field_enum is not None:
            field_val = self._emit_enum_variant_with_type(field_expr, field_enum)
        elif self._has_range_index_tail(field_expr):
            # a `Span<T>` field is a view slot, as for a let.
            field_val = self._emit_for_slot(field_expr, expected_type)
        elif self._is_generic_static_call(field_expr):
            # `S<T> { c: Cell.mk() }` in a generic body, which monomorph_infer
            # leaves alone: the call is on the field's instance (§11.3).
            field_val = self._emit_for_slot(field_expr, expected_type)
        else:
            # The field's enum, or none, replaces the expected enum for its
            # value, as a parameter's does for an argument: an `if`/`match`
            # hands it to its branches, and the enclosing expression's (the
            # `Option<S>` of `Some(S { .. })`) must not reach a `Some` inside
            # the field. Its literals take the field's width, as an
            # argument's take its parameter's.
            with self._int_slot_context(expected_type, field_expr):
                field_val = self._emit_value_arg(
                    field_expr, expected_type,
                    lambda e: self._emit_into_array_slot(e, expected_type))
        field_ty = self._ritz_type_to_llvm(expected_type)
        # Section 7.5: the field's type is a declared slot, like a
        # typed let's. Checked before `_convert_type`, which truncates.
        self._check_slot_narrowing(
            field_expr, field_val, field_ty, expected_type,
            f"field `{field_name}` of `{struct_name}` is `{{t}}`", "field")
        field_val = self._convert_type(field_val, field_ty, field_expr)
        if field_val.type != field_ty:
            # _convert_type passes what it can't convert through unchanged:
            # an aggregate into an aggregate field, or into a
            # scalar one (`S { v: T { .. } }` with `v: u8`).
            # insertvalue would refuse either with an llvmlite TypeError.
            got = (self._named_aggregates().get(field_val.type)
                   or self._type_spelling(str(field_val.type), self._infer_ritz_type(field_expr)))
            raise EmitError(f"field `{field_name}` of `{struct_name}` is "
                            f"`{type_to_string(expected_type)}`, not `{got}`",
                            field_expr.span)
        return field_val

    def _sret_dest(self, fn: ir.Function, ret_type: ir.Type) -> Optional[ir.Value]:
        """`fn`'s sret pointer when it returns `ret_type` through one."""
        if self._sret_type_of(fn) is ret_type:
            return fn.args[0]
        return None

    def _emit_large_lit_into(self, expr: rast.Expr, dest: Optional[ir.Value]) -> bool:
        """AGAST #1741: build `expr` in place at `dest` if it is a literal of
        exactly `dest`'s large struct type; False (emitting nothing) otherwise.

        The caller vouches that `dest` is fresh storage no initialiser can
        observe (a new var's alloca, or this function's own sret slot), the
        same contract as _retarget_slot.
        """
        if dest is None or not isinstance(expr, rast.StructLit):
            return False
        ty = self.struct_types.get(expr.name)
        if (ty is None or dest.type != ir.PointerType(ty)
                or self._sret_struct_type(ty) is None):
            return False
        self._emit_struct_lit_into(expr, dest)
        self._release_operands(expr)
        if getattr(expr, 'hold_type', None) is not None:
            self._own_slot(expr, dest, expr.hold_type)
        return True

    def _emit_struct_lit_into(self, expr: rast.StructLit, dest: ir.Value) -> None:
        """AGAST #1741: build a struct literal in place at `dest` (a %T*).

        As ritz1's emit_struct_lit_to_alloca: one GEP + store per field, in
        source order.  An array-fill field is filled in place and a nested
        large literal is built into its field, so neither forms a
        first-class aggregate either; an omitted field is zeroed (memset
        when large).  `dest` must be storage no initialiser can observe.
        """
        struct_type, field_defs = self._struct_lit_layout(expr)
        zero = ir.Constant(self.i32, 0)
        given = set()
        for idx, field_expr in self._struct_lit_field_indices(expr, field_defs):
            given.add(idx)
            field_name, expected_type = field_defs[idx]
            field_ty = struct_type.elements[idx]
            field_ptr = self.builder.gep(dest, [zero, ir.Constant(self.i32, idx)],
                                         inbounds=True)
            if (isinstance(field_expr, rast.ArrayFill)
                    and isinstance(field_ty, ir.ArrayType)
                    and field_expr.count == field_ty.count):
                self._literal_into_slot(expected_type, field_expr)
                self._emit_array_fill_to_alloca(field_expr, field_ptr, field_ty, expected_type)
            elif self._emit_large_lit_into(field_expr, field_ptr):
                pass
            else:
                val = self._emit_struct_lit_field(field_expr, expected_type,
                                                  field_name, expr.name)
                self.builder.store_fresh(val, field_ptr)
        for idx, field_ty in enumerate(struct_type.elements):
            if idx in given:
                continue
            field_ptr = self.builder.gep(dest, [zero, ir.Constant(self.i32, idx)],
                                         inbounds=True)
            if self._type_size_bytes(field_ty) >= SRET_MIN_BYTES:
                # Exact alloc size (padding included): `gep (T* null, 1)`.
                size = ir.Constant(field_ty.as_pointer(), None).gep(
                    [ir.Constant(self.i32, 1)]).ptrtoint(self.i64)
                self._emit_memset(self.builder.bitcast(field_ptr, self.i8.as_pointer()),
                                  ir.Constant(self.i8, 0), size)
            else:
                self.builder.store(self._zero_constant(field_ty), field_ptr)

    def _get_local_alloca(self, expr: rast.Expr) -> Optional[ir.AllocaInstr]:
        """Get the alloca for a local variable expression, if applicable.

        Returns the alloca pointer if expr is an identifier that's a local variable,
        otherwise returns None.
        """
        if isinstance(expr, rast.Ident):
            name = expr.name
            if name in self.locals:
                alloca, _ = self.locals[name]
                return alloca
        return None

    @staticmethod
    def _call_rooted_field(expr: rast.Expr) -> bool:
        """Whether `expr` is a field chain on a call, `sp(@s).inner`."""
        if not isinstance(expr, rast.Field):
            return False
        while isinstance(expr, rast.Field):
            expr = expr.expr
        return isinstance(expr, (rast.Call, rast.MethodCall))

    def _names_struct_value(self, expr: rast.Expr) -> bool:
        """Whether `expr` is an element or field whose type is a struct, not
        a pointer to one: `ps[i].inn`, `a[i]`.  Its address is the place."""
        if not isinstance(expr, (rast.Index, rast.Field)):
            return False
        ty = self._infer_ritz_type(expr)
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        return (isinstance(ty, rast.NamedType)
                and isinstance(self._ritz_type_to_llvm(ty), ir.BaseStructType))

    def _struct_place_addr(self, expr: rast.Expr) -> Optional[ir.Value]:
        """The address of `expr` if it names struct storage, else None.

        Covers a struct-typed local (its alloca), a local holding a `*T`
        (a pointer param is spilled to one), a struct-typed global not
        shadowed by a local or param, a `@T` / `@&T` reference param (its
        pointer), `*p` of a local or param declared a raw pointer to a struct
        (a poll names its future's fields `(*self).name`, and a future may
        hold a large local), an array's struct-typed element (`ps[i]`,
        AGAST #5032), and a field chain on any of those whose every step is a
        declared struct field. Anything else (a by-value param, Box implicit
        deref, a call's temporary, a range slice) is None: the caller takes
        its general path.
        """
        if isinstance(expr, rast.Grouped):
            return self._struct_place_addr(expr.expr)
        if isinstance(expr, rast.UnaryOp) and expr.op == '*':
            pointer = expr.operand
            while isinstance(pointer, rast.Grouped):
                pointer = pointer.expr
            if (isinstance(pointer, rast.Ident)
                    and isinstance(self._infer_ritz_type(pointer), rast.PtrType)):
                return self._struct_place_addr(pointer)
            return None
        if isinstance(expr, rast.Ident):
            name = expr.name
            if name in self.locals:
                addr = self.locals[name][0]
            elif name in self.params:
                # A `@T` / `@&T` reference param is the struct's address: a
                # `*T` pointer. Reading `p.field` through it is a GEP + field
                # load, never a whole-struct load. A by-value
                # struct param is an SSA value with no address to GEP through.
                val, ty = self.params[name]
                if isinstance(ty, ir.PointerType) and isinstance(
                        ty.pointee, ir.BaseStructType):
                    return val
                return None
            elif name in self.globals:
                addr = self.globals[name][0]
            else:
                return None
            if isinstance(addr.type, ir.PointerType):
                pointee = addr.type.pointee
                if isinstance(pointee, ir.BaseStructType):
                    return addr
                # A `*T` local holds T's address, so read it and let the
                # caller GEP through. The general path would instead load the
                # whole struct and extract a field: for a tall nested struct
                # (squeeze's DeflateStream) that load crashes LLVM -O0.
                if (isinstance(pointee, ir.PointerType)
                        and isinstance(pointee.pointee, ir.BaseStructType)):
                    return self.builder.load(addr)
            return None
        if isinstance(expr, rast.Field) and not expr.field.isdigit():
            ptr = self._struct_place_field_ptr(expr)
            if ptr is not None and isinstance(ptr.type.pointee, ir.BaseStructType):
                return ptr
        if isinstance(expr, rast.Index):
            # `ps[i].f` on an array of structs: the element is stored in the
            # array, so address it and read the field through a GEP — as the
            # store path already does — never a whole-element
            # load + extractvalue. A struct with an `index`
            # trait is that trait's place, left to the general path. A range
            # index `s[a..b]` is a fresh slice value, not a place.
            if isinstance(expr.index, rast.Range):
                return None
            if temp_root(expr) is not None:
                return None
            if self._struct_index_base(expr) is not None:
                return None
            if not self._names_struct_value(expr):
                return None
            return self._emit_lvalue_addr(expr, rvalue_root=True)
        return None

    def _struct_place_field_ptr(self, expr: rast.Field) -> Optional[ir.Value]:
        """GEP to `expr.field` when `expr.expr` is struct storage, else None.

        AGAST #1914: reading a field through a loaded struct value
        (`load %Big` + `extractvalue`) makes LLVM -O0 expand the whole struct
        into scalar DAG nodes -- tens of seconds for a ~74 KB global.
        """
        if expr.field.isdigit():
            return None
        base = self._struct_place_addr(expr.expr)
        if base is None:
            return None
        struct_name = self._get_struct_name_from_type(base.type.pointee)
        if not struct_name or not self._struct_has_field(struct_name, expr.field):
            return None
        return self._struct_field_ptr(base, struct_name, expr.field)

    def _names_a_value(self, name: str) -> bool:
        """Is `name` a value or a type in scope, not a module's qualifier?"""
        return (
            name in self.locals
            or name in self.params
            or name in self.globals
            or name in self.ritz_types
            or name in self.constants
            or name in self.const_arrays
            or name in self.const_strviews
            or name in self.functions
            or name in self.struct_types
            or name in self.enum_types
        )

    def _is_module_item(self, qualifier: str, name: str) -> bool:
        """Is `qualifier.name` module access: a qualifier naming no value or
        type in scope (nor a built-in type, nor one with an impl), before a
        name the program's items define?"""
        if (self._names_a_value(qualifier) or qualifier in BUILTIN_TYPES
                or qualifier in self.type_aliases
                or any(ty == qualifier for (_, ty) in self.impls)):
            return False
        return (name in self.constants or name in self.const_arrays
                or name in self.const_strviews
                or name in self.globals or name in self.functions)

    def _refuse_module_item(self, qualifier: str, name: str, span) -> None:
        if self._is_module_item(qualifier, name):
            raise EmitError(module_item_access_removed(qualifier, name), span)

    def _array_len_of(self, expr: rast.Field) -> Optional[int]:
        """N, when `expr` is `xs.len` of an `[N]T` (or a pointer to one); else None."""
        if expr.field != 'len':
            return None
        ty = self._infer_ritz_type(expr.expr)
        while isinstance(ty, (rast.PtrType, rast.RefType)):
            ty = ty.inner
        if ty is not None:
            ty = resolve_alias_in(ty, self.type_aliases)
        if isinstance(ty, rast.ArrayType) and isinstance(ty.size, int):
            return ty.size
        return None

    @staticmethod
    def _is_place_path(expr: rast.Expr) -> bool:
        """True for `x`, `x.f`, `x.f.g`: reading it has no effect to keep."""
        while isinstance(expr, rast.Field):
            expr = expr.expr
        return isinstance(expr, rast.Ident)

    def _emit_field_access(self, expr: rast.Field) -> ir.Value:
        """Emit field access: struct_val.field or struct_ptr->field.

        Supports:
        - Tuple field access: tuple.0, tuple.1, etc. (numeric indices)
        - Implicit deref for Box<T> types:
          If b: Box<Point>, then b.x is equivalent to (*b.ptr).x

        For local variables, uses GEP directly on the alloca to avoid loading
        the entire struct into a register (which can crash LLVM for large structs).
        """
        if getattr(expr, 'moves_field', False):
            self._note_field_move(expr)
        # `m.K` / `m.f`: no `module.item` access (§15.3).  Was a
        # flat lookup of K, so it compiled while `m.f()` did not.
        if isinstance(expr.expr, rast.Ident):
            self._refuse_module_item(expr.expr.name, expr.field, expr.span)

        # Qualified enum variant access: EnumName.Variant (or EnumName::Variant
        # if the parser lowers `::` to a Field node). Resolve to the variant
        # constructor for the named enum type.
        if isinstance(expr.expr, rast.Ident):
            enum_name = expr.expr.name
            if enum_name in self.enum_types:
                variant = self._get_enum_variant(enum_name, expr.field)
                if variant.fields:
                    raise self._err(
                        f"Variant '{enum_name}.{expr.field}' requires constructor args"
                    )
                return self._emit_enum_variant_constructor_for_type(expr.field, [], enum_name)

        array_len = self._array_len_of(expr)
        if array_len is not None:
            if not self._is_place_path(expr.expr):
                self._emit_expr(expr.expr)      # a call still runs for its effects
            return ir.Constant(self.i64, array_len)

        # A field S doesn't have, read through S's `Deref` (§7.7). First,
        # so `h.0` of a struct is S's lack of a field `0`, and not read by
        # position below.
        derefed = self._deref_field(expr, "read")
        if derefed is not None:
            return self._emit_expr(derefed)

        # Check for tuple field access (numeric field names)
        if expr.field.isdigit():
            index = int(expr.field)
            struct_val = self._emit_expr(expr.expr)

            # Handle tuple values (LiteralStructType)
            if isinstance(struct_val.type, ir.LiteralStructType):
                return self.builder.extract_value(struct_val, index)
            # Handle pointer to tuple
            elif isinstance(struct_val.type, ir.PointerType):
                pointee = struct_val.type.pointee
                if isinstance(pointee, ir.LiteralStructType):
                    # GEP to the field, then load
                    field_ptr = self.builder.gep(struct_val,
                        [ir.Constant(self.i32, 0), ir.Constant(self.i32, index)])
                    return self.builder.load(field_ptr)
            # Fallback: try extractvalue on any struct-like type
            if isinstance(struct_val.type, ir.BaseStructType):
                return self.builder.extract_value(struct_val, index)
            raise self._err(f"Cannot access tuple field {index} on type: {struct_val.type}")

        # Optimization: if the inner expression is a local variable, use GEP directly
        # instead of loading the entire struct then extracting a field.
        local_alloca = self._get_local_alloca(expr.expr)
        if local_alloca is not None:
            pointee_type = local_alloca.type.pointee
            if isinstance(pointee_type, ir.BaseStructType):
                struct_name = self._get_struct_name_from_type(pointee_type)
                if struct_name:
                    idx = self._get_struct_field_index(struct_name, expr.field)
                    field_ptr = self.builder.gep(local_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
                    return self.builder.load(field_ptr)

        # A field of a struct *place* (a global, or a chain like `l.a.b` /
        # `g.a.b`): GEP to it and load only the field.
        field_ptr = self._struct_place_field_ptr(expr)
        if field_ptr is not None:
            return self.builder.load(field_ptr)

        struct_val = self._emit_expr(expr.expr)

        # Determine if we're accessing through a pointer or value
        if isinstance(struct_val.type, ir.PointerType):
            # Through every level of pointer to the struct (§5.4).
            levels, end = self._pointer_levels(struct_val.type)
            if levels > 1 and isinstance(end, ir.BaseStructType):
                struct_val = self._through_pointers(struct_val)
            pointee_type = struct_val.type.pointee
            if isinstance(pointee_type, ir.BaseStructType):
                # This is a pointer to a struct type - we need to GEP to the field, then load
                struct_name = self._get_struct_name_from_type(pointee_type)
                if struct_name:
                    idx = self._get_struct_field_index(struct_name, expr.field)
                    # GEP to field
                    field_ptr = self.builder.gep(struct_val, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
                    # Load the field value
                    return self.builder.load(field_ptr)
                else:
                    raise self._err(f"Cannot determine struct type for pointer")
            elif isinstance(pointee_type, ir.PointerType):
                # Pointers that don't end at a struct (taken off above).
                raise self._err("Cannot access field on double pointer: "
                               f"{self._type_spelling(str(pointee_type))}")
            else:
                # LLVM type doesn't tell us the struct type - try Ritz type info
                ritz_type = self._infer_ritz_type(expr.expr)
                if ritz_type:
                    # Handle RefType: @T where T is a struct
                    inner_type = ritz_type
                    if isinstance(inner_type, rast.RefType):
                        inner_type = inner_type.inner
                    if isinstance(inner_type, rast.PtrType):
                        inner_type = inner_type.inner
                    if isinstance(inner_type, rast.NamedType):
                        struct_name = inner_type.name
                        if struct_name in self.struct_types:
                            # We know it's a pointer to this struct type - bitcast and access
                            llvm_struct_type = self.struct_types[struct_name]
                            typed_ptr = self.builder.bitcast(struct_val, ir.PointerType(llvm_struct_type))
                            idx = self._get_struct_field_index(struct_name, expr.field)
                            field_ptr = self.builder.gep(typed_ptr, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
                            return self.builder.load(field_ptr)
                raise self._err("Cannot access field on non-struct pointer: "
                               f"{self._type_spelling(str(pointee_type))}")
        elif isinstance(struct_val.type, ir.BaseStructType):
            # Value of struct type: extract the field
            struct_name = self._get_struct_name_from_type(struct_val.type)
            if struct_name is None and self._is_builtin_strview(expr.expr):
                # A "..." literal with no StrView registered is a bare
                # `{ i8*, i64 }`: name it from its Ritz type.
                self._ensure_strview_type()
                struct_name = 'StrView'
            if struct_name:
                idx = self._get_struct_field_index(struct_name, expr.field)
                return self.builder.extract_value(struct_val, idx)
            else:
                raise self._err(f"Cannot determine struct type for value")
        else:
            raise self._err("Cannot access field on non-struct type: "
                           f"{self._type_spelling(str(struct_val.type))}")

    # llvmlite raises TypeError from ir.CallInstr.__init__ when a call's
    # arguments do not match the callee's signature. Its message is the only
    # thing the user ever saw: no file, no line, no callee, and LLVM's spelling
    # of the types rather than the `*u8` / `StrView` they wrote.
    _LLVMLITE_CALL_MISMATCH = (
        "arg mismatch",          # "Type of #1 arg mismatch: %StrView != i8*"
        "Incorrect number of arguments",
    )

    def _emit_call(self, call: rast.Call) -> ir.Value:
        """Emit a function call, converting llvmlite's signature complaints
        into located diagnostics.

        AGAST #1366. `47_lisp` and `51_loadtest` sat misfiled on the
        known-failure allowlist for months because the error named neither the
        file nor the callee; locating them by reading the source picked the
        wrong call site twice, and what actually worked was patching this
        method to print `fname` — which a user cannot do to their own
        compiler.

        Only llvmlite's *signature* TypeErrors are converted (see
        _LLVMLITE_CALL_MISMATCH). Anything else re-raises untouched, so a
        genuine bug in the emitter still surfaces as a Python traceback
        instead of being disguised as a user error.
        """
        self._record_assert_site(call)
        try:
            return self._emit_call_inner(call)
        except TypeError as exc:
            msg = str(exc)
            if not any(k in msg for k in self._LLVMLITE_CALL_MISMATCH):
                raise
            # llvmlite counts arguments from 1; point at that argument's own
            # span when we can, so the caret lands on the wrong value rather
            # than on the call as a whole.
            m = re.search(r"#(\d+) arg mismatch", msg)
            arg_index = int(m.group(1)) - 1 if m else None
            raise EmitError(
                self._call_mismatch_message(call, msg),
                self._call_span(call, arg_index),
            ) from None

    @staticmethod
    def _call_span(call: rast.Call, arg_index: Optional[int] = None):
        """Span for a call diagnostic: the offending argument if we can
        identify it, else the call itself.

        llvmlite counts arguments from 1.
        """
        if arg_index is not None and 0 <= arg_index < len(call.args):
            arg_span = getattr(call.args[arg_index], "span", None)
            if arg_span is not None:
                return arg_span
        return getattr(call, "span", None)

    def _call_mismatch_message(self, call: rast.Call, llvm_msg: str) -> str:
        """Rewrite llvmlite's message with the callee's name in front of it."""
        fname = call.func.name if isinstance(call.func, rast.Ident) else "<expression>"
        return self._arg_mismatch_message(fname, fname, len(call.args), llvm_msg, call.args)

    def _arg_mismatch_message(self, fname: str, key: str, nargs: int,
                              llvm_msg: str, arg_exprs: Sequence[rast.Expr] = ()) -> str:
        """llvmlite's call complaint `llvm_msg` in Ritz's words, naming the
        callee `fname`.  `key` is its `self.functions` entry, whose def spells
        the parameter types; `nargs` the arguments the call passes, counted
        as llvmlite counts them (a method's receiver is argument 1).  An
        instance `g$arr4_i32` is named by its generic, `g`."""
        fname = fname.partition("$")[0]
        m = re.search(r"#(\d+) arg mismatch", llvm_msg)
        if m:
            n = int(m.group(1))
            as_int = self._enum_arg_message(key, nargs, fname, n, llvm_msg)
            if as_int is not None:
                return as_int
            another = self._another_struct_arg_message(key, nargs, fname, n, llvm_msg)
            if another is not None:
                return another
            # a pointer to another struct, which _convert_type
            # does not bitcast, in _check_struct_ptr_arg's words.
            p = re.search(r"arg mismatch: (.+)\* != (.+)\*$", llvm_msg.strip())
            pair = p and self._another_struct_names(p.group(1), p.group(2))
            if pair:
                return (f"argument {n} of `{fname}` has the wrong type: "
                        f"*{pair[1]} != *{pair[0]}")
            return (f"argument {n} of `{fname}` has the wrong type: "
                    + self._arg_kind_message(key, nargs, n, llvm_msg, arg_exprs))
        return f"call to `{fname}`: {llvm_msg}"

    def _arg_kind_message(self, key: str, nargs: int, n: int, llvm_msg: str,
                          arg_exprs: Sequence[rast.Expr]) -> str:
        """`parameter `s` is declared `P` but its argument is a float`:
        argument `n` is of another kind than its parameter, read back from
        llvmlite's `#n arg mismatch: <param> != <arg>`, in ritz1's words
        (call_check.ritz cc_kind_error).  `arg_exprs` are the arguments as
        llvmlite numbers them, when the caller has them."""
        m = re.search(r"arg mismatch: (.+) != (.+)$", llvm_msg.strip())
        if not m:
            return llvm_msg
        want, got = m.group(1).strip(), m.group(2).strip()
        param, declared = f"{n}", None
        fn_entry = self.functions.get(key)
        if fn_entry is not None:
            params = fn_entry[1].params
            if len(params) == nargs and 0 < n <= len(params):
                param, declared = f"`{params[n - 1].name}`", params[n - 1].type
                if self._takes_place(params[n - 1]):
                    declared = rast.RefType(declared.span, declared, mutable=True)
        arg = arg_exprs[n - 1] if 0 < n <= len(arg_exprs) else None
        by_llvm = {str(ty): name for ty, name in self._named_aggregates().items()}
        if isinstance(arg, rast.NullLit):
            found = "`null`"
        elif got in by_llvm:
            found = f"a `{by_llvm[got]}`"
        elif want not in by_llvm or re.fullmatch(r"\[.*\]\**", got):
            found = f"a `{self._type_spelling(got, self._infer_ritz_type(arg) if arg else None)}`"
        elif isinstance(arg, rast.CStringLit):
            found = "a `*u8`"
        elif got.endswith("*"):
            found = "a pointer"
        elif got in ("double", "float"):
            found = "a float"
        elif got == "i1":
            found = "a `bool`"
        else:
            found = "an integer"
        return (f"parameter {param} is declared `{self._type_spelling(want, declared)}` "
                f"but its argument is {found}")

    def _enum_arg_message(self, key: str, nargs: int, fname: str, n: int,
                          llvm_msg: str) -> Optional[str]:
        """AGAST #2136: argument `n` is an enum value where the callee takes
        an integer.  llvmlite's message is the only record of the two types
        here (`Type of #1 arg mismatch: i64 != %"enum.m.St"`), so it is read
        back against the enum and integer LLVM types; the parameter's Ritz
        spelling (`u64`, not LLVM's `i64`) comes from the callee's def."""
        m = re.search(r"arg mismatch: (\S+) != (.+)$", llvm_msg.strip())
        if not m or not re.fullmatch(r"i\d+", m.group(1)):
            return None
        found = m.group(2).strip()
        enum_name = None
        for name, (enum_type, _) in self.enum_types.items():
            if str(enum_type) == found:
                enum_name = name
                break
        if enum_name is None:
            return None
        expected = m.group(1)
        fn_entry = self.functions.get(key)
        if fn_entry is not None:
            params = fn_entry[1].params
            if len(params) == nargs and 0 < n <= len(params):
                expected = self._format_ritz_type(params[n - 1].type)
        return (f"argument {n} of `{fname}`: "
                + self._enum_as_int_message(expected, enum_name))

    def _another_struct_arg_message(self, key: str, nargs: int, fname: str, n: int,
                                    llvm_msg: str) -> Optional[str]:
        """AGAST #3294: argument `n` is a struct of another type than its
        parameter's, read back from llvmlite's `%D != %C`.  #2293's words,
        naming the parameter when the callee's def is known."""
        m = re.search(r"arg mismatch: (.+) != (.+)$", llvm_msg.strip())
        pair = m and self._another_struct_names(m.group(1), m.group(2))
        if not pair:
            return None
        param = f"#{n}"
        fn_entry = self.functions.get(key)
        if fn_entry is not None:
            params = fn_entry[1].params
            if len(params) == nargs and 0 < n <= len(params):
                param = params[n - 1].name
        return let_rules.another_struct_argument(param, *pair)

    def _check_fn_type_arity(self, call: rast.Call, fname: str,
                             fn_type: rast.FnType) -> None:
        """AGAST #3333: a call through a fn pointer passes as many arguments
        as its `fn(..)` type takes, in a direct call's words and place.

        The emit loops below zip the arguments with the params, so an extra
        argument was dropped without a word and a missing one died in
        llvmlite's IndexError. `fname` is the callee as the message names it:
        the local or param, or `<expression>` for a nameless one, as
        _call_mismatch_message names it. Argument *kinds* need nothing here:
        llvmlite's mismatch reaches _emit_call as a direct call's does."""
        if len(call.args) != len(fn_type.params):
            raise EmitError(
                f"`{fname}` called with {len(call.args)} argument(s) but "
                f"defined with {len(fn_type.params)}",
                self._call_span(call))

    def _local_holds_no_fn(self, name: str) -> bool:
        """True when `name` is a local or param whose value is no fn pointer."""
        if name in self.locals:
            ty = self.locals[name][1]
        elif name in self.params:
            ty = self.params[name][1]
        else:
            return False
        return not (isinstance(ty, ir.PointerType)
                    and isinstance(getattr(ty, 'pointee', None), ir.FunctionType))

    def _try_emit_simd_builtin(self, fname: str, args: list) -> Optional[ir.Value]:
        """The IR of SIMD/AES-NI/SHA-NI builtin `fname`, or None if it is not
        one. The builtins are a table in emitter/intrinsics.py (AGAST #1826)."""
        return intrinsics.try_emit_simd_builtin(self, fname, args)

    def _try_emit_bitops_intrinsic(self, expr: rast.MethodCall, type_name: str) -> Optional[ir.Value]:
        """The IR of BitOps method `expr` (rotl, clz, popcnt...) on a primitive
        integer, or None: a table in emitter/intrinsics.py (AGAST #1826)."""
        return intrinsics.try_emit_bitops_intrinsic(self, expr, type_name)

    # =========================================================================
    # Builtin method dispatchers (Option/Result/StrView/Span/Vec)
    # Run before the regular impl-table lookup so missing UFCS wrappers don't
    # block obvious intrinsic patterns. Mirrors the dispatch chain from the
    # holy-fuck-wip branch.
    # =========================================================================

    def _try_emit_enum_predicate_method(
        self,
        expr: rast.MethodCall,
        type_name: str,
        receiver_probe: Optional[ir.Value] = None,
    ) -> Optional[ir.Value]:
        """Emit Option/Result predicate methods (is_some/is_none/is_ok/is_err)."""
        if expr.args:
            return None
        if expr.method not in ('is_some', 'is_none', 'is_ok', 'is_err'):
            return None
        if type_name not in self.enum_types:
            return None

        target_variant = {
            'is_some': 'Some',
            'is_none': 'None',
            'is_ok': 'Ok',
            'is_err': 'Err',
        }[expr.method]

        enum_type, variants = self.enum_types[type_name]
        tag_idx = None
        for i, variant in enumerate(variants):
            if variant.name == target_variant:
                tag_idx = i
                break
        if tag_idx is None:
            return None
        tag_const = self._enum_tag_const(type_name, target_variant)

        receiver = receiver_probe if receiver_probe is not None else self._emit_expr(expr.expr)
        # Through every level of pointer to the enum (§5.4).
        levels, end = self._pointer_levels(receiver.type)
        if levels and end == enum_type:
            receiver = self.builder.load(self._through_pointers(receiver))
        receiver = self._convert_type(receiver, enum_type)

        enum_alloca = self.builder._entry_alloca(enum_type, "enum.pred")
        self.builder.store(receiver, enum_alloca)
        tag_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        tag_val = self.builder.load(tag_ptr)
        return self.builder.icmp_unsigned('==', tag_val, tag_const)

    def _try_emit_strview_builtin(
        self,
        expr: rast.MethodCall,
        type_name: str,
        receiver_probe: Optional[ir.Value] = None,
    ) -> Optional[ir.Value]:
        """Emit built-in StrView methods (as_bytes -> Span<u8>)."""
        if type_name != 'StrView':
            return None
        if expr.method != 'as_bytes':
            return None
        if expr.args:
            raise self._err("as_bytes() takes no arguments")

        recv = receiver_probe if receiver_probe is not None else self._emit_expr(expr.expr)
        if isinstance(recv.type, ir.PointerType) and isinstance(recv.type.pointee, ir.BaseStructType):
            struct_name = self._get_struct_name_from_type(recv.type.pointee)
            if struct_name == 'StrView':
                recv = self.builder.load(recv)

        ptr = self.builder.extract_value(recv, 0)
        length = self.builder.extract_value(recv, 1)

        # A `Span<u8>` this module never declared is materialized, as a named
        # struct with its fields: a bare `{ ptr, i64 }`'s `.len` named no
        # field, an unlocated ValueError.
        u8_span = rast.NamedType(expr.span, 'Span', [rast.NamedType(expr.span, 'u8', [])])
        span_ty = self.struct_types[self._ensure_builtin_generic_struct_specialization(u8_span)]
        span = self.builder.insert_value(ir.Constant(span_ty, ir.Undefined), ptr, 0)
        span = self.builder.insert_value(span, length, 1)
        return span

    def _try_emit_len_builtin(
        self,
        expr: rast.MethodCall,
        type_name: str,
        receiver_probe: Optional[ir.Value] = None,
    ) -> Optional[ir.Value]:
        """Emit direct .len() for Vec/Span/StrView when no UFCS wrapper is found."""
        if expr.method != 'len' or expr.args:
            return None
        if not (type_name.startswith('Vec$') or type_name.startswith('Span$') or type_name == 'StrView'):
            return None

        recv = receiver_probe if receiver_probe is not None else self._emit_expr(expr.expr)

        # Pointer receiver: load named field directly when we know the struct
        if isinstance(recv.type, ir.PointerType) and isinstance(recv.type.pointee, ir.BaseStructType):
            struct_name = self._get_struct_name_from_type(recv.type.pointee)
            if struct_name and self._struct_has_field(struct_name, 'len'):
                idx = self._get_struct_field_index(struct_name, 'len')
                field_ptr = self.builder.gep(recv, [ir.Constant(self.i32, 0), ir.Constant(self.i32, idx)])
                return self.builder.load(field_ptr)
            recv = self.builder.load(recv)

        # Value receiver: extract named field when possible
        if isinstance(recv.type, ir.BaseStructType):
            struct_name = self._get_struct_name_from_type(recv.type)
            if struct_name and self._struct_has_field(struct_name, 'len'):
                idx = self._get_struct_field_index(struct_name, 'len')
                return self.builder.extract_value(recv, idx)

        # Fallback for literal layouts used by lightweight views
        if isinstance(recv.type, ir.LiteralStructType) and len(recv.type.elements) >= 2:
            return self.builder.extract_value(recv, 1)

        return None

    def _try_emit_enum_unwrap_method(
        self,
        expr: rast.MethodCall,
        type_name: str,
        receiver_probe: Optional[ir.Value] = None,
    ) -> Optional[ir.Value]:
        """Emit Option/Result unwrap()/unwrap_or() directly without ritzlib helpers."""
        if expr.method not in ('unwrap', 'unwrap_or'):
            return None
        if type_name not in self.enum_types:
            return None
        if not (type_name.startswith('Result$') or type_name.startswith('Option$')):
            return None
        if expr.method == 'unwrap' and expr.args:
            return None
        if expr.method == 'unwrap_or' and len(expr.args) != 1:
            return None

        enum_type, variants = self.enum_types[type_name]
        target_variant = 'Ok' if type_name.startswith('Result$') else 'Some'
        target_variant_def = next((v for v in variants if v.name == target_variant), None)
        if target_variant_def is None or not target_variant_def.fields:
            return None

        payload_type = target_variant_def.fields[0]
        llvm_payload_type = self._ritz_type_to_llvm(payload_type)
        target_tag = self._get_enum_variant_tag(type_name, target_variant)

        recv = receiver_probe if receiver_probe is not None else self._emit_expr(expr.expr)
        if isinstance(recv.type, ir.PointerType) and recv.type.pointee == enum_type:
            recv = self.builder.load(recv)
        recv = self._convert_type(recv, enum_type)

        enum_alloca = self.builder._entry_alloca(enum_type, "unwrap.enum")
        self.builder.store(recv, enum_alloca)

        tag_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        tag_val = self.builder.load(tag_ptr)
        is_target = self.builder.icmp_unsigned(
            '==', tag_val, self._enum_tag_const(type_name, target_variant))

        ok_block = self.current_fn.append_basic_block("unwrap.ok")
        bad_block = self.current_fn.append_basic_block("unwrap.bad")
        merge_block = self.current_fn.append_basic_block("unwrap.merge")
        self.builder.cbranch(is_target, ok_block, bad_block)

        self.builder.position_at_end(ok_block)
        data_index = self._get_enum_data_index(type_name)
        data_ptr = self.builder.gep(enum_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, data_index)])
        payload_ptr = self.builder.bitcast(data_ptr, ir.PointerType(llvm_payload_type))
        payload_val = self.builder.load(payload_ptr)
        self.builder.branch(merge_block)
        ok_exit = self.builder.block

        bad_val = None
        bad_exit = None
        self.builder.position_at_end(bad_block)
        if expr.method == 'unwrap_or':
            error = next((v.fields[0] for v in variants if v.name == 'Err' and v.fields), None)
            if error is not None and self.move_types.is_move_only(error):
                # Nothing can take the error: it drops, and the default runs.
                error_ptr = self.builder.gep(
                    enum_alloca, [ir.Constant(self.i32, 0),
                                  ir.Constant(self.i32, self._get_enum_data_index(type_name))])
                self._emit_drop_glue(
                    self.builder.bitcast(
                        error_ptr, ir.PointerType(self._ritz_type_to_llvm(error))), error)
            default = expr.args[0]
            if isinstance(default, rast.StringLit) and llvm_payload_type == self.i8.as_pointer():
                # `"q"` in a `*u8` slot is its bytes, as in a
                # `let p: *u8 = "q"`; a StrView converted to `ptr` was bad IR.
                bad_val = self._const_str_ptr(default.value)
            else:
                bad_val = self._emit_value_arg(default, payload_type, self._emit_expr)
            bad_val = self._convert_type(bad_val, llvm_payload_type)
            self.builder.branch(merge_block)
            bad_exit = self.builder.block
        else:
            trap_ty = ir.FunctionType(self.void, [])
            trap = self.module.declare_intrinsic('llvm.trap', [], fnty=trap_ty)
            self.builder.call(trap, [])
            self.builder.unreachable()

        self.builder.position_at_end(merge_block)
        phi = self.builder.phi(llvm_payload_type, name="unwrap.val")
        phi.add_incoming(payload_val, ok_exit)
        if bad_exit is not None:
            phi.add_incoming(bad_val, bad_exit)
        return phi

    BUILTIN_GENERIC_TYPES = ('Vec', 'Span', 'Option', 'Result', 'Box')

    def _builtin_type_receiver(self, expr: rast.Expr) -> Optional[str]:
        """`Span` in `Span.empty()`: the built-in generic type a method call's
        receiver names, or None when the receiver is a value."""
        if not (isinstance(expr, rast.MethodCall) and isinstance(expr.expr, rast.Ident)):
            return None
        base_name = expr.expr.name
        if base_name not in self.BUILTIN_GENERIC_TYPES:
            return None
        # A local shadowing the type name is a value, not a type.
        if (base_name in self.locals or base_name in self.params
                or base_name in self.ritz_types):
            return None
        return base_name

    def _generic_type_receiver(self, name: str, method: str) -> bool:
        """Is `name` in `name.method(..)` a generic struct or enum, not a value?

        A variant of a generic enum (`Slot.Full(5)`) isn't a method call, so
        it's left to the paths that build variants.
        """
        if name in self.locals or name in self.params or name in self.globals:
            return False
        variants = getattr(self, 'generic_types', {}).get(name)
        return variants is not None and method not in variants

    def _is_generic_static_call(self, expr: rast.Expr) -> bool:
        """Is `expr` a `Slot.mk(..)` that takes its instance from its slot?"""
        return (isinstance(expr, rast.MethodCall) and isinstance(expr.expr, rast.Ident)
                and self._generic_type_receiver(expr.expr.name, expr.method))

    def _generic_static_instance(self, expr: rast.MethodCall) -> str:
        """The instance `Slot.mk(5)` calls `mk` on: the slot's (AGAST #2185).

        A call whose arguments or slot bind every type parameter reaches here
        already named for its instance (monomorph_infer._infer_static_call).
        What's left takes its instance from the slot the call fills, as a
        bare variant constructor does (§11.3): a typed `let`'s, a
        parameter's, the fn's return type.  With no slot, or one that isn't
        an instance of this type, it's an error at the call.
        """
        name = expr.expr.name
        expected = self.expected_ritz_type
        if expected is not None:
            expected = resolve_alias_in(expected, self.type_aliases)
        if isinstance(expected, rast.NamedType):
            # Monomorph spells a slot's `Slot<i32>` as its instance, `Slot$i32`;
            # an alias's target (`type S = Slot<i32>`) it leaves as written.
            inst = expected.name
            if expected.name == name and expected.args:
                inst = self._get_specialized_type_name(expected)
            if inst.startswith(name + '$') and (inst in self.struct_types
                                                 or inst in self.enum_types):
                return inst
        raise EmitError(f"can't infer the type arguments of `{name}` for "
                        f"`{name}.{expr.method}`: give the binding a type", expr.span)

    def _try_emit_associated_builtin_call(self, expr: rast.MethodCall) -> Optional[ir.Value]:
        """Emit `Span.empty()` / `Vec.new()` style associated calls.

        `Type.method(args)` parses as a method call whose receiver is the bare
        type name. For the built-in generics the concrete type argument is not
        spelled, so take it from the expected type of the surrounding context
        and dispatch to its impl's static method (`Span$u8_empty`).
        """
        base_name = self._builtin_type_receiver(expr)
        if base_name is None:
            return None

        expected = self.expected_ritz_type
        while isinstance(expected, (rast.PtrType, rast.RefType)):
            expected = expected.inner
        type_name = None
        if isinstance(expected, rast.NamedType):
            if expected.args:
                if expected.name == base_name:
                    type_name = self._get_specialized_type_name(expected)
            elif expected.name.startswith(base_name + '$'):
                type_name = expected.name
        if type_name is None:
            if base_name == 'Span':
                # nothing else can type a bare `Span`; falling
                # through emitted it as a value ("Unknown identifier: Span").
                raise EmitError(span_empty_needs_slot(expr.method), expr.span)
            return None

        fn_name = self.method_lookup.get((type_name, expr.method))
        if fn_name is None:
            # `Span<T>.empty()` is `{ null, 0 }` - a built-in shape, so it must
            # work without importing ritzlib.span.
            if base_name == 'Span' and expr.method == 'empty' and not expr.args:
                span_ty = self._ritz_type_to_llvm(expected)
                out = ir.Constant(span_ty, ir.Undefined)
                out = self.builder.insert_value(
                    out, ir.Constant(span_ty.elements[0], None), 0)
                return self.builder.insert_value(out, ir.Constant(self.i64, 0), 1)
            return None
        fn, fn_def = self.functions[fn_name]
        args = [self._emit_expr(a) for a in expr.args]
        if fn_def is not None and fn_def.params:
            for i, param in enumerate(fn_def.params):
                if i < len(args):
                    args[i] = self._convert_type(
                        args[i], self._ritz_type_to_llvm(param.type))
        return self.builder.call(fn, args)

    def _try_emit_builtin_span_method(self, expr: rast.MethodCall,
                                      type_name: str) -> Optional[ir.Value]:
        """Emit the intrinsic `Span<T>` methods without a ritzlib import.

        `Span<T>` is `{ ptr, len }`, so `len`/`ptr`/`is_empty`/`slice` are pure
        struct operations. A module that only ever *receives* a span (e.g. via
        an imported signature) must not be forced to import ritzlib.span to
        use them.
        """
        if not (type_name == 'Span' or type_name.startswith('Span$')):
            return None

        if expr.method == 'slice' and len(expr.args) == 2:
            return self._emit_span_slice(rast.SliceExpr(
                span=expr.span,
                expr=expr.expr,
                start=expr.args[0],
                end=expr.args[1],
            ), clamp=True)

        if expr.method in ('len', 'ptr', 'is_empty') and not expr.args:
            span_val = self._emit_expr(expr.expr)
            if isinstance(span_val.type, ir.PointerType):
                span_val = self.builder.load(span_val)
            if expr.method == 'ptr':
                return self.builder.extract_value(span_val, 0)
            length = self.builder.extract_value(span_val, 1)
            if expr.method == 'len':
                return length
            return self.builder.icmp_signed('==', length, ir.Constant(length.type, 0))

        return None

    def _builtin_receiver_name(self, expr: rast.Expr) -> Optional[str]:
        """The impl target a primitive/built-in receiver names (#4294).

        `i64`, `bool`, `StrView`, `Span$u8` and `ptr_u8` are method-dispatch
        names for built-in types; a reference to one dispatches on the type
        it refers to.  None for a struct, an enum or anything else."""
        ty = self._infer_ritz_type(expr)
        if isinstance(ty, rast.RefType):
            ty = ty.inner
        if isinstance(ty, rast.PtrType):
            inner = ty.inner
            if (isinstance(inner, rast.NamedType) and inner.name == 'u8'
                    and not inner.args):
                return 'ptr_u8'
            return None
        if (isinstance(ty, rast.NamedType) and not ty.args
                and ty.name in PRIMITIVES):
            return ty.name
        return None

    def _method_def(self, type_name: str, method: str) -> Optional[rast.FnDef]:
        """`type_name`'s method `method`, from its impls."""
        for (_, ty), methods in self.impls.items():
            if ty == type_name:
                for m in methods:
                    if m.name == method:
                        return m
        return None

    @staticmethod
    def _mutates_self(fn: rast.FnDef) -> bool:
        """Does `fn` take `self: @&T` or `self:& T`?"""
        if not fn.params:
            return False
        p = fn.params[0]
        if isinstance(p.type, rast.RefType):
            return p.type.mutable
        return p.borrow == rast.Borrow.MUTABLE

    def _receiver_struct(self, recv: rast.Expr) -> Optional[str]:
        """The struct `recv` is, or points at (§7.7), by its mangled name."""
        ty = self._infer_ritz_type(recv)
        if ty is None:
            return None
        ty = resolve_alias_in(ty, self.type_aliases)
        if isinstance(ty, (rast.PtrType, rast.RefType)):
            ty = resolve_alias_in(ty.inner, self.type_aliases)
        if not isinstance(ty, rast.NamedType):
            return None
        name = mangle_generic_name(ty.name, ty.args) if ty.args else ty.name
        return name if name in self.struct_fields else None

    def _fn_field_call(self, expr: rast.MethodCall) -> Optional[rast.Call]:
        """`h.f(1)` on a struct with no method `f` and a `fn(...)` field `f`:
        the call `(h.f)(1)`, with exactly the written arguments (LARB R41,
        §5.5). A method wins (`s.len()` beside a `len: i64` field), and so
        does a built-in one (`v.len()` on a `Span`, dispatched below), which
        is why the field must be a fn here too: the checker refuses a fn
        field beside a method, but returns early on built-in receivers."""
        base = expr.expr
        while isinstance(base, rast.Grouped):
            base = base.expr
        name = self._receiver_struct(base)
        if name is None or (name, expr.method) in self.method_lookup:
            return None
        if not any(field_name == expr.method
                   and isinstance(resolve_alias_in(ty, self.type_aliases), rast.FnType)
                   for field_name, ty in self.struct_fields[name]):
            return None
        callee = rast.Field(expr.span, expr.expr, expr.method, expr.name_span)
        return rast.Call(expr.span, callee, expr.args)

    def _receiver_method_def(self, expr: rast.MethodCall) -> Optional[rast.FnDef]:
        name = self._receiver_struct(expr.expr)
        return self._method_def(name, expr.method) if name else None

    def _deref_method_call(self, expr: rast.MethodCall) -> rast.MethodCall:
        """`s.m()` with `m` not S's but its `Deref` target's (§7.7 rule 2): the
        call on `*S_deref(@s)`, or `*S_deref_mut(@&s)` for a `self: @&T` method."""
        base = expr.expr
        while isinstance(base, rast.Grouped):
            base = base.expr
        name = self._receiver_struct(base)
        if name is None or (name, expr.method) in self.method_lookup:
            return expr
        traits = self._deref_traits(name)
        target = self._deref_target(name) if 'Deref' in traits else None
        if not isinstance(target, rast.NamedType):
            return expr
        fn = self._method_def(target.name, expr.method)
        if fn is None:
            return expr
        ty = resolve_alias_in(self._infer_ritz_type(base), self.type_aliases)
        through = isinstance(ty, (rast.PtrType, rast.RefType))
        use = f"method:{expr.method}" if self._mutates_self(fn) else "read"
        where = expr.name_span or expr.span
        inner = self._through_deref(expr, name, base, through, traits, use, where)
        # The reference itself is the receiver: `self` is the T it refers to.
        return rast.MethodCall(expr.span, inner.operand, expr.method, expr.args, expr.name_span)

    def _evaluate_once(self, expr: rast.Expr) -> None:
        """Evaluate `expr` now; `_emit_expr` returns this value from here on."""
        self._evaluated_once[id(expr)] = self._emit_expr(expr)

    def _field_of_rvalue(self, expr: rast.Expr) -> bool:
        """Is `expr` a field chain `r.f.g` whose root `r` is a value rather
        than a place: a call or literal that isn't a pointer to one?

        `pw(@w).p` reaches through the pointer `pw` returns, so it's a place
        in `*w`; `mw().p` is a part of the value `mw` returned, which has no
        address. Call after _evaluate_place_operands, which holds the root.

        An element of an array in the value is as much a part of it as a
        field (`mka()[1]`, `mv().a[1].p`, AGAST #3234); one behind a pointer
        (`mq(@p)[1]`, `mwp().pp[1]`) is a place, and so are a name's elements.
        An element of a Span the value is (`ms()[1]`) is read as one too: a
        method that writes it is refused, as ritz1 refuses it. So is an
        element of a Vec in the value (`mw().v[1]`), which frees it; a Span
        field's element (`mw().s[1]`) is in what the Span views, a place.
        """
        part_of = self._value_root(expr)
        if part_of is None or isinstance(part_of, rast.Ident):
            return False
        if isinstance(part_of, rast.UnaryOp) and part_of.op == '*':
            return False
        root = self._evaluated_once.get(id(part_of))
        return root is not None and not isinstance(root.type, ir.PointerType)

    def _value_root(self, expr: rast.Expr) -> Optional[rast.Expr]:
        """The root of the field and element chain `expr` when every step is
        a part of the one before; None when `expr` is no chain, or a step
        goes through a pointer or a Span field to a place elsewhere."""
        if not isinstance(expr, (rast.Field, rast.Index)):
            return None
        while isinstance(expr, (rast.Field, rast.Index)):
            base = expr.expr
            base_is_part = isinstance(base, (rast.Field, rast.Index))
            if isinstance(expr, rast.Index) and (
                    isinstance(expr.index, rast.Range)
                    or not (isinstance(self._infer_ritz_type(base), rast.ArrayType)
                            or self._buffer_by_value(base))
                    or (base_is_part and self._span_by_value(base))):
                return None
            if base_is_part and isinstance(self._infer_ritz_type(base),
                                           (rast.PtrType, rast.RefType)):
                return None
            expr = base
        return expr

    def _refuse_part_of_temp(self, expr: rast.Expr) -> None:
        """TempPlace when `expr`, a store's target or an `@` that outlives
        its statement, is a part of a call's by-value result."""
        root = self._value_root(expr)
        if isinstance(root, TEMP_ROOTS) and not isinstance(
                self._infer_ritz_type(root), (rast.PtrType, rast.RefType)):
            raise TempPlace(root)

    def _evaluate_place_operands(self, expr: rast.Expr) -> None:
        """Evaluate what a place depends on, left to right.

        `arr[next()].m()` is emitted as a value for its type and as an
        address for `self`. Those are different emissions of one place, so
        they can only agree if its operands are evaluated before either.
        """
        if isinstance(expr, rast.Field):
            self._evaluate_place_operands(expr.expr)
        elif isinstance(expr, rast.Index):
            self._evaluate_place_operands(expr.expr)
            # `a[lo..hi]` lowers to a slice: its range isn't a value.
            if not isinstance(expr.index, rast.Range):
                self._evaluate_once(expr.index)
        elif isinstance(expr, rast.UnaryOp) and expr.op == '*':
            self._evaluate_once(expr.operand)
        elif not isinstance(expr, rast.Ident):
            self._evaluate_once(expr)

    def _check_method_arity(self, expr: rast.MethodCall, fn: ir.Function,
                            given: int) -> None:
        """AGAST #3319: a method call passes as many arguments as its method
        takes, in _emit_call's words.  `given` counts a receiver as argument
        1, as the method's `:&` and type diagnostics number them."""
        want = len(self._fn_param_types(fn))
        if given != want:
            raise EmitError(
                f"`{expr.method}` called with {given} argument(s) but "
                f"defined with {want}", expr.span)

    def _emit_method_call_insn(self, expr: rast.MethodCall, fn: ir.Function,
                               key: str, args: list, lead: int) -> ir.Value:
        """AGAST #3319: the call to a method's fn, `args` led by `lead`
        receivers, with llvmlite's signature complaint made _emit_call's
        located one.  The argument named is the first whose logical type
        isn't its parameter's; llvmlite's `#N` counts an sret slot, so it's
        not read.  A complaint no argument explains is the emitter's own and
        re-raises, as _emit_call's does."""
        try:
            return self.builder.call(fn, args)
        except TypeError as exc:
            if not any(k in str(exc) for k in self._LLVMLITE_CALL_MISMATCH):
                raise
            for i, (arg, want) in enumerate(zip(args, self._fn_param_types(fn))):
                if arg.type == want:
                    continue
                at = expr.args[i - lead] if i >= lead else expr.expr
                msg = f"Type of #{i + 1} arg mismatch: {want} != {arg.type}"
                raise EmitError(
                    self._arg_mismatch_message(expr.method, key, len(args), msg,
                                              [expr.expr] * lead + list(expr.args)),
                    getattr(at, 'span', None) or expr.span) from None
            raise

    @staticmethod
    def _pointer_levels(ty: ir.Type) -> Tuple[int, ir.Type]:
        """How many pointers `ty` is, and what they end at."""
        levels = 0
        while isinstance(ty, ir.PointerType):
            levels, ty = levels + 1, ty.pointee
        return levels, ty

    def _through_pointers(self, ptr: ir.Value) -> ir.Value:
        """`ptr` loaded until it points at what isn't a pointer: `.` goes
        through every pointer level to the struct (§5.4, #2398), so a `C***`
        becomes the `C*` a GEP wants. Pointers only, never `Deref` (§7.7)."""
        while isinstance(ptr.type, ir.PointerType) and isinstance(ptr.type.pointee, ir.PointerType):
            ptr = self.builder.load(ptr)
        return ptr

    def _receiver_value_type(self, recv: rast.Expr, probe: Optional[ir.Value]) -> Optional[ir.Type]:
        """The type of what `recv` holds, without emitting it: a receiver is
        either an Ident, whose binding says, or was probed already."""
        if probe is not None:
            return probe.type
        if isinstance(recv, rast.Ident):
            for table in (self.locals, self.globals, self.params):
                if recv.name in table:
                    return table[recv.name][1]
        return None

    def _receiver_short_of_self(self, recv: rast.Expr, self_type: ir.Type,
                                probe: Optional[ir.Value]) -> bool:
        """Is `recv` a place one pointer level short of a `self: **C`?

        §5.4: a `self` that's a pointer to a pointer takes the levels it asks
        for, so `q.rd()` with `q: *C` lends `q`, as `name:& *U` lends a `*U`
        place (§13.3, AGAST #2403). Nothing else is borrowed for it: a call
        result, or a receiver two levels short, is refused. A `self` of one
        level keeps what it's always done, including an rvalue spilled.
        """
        self_levels, _ = self._pointer_levels(self_type)
        if self_levels < 2:
            return False
        held = self._receiver_value_type(recv, probe)
        if held is None:
            return False
        levels, _ = self._pointer_levels(held)
        if levels >= self_levels:
            return False    # _load_to_self takes off what it has to spare
        is_place = (isinstance(recv, (rast.Ident, rast.Field, rast.Index))
                    or (isinstance(recv, rast.UnaryOp) and recv.op == '*'
                        and isinstance(probe, ir.LoadInstr)))
        if levels + 1 == self_levels and is_place:
            return True
        raise EmitError(ref_rules.RECEIVER_SHORT_OF_SELF, recv.span)

    @staticmethod
    def _deref_place_receiver(recv: rast.Expr, self_type: ir.Type,
                              probe: Optional[ir.Value]) -> bool:
        """Is `recv` a `*p` whose pointee is what a pointer `self` points at?

        `*p` is a place (LARB R9), so a `self: *T`, `@T` or `@&T` method runs
        on the pointee. The probe is the load of `*p`; its operand is `p`'s
        value, already evaluated once. A by-value `self` still takes a copy.
        """
        return (isinstance(recv, rast.UnaryOp) and recv.op == '*'
                and isinstance(self_type, ir.PointerType)
                and isinstance(probe, ir.LoadInstr)
                and probe.type == self_type.pointee)

    def _borrow_receiver(self, recv: rast.Expr, param: rast.Param,
                         probe: Optional[ir.Value]) -> ir.Value:
        """`recv`'s address, as `@&recv` would give it (`@recv` for an `@*C`
        `self`): a `let` lends its storage to a shared `self` only."""
        if not (isinstance(param.type, rast.RefType) and not param.type.mutable):
            self._check_let_mut_borrow(recv)
        if isinstance(recv, rast.UnaryOp):
            # `(*pp).m()`: the probe loaded `*pp` from `pp`, which is its place.
            # Emitting `pp` again would run its operands twice.
            return probe.operands[0]
        return self._emit_lvalue_addr(recv)

    def _load_to_self(self, receiver: ir.Value, self_type: ir.Type) -> ir.Value:
        """Load through the pointers a receiver has beyond what `self` takes.

        `p.set(3)` with `p: @*C` finds `C.set` from the pointee, but `p` is a
        `C**`. `_convert_type` would bitcast that to the `C*` it wants, so the
        method gets the slot holding the pointer (AGAST #2397). A pointer
        `self` needn't end at the receiver's type (`string_first(s: *u8)`), so
        it's the count that matters. A by-value `self` that isn't what the
        pointers end at is a conversion, left to `_convert_type`.
        """
        levels, pointee = self._pointer_levels(receiver.type)
        self_levels, self_pointee = self._pointer_levels(self_type)
        if self_levels or pointee == self_pointee:
            for _ in range(levels - self_levels):
                receiver = self.builder.load(receiver)
        return receiver

    def _hosted_write_nr(self) -> int:
        """The write syscall a hosted print or trap uses."""
        if self.target_os == "harland":
            return SYSCALL_WRITE_HARLAND
        return SYSCALL_WRITE_LINUX

    def _hosted_exit_nr(self) -> int:
        """The exit syscall a hosted assert or trap uses."""
        if self.target_os == "harland":
            return SYSCALL_EXIT_HARLAND
        return SYSCALL_EXIT_LINUX

    def _emit_write_syscall(self, fd: ir.Value, buf: ir.Value, count: ir.Value) -> ir.Value:
        """Emit a write syscall (fd, buf, count) -> bytes written."""
        # Convert args to i64
        fd_64 = self._to_i64(fd)
        buf_64 = self._to_i64(buf)
        count_64 = self._to_i64(count)

        asm_str = "syscall"
        constraints = "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"
        asm_func_ty = ir.FunctionType(self.i64, [self.i64, self.i64, self.i64, self.i64])
        asm_args = [ir.Constant(self.i64, self._hosted_write_nr()), fd_64, buf_64, count_64]

        asm_ir = ir.InlineAsm(asm_func_ty, asm_str, constraints, side_effect=True)
        return self.builder.call(asm_ir, asm_args)

    def _to_i64(self, val: ir.Value) -> ir.Value:
        """Convert a value to i64."""
        if val.type == self.i64:
            return val
        elif isinstance(val.type, ir.IntType):
            return self.builder.sext(val, self.i64)
        elif isinstance(val.type, ir.PointerType):
            return self.builder.ptrtoint(val, self.i64)
        else:
            raise InternalError(f"Cannot convert {val.type} to i64")

    def _zero_constant(self, llvm_type: ir.Type) -> ir.Constant:
        """Create a zero/null constant for any LLVM type."""
        if isinstance(llvm_type, ir.IntType):
            return ir.Constant(llvm_type, 0)
        elif isinstance(llvm_type, ir.PointerType):
            return ir.Constant(llvm_type, None)
        elif isinstance(llvm_type, (ir.FloatType, ir.DoubleType)):
            return ir.Constant(llvm_type, 0.0)
        else:
            # Structs, arrays, etc. - use zeroinitializer
            return ir.Constant(llvm_type, None)

    def _mem_builtin_operand(self, arg: rast.Expr, ty: ir.Type) -> str:
        """The type a memory builtin refuses `arg` for, as the source writes
        it: its pointee when it is a pointer, else its own."""
        if isinstance(ty, ir.PointerType) and not ty.is_opaque:
            ty = ty.pointee
        ritz_ty = self._infer_ritz_type(arg)
        if ritz_ty is not None:
            ritz_ty = resolve_alias_in(ritz_ty, self.type_aliases)
            if isinstance(ritz_ty, (rast.PtrType, rast.RefType)):
                ritz_ty = ritz_ty.inner
            return source_type_name(ritz_ty)
        by_llvm = {str(t): source_type_name(name)
                   for name, (t, _) in self.enum_types.items()}
        by_llvm.update((str(t), source_type_name(name)) for name, t in self.struct_types.items())
        return self._llvm_spelling(str(ty), by_llvm)

    def _mem_builtin_ptr(self, fname: str, call: rast.Call) -> ir.Value:
        """The pointer operand of a memory builtin, checked to point at an
        integer type (LANGUAGE_SPEC §18.4: no bool, float, pointer or struct
        pointees)."""
        ptr = self._emit_expr(call.args[0])
        ty = ptr.type
        if (not isinstance(ty, ir.PointerType) or ty.is_opaque
                or not isinstance(ty.pointee, ir.IntType)
                or ty.pointee.width not in (8, 16, 32, 64)):
            raise EmitError(f"{fname} needs a pointer to an integer type "
                            f"(i8..u64), got a {self._mem_builtin_operand(call.args[0], ty)}",
                            call.span)
        return ptr

    def _emit_mem_builtin(self, fname: str, call: rast.Call) -> ir.Value:
        """volatile_* / atomic_* / fence (LANGUAGE_SPEC §18.4-§18.5, AGAST #1879)."""
        arity, rmw_op = MEM_BUILTINS[fname]
        if len(call.args) != arity:
            plural = '' if arity == 1 else 's'
            raise EmitError(f"{fname} takes {arity} argument{plural}, "
                            f"got {len(call.args)}", call.span)
        if fname == 'fence':
            return self.builder.fence('seq_cst')
        ptr = self._mem_builtin_ptr(fname, call)
        ity = ptr.type.pointee
        nbytes = ity.width // 8
        vals = [self._convert_type(self._emit_expr(a), ity) for a in call.args[1:]]
        bb = self.builder.block
        if fname == 'volatile_load':
            instr = _VolatileLoad(bb, ptr, typ=ity)
            self.builder._insert(instr)
            return instr
        if fname == 'volatile_store':
            instr = _VolatileStore(bb, vals[0], ptr)
            self.builder._insert(instr)
            return ir.Constant(self.i32, 0)
        if fname == 'atomic_load':
            # LLVM requires an alignment on atomic accesses: the natural one.
            return self.builder.load_atomic(ptr, 'seq_cst', nbytes)
        if fname == 'atomic_store':
            self.builder.store_atomic(vals[0], ptr, 'seq_cst', nbytes)
            return ir.Constant(self.i32, 0)
        if fname == 'atomic_cmpxchg':
            pair = self.builder.cmpxchg(ptr, vals[0], vals[1], 'seq_cst', 'seq_cst')
            return self.builder.extract_value(pair, 0)
        return self.builder.atomic_rmw(rmw_op, ptr, vals[0], 'seq_cst')

    def _value_kind(self, ty: ir.Type) -> str:
        """The words for a type that isn't bool. i1 is only ever bool here."""
        if isinstance(ty, ir.IntType):
            return bool_rules.INTEGER
        if isinstance(ty, ir.PointerType):
            return bool_rules.POINTER
        if self._is_float_type(ty):
            return bool_rules.FLOAT
        return bool_rules.OTHER

    @staticmethod
    def _value_span(expr: rast.Expr) -> Optional[rast.Span]:
        """Where a value is reported. ritz1 keeps no parens, so neither does this."""
        while True:
            if isinstance(expr, rast.Grouped):
                expr = expr.expr
            elif isinstance(expr, rast.BinOp):
                expr = expr.left
            elif isinstance(expr, rast.Cast):
                expr = expr.expr
            else:
                return expr.span

    def _emit_index_value(self, index: rast.Expr) -> ir.Value:
        """`a[i]`: no bool, though a bool would widen to a perfectly good GEP."""
        val = self._emit_expr(index)
        if val.type == self.i1:
            raise EmitError(bool_rules.bool_into_slot(bool_rules.INTEGER),
                            self._value_span(index))
        return val

    def _require_bool(self, val: ir.Value, expr: rast.Expr, what: str) -> ir.Value:
        """A condition, or an operand of `and`/`or`/`not` (LARB R4)."""
        if val.type != self.i1:
            raise EmitError(bool_rules.must_be_bool(what, self._value_kind(val.type)),
                            self._value_span(expr))
        return val

    def _check_bool_operands(self, expr: rast.BinOp, left: ir.Value, right: ir.Value) -> None:
        """A binary operator other than `and`/`or`, before any widening."""
        bools = [(val, side) for val, side in ((left, expr.left), (right, expr.right))
                 if val.type == self.i1]
        if not bools:
            return
        if expr.op in bool_rules.COMPARISONS:
            if len(bools) == 1:
                other = right if left.type == self.i1 else left
                raise EmitError(bool_rules.cannot_compare(self._value_kind(other.type)),
                                self._value_span(expr))
            return
        side = bools[0][1]
        if expr.op in bool_rules.BITWISE:
            inner = side
            while isinstance(inner, rast.Grouped):
                inner = inner.expr
            compare = isinstance(inner, rast.BinOp) and inner.op in bool_rules.COMPARISONS
            raise EmitError(bool_rules.operand_is_bool(expr.op, bool_rules.INTEGER, compare),
                            self._value_span(side))
        if expr.op in bool_rules.ARITHMETIC:
            raise EmitError(bool_rules.operand_is_bool(expr.op, 'a number'),
                            self._value_span(side))

    def _check_bool_slot(self, val: ir.Value, target_type: ir.Type,
                         at: Optional[rast.Expr]) -> None:
        """bool converts to nothing implicitly, and nothing converts to it."""
        scalars = (ir.IntType, ir.PointerType, ir.FloatType, ir.DoubleType)
        if ((val.type == self.i1) == (target_type == self.i1)
                or not isinstance(val.type, scalars)
                or not isinstance(target_type, scalars)):
            return
        # Passing `@b` where a bool is wanted reads through it, below.
        if isinstance(val.type, ir.PointerType) and val.type.pointee == target_type:
            return
        if at is None:
            origin = self._value_origin.get(id(val))
            at = origin[1] if origin is not None and origin[0] is val else None
        span = self._value_span(at) if at is not None else None
        if val.type == self.i1:
            raise EmitError(bool_rules.bool_into_slot(self._value_kind(target_type)), span)
        raise EmitError(bool_rules.value_into_bool(self._value_kind(val.type)), span)

    def _check_str_tail(self, val: ir.Value, tail: rast.Expr) -> None:
        """No conversion reaches `*u8` from a StrView or String, and a bare
        `"..."` literal is one of those two, never `*u8` (AGAST #4694): it was
        refused at its slot before it was emitted, so it never gets here.
        A tail that leaves (`return`, `break`) is ir.Undefined: nothing lands."""
        if val is ir.Undefined or isinstance(val.type, ir.PointerType):
            return
        name = self._get_struct_name_from_type(val.type)
        if name == 'String' or self._is_strview_llvm_type(val.type):
            raise EmitError(_STR_AS_PTR['String' if name == 'String' else 'StrView'],
                            self._value_span(tail))

    def _int_into_float_slot(self, val: ir.Value, target_type: ir.Type,
                             at: Optional[rast.Expr]) -> ir.Value:
        """An integer value landing in an f32 / f64 slot (LANGUAGE_SPEC §7.5,
        AGAST #2945): a let/var initialiser, an assignment, an argument, a
        return, a field.  Allowed only when every value of the source type is
        exact in the float (f64: <= 32 bits, f32: <= 16 bits), and converted
        by the source's signedness: `let d: f64 = x` with x: u32 = 4e9 was
        sitofp'd to a negative.  A literal is exempt; anything else inexact is
        an error asking for `as`, which keeps #2192's conversion."""
        src = at
        if src is None:
            origin = self._value_origin.get(id(val))
            if origin is not None and origin[0] is val:
                src = origin[1]
        if src is None or float_rules.int_literal_only(src):
            return self.builder.sitofp(val, target_type)
        width = val.type.width
        unsigned = self._origin_unsigned(val, src)
        dst = 'f32' if isinstance(target_type, ir.FloatType) else 'f64'
        if not float_rules.is_exact(width, dst):
            src_name = f"{'u' if unsigned else 'i'}{width}"
            raise EmitError(float_rules.int_into_float_inexact(src_name, dst),
                            self._value_span(src))
        if unsigned:
            return self.builder.uitofp(val, target_type)
        return self.builder.sitofp(val, target_type)

    @staticmethod
    def _float_literal_only(expr: rast.Expr) -> bool:
        """Is `expr` a float literal, or a constant expression of literals
        (`0.1`, `0.0 - 7.5`, `-(1.0 / 3.0)`)?  Such an expression is evaluated
        as f64 and rounded once into an f32 slot (LARB R70, AGAST #3802)."""
        if isinstance(expr, (rast.FloatLit, rast.IntLit)):
            return True
        if isinstance(expr, rast.Grouped):
            return LLVMEmitter._float_literal_only(expr.expr)
        if isinstance(expr, rast.UnaryOp) and expr.op == '-':
            return LLVMEmitter._float_literal_only(expr.operand)
        if isinstance(expr, rast.BinOp) and expr.op in ('+', '-', '*', '/', '%'):
            return (LLVMEmitter._float_literal_only(expr.left)
                    and LLVMEmitter._float_literal_only(expr.right))
        # An if / match whose every arm is one of these, as §7.5's integer
        # narrowing rule allows: the arms merge as f64 before the slot sees them.
        if isinstance(expr, rast.Block):
            return (not expr.stmts and expr.expr is not None
                    and LLVMEmitter._float_literal_only(expr.expr))
        if isinstance(expr, rast.If):
            return (expr.else_block is not None
                    and LLVMEmitter._float_literal_only(expr.then_block)
                    and LLVMEmitter._float_literal_only(expr.else_block))
        if isinstance(expr, rast.Match):
            return all(LLVMEmitter._float_literal_only(arm.body) for arm in expr.arms)
        return False

    def _f64_into_f32_slot(self, val: ir.Value, target_type: ir.Type,
                           at: Optional[rast.Expr]) -> ir.Value:
        """An f64 value landing in an f32 slot (LANGUAGE_SPEC §7.5 "Float
        narrowing", LARB R70, AGAST #3802): a let/var initialiser, an
        assignment, an argument, a return, a field, an array element.  Only a
        float literal or a constant expression of them narrows silently;
        anything else is an error asking for `as f32`, as an inexact integer
        into a float is (#2945)."""
        src = at
        if src is None:
            origin = self._value_origin.get(id(val))
            if origin is not None and origin[0] is val:
                src = origin[1]
        if src is None or self._float_literal_only(src):
            return self.builder.fptrunc(val, target_type)
        raise EmitError(float_rules.f64_into_f32(),
                        self._value_span(src))

    def _pin_arm_unsigned(self, val) -> None:
        """Record match arm value `val`'s signedness while its bindings are
        in scope (AGAST #3332), for _merge_arms_at_float to convert it by."""
        if not isinstance(getattr(val, 'type', None), ir.IntType):
            return
        origin = self._value_origin.get(id(val))
        if origin is None or origin[0] is not val:
            return
        unsigned = self._int_shape(origin[1], val.type.width < 64)[1]
        self._arm_unsigned[id(val)] = (val, unsigned)

    def _origin_unsigned(self, val: ir.Value, src: rast.Expr) -> bool:
        """Is integer `val`, from expression `src`, unsigned? A match arm's
        value takes what _pin_arm_unsigned read in the arm: by the merge, a
        payload binding's type has gone out of scope."""
        pinned = self._arm_unsigned.get(id(val))
        if pinned is not None and pinned[0] is val:
            return pinned[1]
        return self._int_shape(src, val.type.width < 64)[1]

    def _int_source_unsigned(self, val: ir.Value, at: Optional[rast.Expr]) -> bool:
        """Is integer `val`, about to widen into a wider slot, unsigned (AGAST
        #3085)? Asked of `at`, the expression it came from, or failing that of
        the expression _emit_expr recorded for it, as _int_into_float_slot
        does: a caller converting a value it didn't just emit (an operand, a
        tuple element) passes no `at`. An unknown source is signed."""
        src = at
        if src is None:
            origin = self._value_origin.get(id(val))
            if origin is not None and origin[0] is val:
                src = origin[1]
        if src is None:
            return False
        return self._int_shape(src, val.type.width < 64)[1]

    def _convert_type(self, val: ir.Value, target_type: ir.Type,
                      at: Optional[rast.Expr] = None, arg: bool = False) -> ir.Value:
        """Convert a value to the target type if needed. `at` is the expression
        it came from, for callers that emit several before converting any: one
        SSA value can be two arguments (`s.m(n, n)`). `arg`: `val` is a call
        argument, whose pointer is held to LARB R71."""
        if val.type == target_type:
            return val
        self._check_bool_slot(val, target_type, at)

        # Floating-point conversions: f32 widens silently; f64 narrows only
        # from a literal (LANGUAGE_SPEC §7.5 "Float narrowing").
        if isinstance(val.type, ir.FloatType) and isinstance(target_type, ir.DoubleType):
            return self.builder.fpext(val, target_type)
        if isinstance(val.type, ir.DoubleType) and isinstance(target_type, ir.FloatType):
            return self._f64_into_f32_slot(val, target_type, at)

        # Integer -> floating-point: only where exact, by the source's
        # signedness (LANGUAGE_SPEC §7.5).
        if isinstance(val.type, ir.IntType) and isinstance(target_type, (ir.FloatType, ir.DoubleType)):
            return self._int_into_float_slot(val, target_type, at)
        if isinstance(val.type, (ir.FloatType, ir.DoubleType)) and isinstance(target_type, ir.IntType):
            return self.builder.fptosi(val, target_type)

        # Integer conversions
        if isinstance(val.type, ir.IntType) and isinstance(target_type, ir.IntType):
            if val.type.width < target_type.width:
                # zext for i1 (boolean) to preserve 0/1 and for an unsigned
                # source (`let w: i64 = x` with x: u8 = 200 was
                # sext'd to -56); sext for a signed one.
                if val.type.width == 1 or self._int_source_unsigned(val, at):
                    return self.builder.zext(val, target_type)
                return self.builder.sext(val, target_type)
            elif val.type.width > target_type.width:
                pending = self._assign_narrowing
                if pending is not None and pending[0] is val:
                    self._check_slot_narrowing(pending[1], val, target_type,
                                               pending[2], pending[3], "assign",
                                               at=pending[4])
                return self.builder.trunc(val, target_type)

        # Pointer to integer
        if isinstance(val.type, ir.PointerType) and isinstance(target_type, ir.IntType):
            return self.builder.ptrtoint(val, target_type)

        # Integer to pointer
        if isinstance(val.type, ir.IntType) and isinstance(target_type, ir.PointerType):
            return self.builder.inttoptr(val, target_type)

        # Pointer to pointer (bitcast). At a call argument only what LARB R71
        # allows: a `*u8` of any pointer, or any pointer of a `*u8` (the same
        # pointee returned above). Any other pointer goes to the call as it
        # is, and llvmlite's mismatch is the located "argument N of `f`
        # has the wrong type". A fn pointer into a fn pointer
        # isn't R71's: a procedure is emitted `i32 (..)` for a `fn(..)`'s void.
        if isinstance(val.type, ir.PointerType) and isinstance(target_type, ir.PointerType):
            byte_ptr = self.i8.as_pointer()
            if (arg and val.type != byte_ptr and target_type != byte_ptr
                    and not (isinstance(val.type.pointee, ir.FunctionType)
                             and isinstance(target_type.pointee, ir.FunctionType))):
                return val
            return self.builder.bitcast(val, target_type)

        # Auto-deref when a value type is expected and we have a pointer to that value.
        # Helps at call sites that pass `@x` where `T` is expected.
        if isinstance(val.type, ir.PointerType) and not isinstance(target_type, ir.PointerType):
            if val.type.pointee == target_type:
                return self.builder.load(val)

        # `[N x T1]` to `[N x T2]` isn't a conversion (LARB R5). A literal was
        # built at its slot's type, and the checker refused anything else it
        # could name, so this is what it couldn't.
        if (isinstance(val.type, ir.ArrayType) and isinstance(target_type, ir.ArrayType)
                and val.type.count == target_type.count):
            raise EmitError(array_rules.ELEMENT_MISMATCH,
                            self._value_span(at) if at is not None else None)

        # Struct/tuple conversion: {T1, T2, ...} to {U1, U2, ...}
        # Both LiteralStructType (tuples) and IdentifiedStructType (named structs)
        if isinstance(val.type, ir.LiteralStructType) and isinstance(target_type, ir.LiteralStructType):
            if len(val.type.elements) == len(target_type.elements):
                # Convert element by element
                result = ir.Constant(target_type, ir.Undefined)
                for i in range(len(val.type.elements)):
                    elem = self.builder.extract_value(val, i)
                    converted_elem = self._convert_type(elem, target_type.elements[i])
                    result = self.builder.insert_value(result, converted_elem, i)
                return result

        # No int -> single-field struct wrap: nothing converts to a struct
        # (LARB R47, LANGUAGE_SPEC §9.2). The int reaches the
        # call unconverted and is "argument N of `f` has the wrong type".

        # Span-shape conversions: target is `{ *T, i64 }` and source is an
        # array value, a pointer-to-array, or a pointer-to-Vec-like struct.
        # These support auto-borrow coercion at call sites, e.g.:
        #   - `[N]u8`      -> Span<u8>  (materialize to stack, take ptr+len)
        #   - `*[N]u8`     -> Span<u8>  (decay to pointer, embed length)
        #   - `*Vec<u8>`   -> Span<u8>  (project data/len fields)
        if isinstance(target_type, ir.BaseStructType):
            elems = target_type.elements
            if (len(elems) == 2
                    and isinstance(elems[0], ir.PointerType)
                    and elems[1] == self.i64):
                target_elem_ty = elems[0].pointee
                # Array value -> Span: store to a temp, then take ptr+len.
                if isinstance(val.type, ir.ArrayType) and val.type.element == target_elem_ty:
                    temp_arr = self._alloca_in_entry_block(val.type, "span.arr")
                    self.builder.store(val, temp_arr)
                    zero = ir.Constant(self.i32, 0)
                    ptr = self.builder.gep(temp_arr, [zero, zero])
                    length = ir.Constant(self.i64, val.type.count)
                    span = self.builder.insert_value(ir.Constant(target_type, ir.Undefined), ptr, 0)
                    span = self.builder.insert_value(span, length, 1)
                    return span
                # Pointer to array -> Span.
                if isinstance(val.type, ir.PointerType) and isinstance(val.type.pointee, ir.ArrayType):
                    arr_ty = val.type.pointee
                    if arr_ty.element == target_elem_ty:
                        zero = ir.Constant(self.i32, 0)
                        ptr = self.builder.gep(val, [zero, zero])
                        length = ir.Constant(self.i64, arr_ty.count)
                        span = self.builder.insert_value(ir.Constant(target_type, ir.Undefined), ptr, 0)
                        span = self.builder.insert_value(span, length, 1)
                        return span
                # Pointer to Vec-like struct { *T, i64, ... } -> Span projection.
                if isinstance(val.type, ir.PointerType) and isinstance(val.type.pointee, ir.BaseStructType):
                    src_elems = val.type.pointee.elements
                    if (src_elems is not None
                            and len(src_elems) >= 2
                            and isinstance(src_elems[0], ir.PointerType)
                            and src_elems[0].pointee == target_elem_ty
                            and isinstance(src_elems[1], ir.IntType)):
                        zero = ir.Constant(self.i32, 0)
                        data_ptr_ptr = self.builder.gep(val, [zero, ir.Constant(self.i32, 0)])
                        len_ptr = self.builder.gep(val, [zero, ir.Constant(self.i32, 1)])
                        data_ptr = self.builder.load(data_ptr_ptr)
                        length = self.builder.load(len_ptr)
                        if length.type != self.i64:
                            length = self._convert_type(length, self.i64)
                        span = self.builder.insert_value(ir.Constant(target_type, ir.Undefined), data_ptr, 0)
                        span = self.builder.insert_value(span, length, 1)
                        return span

        return val

    @staticmethod
    def _is_aggregate(ty: ir.Type) -> bool:
        return isinstance(ty, (ir.BaseStructType, ir.ArrayType))

    @staticmethod
    def _is_scalar(ty: ir.Type) -> bool:
        return isinstance(ty, (ir.IntType, ir.FloatType, ir.DoubleType))

    @staticmethod
    def _has_interp_placeholder(s: str) -> bool:
        """Would this text have interpolated, had it been a plain string?

        AGAST #1374. Mirrors the lexer's rule in `_lex_string` (lexer.py:206):
        a `{` starts interpolation only when a matching `}` follows, and `{{`
        is an escaped literal brace. Reproducing the lexer's rule rather than
        inventing one matters in both directions -- a stricter test would
        reject c-strings that `"..."` would have left alone, and a looser one
        would miss the defect it exists to catch.

        This runs on the token VALUE, not on source text, so the lexer's
        stop-at-closing-quote has no analogue here. `{{` is NOT collapsed in a
        c-string -- only `_lex_string` does that -- so it survives to be seen.
        """
        i, n = 0, len(s)
        while i < n:
            if s[i] == '{':
                if i + 1 < n and s[i + 1] == '{':
                    i += 2          # escaped brace, not a placeholder
                    continue
                depth, j = 1, i + 1
                while j < n:
                    if s[j] == '{':
                        depth += 1
                    elif s[j] == '}':
                        depth -= 1
                        if depth == 0:
                            return True
                    j += 1
            i += 1
        return False

    # Ring operations folded by `_const_int_value`: their low bits do not
    # depend on the width the intermediate was computed at, so the folded
    # value truncated to the declared width is exactly what the generated
    # code produces, even if an intermediate wrapped. `/`, `%` and `>>` are
    # NOT ring operations and are folded separately, under stricter guards.
    _RING_FOLD_OPS = {
        '+': lambda a, b: a + b,
        '-': lambda a, b: a - b,
        '*': lambda a, b: a * b,
        '&': lambda a, b: a & b,
        '|': lambda a, b: a | b,
        '^': lambda a, b: a ^ b,
    }

    def _const_int_value(self, expr, whole: bool = False) -> Optional[int]:
        """Exact value of a compile-time integer expression, or None.

        AGAST #1393. Used only to decide whether a narrowing is provably
        lossless, so every case must be sound: None means "not proven", which
        makes the caller demand an explicit `as`.

        A named constant narrower than 64 bits is accepted only when it is the
        WHOLE initialiser (`whole=True`). Inside an expression it would be
        computed at its own width -- `A + A` with `A: u8 = 200` wraps before
        any widening -- so its exact value would not be the generated one.
        """
        if isinstance(expr, rast.IntLit):
            return expr.value
        if isinstance(expr, rast.Grouped):
            return self._const_int_value(expr.expr, whole)
        if isinstance(expr, rast.Ident):
            # Same precedence as emission: constants shadow locals.
            entry = self.constants.get(expr.name)
            if entry is None:
                return None
            value, ty = entry
            if not isinstance(value, int) or not isinstance(ty, ir.IntType):
                return None
            if ty.width < 64 and not whole:
                return None
            return value
        if isinstance(expr, rast.UnaryOp) and expr.op in ('-', '~'):
            inner = self._const_int_value(expr.operand)
            if inner is None:
                return None
            return -inner if expr.op == '-' else ~inner
        if isinstance(expr, rast.BinOp):
            left = self._const_int_value(expr.left)
            right = self._const_int_value(expr.right)
            if left is None or right is None:
                return None
            if expr.op == '<<':
                # A shift of 64 or more is poison in LLVM, not 0.
                return left << right if 0 <= right < 64 else None
            if expr.op in ('>>', '/', '%'):
                # Operands here are computed at 64 bits (see the Ident case),
                # and these results depend on the operand VALUES, not only on
                # their low bits. They equal the exact values only when both
                # lie in [0, 2^63): then signed and unsigned forms (ashr/lshr,
                # sdiv/udiv, srem/urem) agree, and no intermediate wrapped.
                # `(1 << 62) * 4 >> 60` is 16 exactly but 0 at runtime.
                if not (0 <= left < (1 << 63) and 0 <= right < (1 << 63)):
                    return None
                if expr.op == '>>':
                    return left >> right if right < 64 else None
                if right == 0:
                    return None
                return left // right if expr.op == '/' else left % right
            fold = self._RING_FOLD_OPS.get(expr.op)
            return fold(left, right) if fold else None
        return None

    def _provable_int_range(self, expr, whole: bool = False):
        """(lo, hi) bounding every value `expr` can produce, or None.

        AGAST #1393. Deliberately small -- exactly the shapes the corpus sweep
        found to be lossless in practice:

          * a compile-time constant           -> (v, v)
          * `e & K` with constant K >= 0      -> (0, K), either operand order
          * `if`/`match` whose every arm has a range -> their union

        No reasoning about comparisons, loop bounds or variables. Widening
        this is a language decision, pinned by test_implicit_narrowing.py.
        """
        value = self._const_int_value(expr, whole)
        if value is not None:
            return (value, value)
        if isinstance(expr, rast.Grouped):
            return self._provable_int_range(expr.expr)
        if isinstance(expr, rast.BinOp) and expr.op == '&':
            masks = [k for k in (self._const_int_value(expr.left),
                                 self._const_int_value(expr.right))
                     if k is not None and k >= 0]
            if masks:
                return (0, min(masks))
            return None
        if isinstance(expr, rast.Block):
            return self._provable_int_range(expr.expr) if expr.expr is not None else None
        if isinstance(expr, rast.If):
            if expr.else_block is None:
                return None
            arms = [expr.then_block, expr.else_block]
        elif isinstance(expr, rast.Match):
            arms = [arm.body for arm in expr.arms]
        else:
            return None
        # An arm that leaves (return/break/continue) yields no value to fit:
        # `let n: i32 = if c then 2 else return 40` is provable.
        ranges = [self._provable_int_range(arm) for arm in arms
                  if not arm_diverges(arm)]
        if not ranges or any(r is None for r in ranges):
            return None
        return (min(r[0] for r in ranges), max(r[1] for r in ranges))

    def _check_implicit_narrowing(self, stmt, src_ty: ir.Type,
                                  declared_ty: ir.Type,
                                  val: Optional[ir.Value] = None) -> None:
        """Reject `let n: i32 = <i64 expr>` unless it provably loses no bits.

        AGAST #1393, the decision taken in #1364: implicit narrowing is an
        error and an explicit `as T` is required. Refined 2026-09-24 so that
        narrowings the compiler can PROVE lossless stay legal (see
        `_provable_int_range`): of the 35 sites a 115-package sweep found,
        28 were such constants and masks, and demanding `as` on them would
        have taught people to cast reflexively -- the habit that hides the
        one real defect the sweep found (#1443).

        `src_ty` must be the initialiser's type BEFORE `_convert_type`; after
        it the truncation has already happened and the narrowing is
        invisible. An explicit `as T` needs no special case: the Cast has
        already produced the declared width, so nothing narrows here.
        """
        declared = getattr(stmt, "type", None)
        src_name = self._unproven_narrowing(getattr(stmt, "value", None), src_ty,
                                            declared_ty, declared, val)
        if src_name is None:
            return
        declared_name = self._format_ritz_type(declared)
        raise EmitError(
            f"implicit narrowing: `{stmt.name}` is declared `{declared_name}` "
            f"but its initialiser has type `{src_name}`, and the compiler "
            f"cannot prove the value fits. Write `<expr> as {declared_name}` "
            f"if truncation is intended, or declare `{stmt.name}` as "
            f"`{src_name}`",
            getattr(stmt, "span", None),
        )

    def _note_int_merge(self, phi: ir.Value, arms) -> None:
        """Remember integer phi `phi`'s arms as they were before the merge
        widened them, for `_arms_fit` (#1444). Every integer merge, not only
        one that widened an arm: `else if` nests one merge in another, and
        `if a then 1 else 0` has no narrower arm, yet as an arm of an outer
        merge it must still be judged arm by arm."""
        if isinstance(phi.type, ir.IntType):
            self._int_merges[id(phi)] = (phi, list(arms))

    @staticmethod
    def _int_const_arm(arm) -> Optional[int]:
        """The signed value of a constant merge arm, else None (#1444).

        A literal is an `ir.Constant`; `-1` and `0 - 1` are emitted as an
        unfolded `sub C1, C2`, which is just as constant (§7.5: "a constant
        expression that fits").
        """
        if (isinstance(arm, ir.Instruction) and arm.opname == 'sub'
                and len(arm.operands) == 2):
            a, b = (LLVMEmitter._int_const_arm(o) for o in arm.operands)
            if a is None or b is None:
                return None
            v = (a - b) & ((1 << arm.type.width) - 1)
        elif isinstance(arm, ir.Constant) and isinstance(arm.constant, int):
            v = arm.constant
        else:
            return None
        if v >= 1 << (arm.type.width - 1):
            v -= 1 << arm.type.width     # llvmlite may hold it unsigned
        return v

    def _forget_int_merge(self, val: Optional[ir.Value]) -> None:
        """A `let` has bound merge `val` to a name: from here on it is that
        name's type, not its arms (§7.5, AGAST #1688). An immutable `let`
        keeps the phi itself as the name's value, so without this `_arms_fit`
        found it by identity wherever the name was read, and judged `let a =
        if c then x else 0` / `let n: i32 = a` lossless where `var a` was not."""
        if val is not None:
            self._int_merges.pop(id(val), None)

    def _arms_fit(self, val: Optional[ir.Value], width: int, signs) -> bool:
        """Is `val` an if/match merge each of whose arms fits `width` bits?

        #1444. A merge is as wide as its widest arm, and an integer-literal
        arm is an `i64`, so `if n <= 1 then 1 else n` (n: i32) is an i64 phi.
        Narrowing it back to the `i32` it came from loses nothing: an arm no
        wider than the slot was only extended, and a constant arm is checked
        by value. Judged on the arms as emitted, not on inferred types.
        """
        entry = self._int_merges.get(id(val)) if val is not None else None
        if entry is None or entry[0] is not val:
            return False
        for arm in entry[1]:
            v = self._int_const_arm(arm)
            if v is not None:
                if not any(self._int_literal_fits(v, width, u) for u in signs):
                    return False
            elif not (isinstance(getattr(arm, 'type', None), ir.IntType)
                      and (arm.type.width <= width or self._arms_fit(arm, width, signs))):
                return False
        return True

    def _unproven_narrowing(self, value, src_ty: ir.Type, declared_ty: ir.Type,
                            declared, val: Optional[ir.Value] = None) -> Optional[str]:
        """The source type's name if `value` narrows and might lose bits.
        `val` is its emitted value, if the caller has it, for `_arms_fit`."""
        if not (isinstance(src_ty, ir.IntType) and isinstance(declared_ty, ir.IntType)):
            return None
        if src_ty.width <= declared_ty.width or declared_ty.width == 1:
            return None
        # A slot whose Ritz type is unknown (None) has no known signedness:
        # a value fitting it either way is not a narrowing anyone can show.
        signs = ((False, True) if declared is None
                 else (self._is_unsigned_type(declared),))
        rng = self._provable_int_range(value, whole=True)
        if rng is not None:
            lo, hi = rng
            if any(self._int_literal_fits(lo, declared_ty.width, unsigned)
                   and self._int_literal_fits(hi, declared_ty.width, unsigned)
                   for unsigned in signs):
                return None
        if self._arms_fit(val, declared_ty.width, signs):
            return None
        src_name = None
        try:
            inferred = self._infer_ritz_type(value)
            if isinstance(inferred, rast.NamedType) and inferred.name in self._INT_TYPE_WIDTHS:
                src_name = inferred.name
        except Exception:
            src_name = None
        if src_name is None or self._INT_TYPE_WIDTHS.get(src_name) != src_ty.width:
            src_name = f"i{src_ty.width}"
        return src_name

    def _expect_assign_narrowing(self, target: rast.Expr, value: rast.Expr,
                                 val: ir.Value, lowered_let: Optional[str] = None,
                                 at: Optional[rast.Span] = None,
                                 lowered_return: Optional[str] = None) -> None:
        """Arm section 7.5 for the store of assigned value `val` (#1444).

        An assignment stores through one of a dozen routes (a name, a global,
        an element, a field, `*p`, ...), each converting `val` to its own slot
        type. Rather than repeat the check in each, `_convert_type` runs it
        when it truncates this very value, whichever route stores it.
        """
        try:
            slot = self._infer_ritz_type(target)
        except Exception:
            slot = None
        # An async fn's `let v: T = await e` is a store into `*self.v`: the
        # user wrote `v`, at the `let`, and the value has no position.
        # An async fn's `return e` is a store into `*self.__result`: the user
        # wrote a return, so say what `_check_return_narrowing` says.
        place = lowered_let if lowered_let is not None else self._place_text(target)
        if lowered_return is not None:
            what = f"`{lowered_return}` returns `{{t}}`"
        elif place is not None:
            what = f"`{place}` is `{{t}}`"
        else:
            what = "the place assigned is `{t}`"
        self._assign_narrowing = (val, value, slot, what, at if lowered_let else None)

    @classmethod
    def _place_text(cls, expr: rast.Expr) -> Optional[str]:
        """`p.x`, `a[..]`, `*p`: a short name for an assigned place."""
        if isinstance(expr, rast.Ident):
            return expr.name
        if isinstance(expr, rast.Grouped):
            inner = cls._place_text(expr.expr)
            return f"({inner})" if inner is not None else None
        if isinstance(expr, rast.Field):
            inner = cls._place_text(expr.expr)
            return f"{inner}.{expr.field}" if inner is not None else None
        if isinstance(expr, rast.Index):
            inner = cls._place_text(expr.expr)
            return f"{inner}[..]" if inner is not None else None
        if isinstance(expr, rast.UnaryOp) and expr.op == '*':
            inner = cls._place_text(expr.operand)
            return f"*{inner}" if inner is not None else None
        return None

    def _check_arg_narrowing(self, arg: rast.Expr, val: ir.Value,
                             param_ty: ir.Type, param: Optional[rast.Type],
                             callee: str, index: int) -> None:
        """Section 7.5 for argument `index` (0-based) of a call (#1444)."""
        name = callee.partition('$')[0]
        self._check_slot_narrowing(
            arg, val, param_ty, param,
            f"argument {index + 1} of `{name}` is `{{t}}`", "arg")

    def _check_return_narrowing(self, value: rast.Expr, val: ir.Value,
                                ret_type: ir.Type, ret_ritz: Optional[rast.Type]) -> None:
        """Section 7.5 for a `return` or a fn's tail value (#1444)."""
        fn_def = self.current_fn_def
        if self._is_procedure(fn_def):
            return      # a procedure's tail is evaluated for effect, not returned
        if getattr(fn_def, 'is_async_poll', False):
            return      # PollAbi's bool answer (R78); the async fn's result is
                        # judged at its `__result` store
        name = getattr(fn_def, 'name', None)
        what = f"`{name}` returns `{{t}}`" if name else "this fn returns `{t}`"
        self._check_slot_narrowing(value, val, ret_type, ret_ritz, what, "return")

    def _check_slot_narrowing(self, value: rast.Expr, val: ir.Value,
                              slot_ty: ir.Type, slot: Optional[rast.Type],
                              what: str, kind: str = "",
                              at: Optional[rast.Span] = None) -> None:
        """Section 7.5 for an assignment, a call argument or a return (#1444).

        `what` names the slot with a `{t}` for its type: "`n` is `{t}`",
        "argument 2 of `take` is `{t}`", "`r` returns `{t}`". `slot` is its
        Ritz type, for signedness; None when unknown, which accepts a
        constant fitting either signedness. `val` is the value as emitted,
        before `_convert_type`, as for `_check_implicit_narrowing`.
        """
        src_ty = getattr(val, 'type', None)
        if (slot is not None and isinstance(slot_ty, ir.IntType)
                and self._slot_width(slot) not in (None, slot_ty.width)):
            slot = None     # e.g. a closure's `return`, not its enclosing fn's
        src_name = self._unproven_narrowing(value, src_ty, slot_ty, slot, val)
        if src_name is None:
            return
        slot_name = (self._format_ritz_type(slot) if slot is not None
                     else f"i{slot_ty.width}")
        probe = os.environ.get("RITZ_NARROWPROBE")
        if probe:
            span = self._value_span(value)
            try:
                text = open(span.file).read().splitlines()[span.line - 1].strip()
            except Exception:
                text = "?"
            with open(probe, "a") as fh:
                fh.write(f"{kind}\t{span!r}\t{src_name}\t{slot_name}\t"
                         f"{self._probe_literal_artifact(value, slot_ty.width)}\t"
                         f"{getattr(self.current_fn_def, 'name', '?')}\t{text}\n")
            return
        raise EmitError(
            f"implicit narrowing: {what.format(t=slot_name)} but this value has "
            f"type `{src_name}`, and the compiler cannot prove the value fits. "
            f"Write `<expr> as {slot_name}` if truncation is intended",
            at if at is not None else self._value_span(value),
        )

    def _probe_literal_artifact(self, value, width: int) -> str:
        """PROBE ONLY (#1444): is the wide type only from a literal operand?"""
        leaves, stack = [], [value]
        while stack:
            e = stack.pop()
            if isinstance(e, rast.Grouped):
                stack.append(e.expr)
            elif isinstance(e, rast.BinOp):
                stack += [e.left, e.right]
            elif isinstance(e, rast.UnaryOp) and e.op in ('-', '~'):
                stack.append(e.operand)
            else:
                leaves.append(e)
        if not any(isinstance(e, rast.IntLit) for e in leaves):
            return "real"
        for e in leaves:
            if isinstance(e, rast.IntLit):
                continue
            try:
                t = self._infer_ritz_type(e)
            except Exception:
                return "real"
            if not (isinstance(t, rast.NamedType)
                    and self._INT_TYPE_WIDTHS.get(t.name, 99) <= width):
                return "real"
        return "literal"

    def _slot_width(self, slot: rast.Type) -> Optional[int]:
        """The integer width of Ritz type `slot`, or None if not an integer."""
        try:
            ty = self._ritz_type_to_llvm(slot)
        except Exception:
            return None
        return ty.width if isinstance(ty, ir.IntType) else None

    def _check_element_narrowing(self, element: rast.Expr, src_ty: ir.Type,
                                 declared_ty: ir.Type, declared: rast.Type) -> None:
        """Section 7.5 for one array element: `[1, k]` into `[2]u8` (#2341)."""
        src_name = self._unproven_narrowing(element, src_ty, declared_ty, declared)
        if src_name is None:
            return
        declared_name = self._format_ritz_type(declared)
        raise EmitError(
            f"implicit narrowing: this element of a `{declared_name}` array has "
            f"type `{src_name}`, and the compiler cannot prove the value fits. "
            f"Write `<expr> as {declared_name}` if truncation is intended",
            self._value_span(element),
        )

    def _check_initialiser_has_value(self, stmt, val) -> None:
        """Reject a typed `let`/`var` whose initialiser yielded no value.

        A match whose live arms have irreconcilable types yields a NoValue
        (#1321). Read as a value it died with a raw `'_Undefined' object has
        no attribute 'type'` (#1357, #2027). A pointer or bool arm next to a
        float arm under a float annotation lands here too (#2027, #2093).
        Reported at the `let`, naming its annotation: a consumer with no
        annotation reports the NoValue at its match instead (#1357).
        """
        if not has_no_value(val):
            return
        raise EmitError(
            f"`{stmt.name}` is declared `{self._format_ritz_type(stmt.type)}` "
            f"but its initialiser has no single value type: its match / if "
            f"arms yield values that cannot be merged at that type",
            getattr(stmt, "span", None),
        )

    def _check_let_annotation(self, stmt, val: ir.Value, declared_ty: ir.Type) -> None:
        """Reject `let x: T = expr` where expr cannot possibly be a T.

        AGAST #1364.  _convert_type ends in a bare `return val`: when it does
        not know how to convert, it hands the value back unchanged.  LetStmt
        then filed the DECLARED type against a value that did not have it, so
        the annotation was discarded and the eventual error surfaced a line or
        two later naming a type the programmer never wrote.  ritz0's type
        checker (then behind `--check-types`) didn't see it, so emission was
        the first pass that could notice.

        Scope is deliberately the irreconcilable case only -- a scalar
        annotation on an aggregate value, or the reverse.  Implicit NARROWING
        (`let n: i32 = <i64>`, which truncates silently) is untouched: whether
        that stays legal is an open language question in #1364, not something
        to settle inside a bug fix.

        The check must not simply compare LLVM types.  _convert_type returns a
        value of a deliberately different type in several cases the compiler
        depends on -- see the controls in test_let_annotation_mismatch.py --
        so it asks the narrower question: is one side an aggregate and the
        other a scalar?
        """
        actual = val.type
        if actual == declared_ty:
            return
        if not ((self._is_aggregate(actual) and self._is_scalar(declared_ty))
                or (self._is_scalar(actual) and self._is_aggregate(declared_ty))):
            return
        # `let r: i32 = g()` for an async g is the missing
        # `await`; naming only the internal future kept 53/54/55_async on the
        # known-failures list as "unmigrated async" for months.
        call = stmt.value
        if (isinstance(call, rast.Call) and isinstance(call.func, rast.Ident)
                and call.func.name in self.async_functions
                and call.func.name not in self.locals):
            raise EmitError(
                let_rules.async_call_without_await(
                    stmt.name, self._format_ritz_type(stmt.type), call.func.name),
                getattr(stmt, "span", None),
            )
        found = self._type_spelling(str(actual), self._infer_ritz_type(stmt.value, val))
        raise EmitError(
            let_rules.initialiser_type(stmt.name, self._format_ritz_type(stmt.type), found),
            getattr(stmt, "span", None),
        )

    def _reject_async_method_into(self, stmt) -> None:
        """Refuse `let v: T = recv.m(..)` for an async `m`: the call is the
        method's future, so the binding is missing an `await` (§16.2)."""
        call = stmt.value
        while isinstance(call, rast.Grouped):
            call = call.expr
        if (stmt.type is None or not isinstance(call, rast.MethodCall)
                or self._async_method_symbol(call) is None):
            return
        in_poll = getattr(self.current_fn_def, 'is_async_poll', False)
        path = future_rules.receiver_path(call.expr, in_poll)
        called = f"{path}.{call.method}" if path is not None else call.method
        raise EmitError(
            let_rules.async_call_without_await(
                stmt.name, self._format_ritz_type(stmt.type), called),
            getattr(stmt, "span", None))

    def _reject_another_struct(self, stmt, val: ir.Value, declared_ty: ir.Type) -> None:
        """Refuse `let d: D = c` / `var d: D = c` where `c` is a struct of another type.

        AGAST #2293.  _convert_type hands a struct of another type back
        unchanged, so a `let` kept `d` a `C` under its `D` annotation: only a
        later `d.a` failed ("Unknown field 'a' in struct 'C'"), and a body that
        read no `D` field ran.  A `c:& C` parameter reads as its pointer here,
        so a pointer to a struct counts as the struct it points at.  Checked
        before conversion, at the binding, with the message ritz1 gives
        (ritz1/src/let_check.ritz).
        """
        pair = self._another_struct_pair(val, declared_ty)
        if pair is not None:
            raise EmitError(let_rules.another_struct(stmt.name, *pair),
                            getattr(stmt, "span", None))

    def _another_struct_pair(self, val: ir.Value, declared_ty: ir.Type):
        """(declared, actual) struct names when `val` is a struct of another type
        than `declared_ty`, else None (AGAST #2293, #3293)."""
        if has_no_value(val) or not isinstance(declared_ty, ir.IdentifiedStructType):
            return None
        actual = val.type
        lent = isinstance(actual, ir.PointerType) and isinstance(actual.pointee, ir.IdentifiedStructType)
        if lent:
            actual = actual.pointee
        if not isinstance(actual, ir.IdentifiedStructType) or actual == declared_ty:
            return None
        names = self._named_aggregates()
        declared, found = names.get(declared_ty), names.get(actual)
        if declared is None or found is None or declared == found:
            return None
        if lent and declared.startswith('Span$') and found.startswith('Vec$'):
            return None     # `@v` is a view of its elements (§13); _convert_type builds it
        return declared, found

    def _reject_another_struct_return(self, val: ir.Value, ret_type: ir.Type, span) -> None:
        """Refuse `return c` / a tail `c` of a struct of another type (AGAST #3293).

        _convert_type hands it back unchanged, so `ret %C` in a `-> D` fn
        reached clang, unlocated.  `span` is the `return`, or the tail value.
        Same rule and wording as _reject_another_struct (ritz1/src/let_check.ritz).
        """
        pair = self._another_struct_pair(val, ret_type)
        if pair is not None:
            raise EmitError(let_rules.another_struct_return(*pair), span)

    def _format_ritz_type(self, ty: rast.Type) -> str:
        """Source spelling of a declared type, for diagnostics: a named type
        by its name (an instance by its mangled one, `Span$i32`, as ritz1
        names it), a pointer, reference or array by its parts."""
        return let_rules.type_spelling(ty)

    _LLVM_SCALAR_SPELLING = {"i1": "bool", "double": "f64", "float": "f32"}

    def _type_spelling(self, llvm_text: str, ritz_ty: Optional[rast.Type] = None) -> str:
        """The type LLVM spells `llvm_text` (`%"struct.m.P"`, `i8**`), as
        Ritz source does (`P`, `**i8`).  `ritz_ty`, the Ritz type the value
        or slot was given, wins when it lowers to `llvm_text`: an LLVM
        integer has no sign, so only it can say `u64` or `*u8`."""
        llvm_text = llvm_text.strip()
        if ritz_ty is not None:
            try:
                if str(self._ritz_type_to_llvm(ritz_ty)) == llvm_text:
                    return self._format_ritz_type(ritz_ty)
            except (EmitError, InternalError):
                pass
        by_llvm = {str(ty): name for ty, name in self._named_aggregates().items()}
        return self._llvm_spelling(llvm_text, by_llvm)

    @classmethod
    def _llvm_spelling(cls, text: str, by_llvm: Dict[str, str]) -> str:
        """`text`, an LLVM type, spelled as Ritz source spells it: `[2 x
        i32]**` is `**[2]i32`, `{i32, i64}` the tuple `(i32, i64)`, and a
        struct or enum its name in `by_llvm`.  What has no Ritz spelling
        stays as LLVM wrote it."""
        text = text.strip()
        if text in by_llvm:
            return by_llvm[text]
        if text.endswith("*"):
            return "*" + cls._llvm_spelling(text[:-1], by_llvm)
        array = re.fullmatch(r"\[(\d+) x (.+)\]", text)
        if array:
            return f"[{array[1]}]{cls._llvm_spelling(array[2], by_llvm)}"
        if text.startswith("{") and text.endswith("}"):
            parts = cls._top_level_split(text[1:-1])
            return "(" + ", ".join(cls._llvm_spelling(p, by_llvm) for p in parts) + ")"
        return cls._LLVM_SCALAR_SPELLING.get(text, text)

    @staticmethod
    def _top_level_split(text: str) -> List[str]:
        """`text` split at the commas outside any brackets or quotes."""
        parts, depth, quoted, start = [], 0, False, 0
        for i, ch in enumerate(text):
            if ch == '"':
                quoted = not quoted
            elif not quoted and ch in "[{(<":
                depth += 1
            elif not quoted and ch in "]})>":
                depth -= 1
            elif not quoted and depth == 0 and ch == ",":
                parts.append(text[start:i])
                start = i + 1
        parts.append(text[start:])
        return parts

    def _vec_elem_type(self, ty: Optional[rast.Type]) -> Optional[rast.Type]:
        """Element type of a `Vec<T>` / mangled `Vec$T` type, else None.

        A plain scalar suffix (`Vec$u8`) maps straight back.  Any other suffix
        (`Vec$T`, `Vec$ptr_u8`) isn't reversible from the name, so the element
        is read off the instantiated struct's `data: *T` field.  A struct field
        `ts: Vec<T>` is stored as `Vec$T`, and without this `o.ts[i]` had no
        type: `o.ts[i].edges` then wasn't seen as a Vec and ritz0 crashed,
        "Cannot index type: Vec$E" (AGAST #2567).
        """
        if not isinstance(ty, rast.NamedType):
            return None
        if ty.name == 'Vec' and ty.args:
            return ty.args[0]
        if ty.name.startswith('Vec$'):
            suffix = ty.name[4:]
            if suffix in ('u8', 'u16', 'u32', 'u64', 'i8', 'i16', 'i32',
                          'i64', 'f32', 'f64', 'bool'):
                return rast.NamedType(ty.span, suffix, [])
            for fname, ftype in self.struct_fields.get(ty.name, ()):
                if fname == 'data' and isinstance(ftype, rast.PtrType):
                    return ftype.inner
        return None

    _INT_ARITH_OPS = ('+', '-', '*', '/', '%', '&', '|', '^', '<<', '>>')

    def _is_unsigned_type(self, ty: rast.Type) -> bool:
        """Check if a Ritz type is unsigned.

        An alias is its target (#3695): `type NodeId = u32` is unsigned, so a
        NodeId sign-extends nowhere and a u32 literal fits it.
        """
        if isinstance(ty, rast.NamedType) and not ty.args and ty.name in self.type_aliases:
            ty = resolve_alias_in(ty, self.type_aliases)
        if isinstance(ty, rast.NamedType):
            return ty.name in ('u8', 'u16', 'u32', 'u64')
        return False

    def _int_shape(self, expr: rast.Expr, narrowed: bool) -> Tuple[int, bool]:
        """`(bits, unsigned)` of integer expression `expr`, for `>>` (#2356) and
        for `/`, `%` and the ordered compares (#2361).

        The emitter's old signedness rule had no arm for an operator, so
        `(h ^ x) >> 33` on a u64 sign-filled. The wider operand wins, at equal
        width the unsigned one does, and a shift keeps its left operand's
        signedness. A literal is an i64, unless only a u64 can hold it, or
        `narrowed` says the emitted value is narrower than 64 bits: then the
        literal took its sibling's type (LARB R21, _literal_takes_operand_type)
        or, on a shift's left, the slot's (_retype_literal_operand). ritz1's
        int_operand_shape is this, with R21's rule spelled out, as ritz1 holds
        every integer in an i64.
        """
        if isinstance(expr, rast.IntLit):
            return 64, expr.value >= 1 << 63
        if isinstance(expr, rast.UnaryOp) and expr.op in ('-', '~'):
            return self._int_shape(expr.operand, narrowed)
        if isinstance(expr, rast.BinOp) and expr.op in self._INT_ARITH_OPS:
            # A folded all-literal operand took its sibling's type too.
            if narrowed and (isinstance(expr.right, rast.IntLit)
                             or fold_literal_i64(expr.right) is not None):
                return self._int_shape(expr.left, narrowed)
            if narrowed and (isinstance(expr.left, rast.IntLit)
                             or fold_literal_i64(expr.left) is not None):
                return self._int_shape(expr.right, narrowed)
            lbits, lunsigned = self._int_shape(expr.left, narrowed)
            rbits, runsigned = self._int_shape(expr.right, narrowed)
            if expr.op in ('<<', '>>'):
                return max(lbits, rbits), lunsigned
            if lbits != rbits:
                return (lbits, lunsigned) if lbits > rbits else (rbits, runsigned)
            return lbits, lunsigned or runsigned
        ty = self._infer_ritz_type(expr)
        if isinstance(ty, rast.RefType):       # `*r` with `r: @T`
            ty = ty.inner
        if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            callee = self.ritz_types.get(expr.func.name)
            if isinstance(callee, rast.FnType):
                ty = callee.ret
        name = ty.name if isinstance(ty, rast.NamedType) else None
        unsigned = self._is_unsigned_type(ty) or self._expr_unsigned(expr)
        return self._INT_TYPE_WIDTHS.get(name, 64), unsigned

    def _operands_unsigned(self, expr: rast.BinOp, left: ir.Value) -> bool:
        """Do `/`, `%` and `<` `<=` `>` `>=` take their unsigned form? They do
        when either operand is unsigned, by _int_shape's rule (#2361), so an
        operator expression has its operands' type: `(a ^ z) > 1` on a u64 is
        unsigned. `left` is the operand as emitted, both sides at its width,
        or a pointer for a pointer compare."""
        narrowed = isinstance(left.type, ir.IntType) and left.type.width < 64
        return (self._int_shape(expr.left, narrowed)[1]
                or self._int_shape(expr.right, narrowed)[1])

    def _is_float_type(self, llvm_ty: ir.Type) -> bool:
        """Check if an LLVM type is a floating-point type."""
        return isinstance(llvm_ty, (ir.FloatType, ir.DoubleType))

    def _try_emit_float_intrinsic(self, expr: rast.MethodCall, receiver: Optional[ir.Value] = None) -> Optional[ir.Value]:
        """Try to emit float methods via LLVM intrinsics.

        Supports expression receivers like `(x + y).ceil()`.
        Returns None when the method isn't a recognised float intrinsic
        or the receiver isn't a float/double value.
        """
        method = expr.method
        if method not in ('ceil', 'floor', 'round', 'trunc', 'abs'):
            return None

        recv = receiver if receiver is not None else self._emit_expr(expr.expr)
        if not isinstance(recv.type, (ir.FloatType, ir.DoubleType)):
            return None     # an impl's own `round`, with whatever parameters
        if len(expr.args) != 0:
            raise self._err(f"{method}() takes no arguments")

        def _unary(name, *args):
            fn_type = ir.FunctionType(recv.type, [recv.type] * len(args))
            intrinsic = self.module.declare_intrinsic(
                name, [recv.type], fnty=fn_type)
            return self.builder.call(intrinsic, list(args))

        if method == 'abs':
            # llvm.fabs lowers to an and-mask, never a libcall.
            return _unary('llvm.fabs', recv)

        # floor/ceil/round/trunc are IEEE roundings to an integer, lowered
        # inline: llvm.floor & co. are libm libcalls on baseline x86-64 and
        # ritz links no libc. A value of magnitude 2^52 (2^23 for f32) or
        # more, an infinity or NaN is integral already and passes through;
        # below that the i64 round trip is exact. llvm.copysign (a mask)
        # gives a result that rounds to zero the operand's sign.
        # round works on |x| and takes x's sign back at the end, so a tie
        # goes away from zero.
        is_f32 = isinstance(recv.type, ir.FloatType)
        integral_from = ir.Constant(recv.type, 8388608.0 if is_f32 else 4503599627370496.0)
        one = ir.Constant(recv.type, 1.0)
        half = ir.Constant(recv.type, 0.5)
        zero = ir.Constant(recv.type, 0.0)
        magnitude = _unary('llvm.fabs', recv)
        passes = self.builder.fcmp_unordered('>=', magnitude, integral_from)
        # The passing values never reach fptosi, so it is never poison.
        v = self.builder.select(
            passes, zero, magnitude if method == 'round' else recv)
        t = self.builder.sitofp(self.builder.fptosi(v, self.i64), recv.type)
        if method == 'floor':
            r = self.builder.select(
                self.builder.fcmp_ordered('>', t, v), self.builder.fsub(t, one), t)
        elif method == 'ceil':
            r = self.builder.select(
                self.builder.fcmp_ordered('<', t, v), self.builder.fadd(t, one), t)
        elif method == 'round':
            # v - t is exact, so there is no second rounding.
            away = self.builder.fcmp_ordered('>=', self.builder.fsub(v, t), half)
            r = self.builder.select(away, self.builder.fadd(t, one), t)
        else:
            r = t
        return self.builder.select(
            passes, recv, _unary('llvm.copysign', r, recv), name=method)

    def _emit_try_op(self, expr: rast.TryOp) -> ir.Value:
        """Emit the try operator: expr?

        For Result<T, E>:
        - If expr is Ok(v), return v
        - If expr is Err(e), return early from the function with Err(e)

        The enclosing function must return Result<_, E> with the same error type.
        """
        # Emit the inner expression
        result_val = self._emit_expr(expr.expr)

        # Get the enum name from the expression type
        enum_name = self._get_enum_name_from_expr(expr.expr)
        if not enum_name:
            # An await driven in place is `unknown` to the typing pass
            # (_await_type): the value it gave names its enum.
            enum_name = self._enum_of_value(result_val)
        if not enum_name:
            # Ritz-level words, as ritz1 says them: no Python
            # class name.
            raise self._err("Try operator requires a Result or an Option")

        if enum_name == 'Option' or enum_name.startswith("Option$"):
            # `opt?` on an Option<T>: unwrap Some, or return None early.
            return self._emit_try_op_option(expr, result_val, enum_name)

        if not enum_name.startswith("Result$"):
            raise self._err(
                f"Try operator requires a Result or Option type, got: {enum_name}")

        # Get the Result type info
        enum_type, variants = self.enum_types[enum_name]

        # Store result to memory so we can extract tag and data
        result_alloca = self.builder._entry_alloca(enum_type, "try.result")
        self.builder.store_fresh(result_val, result_alloca)

        # Load the tag
        tag_ptr = self.builder.gep(result_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        tag = self.builder.load(tag_ptr)

        # Create blocks for Ok and Err cases
        ok_block = self.current_fn.append_basic_block("try.ok")
        err_block = self.current_fn.append_basic_block("try.err")
        merge_block = self.current_fn.append_basic_block("try.merge")

        # Result<T, E> has tag 0 = Ok, tag 1 = Err
        is_ok = self.builder.icmp_unsigned('==', tag, ir.Constant(self.i8, 0))
        self.builder.cbranch(is_ok, ok_block, err_block)

        # Err block: return early with Err(e)
        self.builder.position_at_end(err_block)

        # Get the function's return type - must also be a Result
        ret_type = self._fn_ret_type(self.current_fn)
        ret_ritz_type = self.current_fn_def.ret_type if self.current_fn_def else None

        # Extract the Err payload from the result
        # Get the Err variant's field type
        err_variant = next((v for v in variants if v.name == "Err"), None)
        if not err_variant or not err_variant.fields:
            raise self._err(f"Result type {enum_name} has no Err variant with payload")

        err_field_type = err_variant.fields[0]
        llvm_err_type = self._ritz_type_to_llvm(err_field_type)

        # Get pointer to data buffer (index depends on alignment padding)
        data_index = self._get_enum_data_index(enum_name)
        data_ptr = self.builder.gep(result_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, data_index)])
        err_ptr = self.builder.bitcast(data_ptr, ir.PointerType(llvm_err_type))
        err_val = self.builder.load(err_ptr)

        # Create the Err result to return
        # We need to construct a Result<T', E> where T' is the function's return type's Ok payload
        # The function return type should be Result_X_Y where Y matches our E
        fn_ret_type_name = self._result_try_target(enum_name, ret_ritz_type)

        fn_ret_enum_type, _ = self.enum_types[fn_ret_type_name]

        # Create a new Result with Err variant
        ret_alloca = self.builder.built_slot(fn_ret_enum_type, "try.ret")

        # Set tag to 1 (Err)
        ret_tag_ptr = self.builder.gep(ret_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, 0)])
        self.builder.store(ir.Constant(self.i8, 1), ret_tag_ptr)

        # Store the error value (use data index for the return type enum)
        ret_data_index = self._get_enum_data_index(fn_ret_type_name)
        ret_data_ptr = self.builder.gep(ret_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, ret_data_index)])
        ret_err_ptr = self.builder.bitcast(ret_data_ptr, ir.PointerType(llvm_err_type))
        self.builder.store(err_val, ret_err_ptr)

        # Load the result and return
        ret_val = self.builder.built_value(ret_alloca)

        # Emit drops before early return (no variable to exclude)
        self._drop_scopes_and_ret(ret_val)

        # Ok block: extract the Ok payload and continue
        self.builder.position_at_end(ok_block)

        # Get the Ok variant's field type
        ok_variant = next((v for v in variants if v.name == "Ok"), None)
        if not ok_variant or not ok_variant.fields:
            raise self._err(f"Result type {enum_name} has no Ok variant with payload")

        ok_field_type = ok_variant.fields[0]
        llvm_ok_type = self._ritz_type_to_llvm(ok_field_type)

        # Extract the Ok payload (reuse data_index from earlier)
        ok_data_ptr = self.builder.gep(result_alloca, [ir.Constant(self.i32, 0), ir.Constant(self.i32, data_index)])
        ok_ptr = self.builder.bitcast(ok_data_ptr, ir.PointerType(llvm_ok_type))
        return self._try_payload_at_merge(ok_ptr, merge_block)

    def _same_result_error_type(self, operand_name: str,
                                fn_ret_name: str) -> bool:
        """§14.2: do these two `Result` instantiations carry the same `E`?

        Canonical type-name equality after alias resolution — the spelling
        `_type_to_name_suffix` gives, which is also how the monomorphizer
        names instantiations.  Layout equality is *not* the rule (AGAST
        #4467): `Result<i32, CodeA>` and `Result<i32, CodeB>` are different
        `E`s even when `CodeA` and `CodeB` lay out identically.

        The `Err` variant of a specialised `Result$...` carries the resolved
        field type, so `type Code = u8` in one signature and `u8` in the
        other compare equal.
        """
        def error_type(name: str) -> Optional[rast.Type]:
            variants = self.enum_types[name][1]
            err = next((v for v in variants if v.name == "Err"), None)
            if err is None or not err.fields:
                return None
            return err.fields[0]

        operand_e = error_type(operand_name)
        fn_ret_e = error_type(fn_ret_name)
        if operand_e is None or fn_ret_e is None:
            return False
        try:
            return (self._type_to_name_suffix(operand_e)
                    == self._type_to_name_suffix(fn_ret_e))
        except TypeError:
            # An unspellable type is not silently assumed equal.
            return False

    def _result_try_target(self, enum_name: str,
                           ret_ritz_type: Optional[rast.Type]) -> str:
        """The Result instance a `?` on the Result `enum_name` returns its
        `Err` as, in a fn declared `-> ret_ritz_type`; refused unless §14.2
        allows it.  Shared by `?` and by an async fn's lowered `?` (a match
        whose `try_of` is the async fn's declared type, AGAST #5022)."""
        fn_ret_type_name = None
        if isinstance(ret_ritz_type, rast.NamedType):
            if ret_ritz_type.args:
                # Generic instantiation like Result<i32, i32>
                fn_ret_type_name = self._get_specialized_type_name(ret_ritz_type)
            else:
                # Simple named type (already monomorphized)
                fn_ret_type_name = ret_ritz_type.name

        # LANGUAGE_SPEC §14.2: the enclosing fn must return a Result, not
        # just any enum.  `not in self.enum_types` let an Option-returning fn
        # compile `Err` as `None` and an unrelated user enum reach
        # `_get_enum_data_index` ("Enum X has no data buffer").
        if not fn_ret_type_name or not fn_ret_type_name.startswith("Result$"):
            raise self._err(f"Try operator used in function not returning Result type "
                            f"(got {source_type_name(fn_ret_type_name or 'None')})")

        # §14.2 also requires the same E.
        if not self._same_result_error_type(enum_name, fn_ret_type_name):
            raise self._err(
                "Try operator on a Result used in a function returning a"
                " Result with a different error type")
        return fn_ret_type_name

    def _option_try_target(self, ret_ritz_type: Optional[rast.Type]) -> str:
        """The Option instance a `?` on an Option returns `None` as, in a fn
        declared `-> ret_ritz_type`; refused unless it is an Option (§14.2)."""
        fn_ret_enum = self._return_enum_name(ret_ritz_type)
        if fn_ret_enum is None or not (
                fn_ret_enum == 'Option' or fn_ret_enum.startswith('Option$')):
            raise self._err(
                "Try operator on an Option used in a function that does not "
                f"return an Option (got {source_type_name(fn_ret_enum or 'None')})")
        return fn_ret_enum

    def _check_try_carrier(self, enum_name: Optional[str],
                           ret_ritz_type: Optional[rast.Type]):
        """§14.2's refusals for a `?` on a value of the enum `enum_name` in a
        fn declared `-> ret_ritz_type`, in `_emit_try_op`'s words."""
        if enum_name == 'Option' or (enum_name or '').startswith('Option$'):
            self._option_try_target(ret_ritz_type)
        elif (enum_name or '').startswith('Result$'):
            self._result_try_target(enum_name, ret_ritz_type)
        elif enum_name:
            raise self._err(
                f"Try operator requires a Result or Option type, got: {enum_name}")
        else:
            raise self._err("Try operator requires a Result or an Option")

    def _return_enum_name(self, ret_ritz_type: Optional[rast.Type]) -> Optional[str]:
        """Name of the enum a fn declared `-> ret_ritz_type` returns, if one."""
        if not isinstance(ret_ritz_type, rast.NamedType):
            return None
        if ret_ritz_type.args:
            name = self._get_specialized_type_name(ret_ritz_type)
            if name in self.enum_types:
                return name
            return self._ensure_builtin_generic_specialization(ret_ritz_type)
        if ret_ritz_type.name in self.enum_types:
            return ret_ritz_type.name
        return None

    def _emit_try_op_option(self, expr: rast.TryOp, opt_val: ir.Value,
                            enum_name: str) -> ir.Value:
        """Emit `opt?`: yield the Some payload, or return None from the caller.

        The enclosing function must itself return an Option.
        """
        enum_type, variants = self.enum_types[enum_name]

        if (isinstance(opt_val.type, ir.PointerType)
                and opt_val.type.pointee == enum_type):
            opt_val = self.builder.load(opt_val)

        opt_alloca = self.builder._entry_alloca(enum_type, "try.opt")
        self.builder.store_fresh(opt_val, opt_alloca)

        zero = ir.Constant(self.i32, 0)
        tag = self.builder.load(self.builder.gep(opt_alloca, [zero, zero]))
        some_tag = self._get_enum_variant_tag(enum_name, 'Some')

        some_block = self.current_fn.append_basic_block("try.some")
        none_block = self.current_fn.append_basic_block("try.none")
        merge_block = self.current_fn.append_basic_block("try.merge")

        is_some = self.builder.icmp_unsigned(
            '==', tag, ir.Constant(self.i8, some_tag))
        self.builder.cbranch(is_some, some_block, none_block)

        # None: return None of the *caller's* Option type.
        self.builder.position_at_end(none_block)
        fn_ret_enum = self._option_try_target(
            self.current_fn_def.ret_type if self.current_fn_def else None)
        ret_enum_type, _ = self.enum_types[fn_ret_enum]
        ret_alloca = self.builder.built_slot(ret_enum_type, "try.ret")
        self.builder.store(
            ir.Constant(self.i8, self._get_enum_variant_tag(fn_ret_enum, 'None')),
            self.builder.gep(ret_alloca, [zero, zero]))
        ret_val = self.builder.built_value(ret_alloca)
        self._drop_scopes_and_ret(ret_val)

        # Some: extract the payload.
        self.builder.position_at_end(some_block)
        some_variant = next((v for v in variants if v.name == 'Some'), None)
        if not some_variant or not some_variant.fields:
            raise self._err(f"Option type {enum_name} has no Some payload")
        llvm_payload_type = self._ritz_type_to_llvm(some_variant.fields[0])
        data_index = self._get_enum_data_index(enum_name)
        data_ptr = self.builder.gep(
            opt_alloca, [zero, ir.Constant(self.i32, data_index)])
        return self._try_payload_at_merge(
            self.builder.bitcast(data_ptr, ir.PointerType(llvm_payload_type)), merge_block)

    def _try_payload_at_merge(self, payload_ptr, merge_block):
        """Branch to `merge_block` and yield the `?` payload at `payload_ptr`
        there.  A large one is loaded in the merge block, where a consumer's
        store copies it pointer-to-pointer; a `phi %T` would be a first-class
        value that store cannot see through."""
        ty = payload_ptr.type.pointee
        if self._sret_struct_type(ty) is not None:
            self.builder.branch(merge_block)
            self.builder.position_at_end(merge_block)
            return self.builder.load(payload_ptr, name="try.val")
        payload = self.builder.load(payload_ptr)
        self.builder.branch(merge_block)
        exit_block = self.builder.block
        self.builder.position_at_end(merge_block)
        phi = self.builder.phi(ty, name="try.val")
        phi.add_incoming(payload, exit_block)
        return phi

    def _get_specialized_type_name(self, ty: rast.NamedType) -> str:
        """Get the specialized name for a generic type (e.g., Result<i32, i32> -> Result$i32_i32)."""
        base = ty.name
        arg_parts = []
        for arg in ty.args:
            arg_parts.append(self._type_to_name_suffix(arg))
        # Use $ separator between base name and type args (matches monomorphizer)
        return f"{base}${'_'.join(arg_parts)}"

    def _type_to_name_suffix(self, ty: rast.Type) -> str:
        """Convert a type to a name suffix for monomorphization.

        A type alias spells as its target, as in the monomorphizer: `Pair<Id>`
        with `type Id = u32` is Pair$u32, not Pair$Id (AGAST #2049).

        Every node spells as `monomorph.mangle_type_name` spells it, except a
        nested generic NamedType, which keeps the `Base$args` name its struct
        is registered under. There is no `str(ty)` fallback: it embeds the
        source span, so one type written at two places got two names
        (AGAST #1321 for tuples, #2742 for fn/ref/array/vector).
        """
        ty = resolve_alias_in(ty, self.type_aliases)
        suffix = self._type_to_name_suffix
        if isinstance(ty, rast.NamedType):
            if ty.args:
                return self._get_specialized_type_name(ty)
            return ty.name
        elif isinstance(ty, rast.PtrType):
            # `*mut T` is another spelling of `*T` (LARB R74).
            return "ptr_" + suffix(ty.inner)
        elif isinstance(ty, rast.RefType):
            return ("refmut_" if ty.mutable else "ref_") + suffix(ty.inner)
        elif isinstance(ty, rast.ArrayType):
            return f"arr{ty.size}_{suffix(ty.inner)}"
        elif isinstance(ty, rast.TupleType):
            if not ty.elements:
                return "unit"
            return "tuple_" + "_".join(suffix(e) for e in ty.elements)
        elif isinstance(ty, rast.FnType):
            # Spelled whole as mangle_type_name spells it, a generic inside
            # it with `_` (`fn1_Key_ret_Option_i64`), as the monomorphizer
            # names the instance a fn-typed argument makes.
            return mangle_type_name(ty)
        elif isinstance(ty, rast.VectorType):
            return f"vec{ty.count}_{suffix(ty.inner)}"
        raise TypeError(
            f"_type_to_name_suffix: no spelling for {type(ty).__name__}")

    def _fieldless_enum_variants(self, ty: ir.Type) -> Optional[list]:
        """Variants of `ty` if it is an enum whose variants ALL carry no payload.

        Returns None for anything else — a plain struct, or an enum with a
        payload. The distinction is the whole point: an enum is laid out as
        `{ i8 tag, [pad], [payload] }`, so when no variant has a payload the
        tag IS the value and comparing it is exact equality. The moment one
        variant carries data, tag equality stops being value equality
        (`Some(1) == Some(2)` would answer true), so those keep falling
        through to `_reject_aggregate_compare`.
        """
        if not isinstance(ty, (ir.LiteralStructType, ir.IdentifiedStructType)):
            return None
        ty_name = getattr(ty, 'name', None)
        if not ty_name:
            return None
        for enum_type, variants in self.enum_types.values():
            # Match on the identified type itself where possible; the name
            # comparison covers enums re-fetched from the module context.
            if enum_type is ty or getattr(enum_type, 'name', None) == ty_name:
                if all(not v.fields for v in variants):
                    return variants
                return None
        return None

    def _try_enum_tag_compare(self, op: str, left_val: ir.Value,
                              right_val: ir.Value) -> Optional[ir.Value]:
        """Lower `==`/`!=` on a payload-less enum to a tag comparison.

        docs/STYLE.md (now docs/STANDARD.md) documented `token.kind == TokenKind.Ident` as the idiom
        to prefer over `match` for a single-variant test, and it had never
        worked: ritz0 emitted `icmp eq %"enum.mod.TokenKind"` — invalid IR,
        because `icmp` takes integers and pointers only. It survived because
        `make check-doc-examples` stops at .ll and never links; a real build
        died at clang with "icmp requires integer operands" pointing into
        generated IR (AGAST #1358).

        Field 0 is the tag for every enum layout in `_define_enum`.
        """
        if self._fieldless_enum_variants(left_val.type) is None:
            return None
        if right_val.type != left_val.type:
            return None
        left_tag = self.builder.extract_value(left_val, 0, name="enum.lhs.tag")
        right_tag = self.builder.extract_value(right_val, 0, name="enum.rhs.tag")
        return self.builder.icmp_unsigned(op, left_tag, right_tag)

    def _reject_pointer_strlit_compare(self, expr: rast.BinOp, left: ir.Value,
                                       right: ir.Value) -> None:
        """Refuse `p == "lit"` / `p != "lit"` (either side) with `p` a pointer.

        A bare literal is a StrView, so this was an `icmp` of a pointer
        against `{i8*, i64}` that clang rejects (AGAST #2514).  The ruling is
        to refuse rather than lower the literal to `*u8`: a `*u8` is not
        necessarily a string, and strings are compared with string functions.
        A `*u8` slot (`let p: *u8 = "lit"`, an argument) is untouched.

        A C-string literal (`p == c"lit"`) is refused too (AGAST #3196): it
        type-checks as `*u8 == *u8`, but compares the pointer with the
        literal's address, not its text.
        """
        if expr.op not in ('==', '!='):
            return
        for lit, other in ((expr.left, right), (expr.right, left)):
            if (isinstance(lit, (rast.StringLit, rast.CStringLit))
                    and isinstance(other.type, ir.PointerType)):
                raise EmitError(
                    f"'{expr.op}' is not supported between a pointer and a string"
                    f" literal — a *u8 is not necessarily a string; compare it with"
                    f" streq(p, c\"...\") from ritzlib.str",
                    getattr(expr, 'span', None))

    def _reject_aggregate_compare(self, op: str, left_val: ir.Value,
                                  expr: rast.BinOp) -> None:
        """Raise a located diagnostic for `==`/`!=` on aggregate operands.

        `icmp` only takes integers/pointers; letting a struct through emits
        invalid IR that surfaces at link time as "icmp requires integer
        operands" pointing at generated IR — a red herring (AGAST #1321,
        angelo hinting/instructions.ritz comparing StrViews with `==`).
        """
        ty = left_val.type
        if self._fieldless_enum_variants(ty) is not None:
            # _try_enum_tag_compare took two of one enum: `E.A == r` is of two
            # types, in _check_comparison's words for `r == E.A`.
            other = self._infer_ritz_type(expr.right)
            named = "another type" if other is None else self._format_ritz_type(other)
            raise EmitError(f"cannot compare {self._type_spelling(str(ty))} with {named}",
                            getattr(expr, 'span', None))
        if isinstance(ty, (ir.LiteralStructType, ir.IdentifiedStructType,
                           ir.ArrayType)):
            type_name = self._type_spelling(str(ty))
            hint = ""
            if type_name == 'StrView' or str(type_name).startswith('StrView'):
                hint = " — use a.eq(b) from ritzlib.strview"
            elif type_name == 'String':
                hint = " — use a.eq_string(@b) from ritzlib.string"
            elif any(t == ty for t, _ in self.enum_types.values()):
                # An enum carrying data, where tag equality would not be
                # value equality.
                hint = (" — a variant carries a payload, so `==` would compare"
                        " tags only; use `match` to test the variant")
            raise EmitError(
                f"'{op}' is not supported for struct type '{type_name}'"
                f"{hint}", getattr(expr, 'span', None))

    def _emit_cast(self, expr: rast.Cast) -> ir.Value:
        """Emit a type cast: expr as Type.

        This is an explicit cast operation that allows conversions that
        the implicit _convert_type might not allow. It also provides
        type information for subsequent operations (e.g., field access
        on cast pointers).
        """
        self._literal_into_slot(expr.target, expr.expr, fit=False)
        val = self._emit_into_array_slot(expr.expr, expr.target)

        target_type = self._ritz_type_to_llvm(expr.target)
        self._reject_struct_as_struct(val, target_type, expr)

        if target_type == self.i1:
            raise EmitError(bool_rules.AS_BOOL_REMOVED, self._value_span(expr))
        if val.type == self.i1 and not isinstance(target_type, ir.IntType):
            raise EmitError(bool_rules.cannot_cast(self._value_kind(target_type)),
                            self._value_span(expr))

        if isinstance(target_type, ir.IntType):
            enum_int = self._try_emit_enum_to_int(val, target_type, expr)
            if enum_int is not None:
                return enum_int
            # `a[1] as i32` on a `[3]S`, or `s as i32`, fell
            # through to _convert_type, which no-ops on a struct: clang then
            # refused the IR.  Its address casts (`@a[1] as *u8`), a field does.
            if (isinstance(val.type, ir.BaseStructType)
                    and self._names_an_integer(expr.target)):
                raise EmitError(
                    f"cannot cast struct `{self._struct_spelling(val, expr.expr)}` to "
                    f"`{self._integer_spelling(expr.target)}`: {self.STRUCT_AS_INTEGER} "
                    f"(read one of its fields, or take its address with @)",
                    self._value_span(expr))

        # Check if source OR target is unsigned for proper extension
        # When casting to unsigned (e.g., i32 as u64), use zext to avoid sign pollution
        # When casting from unsigned (e.g., u8 as u64), also use zext
        # An operator expression is its operands' type (_int_shape): with
        # `x: u8`, `(x + 1) as i64` zero-extends the u8 sum (LARB R21).
        src_unsigned = (self._int_shape(expr.expr, val.type.width < 64)[1]
                        if isinstance(val.type, ir.IntType)
                        else self._expr_unsigned(expr.expr))
        use_zext = src_unsigned or self._is_unsigned_type(expr.target)

        # Handle integer widening with proper sign extension
        if isinstance(val.type, ir.IntType) and isinstance(target_type, ir.IntType):
            if val.type.width < target_type.width:
                # Boolean always uses zext
                if val.type.width == 1:
                    return self.builder.zext(val, target_type)
                # Unsigned types use zext
                if use_zext:
                    return self.builder.zext(val, target_type)
                return self.builder.sext(val, target_type)
            elif val.type.width > target_type.width:
                return self.builder.trunc(val, target_type)
            else:
                return val  # Same width

        # Integer <-> float: the integer side's signedness picks
        # the instruction.  _convert_type can't know it and assumes signed.
        floats = (ir.FloatType, ir.DoubleType)
        if isinstance(val.type, ir.IntType) and isinstance(target_type, floats):
            if src_unsigned:
                return self.builder.uitofp(val, target_type)
            return self.builder.sitofp(val, target_type)
        if isinstance(val.type, floats) and isinstance(target_type, ir.IntType):
            unsigned = self._is_unsigned_type(resolve_alias_in(expr.target, self.type_aliases))
            return self._emit_float_to_int_sat(val, target_type, unsigned)

        # f64 <-> f32: `as` is how a non-literal f64 narrows.
        if isinstance(val.type, ir.DoubleType) and isinstance(target_type, ir.FloatType):
            return self.builder.fptrunc(val, target_type)

        # Use _convert_type for other conversions
        return self._convert_type(val, target_type)

    def _reject_struct_as_struct(self, val: ir.Value, target_type: ir.Type,
                                 expr: rast.Cast) -> None:
        """`c as D` or `r as D` (`r` an `@C` / `*C`) with C and D two structs
        is refused at the `as` (LANGUAGE_SPEC §7.5, LARB R72, AGAST #3012).

        By value _convert_type no-oped, so `d` was C under D's name; through a
        reference it fell through to the pointer itself, with C's fields.
        `r as C` (#3004) reads the referent and `@c as *D` is a pointer cast:
        neither has a struct on both sides."""
        src = val.type.pointee if isinstance(val.type, ir.PointerType) else val.type
        if src is target_type:
            return
        structs = {id(t) for t in self.struct_types.values()}
        if id(src) not in structs or id(target_type) not in structs:
            return
        src_ritz = self._infer_ritz_type(expr.expr)
        if isinstance(src_ritz, (rast.RefType, rast.PtrType)):
            src_ritz = src_ritz.inner
        src_name = (self._format_ritz_type(src_ritz) if src_ritz is not None
                    else getattr(src, 'name', str(src)))
        dst_name = self._format_ritz_type(expr.target)
        raise EmitError(
            f"cannot cast `{src_name}` to `{dst_name}`: `as` doesn't convert between "
            f"structs: build a `{dst_name}` from the fields",
            expr.as_span or self._value_span(expr))

    def _emit_float_to_int_sat(self, val: ir.Value, target_type: ir.IntType,
                               unsigned: bool) -> ir.Value:
        """`f as <int>`: round toward zero, saturate at the target's range, NaN
        is 0 (LANGUAGE_SPEC §7.5, AGAST #2192).  A bare fptosi/fptoui is
        poison out of range, and -O2 deletes whatever depends on poison: a
        `[[test]]` doing `assert (200.0 as u8) == 200` lost its body, `ret`
        included, and ran off its end into SIGSEGV."""
        src = 'f32' if isinstance(val.type, ir.FloatType) else 'f64'
        name = f"llvm.fpto{'u' if unsigned else 's'}i.sat.i{target_type.width}.{src}"
        fn = self.module.globals.get(name)
        if fn is None:
            fn = ir.Function(self.module, ir.FunctionType(target_type, [val.type]), name=name)
        return self.builder.call(fn, [val])

    def _enum_entry_of_type(self, ty: ir.Type) -> Optional[Tuple[str, List[rast.Variant]]]:
        """`(enum name, variants)` when `ty` is an enum's LLVM type, else None."""
        ty_name = getattr(ty, 'name', None)
        for enum_name, (enum_type, variants) in self.enum_types.items():
            if enum_type is ty or (
                    ty_name is not None
                    and getattr(enum_type, 'name', None) == ty_name):
                return enum_name, variants
        return None

    @staticmethod
    def _enum_as_int_message(expected: str, enum_name: str) -> str:
        return (f"expected {expected}, found enum '{source_type_name(enum_name)}'; "
                "convert with `as`")

    def _reject_enum_as_int(self, val: ir.Value, target_ty: ir.Type,
                            ritz_type: Optional[rast.Type], span) -> None:
        """An enum value where an integer is expected (AGAST #2136).

        LANGUAGE_SPEC §10.4: an enum value is its tag, not an integer;
        "Convert explicitly to pass one as an integer."  _convert_type no-ops
        on an aggregate, so without this a `return St.B` from an i64 fn was
        emitted as `ret %enum.St` -- invalid IR -- and the let / argument /
        assignment forms failed with LLVM's type spelling.  Called wherever a
        value meets a declared type: return, tail, annotated let / var, and
        assignment (arguments go through _call_mismatch_message).
        """
        if has_no_value(val) or not isinstance(target_ty, ir.IntType):
            return
        entry = self._enum_entry_of_type(val.type)
        if entry is None:
            return
        expected = (self._format_ritz_type(ritz_type) if ritz_type is not None
                    else f"i{target_ty.width}")
        raise EmitError(self._enum_as_int_message(expected, entry[0]), span)

    STRUCT_AS_INTEGER = "a struct is not an integer"

    def _struct_spelling(self, val: ir.Value, expr: Optional[rast.Expr]) -> str:
        """`S` for a struct value, from its Ritz type, else its LLVM name."""
        ritz_ty = self._infer_ritz_type(expr) if expr is not None else None
        if ritz_ty is not None:
            return self._format_ritz_type(ritz_ty)
        return getattr(val.type, 'name', None) or str(val.type)

    def _names_an_integer(self, ty: Optional[rast.Type]) -> bool:
        """`ty`, through aliases, is `i8`..`u64`.  Its LLVM type can't say:
        an unresolved name such as `serial.StrView` lowers to an `i8`
        placeholder (_ritz_type_to_llvm), and harland casts to one."""
        ty = resolve_alias_in(ty, self.type_aliases) if ty is not None else None
        return (isinstance(ty, rast.NamedType) and not ty.args
                and ty.name in TypeChecker.INT_TYPES)

    def _integer_spelling(self, ty: rast.Type) -> str:
        """The integer type `ty` names, through aliases: `i64` for a
        `type Word = i64`, as ritz1, which keeps no alias, spells it."""
        return self._format_ritz_type(resolve_alias_in(ty, self.type_aliases))

    def _reject_struct_as_int(self, val: ir.Value, target_ty: ir.Type,
                              ritz_type: Optional[rast.Type],
                              expr: Optional[rast.Expr], span) -> None:
        """A struct value returned from an integer fn (AGAST #2999).

        _convert_type no-ops on an aggregate, so `return a[1]` (a `[3]S`
        element), `return s` or a struct-valued tail in an `-> i64` fn was
        emitted as `ret %S` and clang refused the IR, unlocated.  Enums go
        through _reject_enum_as_int first, so only a plain struct gets here.
        """
        if (has_no_value(val) or not isinstance(target_ty, ir.IntType)
                or not isinstance(val.type, ir.BaseStructType)
                or not self._names_an_integer(ritz_type)):
            return
        expected = self._integer_spelling(ritz_type)
        raise EmitError(
            f"the fn returns `{expected}`, but this is struct "
            f"`{self._struct_spelling(val, expr)}`: {self.STRUCT_AS_INTEGER} "
            f"(return one of its fields)", span)

    def _reject_struct_operand(self, expr: rast.BinOp, left: ir.Value,
                               right: ir.Value) -> None:
        """A struct operand to an arithmetic, bitwise or ordering operator
        (AGAST #2525).

        llvmlite refused `s + 1`, `*(q + 1) + 1` or `a[1] * 2` on a struct
        with "Operands must be the same type", a traceback with no location,
        and let `<` through as invalid IR.  `==` / `!=` have their own
        refusal (_reject_aggregate_compare), after the enum tag comparison.
        """
        if expr.op in ('==', '!='):
            return
        for val, side in ((left, expr.left), (right, expr.right)):
            self._reject_struct_value(expr.op, val, side)

    def _reject_struct_value(self, op: str, val: ir.Value, side: rast.Expr,
                             unary: bool = False) -> None:
        """`val`, the operand `side` of operator `op` (a binary one, or a
        unary `-` / `~`), when it is a struct or an enum: located at `side`."""
        if has_no_value(val) or not isinstance(val.type, ir.BaseStructType):
            return
        entry = self._enum_entry_of_type(val.type)
        if entry is not None:
            raise EmitError(
                f"`{op}` on enum `{entry[0]}`: an enum is not an integer "
                f"(convert it with `as`)", self._value_span(side))
        raise EmitError(
            operator_rules.struct_operand(op, self._struct_spelling(val, side), unary),
            self._value_span(side))

    def _reject_enum_assign(self, target: rast.Expr, val: ir.Value, span) -> None:
        """`x = St.B` where `x` is an integer: _reject_enum_as_int for the
        assignment target, whatever its form (local, global, field, index,
        deref).  The target's type is only inferred once `val` is known to be
        an enum, so ordinary assignments pay nothing."""
        if has_no_value(val) or self._enum_entry_of_type(val.type) is None:
            return
        target_ritz = self._infer_ritz_type(target)
        if target_ritz is None:
            return
        self._reject_enum_as_int(val, self._ritz_type_to_llvm(target_ritz),
                                 target_ritz, span)

    def _try_emit_enum_to_int(self, val: ir.Value, target_type: ir.IntType,
                              expr: rast.Cast) -> Optional[ir.Value]:
        """`e as U` for a fieldless enum value: its discriminant (§10.4).

        None when `val` is no enum.  An enum with a representation type
        holds its discriminant (AGAST #4574): U is an integer cast of it,
        sign-extended for a signed repr.  Otherwise the tag is the
        declaration index; it maps to the discriminant through a select
        chain over constants already reduced to U's width, or, when the
        discriminants are the indices, a plain zext/trunc of the tag.
        """
        entry = self._enum_entry_of_type(val.type)
        if entry is None:
            return None
        enum_name, variants = entry
        for v in variants:
            if v.fields:
                raise EmitError(
                    f"cannot convert enum '{enum_name}' to an integer: variant "
                    f"'{v.name}' carries data", expr.span)
        discs = self._variant_discriminants(variants)
        tag = self.builder.extract_value(val, 0, name="enum.tag")
        if enum_name in self.enum_reprs or discs == list(range(len(discs))):
            if tag.type.width < target_type.width:
                if self._enum_tag_signed(enum_name):
                    return self.builder.sext(tag, target_type)
                return self.builder.zext(tag, target_type)
            if tag.type.width > target_type.width:
                return self.builder.trunc(tag, target_type)
            return tag
        mask = (1 << target_type.width) - 1
        result = ir.Constant(target_type, discs[0] & mask)
        for i in range(1, len(discs)):
            is_i = self.builder.icmp_unsigned('==', tag, ir.Constant(tag.type, i))
            result = self.builder.select(is_i, ir.Constant(target_type, discs[i] & mask),
                                         result)
        return result

    def _enum_of_value(self, val: ir.Value) -> Optional[str]:
        """The enum `val` is a value of, by its LLVM type, or None."""
        for name, (enum_type, _) in self.enum_types.items():
            if val.type == enum_type:
                return name
        return None

    def _get_enum_name_from_expr(self, expr: rast.Expr) -> Optional[str]:
        """Get the enum type name if the expression has an enum type."""
        if isinstance(expr, rast.Ident):
            name = expr.name
            # Check locals (var bindings)
            if name in self.locals:
                alloca, ty = self.locals[name]
                # Check if ty is an enum type
                for enum_name, (enum_ty, _) in self.enum_types.items():
                    if ty == enum_ty:
                        return enum_name
            # Check params (let bindings and function parameters)
            if name in self.params:
                val, ty = self.params[name]
                # Check if ty is an enum type
                for enum_name, (enum_ty, _) in self.enum_types.items():
                    if ty == enum_ty:
                        return enum_name
            # Check ritz_types for declared type
            if name in self.ritz_types:
                ritz_ty = self.ritz_types[name]
                if isinstance(ritz_ty, rast.NamedType) and ritz_ty.name in self.enum_types:
                    return ritz_ty.name
        elif isinstance(expr, rast.UnaryOp) and expr.op == '*':
            # Dereference: *opt where opt is a pointer to an enum
            inner_expr = expr.operand
            if isinstance(inner_expr, rast.Ident):
                name = inner_expr.name
                # Check params for pointer-to-enum type
                if name in self.params:
                    val, ty = self.params[name]
                    if isinstance(ty, ir.PointerType):
                        pointee = ty.pointee
                        for enum_name, (enum_ty, _) in self.enum_types.items():
                            if pointee == enum_ty:
                                return enum_name
                # Check ritz_types for pointer-to-enum
                if name in self.ritz_types:
                    ritz_ty = self.ritz_types[name]
                    if isinstance(ritz_ty, rast.PtrType) and isinstance(ritz_ty.inner, rast.NamedType):
                        inner_name = ritz_ty.inner.name
                        if inner_name in self.enum_types:
                            return inner_name
        elif isinstance(expr, rast.Call):
            # Function call: look up the function's return type
            fn_name = None
            if isinstance(expr.func, rast.Ident):
                fn_name = expr.func.name
            elif isinstance(expr.func, str):
                fn_name = expr.func
            if fn_name:
                fn_name = self._call_typed_by(expr, fn_name)
            if fn_name and fn_name in self.functions:
                _, fn_def = self.functions[fn_name]
                if fn_def and fn_def.ret_type:
                    ret_type = fn_def.ret_type
                    if isinstance(ret_type, rast.NamedType):
                        if ret_type.args:
                            # Generic instantiation like Result<i32, i32>
                            specialized_name = self._get_specialized_type_name(ret_type)
                            if specialized_name in self.enum_types:
                                return specialized_name
                        else:
                            # Simple named type (possibly already monomorphized)
                            if ret_type.name in self.enum_types:
                                return ret_type.name

        # General fallback: anything the cases above do not special-case
        # (method calls, field access, indexing, ...) goes through the type
        # inferencer, so `expr?` works on any expression with a Result type.
        inferred = self._infer_ritz_type(expr)
        if isinstance(inferred, rast.NamedType):
            if inferred.args:
                # Only consult already-materialized specializations: this is a
                # query, and synthesizing one here would rebind the global
                # variant->enum map (`Some`/`Ok`) as a side effect.
                specialized = self._get_specialized_type_name(inferred)
                if specialized in self.enum_types:
                    return specialized
            elif inferred.name in self.enum_types:
                return inferred.name
        return None


def filter_by_target_os(module: rast.Module, target_os: str) -> rast.Module:
    """Filter out items that don't match the target OS.

    Items with [[target_os = "..."]] attribute are only included if the
    attribute value matches the current target_os. Items without the
    attribute are always included.

    Args:
        module: The module to filter
        target_os: The target OS to match (e.g., "linux", "harland")

    Returns:
        A new module with only matching items
    """
    filtered_items = []
    for item in module.items:
        # Check if item has target_os attribute
        if hasattr(item, 'get_attr_value'):
            item_target_os = item.get_attr_value('target_os')
            if item_target_os is not None and item_target_os != target_os:
                # Skip items that don't match target_os
                continue
        elif hasattr(item, 'attrs'):
            # Fallback for items that have attrs but not get_attr_value
            for attr in item.attrs:
                if attr.name == 'target_os' and attr.value is not None:
                    if attr.value != target_os:
                        continue
        filtered_items.append(item)

    # Create new module with filtered items
    return rast.Module(module.span, filtered_items)


def _extract_fn_ir_blocks(ir_str: str) -> Dict[str, str]:
    """Extract per-function 'define' blocks from LLVM IR text.

    Parses the IR string to find each function definition and extracts
    the complete block (from 'define' to the closing '}').

    Args:
        ir_str: Complete LLVM IR text

    Returns:
        Dict mapping function names to their complete define blocks
    """
    import re
    fn_blocks = {}
    # Match: define <ret> @"<name>"(<params>) ... {
    # Function names may be quoted or unquoted
    pattern = re.compile(r'^(define\s+[^@]+@"?([^"(]+)"?\([^)]*\)[^{]*\{)', re.MULTILINE)

    for match in pattern.finditer(ir_str):
        # A private fn's symbol carries its defining file (with
        # `@`); the sig keys blocks by the Ritz name.
        fn_name = re.sub(r'__[0-9a-f]{8}$', '', match.group(2))
        start = match.start()

        # Find the matching closing brace (accounting for nested braces in blocks)
        depth = 0
        pos = match.end() - 1  # Position of the opening '{'
        for i in range(pos, len(ir_str)):
            if ir_str[i] == '{':
                depth += 1
            elif ir_str[i] == '}':
                depth -= 1
                if depth == 0:
                    fn_blocks[fn_name] = ir_str[start:i + 1]
                    break

    return fn_blocks


# the CPU feature each family of x86 intrinsics needs, keyed by
# intrinsic-name prefix. Without the feature, instruction selection aborts
# with "Cannot select: intrinsic %llvm.x86.sha256rnds2" (clang exit 70)
# unless clang happens to be run with -msha / -maes / -mpclmul / -march=native.
# llvm.x86.sse2.* is baseline x86-64 and needs nothing.
_X86_INTRINSIC_FEATURES = (
    ('llvm.x86.sha', '+sha'),
    ('llvm.x86.aesni.', '+aes'),
    ('llvm.x86.pclmulqdq', '+pclmul'),
)

_INTRINSIC_CALL_RE = re.compile(r'@"?(llvm\.x86\.[A-Za-z0-9_.]+)"?\(')


def _add_intrinsic_target_features(ir_str: str) -> str:
    """Give every function that calls an ISA-extension intrinsic the matching
    `"target-features"` attribute.

    This is what clang does for a C function marked
    `__attribute__((target("sha")))`: the feature is enabled for that function
    alone. The rest of the module stays baseline x86-64, so the run-time CPU
    check that guards the call (cryptosec's cpu_has_sha_ni and friends) still
    decides whether the instructions ever execute.

    It must live in the IR. build.py's per-source `clang -c -O2` passes no
    -march flags, and the .ll fallback that used to re-lower the IR at link time
    (with `-march=native -msha`) is gone since AGAST #1731.
    """
    lines = ir_str.split('\n')
    define_idx = None
    features: List[str] = []
    for i, line in enumerate(lines):
        if line.startswith('define '):
            define_idx, features = i, []
            continue
        if define_idx is None:
            continue
        if line == '}':
            if features:
                lines[define_idx] = _with_target_features(lines[define_idx], features)
            define_idx = None
            continue
        if 'llvm.x86.' not in line:
            continue
        for name in _INTRINSIC_CALL_RE.findall(line):
            for prefix, feature in _X86_INTRINSIC_FEATURES:
                if name.startswith(prefix) and feature not in features:
                    features.append(feature)
    return '\n'.join(lines)


# the CPU that an intrinsic-calling function is compiled for.
# LLVM builds a function's subtarget from its own "target-cpu" (else the
# command line's) and its own "target-features", which REPLACES the command
# line's feature string instead of extending it. With "+sha" alone the function
# took `-march=native`'s CPU name but none of its "-feature" masks, so on a VM
# that hides AVX the function got AVX code and SIGILLed. Pinning the CPU makes
# it exactly baseline x86-64 plus the features it calls, under any -march.
_INTRINSIC_FN_CPU = 'x86-64'


def _with_target_features(define_line: str, features: List[str]) -> str:
    """Add `"target-cpu"`/`"target-features"` to a `define` line, keeping `!dbg` last."""
    if '"target-features"' in define_line:
        return define_line  # idempotent (cached IR is already processed)
    attr = (f'"target-cpu"="{_INTRINSIC_FN_CPU}" '
            f'"target-features"="{",".join(sorted(features))}"')
    m = re.search(r'\s(!dbg !\d+)\s*$', define_line)
    if m:
        return f'{define_line[:m.start()]} {attr} {m.group(1)}'
    return f'{define_line.rstrip()} {attr}'


def _splice_cached_ir(ir_str: str, cached_fns: Dict[str, str]) -> str:
    """Replace 'declare' lines with cached 'define' blocks for cached functions.

    Args:
        ir_str: LLVM IR text (with some functions as 'declare')
        cached_fns: Dict mapping fn names to their cached 'define' blocks

    Returns:
        IR text with cached functions spliced in
    """
    import re

    for fn_name, cached_block in cached_fns.items():
        # Match the declare line for this function
        # declare <ret> @"<name>"(<params>)
        escaped_name = re.escape(fn_name)
        # Try both quoted and unquoted forms
        # _IR_PARAMS: an sret declare has `sret(%T)` inside its params.
        pattern = rf'^declare\s+[^@]+@"?{escaped_name}"?{_IR_PARAMS}\s*$'
        match = re.search(pattern, ir_str, re.MULTILINE)
        if match:
            # Replace declare with the cached define block
            ir_str = ir_str[:match.start()] + cached_block + ir_str[match.end():]

    return ir_str


def emit(module: rast.Module, no_runtime: bool = False,
         source_file: str = "unknown.ritz", source_dir: str = ".",
         main_source_path: Optional[str] = None,
         test_mode: bool = False,
         fuzz_mode: bool = False,
         bench_mode: bool = False,
         edge_counters: bool = False,
         target: str = 'x86_64-unknown-linux-gnu',
         target_os: str = 'linux',
         fn_cache_data: Optional[Dict] = None,
         stack_protector: bool = False,
         no_red_zone: bool = False) -> Union[str, Tuple[str, Dict[str, str]]]:
    """Emit a monomorphised, instance-checked module to LLVM IR.

    `module` is what ritz0.PASSES' _monomorph and _check_instances leave
    (instantiate.py, AGAST #3523); a caller with only a parsed module runs
    instantiate.prepare first.

    Args:
        module: The Ritz AST module to emit, monomorphised: its `.generics`
                (instantiate.Generics) and `.typed` set
        no_runtime: If True, don't emit _start and runtime
        source_file: Source filename for debug info (default: unknown.ritz)
        source_dir: Source directory for debug info (default: .)
        main_source_path: Full path to main source file (for separate compilation).
                          Only functions from this file will have bodies emitted.
        test_mode: If True, generate test main instead of regular main
        fuzz_mode: If True, emit the `[[fuzz]]` table and no source `main`
                   (AGAST #5230)
        bench_mode: If True, emit the `[[bench]]` table and no source `main`
                   (AGAST #5249)
        edge_counters: If True, count each basic-block edge into the table
                   the ritzunit fuzz driver maps shared. Fuzz mode implies
                   it, and a dependency of a fuzz binary is compiled with it
                   alone.
        target: Target triple (default: x86_64-unknown-linux-gnu)
                Use x86_64-none-elf for freestanding/kernel builds.
        target_os: Target OS for conditional compilation (default: linux)
        stack_protector: If True, every defined function except a [[naked]]
                         one gets LLVM's sspstrong (AGAST #2590).
        no_red_zone: If True, every defined function gets LLVM's noredzone
                     (AGAST #4308), as a freestanding `target` already does.
        fn_cache_data: Per-function cache data from .ritz.sig (optional).
                       When provided, enables per-fn IR reuse. Functions with
                       matching token hashes will use cached IR instead of
                       re-emitting.

    Returns:
        If fn_cache_data is provided: (ir_str, emitted_fn_ir) tuple
            where emitted_fn_ir is {fn_name: ir_block} for cache storage
        Otherwise: ir_str only (backward compatible)
    """
    generics = getattr(module, 'generics', None)
    if generics is None:
        raise InternalError("emit() takes a monomorphised module: "
                            "run instantiate.prepare (or ritz0.PASSES) first")

    # Note: target_os filtering happens earlier in compile_file() before name resolution

    emitter = LLVMEmitter(source_file=source_file, source_dir=source_dir, target=target,
                          target_os=target_os)
    emitter._generic_arity = generics.arity
    emitter.generic_types = generics.types
    emitter.no_runtime = no_runtime
    emitter.test_mode = test_mode
    emitter.fuzz_mode = fuzz_mode
    emitter.bench_mode = bench_mode
    emitter.edge_counters = edge_counters or fuzz_mode
    emitter.stack_protector = stack_protector
    emitter.no_red_zone = no_red_zone
    emitter.generic_fn_names = generics.fn_names
    emitter.generic_method_names = generics.method_names

    # Configure per-fn cache: tells emitter which functions to skip
    cached_fn_ir = {}
    if fn_cache_data is not None:
        cache_hits = fn_cache_data.get('cache_hits', {})
        sig_data = fn_cache_data.get('sig_data', {})
        cached_fns = sig_data.get('functions', {}) if sig_data else {}
        for fn_name in cache_hits:
            entry = cached_fns.get(fn_name, {})
            ir_text = entry.get('ir', '')
            if ir_text:
                cached_fn_ir[fn_name] = ir_text
        # Tell emitter which functions to skip body emission for
        emitter._cached_fn_names = set(cached_fn_ir.keys())

    # Always use separate compilation - pass source path to control body emission
    if main_source_path:
        ir_str = emitter.emit_module(module, source_file=main_source_path)
    else:
        ir_str = emitter.emit_module(module)

    # Fix up _start to be naked (only if runtime was emitted)
    if not no_runtime:
        ir_str = ir_str.replace('define void @"_start"()', 'define void @_start() naked')
        ir_str = ir_str.replace('@"_start"', '@_start')

    # Splice cached function IR back in (replace declare -> define)
    if cached_fn_ir:
        ir_str = _splice_cached_ir(ir_str, cached_fn_ir)

    if fn_cache_data is not None:
        # Extract per-function IR blocks for cache storage
        emitted_fn_ir = _extract_fn_ir_blocks(ir_str)
        return ir_str, emitted_fn_ir

    return ir_str
