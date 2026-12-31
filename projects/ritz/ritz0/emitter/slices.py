"""A slice's bounds (LANGUAGE_SPEC §3.4): `x[lo..hi]` stops the program
unless `0 <= lo <= hi <= len`, and the `.slice()` method a Span has without
ritzlib.span clamps, as ritzlib's does.

The check is two unsigned compares, `lo <= hi` and `hi <= len`: a negative
`lo` or `hi` is past any length as unsigned.  `lo..=hi` is checked as
`lo..hi +% 1`, so an `hi` of the largest i64 wraps to past any length rather
than overflowing.  The stop is @__ritz_slice_trap, which writes
`<file>:<line>:<col>: slice <lo>..<hi> out of bounds of length <len>` and
exits 1, or stops through `ritz_platform_fatal` on a freestanding target.
ritz1 emits the same function as text (emitter_slice.ritz).

A kernel's image has a fixed window (lx's lxk), so a check is kept small: two
compares and a call taking a site record, `<{ i64 place, [n x i8] file }>`,
from which the trap writes `<file>:<line>:<col>`.  The record holds no
pointer: one would be a dynamic relocation, which a static PIE (lx's copy of
the hosted rperf) has no loader to apply.  The trap and its digit
writer are `linkonce_odr`, which _add_odr_comdats puts in a comdat each, so a
program holds one copy of each rather than one per module.
"""

from collections.abc import Callable

from llvmlite import ir

import ritz_ast as rast

SLICE_TRAP = "__ritz_slice_trap"
SLICE_DIGITS = "__ritz_put_i64"
# The trap's text, `: slice ` at 0, `..` at 8, the tail at 10.
SLICE_TEXT = ": slice .. out of bounds of length "

# A site record's `place`: the file name's length, the line, the column,
# each at most what its bits hold, and three flags: the slice was written
# `..=`, its end is a u64, its start is a u64 (each written unsigned).
PLACE_LEN_SHIFT, PLACE_LINE_SHIFT, PLACE_COL_SHIFT = 48, 24, 3
PLACE_LEN_MAX, PLACE_LINE_MAX, PLACE_COL_MAX = 0xFFFF, 0xFFFFFF, 0x1FFFFF
PLACE_INCLUSIVE, PLACE_HI_U64, PLACE_LO_U64 = 1, 2, 4


def slice_place(file_len: int, line: int, col: int, inclusive: bool,
                hi_u64: bool = False, lo_u64: bool = False) -> int:
    """A site record's packed `place`, as ritz1's slice_site packs it."""
    return ((min(file_len, PLACE_LEN_MAX) << PLACE_LEN_SHIFT)
            | (min(line, PLACE_LINE_MAX) << PLACE_LINE_SHIFT)
            | (min(col, PLACE_COL_MAX) << PLACE_COL_SHIFT)
            | (PLACE_INCLUSIVE if inclusive else 0) | (PLACE_HI_U64 if hi_u64 else 0)
            | (PLACE_LO_U64 if lo_u64 else 0))


