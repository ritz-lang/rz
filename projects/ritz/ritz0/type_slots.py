"""TypeChecker's slot typing: the return / tail slot an expression fills, and
typing a literal, arm or variant constructor into it (`_infer_into`).  Split
out of type_checker.py to keep it under LARB's file-size limit (AGAST #3522)."""

import copy
from typing import List, Optional

import let_rules
import ritz_ast as rast
from monomorph_core import TypeSubstitution, bind_type_params
from tail_value import value_tails

# The emitter's own carriers and the variants each declares.
CARRIER_VARIANTS = {'Option': ('Some', 'None'), 'Result': ('Ok', 'Err')}
CARRIER_NAMES = frozenset(name for names in CARRIER_VARIANTS.values() for name in names)


def bare_variant_name(expr: rast.Expr) -> Optional[str]:
    """The variant a bare `V` / `V(..)` names, or a bare carrier name the
    import resolver wrote qualified (`bare_carrier`), else None."""
    if isinstance(expr, rast.Ident):
        return expr.name
    if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
        return expr.func.name
    if getattr(expr, 'bare_carrier', False):
        return expr.field if isinstance(expr, rast.Field) else expr.method
    return None


class SlotInferMixin:
    """TypeChecker methods that type an expression against the slot it fills.
    Mixed into type_checker.TypeChecker; reads its current fn and tail state."""

    # By-value slots (LANGUAGE_SPEC §13.2)

    def _ret_slot(self) -> Optional[rast.Type]:
        return self.current_fn.ret_type if self.current_fn else None

    def _infer_returned(self, value: rast.Expr, span: Optional[rast.Span]) -> rast.Type:
        """The type of `return value`'s value.  `return ()` from a fn that
        returns nothing is refused, in ritz1's words."""
        if (isinstance(value, rast.TupleLit) and not value.elements
                and self.current_fn is not None and self.current_fn.ret_type is None):
            self._error(let_rules.VALUE_RETURNED_BY_PROCEDURE, span)
        return self._infer_into(value, self._ret_slot())

    def _take_tail_slot(self) -> Optional[rast.Type]:
        slot, self._tail_slot = self._tail_slot, None
        return slot

    def _take_discarding(self) -> bool:
        discarding, self._discarding = self._discarding, False
        return discarding

    def _infer_discarded(self, expr: rast.Expr) -> rast.Type:
        """The type of `expr`, whose value is dropped: an expression
        statement, the tail of a unit fn or a loop body, an arm of a dropped
        `if`/`match`.  A dropped `if` or `match` is a statement, and its arms
        needn't agree (AGAST #3593); the emitter never joins them."""
        inner = expr
        while isinstance(inner, rast.Grouped):
            inner = inner.expr
        if isinstance(inner, (rast.If, rast.Match, rast.Block)):
            self._discarding = True
            ty = self._infer_type(inner)
            self._discarding = False
            return ty
        return self._infer_type(expr)

    def _infer_arm(self, body: rast.Expr, slot: Optional[rast.Type],
                   discarded: bool) -> rast.Type:
        """An arm's or branch's value: dropped with its `if`/`match`, or
        landing in the slot that one lands in.  A dropped one is judged as
        any discarded statement (LARB R69, AGAST #3968): a branch of an `if`
        used as a statement, else-less always, or an arm of a `match` used
        as one, is never a value, so a whole array there is refused."""
        if not discarded:
            return self._infer_into(body, slot)
        ty = self._infer_discarded(body)
        self._check_discarded(body, ty)
        return ty

    def _infer_into(self, expr: rast.Expr, slot: Optional[rast.Type]) -> rast.Type:
        """The type of `expr`, whose value lands in a `slot`-typed place.
        `if`, `match` and block tails land there too, each in its own scope,
        as do the parts of a literal the slot types."""
        if isinstance(expr, rast.Grouped):
            return self._infer_into(expr.expr, slot)
        if isinstance(expr, (rast.If, rast.Match, rast.Block)):
            self._tail_slot = slot
            ty = self._infer_type(expr)
            self._tail_slot = None
            return ty
        saved = (self._carrier_in_slot, self._carrier_slot)
        self._carrier_in_slot = self._slot_carrier(expr, slot)
        self._carrier_slot = slot if self._carrier_in_slot is not None else None
        ty = self._infer_type(expr)
        self._carrier_in_slot, self._carrier_slot = saved
        ty = self._slot_variant_type(expr, ty, slot)
        ty = self._slot_array_type(expr, ty, slot)
        ty = self._slot_string_type(expr, ty, slot)
        if slot is not None and self._is_vec_range_view(expr, ty, slot):
            # A view of the Vec there, so if arms agree. Its element is the
            # Vec's: a generic slot's `Span<T>` would bind T to itself.
            ty = rast.NamedType(expr.span, 'Span', [self._resolve_alias(ty).args[0]])
            # Monomorph reads it: a view wants no copying Vec<T>.slice.
            self.typed.record(expr, ty)
        self._check_ref_slot(expr, ty, slot)
        self._check_array_slot(expr, ty, slot)
        self._check_parts(expr, slot)
        if slot is not None and slot is self._ret_slot():
            self._check_array_into_scalar(expr, ty, slot)
            self._check_return(expr)
        self._check_other_referent(expr, ty, slot)
        return ty

    def _slot_variant_type(self, expr: rast.Expr, ty: rast.Type,
                           slot: Optional[rast.Type]) -> rast.Type:
        """A bare variant `V` or `V(..)` in a slot whose enum declares `V` is
        the slot's variant, as the emitter builds it (AGAST #3602):
        variant_to_enum holds the last enum to declare the name, so an
        `enum Display` with a `None` made every `None` Display's.  Option and
        Result are the emitter's own, so their slots declare their variants
        with or without ritzlib's enum in scope.  Anything else keeps `ty`."""
        if getattr(expr, 'bare_carrier', False):
            in_slot = self._slot_carrier(expr, slot) is not None
            return copy.copy(self._resolve_alias(slot)) if in_slot else ty
        name = bare_variant_name(expr)
        if name is None:
            return ty
        # No local can be named like a variant, so the name is
        # the variant.
        if slot is None or name not in self.variant_to_enum:
            return ty
        base = self._resolve_alias(slot)
        if not isinstance(base, rast.NamedType):
            return ty
        if name in CARRIER_VARIANTS.get(base.name, ()) or self._declares_variant(base, name):
            return copy.copy(base)
        return ty

    def _slot_array_type(self, expr: rast.Expr, ty: rast.Type,
                         slot: Optional[rast.Type]) -> rast.Type:
        """An array literal of bare variants (`[None, None]` beside a user
        enum's `None`), or a fill of one (`[None; N]`), in an `[N]Option<T>`
        slot is the slot's array: each element is the slot's variant, as
        _slot_variant_type types one alone.  Anything else keeps `ty`."""
        if slot is None:
            return ty
        if isinstance(expr, rast.ArrayLit) and expr.elements:
            elements = expr.elements
        elif isinstance(expr, rast.ArrayFill):
            elements = [expr.value]
        else:
            return ty
        base = self._resolve_alias(slot)
        if not isinstance(base, rast.ArrayType):
            return ty
        if all(self._slot_variant_type(e, None, base.inner) is not None for e in elements):
            return copy.copy(base)
        return ty

    def _slot_carrier(self, expr: rast.Expr,
                      slot: Optional[rast.Type]) -> Optional[rast.Expr]:
        """`expr` when it is a bare `Some` / `None` / `Ok(..)` / `Err(..)`
        landing in an Option or Result slot, else None.  The slot names the
        carrier, so the variant is its constructor however many user enums
        also declare the name (AGAST #4945; ritz1's users_variant_wins):
        goliath's `ErrorCode` and harland's `VtdDma` each declaring a unit
        `Ok` made every `Ok(())` in the kernel #2039's ambiguity error."""
        name = bare_variant_name(expr)
        if name is None:
            return None
        base = self._resolve_alias(slot) if slot is not None else None
        if isinstance(base, rast.NamedType) and name in CARRIER_VARIANTS.get(base.name, ()):
            return expr
        return None

    def _check_if(self, expr: rast.If) -> rast.Type:
        """Type check if expression."""
        slot, discarded = self._take_tail_slot(), self._take_discarding()
        cond_type = self._used_type(expr.cond)
        if not self._is_bool_or_opaque(cond_type):
            self._error(f"if condition must be bool, got {self._type_str(cond_type)}",
                      expr.cond.span)
        held = self._hold_carrier_ambiguity([expr.then_block, expr.else_block], slot, discarded)
        try:
            return self._check_if_arms(expr, slot, discarded)
        finally:
            self._release_carrier_ambiguity(held)

    def _check_if_arms(self, expr: rast.If, slot: Optional[rast.Type],
                       discarded: bool) -> rast.Type:
        """An if's type: its branches', joined."""
        self._push_scope()
        then_type = rast.NamedType(expr.span, 'void', [])
        for stmt in expr.then_block.stmts:
            self._check_stmt(stmt)
        if expr.then_block.expr:
            then_type = self._infer_arm(expr.then_block.expr, slot, discarded)
        self._pop_scope()

        if expr.else_block:
            self._push_scope()
            else_type = rast.NamedType(expr.span, 'void', [])
            for stmt in expr.else_block.stmts:
                self._check_stmt(stmt)
            if expr.else_block.expr:
                else_type = self._infer_arm(expr.else_block.expr, slot, discarded)
            self._pop_scope()

            # Both branches should have same type
            then_expr, else_expr = expr.then_block.expr, expr.else_block.expr
            if self._carrier_join(else_expr, then_expr, then_type):
                return then_type
            if self._carrier_join(then_expr, else_expr, else_type):
                return else_type
            if self._value_fits(else_expr, else_type, then_type):
                return then_type
            if self._value_fits(then_expr, then_type, else_type):
                return else_type
            if not discarded:   # a dropped if's branches needn't agree
                self._error(f"if branches have different types: {self._type_str(then_type)} "
                            f"and {self._type_str(else_type)}",
                            (expr.else_block.expr or expr).span)
            return then_type

        return then_type

    def _carrier_join(self, body: Optional[rast.Expr], other_body: Optional[rast.Expr],
                      other: rast.Type) -> bool:
        """True when `body`, an if branch or match arm, joins `other_body`, one
        of type `other`, as the carrier that one builds.  Each of `body`'s
        value tails is a bare `None` / `Some(..)` / `Ok(..)` / `Err(..)` that,
        with no slot to name the carrier, was typed as a user enum declaring
        the name.  The other arm names the carrier then, as a slot would
        (_slot_carrier): by its type, or by being that carrier's constructors
        itself (`Some(3)`, typed before its T is known).  Each tail of `body`
        is retyped `other`."""
        carrier = self._arm_carrier(other_body, other)
        if carrier is None:
            return False
        tails = list(value_tails(body))
        if not tails or not all(self._users_variant(tail, CARRIER_VARIANTS[carrier])
                                for tail in tails):
            return False
        for tail in tails:
            self.typed.record(tail, copy.copy(other))
            self._joined_tails.add(id(tail))
        return True

    def _hold_carrier_ambiguity(self, bodies, slot: Optional[rast.Type],
                                discarded: bool) -> List[int]:
        """Hold the ambiguity error for each arm tail of an if / match
        with no slot that is named like a carrier ctor: another arm may name
        the carrier (_carrier_join), as a slot would.  Returns the tails held,
        for _release_carrier_ambiguity."""
        if slot is not None or discarded:
            return []
        held = []
        for body in bodies:
            for tail in value_tails(body):
                if (bare_variant_name(tail) in CARRIER_NAMES
                        and id(tail) not in self._held_ambiguity):
                    self._held_ambiguity[id(tail)] = None
                    held.append(id(tail))
        return held

    def _release_carrier_ambiguity(self, held: List[int]) -> None:
        """Report each held ambiguity whose tail no join made its carrier's."""
        for key in held:
            owed = self._held_ambiguity.pop(key)
            if owed is not None and key not in self._joined_tails:
                self._error(*owed)

    def _arm_carrier(self, body: Optional[rast.Expr], ty: rast.Type) -> Optional[str]:
        """'Option' or 'Result' when an arm of type `ty` builds that carrier:
        typed as it, or each value tail one of its constructors no user enum
        took.  Else None."""
        base = self._resolve_alias(ty)
        if isinstance(base, rast.NamedType):
            name = base.name.split('$', 1)[0]
            if name in CARRIER_VARIANTS:
                return name
        tails = list(value_tails(body))
        for carrier, variants in CARRIER_VARIANTS.items():
            if tails and all(bare_variant_name(tail) in variants
                             and not self._users_variant(tail, variants) for tail in tails):
                return carrier
        return None

    def _users_variant(self, tail: rast.Expr, variants) -> bool:
        """`tail` is a bare one of `variants` that a user enum declares, and
        that nothing typed as a carrier: the user's, or ambiguous."""
        name = bare_variant_name(tail)
        if name not in variants or not self.variant_declarers.get(name):
            return False
        own = self._resolve_alias(self._tail_type(tail))
        return not (isinstance(own, rast.NamedType)
                    and own.name.split('$', 1)[0] in CARRIER_VARIANTS)

    def _slot_string_type(self, expr: rast.Expr, ty: rast.Type,
                          slot: Optional[rast.Type]) -> rast.Type:
        """A `"..."` in a `*u8` slot is still typed `*u8` here (LARB R3), so
        this pass's own slot checks (_check_ref_slot et al.) treat it as
        compatible rather than raising their own, differently-worded
        mismatch: the literal's actual fate is the emitter's
        `_literal_into_slot`, which refuses it outright (AGAST #4694) rather
        than emitting it as one. Anything else keeps `ty`."""
        if not isinstance(expr, rast.StringLit) or slot is None:
            return ty
        base = self._resolve_alias(slot)
        if not (isinstance(base, rast.PtrType) and isinstance(base.inner, rast.NamedType)
                and base.inner.name == 'u8' and not base.inner.args):
            return ty
        ty = rast.PtrType(expr.span, rast.NamedType(expr.span, 'u8', []), mutable=False)
        self.typed.record(expr, ty)
        return ty

    def _check_variant_unambiguous(self, expr: rast.Expr, name: str,
                                   span: Optional[rast.Span]) -> None:
        """A bare variant `expr` two or more concrete user enums declare is an
        error wherever it appears (AGAST #2039), with the emitter's text: the
        two alphabetically-first declarers.  Match arms resolve against the
        scrutinee and don't come here; a carrier's variant in its own slot is
        the carrier's (_slot_carrier)."""
        declarers = self.variant_declarers.get(name, ())
        if len(declarers) >= 2 and expr is not self._carrier_in_slot:
            a, b = sorted(declarers)[:2]
            message = (f"ambiguous enum variant '{name}': declared by enum '{a}' and "
                       f"enum '{b}'; qualify it, e.g. '{a}.{name}'")
            if id(expr) in self._held_ambiguity:
                self._held_ambiguity[id(expr)] = (message, span)
            else:
                self._error(message, span)

    def _check_parts(self, expr: rast.Expr, slot: Optional[rast.Type]) -> None:
        """The elements of a literal or the payload of a variant landing in
        `slot`, which says what each part is."""
        slot = self._resolve_alias(slot) if slot is not None else None
        self._check_literal_length(expr, slot)
        if isinstance(expr, rast.ArrayLit) and isinstance(slot, rast.ArrayType):
            for element in expr.elements:
                self._infer_into(element, slot.inner)
        elif isinstance(expr, rast.ArrayFill) and isinstance(slot, rast.ArrayType):
            self._infer_into(expr.value, slot.inner)
        elif isinstance(expr, rast.TupleLit) and isinstance(slot, rast.TupleType):
            for element, part in zip(expr.elements, slot.elements):
                self._infer_into(element, part)
        elif isinstance(slot, rast.NamedType) and slot.name in self.enums:
            if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident) \
                    and self._declares_variant_named(slot.name, expr.func.name):
                self._check_payload(expr.args, slot.name, expr.func.name, slot.args)
            elif isinstance(expr, rast.MethodCall) and self._names_variant(expr, slot.name):
                self._check_payload(expr.args, slot.name, expr.method, slot.args)
        elif isinstance(slot, rast.NamedType) and isinstance(expr, rast.Call) \
                and isinstance(expr.func, rast.Ident) and len(expr.args) == 1:
            # The emitter's own Option and Result: the slot names the payload.
            part = {'Some': 0, 'Ok': 0, 'Err': 1}.get(expr.func.name)
            if slot.name in ('Option', 'Result') and part is not None and part < len(slot.args):
                self._infer_into(expr.args[0], slot.args[part])

    def _names_variant(self, expr: rast.MethodCall, enum_name: str) -> bool:
        """Is `expr` `E.V(..)`, a variant of `enum_name` built through a type
        name?  `r.unwrap_or(None)` landing in an Option slot is a method
        call, whose arguments its own slots typed."""
        return (self._type_receiver_name(expr.expr) is not None
                and self._declares_variant_named(enum_name, expr.method))

    def _declares_variant_named(self, enum_name: str, variant: str) -> bool:
        """Does `enum_name` declare `variant`?  A call `wrap(None)` landing in
        its slot is no variant, and its arguments its own params typed."""
        enum = self.enums.get(enum_name)
        return enum is not None and any(v.name == variant for v in enum.variants)

    def _carrier_payload(self, expr: rast.Call) -> Optional[List[Optional[rast.Type]]]:
        """The slots of carrier constructor `expr`'s payload, when it is the
        carrier its slot names (_infer_into): `Ok(None)` landing in a
        Result<Option<T>, E> puts its `None` in an Option<T>, however many
        user enums declare an `Ok`.  None when `expr` is no carrier."""
        if expr is not self._carrier_in_slot or self._carrier_slot is None:
            return None
        slot = self._resolve_alias(self._carrier_slot)
        name = bare_variant_name(expr)
        enum = self.enums.get(slot.name)
        if enum is not None:
            return self._payload_slots(enum, name, slot.args)
        # The emitter's own Option / Result, undeclared here.
        part = {'Some': 0, 'Ok': 0, 'Err': 1}.get(name)
        if part is None or part >= len(slot.args):
            return None
        return [slot.args[part]]

    def _carrier_args(self, expr: rast.Expr, enum_name: str) -> Optional[List[rast.Type]]:
        """The type arguments of the `enum_name` slot `expr` is the carrier
        constructor in (_infer_into), else None."""
        if expr is not self._carrier_in_slot or self._carrier_slot is None:
            return None
        slot = self._resolve_alias(self._carrier_slot)
        if isinstance(slot, rast.NamedType) and slot.name == enum_name:
            return slot.args
        return None

    def _check_payload(self, args: List[rast.Expr], enum_name: Optional[str],
                       variant: str, type_args: Optional[List[rast.Type]] = None
                       ) -> List[rast.Type]:
        """The arguments of `enum_name`'s `variant`, or of an unknown enum's;
        returns their types.  `type_args` are the slot's arguments of a
        generic enum: ritzlib's `Ok(None)` in a `Result<Option<T>, E>` slot
        types its payload into `Option<T>`, not the bare `T`."""
        enum = self.enums.get(enum_name) if enum_name else None
        fields = self._payload_slots(enum, variant, type_args) if enum else []
        types = self._infer_payload(args, fields)
        for i, (arg, actual, field) in enumerate(zip(args, types, fields)):
            # A float is no integer (§7.5).
            if self._is_float(actual) and self._is_integer_type(field):
                self._error(f"payload {i+1} of `{enum.name}.{variant}`: expected "
                            f"{self._type_str(field)}, got {self._type_str(actual)}", arg.span)
        return types

    def _infer_payload(self, args: List[rast.Expr],
                       fields: List[Optional[rast.Type]]) -> List[rast.Type]:
        """The types of a variant's `args`, each landing in its field."""
        return [self._infer_into(arg, fields[i] if i < len(fields) else None)
                for i, arg in enumerate(args)]

    def _payload_slots(self, enum, variant: str,
                       type_args: Optional[List[rast.Type]]) -> List[rast.Type]:
        """`enum`'s `variant`'s fields, at `type_args` when they fill its
        type params."""
        found = next((v for v in enum.variants if v.name == variant), None)
        fields = found.fields if found is not None else []
        params = enum.type_params or []
        if type_args and len(type_args) == len(params):
            subst = dict(zip(params, type_args))
            fields = [self._subst_type(f, subst) for f in fields]
        return fields

    def _variant_type(self, expr: rast.Expr, name: str, args: List[rast.Expr],
                      arg_types: List[rast.Type]) -> rast.Type:
        """The type of variant constructor `expr` (`V(args)` or a unit `V`):
        its enum, and for a generic user enum's (AGAST #4057) the instance it
        builds, which monomorph reads (`_infer_variant_let`): the written
        args (`Full<u8>(5)`), else the fn's return type for an untyped let's
        value when that's an instance of the enum (#2430, #2927), else what
        the payload binds (§4.4): `Full(5)` is a `Slot<i64>`.  Unbound, it is
        the bare enum, for monomorph to report located.  A slot whose enum
        declares the variant overrides this (_slot_variant_type)."""
        enum_name = self.variant_to_enum[name]
        bare = rast.NamedType(expr.span, enum_name, [])
        enum = self.enums.get(enum_name)
        # Option / Result are the builtin constructors'; a variant
        # several enums declare, or named like a fn, is monomorph's to skip.
        if enum is None or not enum.type_params or enum_name in ('Option', 'Result') \
                or self.variant_owners.get(name) != 1 or name in self.functions:
            return bare
        params = enum.type_params
        written = getattr(expr, 'type_args', None)
        if written:
            if len(written) != len(params):
                return bare
            return rast.NamedType(expr.span, enum_name, list(written))
        ret = self._ret_slot()
        if id(expr) in self._untyped_let_values and isinstance(ret, rast.NamedType) \
                and ret.name == enum_name and len(ret.args) == len(params):
            return ret
        variant = next(v for v in enum.variants if v.name == name)
        pairs = [(field, arg, self._binding_type(arg, ty))
                 for field, arg, ty in zip(variant.fields, args, arg_types)]
        bound, conflict = bind_type_params(params, pairs, self._resolve_alias)
        if all(tp in bound and tp not in conflict for tp in params):
            return rast.NamedType(expr.span, enum_name, [bound[tp] for tp in params])
        return bare

    def _method_ret(self, fn_sig, receiver: rast.Type, own_method: bool) -> rast.Type:
        """`fn_sig`'s return type for a method call on `receiver` (AGAST
        #3554): `Self` is the receiver, and a generic receiver's type args
        substitute the impl's type params (an impl method)."""
        ret = fn_sig.ret_type
        if isinstance(ret, rast.NamedType) and ret.name == 'Self' and not ret.args:
            return receiver
        if not isinstance(receiver, rast.NamedType):
            return ret
        if own_method:
            params = [] if fn_sig.type_params else fn_sig.owner_params
        else:
            params = []
        if params and len(params) == len(receiver.args):
            return TypeSubstitution(dict(zip(params, receiver.args))).apply(ret)
        return ret

    def _static_call_instance(self, fn_sig, receiver: rast.NamedType, expr: rast.MethodCall,
                              arg_types: List[rast.Type]) -> rast.NamedType:
        """The instance a static call `Sync.new(out)` on `impl<C> Sync<C>`
        is on, when its arguments bind every C (§4.4), as
        monomorph_infer._infer_static_call names it: `out: Fake` makes it
        `Sync<Fake>`, so `match Sync.new(out)`'s arms bind a `Sync<Fake>`,
        not the template's `Sync<C>`.  Unbound, `receiver` is returned as it
        was, the bare type name."""
        params = fn_sig.owner_params
        if not params:
            return receiver
        pairs = [(param_type, arg, self._binding_type(arg, ty))
                 for (_name, param_type), arg, ty in zip(fn_sig.params, expr.args, arg_types)]
        bound, conflict = bind_type_params(params, pairs, self._resolve_alias)
        if any(tp not in bound or tp in conflict for tp in params):
            return receiver
        return rast.NamedType(receiver.span, receiver.name, [bound[tp] for tp in params])

    def _binding_type(self, arg: rast.Expr, ty: Optional[rast.Type]) -> Optional[rast.Type]:
        """The type `arg` (typed `ty`) binds a type param as, as monomorph's
        `_type_of` has it: `@x` / `@&x` a pointer, which mangles `ptr_` (the
        emitter's spelling, #2335); a tuple literal, or a name an untyped let
        bound one to, nothing (#3064); None where unknown."""
        while isinstance(arg, rast.Grouped):
            arg = arg.expr
        if isinstance(arg, rast.TupleLit) or (
                isinstance(arg, rast.Ident) and arg.name in self._tuple_lit_names):
            return None
        if isinstance(arg, rast.UnaryOp) and arg.op in ('@', '&', '@&', '&mut'):
            inner = self._binding_type(arg.operand, self.typed.type_of(arg.operand))
            if inner is None:
                return None
            return rast.PtrType(arg.span, inner, mutable=arg.op in ('@&', '&mut'),
                                shared=arg.op == '@')
        return None if self._is_unknown(ty) else self._plain(ty)

    def _note_tuple_lit_let(self, stmt) -> None:
        """Track whether `stmt` binds its name to an untyped tuple literal."""
        value = stmt.value
        while isinstance(value, rast.Grouped):
            value = value.expr
        if stmt.type is None and isinstance(value, rast.TupleLit):
            self._tuple_lit_names.add(stmt.name)
        else:
            self._tuple_lit_names.discard(stmt.name)
