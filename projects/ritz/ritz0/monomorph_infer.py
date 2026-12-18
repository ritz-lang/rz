"""Type-argument inference for generic calls, struct literals and variant
constructors (AGAST #1982, #3407): the Monomorphizer's inference half, split
out of monomorph.py to keep it under LARB's file-size limit (AGAST #3522)."""

import copy
import dataclasses
from typing import Dict, List, Optional

import ritz_ast as rast
from monomorph_core import (GenericInferError, TypeSubstitution, _names_type_param,
                            bind_type_params, is_int_literal, resolve_alias,
                            unify_type_params)


def _at(ty: rast.Type, span) -> rast.Type:
    """A copy of inferred type arg `ty`, located at the call or literal it
    was inferred for: nothing wrote it, so an error about it (a failed trait
    bound, §11.5) is reported there."""
    ty = copy.deepcopy(ty)
    ty.span = span
    return ty

class MonoInferMixin:
    """Monomorphizer methods that fill in omitted type args before instances are
    collected.  Mixed into monomorph.Monomorphizer; reads its state."""

    # ------------------------------------------------------------------
    # Type-argument inference for generic calls
    # ------------------------------------------------------------------

    def _infer_call_type_args(self, module: rast.Module) -> None:
        """Fill in the type args of every `f(args)` call to a generic `f`.

        Every fn body is walked, generic ones too: in `fn g<T>(x: T)` a call
        `f(x)` becomes `f<T>(x)`, and specialising g substitutes T as it does
        for a spelled-out call.  Calls are inferred inside-out, so `f(g(x))`
        knows g's instance before it types f's argument.
        """
        # What the expected type made of a call, a chain through it, and a
        # child block's node var, which the typing pass, run before, left as
        # the template's: by node id, and by (file, var name).
        self._expected_types: Dict[int, rast.Type] = {}
        self._children_types: Dict[tuple, rast.Type] = {}
        for item in module.items:
            if isinstance(item, rast.FnDef):
                self._infer_in_fn(item, None)
            elif isinstance(item, rast.ImplBlock):
                for method in item.methods:
                    self._infer_in_fn(method, item.type_name, item.type_params)

    def _infer_in_fn(self, fn: rast.FnDef, impl_type_name: Optional[str],
                     impl_type_params: Optional[List[str]] = None) -> None:
        if fn.body is None:
            return
        self.var_types = {}
        self._tuple_lit_names = set()
        self._infer_ret_type = fn.ret_type
        self._static_call_types: Dict[int, rast.Type] = {}
        # The slot each args-less generic struct literal fills, by id (§9.2):
        # filled top-down here and by _mark_lit_slots, read by
        # _infer_struct_lit_args.  The fn's tail is the return type's slot.
        self._lit_slots: Dict[int, rast.Type] = {}
        # A trailing child block's node var (§7.12): the `add_child` call
        # that adopts it, and the slot it fills, by name.
        self._child_adopter: Dict[str, rast.MethodCall] = {}
        self._child_slots: Dict[str, rast.Type] = {}
        self._mark_lit_slot(fn.body, fn.ret_type)
        for param in fn.params:
            param_type = param.type
            if param_type is None and param.name == 'self' and impl_type_name:
                args = [rast.NamedType(fn.span, tp, []) for tp in (impl_type_params or [])]
                param_type = rast.NamedType(fn.span, impl_type_name, args)
            if param_type is not None:
                self.var_types[param.name] = param_type
        self._infer_walk(fn.body)
        self.var_types = {}
        self._tuple_lit_names = set()

    def _infer_walk(self, node) -> None:
        """Visit `node` in source order: a let's value before its name is
        typed, a call's arguments before the call.  A struct literal's
        fields are `(name, value)` tuples: walked too, so `S { v: id(3) }`
        infers id<i64> and a nested literal its args (§9.2, #3407)."""
        if isinstance(node, (list, tuple)):
            for child in node:
                self._infer_walk(child)
            return
        if not dataclasses.is_dataclass(node) or isinstance(node, type):
            return
        if isinstance(node, rast.Type):
            return
        # Slots before the values that fill them (§9.2): a literal's slot
        # decides its args before its fields are walked, so a nested literal
        # in one of its fields has a slot too.
        if isinstance(node, rast.Block):
            self._note_child_adopters(node.stmts)
        self._mark_lit_slots(node)
        if isinstance(node, rast.StructLit):
            self._struct_lit_from_slot(node)
            self._mark_field_slots(node)
        for f in dataclasses.fields(node):
            if f.name == 'span':
                continue
            self._infer_walk(getattr(node, f.name))
        if isinstance(node, (rast.LetStmt, rast.VarStmt)):
            self._note_tuple_lit_let(node)
            if node.type is None and node.name in self._child_slots:
                node.type = copy.deepcopy(self._child_slots[node.name])
                self._children_types[(node.span.file, node.name)] = node.type
            if node.type is None and node.value is not None:
                node.type = (self._static_call_type(node.value)
                             or self._infer_variant_let(node.value))
            if node.type is not None:
                self.var_types[node.name] = node.type
            elif node.value is not None:
                inferred = self._type_of(node.value)
                if inferred is not None:
                    self.var_types[node.name] = inferred
        elif isinstance(node, rast.Call):
            self._infer_one_call(node)
        elif isinstance(node, rast.MethodCall):
            self._infer_static_call(node)
        elif isinstance(node, rast.StructLit):
            self._infer_struct_lit_args(node)
        elif isinstance(node, rast.Match) and node.ctor_type is None:
            node.ctor_type = self._infer_variant_scrutinee(node.expr)

    def _argless_struct(self, lit: rast.StructLit):
        """(type params, [(field, type)]) of the generic struct an args-less
        literal names, or None when it names a plain struct or has its args.

        The built-in `Span<T>` counts when nothing declares or imports a
        `Span` (AGAST #3357): with no `import ritzlib.span` it isn't in
        generic_structs, and the emitter raised a ValueError."""
        if lit.type_args:
            return None
        struct_def = self.generic_structs.get(lit.name)
        if struct_def is not None:
            return struct_def.type_params, struct_def.fields
        if lit.name == 'Span' and 'Span' not in self.struct_defs:
            # ritzlib/span.ritz's fields.
            t = rast.NamedType(lit.span, 'T', [])
            return ['T'], [('ptr', rast.PtrType(lit.span, t, False)),
                           ('len', rast.NamedType(lit.span, 'i64', []))]
        return None

    def _mark_lit_slot(self, expr, ty: Optional[rast.Type]) -> None:
        """Record `ty` as the slot of the literal `expr` is, or ends in: a
        block's tail, each branch of an `if` / `match` (§9.2)."""
        if expr is None or ty is None:
            return
        if isinstance(expr, rast.Block):
            self._mark_child_var_slot(expr.stmts, expr.expr, ty)
            self._mark_lit_slot(expr.expr, ty)
        elif isinstance(expr, rast.Grouped):
            self._mark_lit_slot(expr.expr, ty)
        elif isinstance(expr, rast.If):
            self._mark_lit_slot(expr.then_block, ty)
            self._mark_lit_slot(expr.else_block, ty)
        elif isinstance(expr, rast.Match):
            for arm in expr.arms:
                self._mark_lit_slot(arm.body, ty)
        elif isinstance(expr, (rast.StructLit, rast.MethodCall, rast.Call)):
            self._lit_slots[id(expr)] = ty
            if isinstance(expr, rast.MethodCall) and self._keeps_instance(expr, ty):
                self._expected_types[id(expr)] = ty
                self._mark_lit_slot(expr.expr, ty)

    def _keeps_instance(self, call: rast.MethodCall, ty: rast.Type) -> bool:
        """Whether `call`, in a slot of type `ty`, gives that slot to its
        receiver (§4.4): its method, on `impl<M..> S<M..>` with `ty` an S,
        takes `self` and returns `S<M..>` at the impl's own params, so the
        receiver is the instance the call is."""
        ty = resolve_alias(ty)
        if not isinstance(ty, rast.NamedType):
            return False
        for impl in self.generic_impls.get(ty.name, ()):
            own = list(impl.type_params)
            for method in impl.methods:
                if method.name != call.method or not method.params \
                        or method.params[0].name != 'self':
                    continue
                ret = method.ret_type
                if isinstance(ret, rast.NamedType) and ret.name == ty.name \
                        and len(ret.args) == len(own) \
                        and all(isinstance(a, rast.NamedType) and not a.args
                                and a.name == o for a, o in zip(ret.args, own)):
                    return True
        return False

    def _note_child_adopters(self, stmts) -> None:
        """Each child block node var adopted by an `add_child` line among
        `stmts` (§7.12): its slot is that call's parameter, known once the
        adopter's type is, which is before the var is walked."""
        for stmt in stmts:
            if isinstance(stmt, rast.ExprStmt) and stmt.added_child \
                    and isinstance(stmt.expr, rast.MethodCall) and stmt.expr.args \
                    and isinstance(stmt.expr.args[0], rast.Ident):
                self._child_adopter[stmt.expr.args[0].name] = stmt.expr

    def _mark_child_var_slot(self, stmts, value, ty: rast.Type) -> None:
        """A block whose value is a child block's node var, `var n = column()`
        then `n`: the var's value fills the block's slot."""
        if not isinstance(value, rast.Ident):
            return
        for stmt in stmts:
            if isinstance(stmt, rast.VarStmt) and stmt.type is None \
                    and stmt.name == value.name and stmt.name.startswith('__children_'):
                self._child_slots[stmt.name] = ty
                self._mark_lit_slot(stmt.value, ty)

    def _method_param_types(self, call: rast.MethodCall):
        """The types of the params after `self` of the method `call` calls on
        a receiver of known type: a plain impl's, or a generic impl's at the
        receiver's instance args.  None when the receiver or method is unknown."""
        recv = self._type_of(call.expr)
        if isinstance(call.expr, rast.Ident) and call.expr.name in self._child_slots:
            recv = self._child_slots[call.expr.name]
        while isinstance(recv, (rast.PtrType, rast.RefType)):
            recv = recv.inner
        recv = resolve_alias(recv) if recv is not None else None
        if not isinstance(recv, rast.NamedType):
            return None
        method = self.impl_methods.get(recv.name, {}).get(call.method)
        if method is not None and method.params and method.params[0].name == 'self':
            return [p.type for p in method.params[1:]]
        for impl in self.generic_impls.get(recv.name, ()):
            if len(impl.type_params) != len(recv.args):
                continue
            subst = TypeSubstitution(dict(zip(impl.type_params, recv.args)))
            for method in impl.methods:
                if method.name == call.method and method.params \
                        and method.params[0].name == 'self':
                    return [subst.apply(p.type) if p.type is not None else None
                            for p in method.params[1:]]
        return None

    def _mark_lit_slots(self, node) -> None:
        """The slots `node` gives its values (§9.2): a typed let / var's, a
        `return`'s (the fn's return type), a call's parameters."""
        if isinstance(node, (rast.LetStmt, rast.VarStmt)) and node.type is not None:
            self._mark_lit_slot(node.value, node.type)
        elif isinstance(node, rast.VarStmt) and node.name in self._child_adopter:
            # A nested child block's node: the slot its adopter's
            # `add_child` gives it.
            types = self._method_param_types(self._child_adopter[node.name])
            if types and types[0] is not None:
                self._child_slots[node.name] = types[0]
                self._mark_lit_slot(node.value, types[0])
        elif isinstance(node, rast.ReturnStmt):
            self._mark_lit_slot(node.value, self._infer_ret_type)
        elif isinstance(node, rast.Call) and isinstance(node.func, rast.Ident) \
                and node.func.name not in self.var_types:
            fn_def = self.fn_signatures.get(node.func.name)
            params = list(fn_def.params) if fn_def is not None else []
            subst = None
            generic = self.generic_functions.get(node.func.name)
            if generic is not None and node.type_args \
                    and len(node.type_args) == len(generic.type_params):
                params = list(generic.params)
                subst = TypeSubstitution(dict(zip(generic.type_params, node.type_args)))
            elif generic is not None and not node.type_args:
                # Args still being inferred: only a param whose type names
                # none of the fn's type params is a slot (LARB R51a).
                params = [None if _names_type_param(p.type, generic.type_params) else p
                          for p in generic.params]
            for param, arg in zip(params, node.args):
                if param is not None and param.type is not None:
                    self._mark_lit_slot(arg, subst.apply(param.type) if subst else param.type)
        elif isinstance(node, rast.MethodCall):
            # A method on a receiver of known type: its params after `self`.
            for param_type, arg in zip(self._method_param_types(node) or (), node.args):
                self._mark_lit_slot(arg, param_type)

    def _mark_field_slots(self, lit: rast.StructLit) -> None:
        """A literal whose struct is known gives each field value that
        field's type as its slot: `Outer { b: Box2 { v: 8 } }` (§9.2)."""
        struct_def = self.struct_defs.get(lit.name)
        if struct_def is None:
            return
        fields = dict(struct_def.fields)
        subst = None
        params = struct_def.type_params or []
        if params and len(lit.type_args) == len(params):
            subst = TypeSubstitution(dict(zip(params, lit.type_args)))
        elif params and lit.type_args:
            return
        for name, value in lit.fields:
            field_type = fields.get(name)
            if field_type is None:
                continue
            if subst is not None:
                self._mark_lit_slot(value, subst.apply(field_type))
            elif not _names_type_param(field_type, params):
                # Args-less with no slot: a field whose type is fully known
                # is still a slot (LARB R51a); one naming a param is not, and
                # its value binds that param after it infers (§4.4).
                self._mark_lit_slot(value, field_type)

    def _struct_lit_from_slot(self, lit: rast.StructLit) -> None:
        """An args-less generic literal in a slot of its struct's instance
        takes that instance's args (§9.2 rule 1, LARB R51): `Box2 { v: 1 }` in
        a `Box2<u8>` slot is `Box2<u8> { v: 1 }`, as if written.  A slot of
        any other type leaves the args to the fields."""
        found = self._argless_struct(lit)
        slot = self._lit_slots.get(id(lit))
        if found is None or slot is None:
            return
        slot = resolve_alias(slot)
        if isinstance(slot, rast.NamedType) and slot.name == lit.name \
                and len(slot.args) == len(found[0]):
            lit.type_args = [copy.deepcopy(a) for a in slot.args]

    def _infer_struct_lit_args(self, lit: rast.StructLit) -> None:
        """An args-less generic literal with no slot binds its args from
        its field values, by section 4.4's rule for a generic call (§9.2
        rule 2, LARB R51): `Box2 { v: 1 }` is `Box2<i64>`, as `Present(1)` is,
        and an integer literal binds a bare `X` only when no other field does.
        A param no field binds, or two bind differently, is a located error
        (rule 3).  The args are written into `lit.type_args`, as if spelled
        out, so every later pass sees `Box2<i64> { .. }`.

        #3311 refused the literal; ritz1's generic_infer infers it too (#3408)."""
        found = self._argless_struct(lit)
        if found is None:
            return
        params, fields = found
        field_types = dict(fields)
        bound, conflict = bind_type_params(
            params, [(field_types.get(name), value, self._type_of(value))
                     for name, value in lit.fields])
        for tp in params:
            if tp not in bound or tp in conflict:
                raise GenericInferError(
                    f"can't infer `{tp}` for `{lit.name}`: write its type arguments, "
                    f"`{lit.name}<{', '.join(params)}> {{ .. }}`", lit.span)
        lit.type_args = [_at(bound[tp], lit.span) for tp in params]

    def _generic_variant(self, name: str):
        """(enum, variant) when `name` is a variant of a generic user enum and
        of no other enum, else None.  Option / Result are the builtin
        constructors' (#2430); two enums declaring it is #2039's error."""
        if name in self.var_types or name in self.fn_signatures \
                or name in self.generic_functions:
            return None
        found = [(e, v) for e in self.enum_defs.values() for v in e.variants
                 if v.name == name]
        if len(found) != 1:
            return None
        enum_def, variant = found[0]
        if not enum_def.type_params or enum_def.name in ('Option', 'Result'):
            return None
        return enum_def, variant

    def _infer_variant_scrutinee(self, value: rast.Expr) -> Optional[rast.Type]:
        """The instance `match Hold(5)` / `match Gone` builds, `Hold` a
        variant of a generic `enum W<T>` (AGAST #2437), or None for any other
        scrutinee.  A scrutinee has no slot and isn't the fn's value (#2419),
        so only the payload binds T, as for an untyped let in a fn that
        returns something else; an unbound T is the same located error.
        ritz0 crashed (`Unknown function: Hold`), ritz1 called `@Hold`."""
        while isinstance(value, rast.Grouped):
            value = value.expr
        if isinstance(value, rast.UnaryOp) and value.op in ('@', '&', '@&', '&mut'):
            value = value.operand
        return self._infer_variant_let(value)

    def _infer_variant_let(self, value: rast.Expr) -> Optional[rast.Type]:
        """The type of an untyped `let s = Full(5)` / `var s = Empty`, `Full`
        a variant of a generic `enum Slot<T>` (AGAST #2927), or None for any
        other initialiser.

        The typing pass types the constructor at its instance (AGAST #4057):
        the fn's return type when it is an instance of that enum, as #2430
        has it for `let o = Some(5)` (a let's value only: a scrutinee's is
        what its payload binds), else
        the instance the payload binds, by section 4.4's rule for a generic
        call: `Full(5)` is a `Slot<i64>`.  A type param the payload leaves
        unbound (any of a unit variant's), which the table leaves bare, is a
        located error here: ritz0 crashed unlocated and ritz1 called `@Full`.
        """
        if isinstance(value, rast.Call) and isinstance(value.func, rast.Ident) \
                and not value.type_args:
            name = value.func.name
        elif isinstance(value, rast.Ident):
            name = value.name
        else:
            return None
        found = self._generic_variant(name)
        if found is None:
            return None
        enum_def, variant = found
        params = enum_def.type_params
        ty = self._type_of(value)
        if isinstance(ty, rast.NamedType) and ty.name == enum_def.name \
                and len(ty.args) == len(params):
            return copy.deepcopy(ty)
        # The first param no typed payload names, else (two bind it
        # differently) the first.
        args = value.args if isinstance(value, rast.Call) else []
        tp = next((tp for tp in params
                   if not any(_names_type_param(f, [tp]) and self._type_of(a) is not None
                              for f, a in zip(variant.fields, args))), params[0])
        raise GenericInferError(
            f"can't infer `{tp}` for `{name}`: give the binding a type", value.span)

    def _infer_one_call(self, call: rast.Call) -> None:
        """Bind the type params of a generic `f(args)` from its arguments.

        An argument binds each T its parameter's type mentions, matched
        structurally (`T`, `@T`, `*T`, `Vec<T>`, `@Vec<T>`...).  An integer
        literal binds a bare `T` param only when no other argument binds T,
        so `vec_push(@&v, 3)` on a Vec<i32> is vec_push<i32>.  A T no
        argument binds, or two bind differently, is a located error.
        """
        if call.type_args or not isinstance(call.func, rast.Ident):
            return
        fn_name = call.func.name
        fn_def = self.generic_functions.get(fn_name)
        if fn_def is None or fn_name in self.var_types:
            return
        params = fn_def.type_params
        bound, conflict = bind_type_params(
            params, [(param.type, arg, self._type_of(arg))
                     for param, arg in zip(fn_def.params, call.args)])
        self.trait_impls.bind_from_bounds(params, fn_def.type_param_bounds or {}, bound)
        # What the arguments leave unbound, the expected type binds through
        # the return type (§4.4); a param both bind differently is in conflict.
        slot = self._lit_slots.get(id(call))
        if slot is not None and fn_def.ret_type is not None \
                and any(tp not in bound for tp in params):
            unify_type_params(fn_def.ret_type, slot, params, bound, conflict)
        for tp in params:
            if tp not in bound or tp in conflict:
                raise GenericInferError(
                    f"can't infer `{tp}` for `{fn_name}`: write `{fn_name}<{tp}>(...)`",
                    call.span)
        call.type_args = [_at(bound[tp], call.span) for tp in params]
        if slot is not None and fn_def.ret_type is not None:
            self._expected_types[id(call)] = TypeSubstitution(
                dict(zip(params, call.type_args))).apply(fn_def.ret_type)

    def _expected_type_of(self, expr) -> Optional[rast.Type]:
        """The type the expected type gave `expr` (§4.4), or None."""
        if isinstance(expr, rast.Ident):
            return self._children_types.get((expr.span.file, expr.name))
        return self._expected_types.get(id(expr))

    def _generic_static_method(self, call: rast.MethodCall):
        """(impl type params, method) of the inherent generic impl that
        `call`, a `Slot.mk(args)`, calls statically, else None."""
        recv = call.expr
        if not isinstance(recv, rast.Ident) or recv.name in self.var_types:
            return None
        for impl in self.generic_impls.get(recv.name, ()):
            if impl.trait_name is not None:
                continue
            for method in impl.methods:
                if method.name == call.method:
                    if method.params and method.params[0].name == 'self':
                        return None
                    return impl.type_params, method
        return None

    def _infer_static_call(self, call: rast.MethodCall) -> None:
        """Name the instance a static call `Slot.mk(args)` on `impl<T>
        Slot<T>` is on, when its arguments and its slot bind every T.

        The arguments bind by section 4.4's call rule, an integer literal
        excepted: it binds nothing here, so `let c: Cell<u8> = Cell.mk(200)`
        is the slot's u8.  The slot, a typed let's, the fn's return type, a
        param's, binds through the method's return type, so `-> Result<Cell<T>,
        E>` into a `Result<Cell<u8>, E>` is Cell<u8>.  Bound, the receiver is
        the instance, as if written `Cell<u8>.mk(200)`.  In a generic body
        the instance names the body's own params (`Sync<A>.new(out)`), and
        each specialisation substitutes them.  Unbound, or bound two ways, the
        call is left as written, for the emitter to refuse at it."""
        found = self._generic_static_method(call)
        if found is None:
            return
        params, method = found
        bound, conflict = bind_type_params(
            params, [(param.type, arg, self._type_of(arg))
                     for param, arg in zip(method.params, call.args)
                     if not is_int_literal(arg)])
        slot = self._lit_slots.get(id(call))
        if slot is not None and method.ret_type is not None:
            unify_type_params(method.ret_type, slot, params, bound, conflict)
        if any(tp not in bound or tp in conflict for tp in params):
            return
        recv = call.expr
        args = [_at(bound[tp], recv.span) for tp in params]
        call.expr = rast.TypeExpr(recv.span, rast.NamedType(recv.span, recv.name, args))
        self._static_call_types[id(call)] = \
            TypeSubstitution(dict(zip(params, args))).apply(method.ret_type)

    def _static_call_type(self, value: rast.Expr) -> Optional[rast.Type]:
        """The type of an inferred static call `Slot.mk(v)`, its method's
        return type at the instance, which types an untyped let of it: the
        typing pass, before inference, has the template's `Slot<T>`."""
        while isinstance(value, rast.Grouped):
            value = value.expr
        ty = self._static_call_types.get(id(value))
        return copy.deepcopy(ty) if ty is not None else None