class SliceEmitter:
    """The bounds of a slice: evaluated, checked, or clamped."""

    def _slice_bound(self, e: rast.Expr) -> ir.Value:
        v = self._emit_expr(e)
        return v if v.type == self.i64 else self._convert_type(v, self.i64, at=e)

    def _slice_bound_u64(self, e: rast.Expr) -> tuple[ir.Value, bool]:
        """`e` as an i64, and whether it is a u64: then its i64 is the same
        bits, read unsigned."""
        v = self._emit_expr(e)
        wide = isinstance(v.type, ir.IntType) and v.type.width == 64
        u64 = wide and self._int_source_unsigned(v, e)
        return (v if v.type == self.i64 else self._convert_type(v, self.i64, at=e)), u64

    def _slice_bounds(self, expr: rast.SliceExpr,
                      length: Callable[[], ir.Value]) -> tuple[ir.Value, ir.Value]:
        """`expr`'s `(lo, hi)`, `hi` exclusive, each bound evaluated once and
        `lo` first, then checked against `length()`.  `x[:]` is in bounds
        whatever the length, so it has no check."""
        lo, lo_u64 = (self._slice_bound_u64(expr.start) if expr.start is not None
                      else (ir.Constant(self.i64, 0), False))
        hi, hi_u64 = self._slice_bound_u64(expr.end) if expr.end is not None else (None, False)
        n = length()
        if hi is None:
            if expr.start is None:
                return lo, n
            hi = n
        elif expr.inclusive:
            hi = self.builder.add(hi, ir.Constant(self.i64, 1))
        trap_block = self.current_fn.append_basic_block("slice.trap")
        if expr.inclusive and hi_u64:
            # `hi + 1` of the largest u64 wraps to 0: past any length, not empty.
            wide_block = self.current_fn.append_basic_block("slice.wide")
            self.builder.cbranch(self.builder.icmp_unsigned('==', hi, ir.Constant(self.i64, 0)),
                                 trap_block, wide_block)
            self.builder.position_at_end(wide_block)
        next_block = self.current_fn.append_basic_block("slice.len")
        ok_block = self.current_fn.append_basic_block("slice.ok")
        self.builder.cbranch(self.builder.icmp_unsigned('>', lo, hi), trap_block, next_block)
        self.builder.position_at_end(next_block)
        self.builder.cbranch(self.builder.icmp_unsigned('>', hi, n), trap_block, ok_block)
        self.builder.position_at_end(trap_block)
        self.builder.call(self._slice_trap_fn(), [self._slice_site(expr, lo_u64, hi_u64), lo, hi, n])
        self.builder.unreachable()
        self.builder.position_at_end(ok_block)
        return lo, hi

    def _slice_site(self, expr: rast.SliceExpr, lo_u64: bool, hi_u64: bool) -> ir.Value:
        """A private `<{ i64 place, [n x i8] file }>` record of `expr`'s site."""
        span = expr.span
        name = self._assert_basename(span.file).encode("utf-8")[:PLACE_LEN_MAX]
        i8p = self.i8.as_pointer()
        name_ty = ir.ArrayType(self.i8, len(name))
        rec_ty = ir.LiteralStructType([self.i64, name_ty], packed=True)
        place = slice_place(len(name), span.line, span.column, expr.inclusive, hi_u64, lo_u64)
        rec = ir.GlobalVariable(self.module, rec_ty,
                                name=self.module.get_unique_name(".ritz_slice_site"))
        rec.linkage = "private"
        rec.global_constant = True
        rec.unnamed_addr = True
        rec.align = 8
        rec.initializer = ir.Constant(rec_ty, [ir.Constant(self.i64, place),
                                               ir.Constant(name_ty, bytearray(name))])
        return rec.bitcast(i8p)

    def _clamped_slice_bounds(self, lo: ir.Value, hi: ir.Value,
                              n: ir.Value) -> tuple[ir.Value, ir.Value]:
        """`Span.slice(lo, hi)`'s bounds as ritzlib.span clamps them: `lo` at
        least 0, `hi` at most `n`, and an empty `(0, 0)` when `lo >= hi`."""
        zero = ir.Constant(self.i64, 0)
        b = self.builder
        lo = b.select(b.icmp_signed('<', lo, zero), zero, lo)
        hi = b.select(b.icmp_signed('>', hi, n), n, hi)
        empty = b.icmp_signed('>=', lo, hi)
        return b.select(empty, zero, lo), b.select(empty, zero, hi)

    def _digits_fn(self) -> ir.Function:
        """`linkonce_odr i64 @__ritz_put_i64(i8* at, i64 v, i64 signed)`: `v`
        in decimal at `at`, read as a u64 unless `signed`, a `-` first when
        signed and negative; the count of bytes written (at most
        20).  Digits are written backwards from the end of a 24-byte scratch
        buffer, then copied, as @__ritz_match_trap writes its value."""
        fn = self.module.globals.get(SLICE_DIGITS)
        if fn is not None:
            return fn
        i64, i8 = self.i64, self.i8
        i8p = i8.as_pointer()
        fn = ir.Function(self.module, ir.FunctionType(i64, [i8p, i64, i64]), name=SLICE_DIGITS)
        fn.linkage = "linkonce_odr"
        at, v, signed = fn.args
        c = lambda k: ir.Constant(i64, k)
        entry = fn.append_basic_block("entry")
        loop = fn.append_basic_block("digit")
        done = fn.append_basic_block("done")
        b = ir.IRBuilder(entry)
        scratch = b.alloca(ir.ArrayType(i8, 24))
        end = b.gep(scratch, [c(0), c(24)])
        neg = b.and_(b.icmp_unsigned('!=', signed, c(0)), b.icmp_signed('<', v, c(0)))
        mag = b.select(neg, b.sub(c(0), v), v)
        b.branch(loop)
        b.position_at_end(loop)
        p = b.phi(i8p)
        val = b.phi(i64)
        np_ = b.gep(p, [c(-1)])
        b.store(b.trunc(b.add(b.urem(val, c(10)), c(48)), i8), np_)
        q = b.udiv(val, c(10))
        p.add_incoming(end, entry)
        p.add_incoming(np_, loop)
        val.add_incoming(mag, entry)
        val.add_incoming(q, loop)
        b.cbranch(b.icmp_unsigned('!=', q, c(0)), loop, done)
        b.position_at_end(done)
        minus_at = b.gep(np_, [c(-1)])
        b.store(ir.Constant(i8, ord('-')), minus_at)
        first = b.select(neg, minus_at, np_)
        count = b.sub(b.ptrtoint(end, i64), b.ptrtoint(first, i64))
        b.call(self._large_copy_helper(), [at, first, count])
        b.ret(count)
        return fn

    def _slice_trap_fn(self) -> ir.Function:
        """`linkonce_odr void @__ritz_slice_trap(i8* site, i64 lo, i64 hi,
        i64 len)`: write `<file>:<line>:<col>: slice <lo>..<hi> out of bounds
        of length <len>` (`..=` and `hi - 1` for an inclusive slice) from the
        site record and the bounds, as one message, then stop with status 1,
        as @__ritz_match_trap does."""
        fn = self.module.globals.get(SLICE_TRAP)
        if fn is not None:
            return fn
        i64, i8 = self.i64, self.i8
        i8p = i8.as_pointer()
        fn = ir.Function(self.module, ir.FunctionType(self.void, [i8p, i64, i64, i64]),
                         name=SLICE_TRAP)
        fn.linkage = "linkonce_odr"
        for attr in ("cold", "noinline", "noreturn", "nounwind"):
            fn.attributes.add(attr)
        site, lo, hi, n = fn.args
        c = lambda k: ir.Constant(i64, k)
        copy = self._large_copy_helper()
        digits = self._digits_fn()
        freestanding = getattr(self, "is_freestanding", False)
        b = ir.IRBuilder(fn.append_basic_block("entry"))
        place = b.load(b.bitcast(site, i64.as_pointer()))
        file = b.gep(site, [c(8)])
        flen = b.lshr(place, c(PLACE_LEN_SHIFT))
        line = b.and_(b.lshr(place, c(PLACE_LINE_SHIFT)), c(PLACE_LINE_MAX))
        col = b.and_(b.lshr(place, c(PLACE_COL_SHIFT)), c(PLACE_COL_MAX))
        inclusive = b.and_(place, c(PLACE_INCLUSIVE))
        hi_signed = b.select(b.icmp_unsigned('==', b.and_(place, c(PLACE_HI_U64)), c(0)), c(1), c(0))
        lo_signed = b.select(b.icmp_unsigned('==', b.and_(place, c(PLACE_LO_U64)), c(0)), c(1), c(0))
        # The file, two numbers of 8 digits at most and three of 20, `::`,
        # the text and `\n`.
        buf = b.alloca(i8, size=b.add(flen, c(128)))
        b.call(copy, [buf, file, flen])
        text = self._get_string_constant(SLICE_TEXT)

        def put_byte(at: ir.Value, byte: str) -> ir.Value:
            b.store(ir.Constant(i8, ord(byte)), b.gep(buf, [at]))
            return b.add(at, c(1))

        def put_text(at: ir.Value, start: int, count: int) -> ir.Value:
            b.call(copy, [b.gep(buf, [at]), b.gep(text, [c(0), c(start)]), c(count)])
            return b.add(at, c(count))

        def put_number(at: ir.Value, v: ir.Value, signed: ir.Value | None = None) -> ir.Value:
            sign = c(1) if signed is None else signed
            return b.add(at, b.call(digits, [b.gep(buf, [at]), v, sign]))

        at = put_number(put_byte(flen, ':'), line)
        at = put_number(put_byte(at, ':'), col)
        at = put_number(put_text(at, 0, 8), lo, lo_signed)
        at = put_text(at, 8, 2)
        is_inclusive = b.icmp_unsigned('!=', inclusive, c(0))
        b.store(ir.Constant(i8, ord('=')), b.gep(buf, [at]))
        at = b.select(is_inclusive, b.add(at, c(1)), at)
        at = put_number(at, b.select(is_inclusive, b.sub(hi, c(1)), hi), hi_signed)
        at = put_number(put_text(at, 10, len(SLICE_TEXT) - 10), n)
        if freestanding:
            # ritz_platform_fatal writes the newline itself.
            fatal = self.module.globals.get("ritz_platform_fatal")
            if fatal is None:
                fatal = ir.Function(self.module,
                                    ir.FunctionType(self.void, [i8p, i64, self.i32]),
                                    name="ritz_platform_fatal")
            b.call(fatal, [buf, at, ir.Constant(self.i32, 1)])
        else:
            at = put_byte(at, '\n')
            asm = lambda k: ir.InlineAsm(
                ir.FunctionType(i64, [i64] * k), "syscall",
                "=&{rax}," + ",".join(["{rax}", "{rdi}", "{rsi}", "{rdx}"][:k])
                + ",~{rcx},~{r11},~{memory}", side_effect=True)
            self._emit_stdout_release(b)
            b.call(asm(4), [c(self._hosted_write_nr()), c(2), b.ptrtoint(buf, i64), at])
            b.call(asm(2), [c(self._hosted_exit_nr()), c(1)])
        b.unreachable()
        return fn
