"""`{x:?}`: a value's Debug, derived from its type's shape (LANGUAGE_SPEC §2.6).

An `impl Debug` is the only word on how its type prints, wherever in the value
it sits. Any other type prints as the source would build it, each part through
its own Debug. ritz1's twin is debug_shape.ritz (the shapes and the refusals)
with emitter_print.ritz's fmt_debug (the lowering).

`_check_debug` walks the whole type before anything is written, so a type with
no form is refused with its path; `_emit_debug_at` then writes the value at an
address, in place: only the scalars at the leaves are loaded.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from llvmlite import ir

import ritz_ast as rast
from emitter.common import EmitError
from monomorph import mangle_generic_name, resolve_alias_in


@dataclass
class DebugShape:
    """How a type prints: `kind`, and the parts that kind has.

    impl     the type's own show_debug; `name` is its dispatch name
    scalar   an integer or bool
    unit     `()`
    ref      as the value it refers to: `elem`
    record   `Name { field: value }`, `Name` with no fields: `parts`
    tuple    `(a, b)`: `parts`
    enum     the variant built: `name` is the enum's linked name
    list     a Vec or a span, `[a, b]`: `elem`s, `parts` its two fields' names
    array    `[a, b]`: `elem`, `count` of them
    none     no form
    """
    kind: str
    name: str = ''
    elem: Optional[rast.Type] = None
    count: int = 0
    parts: List[Tuple[str, rast.Type]] = field(default_factory=list)


# Text prints through ritzlib.fmt's impl alone: its derive would be a pointer
# and a length, or the bytes as numbers.
TEXT_TYPES = frozenset({'StrView', 'String'})

# The pointer and length a list's elements are read from.
LIST_FIELDS = {'Vec': ('data', 'len'), 'Span': ('ptr', 'len')}

SCALAR_TYPES = frozenset({'bool', 'i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64'})


class DebugDeriver:
    """The derived Debug, for `LLVMEmitter`."""

    def _emit_debug_value(self, expr: rast.Expr, sink):
        """Write one `{expr:?}` to `sink`."""
        value = self._emit_expr(expr)
        span = getattr(expr, "span", None)
        ty = self._infer_ritz_type(expr, value)
        if ty is None:
            # Only an LLVM type: a struct's still names it.
            name, _ = self._display_type_name(expr, value)
            if name is None:
                if isinstance(value.type, ir.IntType):
                    return self._emit_scalar_debug(value, None, sink)
                raise self._debug_missing(str(value.type), span)
            ty = rast.NamedType(span, name, [])
        ty = self._debug_type(ty)
        if self._check_debug(ty, span):
            # Built here, the Writer an impl takes is there on every path the
            # variants and elements below branch to.
            self._display_writer_arg(sink, span)
        at, ty = self._debug_place(value, ty)
        self._emit_debug_at(at, ty, sink, span)

    def _debug_place(self, value: ir.Value, ty: rast.Type):
        """An address holding `value`, and the type of what is there: a
        value inferred as `T` may be the address of one."""
        llvm_ty = self._ritz_type_to_llvm(ty)
        if (value.type != llvm_ty and isinstance(value.type, ir.PointerType)
                and value.type.pointee == llvm_ty):
            return value, ty
        slot = self.builder._entry_alloca(value.type, "fmt.debug")
        self.builder.store(value, slot)
        return slot, ty

    def _debug_type(self, ty: rast.Type) -> rast.Type:
        """`ty` past its aliases, the pointer `@x` is inferred as an `@T`."""
        ty = resolve_alias_in(ty, self.type_aliases)
        if isinstance(ty, rast.PtrType) and (ty.shared or ty.mut_ref):
            return rast.RefType(ty.span, ty.inner, mutable=ty.mut_ref)
        return ty

    # ------------------------------------------------------------------
    # The shape of a type
    # ------------------------------------------------------------------

    def _debug_shape(self, ty: rast.Type) -> DebugShape:
        """How `ty` (past its aliases) prints."""
        if isinstance(ty, rast.RefType):
            return DebugShape('ref', elem=self._debug_type(ty.inner))
        name, _ = self._field_dispatch_name(ty)
        if name is not None and self._display_method(name, 'Debug', 'show_debug') is not None:
            return DebugShape('impl', name=name)
        if isinstance(ty, rast.ArrayType):
            return DebugShape('array', elem=self._debug_type(ty.inner),
                              count=self._ritz_type_to_llvm(ty).count)
        if isinstance(ty, rast.TupleType):
            if not ty.elements:
                return DebugShape('unit')
            return DebugShape('tuple', parts=[
                (str(i), self._debug_type(e)) for i, e in enumerate(ty.elements)])
        if not isinstance(ty, rast.NamedType):
            return DebugShape('none')
        return self._debug_named_shape(name)

    def _debug_named_shape(self, name: str) -> DebugShape:
        """How the named type linked as `name`, with no impl, prints."""
        if name in SCALAR_TYPES:
            return DebugShape('scalar')
        if name in self.enum_types:
            return DebugShape('enum', name=name)
        fields = self.struct_fields.get(name)
        if fields is None or name in TEXT_TYPES:
            return DebugShape('none')
        parts = [(f, self._debug_type(t)) for f, t in fields]
        held = LIST_FIELDS.get(name.split('$')[0])
        if held is not None:
            of = dict(parts).get(held[0])
            if isinstance(of, rast.PtrType) and held[1] in dict(parts):
                return DebugShape('list', name=name, elem=self._debug_type(of.inner),
                                  parts=[(f, dict(parts)[f]) for f in held])
        return DebugShape('record', name=name, parts=parts)

    def _debug_variant_parts(self, variant: rast.Variant) -> List[Tuple[str, rast.Type]]:
        """`variant`'s payload, each field by its name or its place."""
        names = variant.field_names or [str(i) for i in range(len(variant.fields))]
        return [(n, self._debug_type(t)) for n, t in zip(names, variant.fields)]

    # ------------------------------------------------------------------
    # The check: every type in the value has a form, and whether one's impl
    # needs a Writer
    # ------------------------------------------------------------------

    def _check_debug(self, ty: rast.Type, span) -> bool:
        """Refuse `ty` if a type in it has no Debug; True if one has an impl."""
        while isinstance(ty, rast.RefType):
            ty = self._debug_type(ty.inner)
        return self._check_debug_part(ty, self._show_type(ty), None, [], span)

    def _check_debug_part(self, ty, path: str, owner: Optional[str], within, span) -> bool:
        """_check_debug of the part at `path`, inside `owner`, the nearest type
        an impl can be written for; `within` are the types it is a part of."""
        shape = self._debug_shape(ty)
        spelling = self._show_type(ty)
        if shape.kind == 'none':
            raise self._debug_missing(spelling, span, None if owner is None else path,
                                      spelling if isinstance(ty, rast.NamedType) else owner)
        if shape.kind == 'impl':
            return True
        if shape.kind in ('record', 'enum'):
            if shape.name in within:
                raise EmitError(
                    f"type `{spelling}` contains itself, so Debug can't be derived "
                    f"for `{path}`; add `impl Debug for {spelling}`", span)
            within = within + [shape.name]
            owner = spelling
        elif owner is None:
            owner = spelling
        needs = False
        for part, part_ty in self._debug_parts(shape):
            needs = self._check_debug_part(part_ty, path + part, owner, within, span) or needs
        return needs

    def _debug_parts(self, shape: DebugShape) -> List[Tuple[str, rast.Type]]:
        """The types a value of `shape` holds, each with its step in a path."""
        if shape.kind == 'ref':
            return [('', shape.elem)]
        if shape.kind in ('list', 'array'):
            return [('[]', shape.elem)]
        if shape.kind in ('record', 'tuple'):
            return [(f'.{name}', ty) for name, ty in shape.parts]
        if shape.kind == 'enum':
            return [(f'.{v.name}.{name}', ty) for v in self.enum_types[shape.name][1]
                    for name, ty in self._debug_variant_parts(v)]
        return []

    @staticmethod
    def _debug_missing(spelling: str, span, path: Optional[str] = None,
                       impl: Optional[str] = None) -> EmitError:
        needed = "" if path is None else f", needed for `{path}`"
        return EmitError(f"type `{spelling}` doesn't implement Debug{needed}; "
                         f"add `impl Debug for {impl or spelling}`", span)

    # ------------------------------------------------------------------
    # The lowering
    # ------------------------------------------------------------------

    def _emit_debug_at(self, at: ir.Value, ty: rast.Type, sink, span) -> None:
        """Write the `ty` at the address `at`, a type _check_debug passed."""
        shape = self._debug_shape(ty)
        if shape.kind == 'ref':
            self._emit_debug_at(self.builder.load(at), shape.elem, sink, span)
        elif shape.kind == 'impl':
            self._emit_display_call_at(at, ty, shape.name, 'show_debug', sink, span)
        elif shape.kind == 'scalar':
            self._emit_scalar_debug(self.builder.load(at), ty, sink)
        elif shape.kind == 'unit':
            self._sink_write_const(sink, "()")
        elif shape.kind == 'record':
            self._sink_write_const(sink, self._show_type(ty))
            self._emit_debug_fields(shape.parts, self._debug_struct_fields(at, shape),
                                    sink, span)
        elif shape.kind == 'tuple':
            self._sink_write_const(sink, "(")
            for i, (_, part_ty) in enumerate(shape.parts):
                if i:
                    self._sink_write_const(sink, ", ")
                self._emit_debug_at(self._debug_field_ptr(at, i), part_ty, sink, span)
            self._sink_write_const(sink, ",)" if len(shape.parts) == 1 else ")")
        elif shape.kind == 'enum':
            self._emit_enum_debug(at, shape.name, sink, span)
        elif shape.kind == 'array':
            first = self.builder.gep(at, [ir.Constant(self.i64, 0), ir.Constant(self.i64, 0)])
            self._emit_list_debug(first, ir.Constant(self.i64, shape.count), shape.elem,
                                  sink, span)
        else:
            data, length = (self.builder.load(self._debug_field_ptr(
                at, self._get_struct_field_index(shape.name, f))) for f, _ in shape.parts)
            self._emit_list_debug(data, length, shape.elem, sink, span)

    def _debug_field_ptr(self, at: ir.Value, index: int) -> ir.Value:
        return self.builder.gep(at, [ir.Constant(self.i32, 0), ir.Constant(self.i32, index)])

    def _debug_struct_fields(self, at: ir.Value, shape: DebugShape) -> List[ir.Value]:
        return [self._debug_field_ptr(at, i) for i in range(len(shape.parts))]

    def _emit_debug_fields(self, parts, places, sink, span) -> None:
        """` { name: value, ... }`, or nothing for no fields."""
        for i, ((name, ty), place) in enumerate(zip(parts, places)):
            self._sink_write_const(sink, f"{', ' if i else ' { '}{name}: ")
            self._emit_debug_at(place, ty, sink, span)
        if parts:
            self._sink_write_const(sink, " }")

    def _emit_scalar_debug(self, value: ir.Value, ty: Optional[rast.Type], sink):
        """An integer's or a bool's Debug, which is its Display."""
        if value.type != self.i1:
            ptr, length = self._format_int_digits(value, None, rtype=ty)
            return self._sink_write_ptr(sink, ptr, length)
        zero = ir.Constant(self.i64, 0)
        texts = [self.builder.gep(self._get_string_constant(t), [zero, zero])
                 for t in ("true", "false")]
        ptr = self.builder.select(value, *texts)
        length = self.builder.select(value, ir.Constant(self.i64, 4), ir.Constant(self.i64, 5))
        return self._sink_write_ptr(sink, ptr, length)

    def _emit_list_debug(self, first: ir.Value, count: ir.Value, elem: rast.Type,
                         sink, span) -> None:
        """`[a, b]`: the `count` elements from the address `first`."""
        self._sink_write_const(sink, "[")
        slot = self.builder._entry_alloca(self.i64, "debug.at")
        self.builder.store(ir.Constant(self.i64, 0), slot)
        blocks = [self.current_fn.append_basic_block(f"debug.{role}")
                  for role in ("next", "item", "comma", "elem", "end")]
        next_, item, comma, elem_block, end = blocks
        self.builder.branch(next_)
        self.builder.position_at_end(next_)
        index = self.builder.load(slot)
        self.builder.cbranch(self.builder.icmp_signed('<', index, count), item, end)
        self.builder.position_at_end(item)
        self.builder.cbranch(self.builder.icmp_signed('>', index, ir.Constant(self.i64, 0)),
                             comma, elem_block)
        self.builder.position_at_end(comma)
        self._sink_write_const(sink, ", ")
        self.builder.branch(elem_block)
        self.builder.position_at_end(elem_block)
        self._emit_debug_at(self.builder.gep(first, [index]), elem, sink, span)
        self.builder.store(self.builder.add(index, ir.Constant(self.i64, 1)), slot)
        self.builder.branch(next_)
        self.builder.position_at_end(end)
        self._sink_write_const(sink, "]")

    def _emit_enum_debug(self, at: ir.Value, name: str, sink, span) -> None:
        """The variant built, `Name`, `Name(a, b)` or `Name { field: a }`; for
        a tag that names none, `Enum(tag)`."""
        _, variants = self.enum_types[name]
        tag = self.builder.load(self._debug_field_ptr(at, 0))
        unknown = self.current_fn.append_basic_block("debug.unknown")
        end = self.current_fn.append_basic_block("debug.variant.end")
        switch = self.builder.switch(tag, unknown)
        for variant in variants:
            block = self.current_fn.append_basic_block(f"debug.{variant.name}")
            switch.add_case(self._enum_tag_const(name, variant.name), block)
            self.builder.position_at_end(block)
            self._emit_variant_debug(at, name, variant, sink, span)
            self.builder.branch(end)
        self.builder.position_at_end(unknown)
        self._sink_write_const(sink, f"{self._show_type(name)}(")
        repr_ty = rast.NamedType(span, self.enum_reprs.get(name, 'u8'), [])
        self._emit_scalar_debug(tag, repr_ty, sink)
        self._sink_write_const(sink, ")")
        self.builder.branch(end)
        self.builder.position_at_end(end)

    def _emit_variant_debug(self, at: ir.Value, name: str, variant: rast.Variant,
                            sink, span) -> None:
        self._sink_write_const(sink, variant.name)
        parts = self._debug_variant_parts(variant)
        if not parts:
            return
        index = self._get_enum_data_index(name)
        offsets, _, _ = self._enum_variant_field_layout(variant)
        places = [self._enum_field_ptr(at, index, offset, self._ritz_type_to_llvm(ty))
                  for offset, ty in zip(offsets, variant.fields)]
        if variant.field_names:
            self._emit_debug_fields(parts, places, sink, span)
            return
        self._sink_write_const(sink, "(")
        for i, ((_, ty), place) in enumerate(zip(parts, places)):
            if i:
                self._sink_write_const(sink, ", ")
            self._emit_debug_at(place, ty, sink, span)
        self._sink_write_const(sink, ")")
