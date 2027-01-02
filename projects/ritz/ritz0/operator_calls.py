"""`a + b` on a struct as the call it means, `a.add(@b)` (LANGUAGE_SPEC §7.13).

The typing pass decides (`OperatorTypes`, part of TypeChecker): it types the operator
as the result of the left operand's `impl`, or refuses it, and notes the method in
`Typed.operators`. `lower_operators` then rewrites each noted operator, so the move
checker, monomorph and the emitter meet only method calls. It runs twice, as the typing
pass does: on the source, and on the monomorphised module, where a generic body's
`*a + *b` has an impl to call.
"""

from typing import Dict, Optional, Tuple

import operator_rules as rules
import ref_rules
import ritz_ast as rast
from monomorph_core import TypeSubstitution, map_child_nodes, source_type_name


class OperatorTypes:
    """The typing pass's rules for an operator with a struct operand."""

    def _register_operator_impl(self, impl: rast.ImplBlock) -> None:
        if impl.trait_name in rules.METHODS:
            self.operator_impls.add((impl.type_name, impl.trait_name))

    def _has_operator(self, ty: rast.Type, trait: str) -> bool:
        ty = self._resolve_alias(ty)
        return isinstance(ty, rast.NamedType) and (ty.name, trait) in self.operator_impls

    def _is_struct(self, ty: rast.Type) -> bool:
        ty = self._resolve_alias(ty)
        return (isinstance(ty, rast.NamedType) and ty.name in self.structs
                and not self._is_type_param(ty))

    def _operator_type(self, expr: rast.BinOp, left: rast.Type,
                       right: rast.Type) -> Optional[rast.Type]:
        """`expr`'s type when an operand is a struct with the operator's impl;
        None for any other operator, which is the numbers' rules to judge."""
        if expr.wrapping or expr.op not in rules.BINARY:
            return None
        trait, method = rules.BINARY[expr.op]
        unknown = rast.NamedType(expr.span, 'unknown', [])
        if self._has_operator(left, trait):
            result = self._operator_result(expr, left, method, expr.right, right)
            return result if result is not None else unknown
        param = self._resolve_alias(left)
        if trait == 'Mul' and self._is_type_param(param) \
                and 'Mul' in self.current_bounds.get(param.name, ()):
            return unknown      # the instance's impl chooses it
        number = self._is_numeric_type(left)
        if self._has_operator(right, trait) and (number or isinstance(left, (rast.PtrType, rast.RefType))):
            struct = source_type_name(right)
            if number and trait == 'Mul':
                self._slot_error(rules.left_picks(
                    struct, ref_rules.render_lent(expr.left), ref_rules.render_lent(expr.right)), expr.left.span)
            else:
                self._slot_error(rules.takes_left(expr.op, struct), expr.left.span)
            return unknown
        return None

    def _negation_type(self, expr: rast.UnaryOp, operand: rast.Type) -> Optional[rast.Type]:
        """`-a`'s type when `a` is a struct with `impl Neg`, else None."""
        if not self._has_operator(operand, rules.NEG[0]):
            return None
        return self._operator_result(expr, operand, rules.NEG[1], None, None)

    def _operator_result(self, expr: rast.Expr, left: rast.Type, method: str,
                         right_expr: Optional[rast.Expr],
                         right: Optional[rast.Type]) -> Optional[rast.Type]:
        """The result of `left`'s `method`, noting the call `expr` means; None,
        with the error, when the right operand isn't what the impl takes."""
        receiver = self._resolve_alias(left)
        sig = self.functions[f"{receiver.name}_{method}"]
        lent = False
        if right_expr is not None:
            slot = self._resolve_alias(self._at_instance(sig, receiver, sig.params[1][1]))
            lent = isinstance(slot, rast.RefType)
            want = self._resolve_alias(slot.inner) if lent else slot
            got = self._resolve_alias(right)
            fits = self._is_opaque(got) or self._is_opaque(want) or (
                self._type_str(got) == self._type_str(want) if lent or self._is_struct(want)
                else self._is_numeric_type(got))
            if not fits:
                self._slot_error(rules.takes_right(
                    expr.op, source_type_name(receiver), source_type_name(want),
                    source_type_name(got)), right_expr.span)
                return None
        operand = expr.operand if right_expr is None else expr.left
        while isinstance(operand, rast.Grouped):
            operand = operand.expr
        if isinstance(operand, (rast.If, rast.Match)):
            self._slot_error(ref_rules.ADDR_OF_VALUE, operand.span)
            return None
        self.typed.note_operator(expr, method, lent)
        return self._method_ret(sig, receiver, True)

    @staticmethod
    def _at_instance(sig, receiver: rast.NamedType, ty: rast.Type) -> rast.Type:
        """`ty`, of `impl<T> W<T>`'s method, at the receiver's type arguments."""
        if len(sig.owner_params) != len(receiver.args):
            return ty
        return TypeSubstitution(dict(zip(sig.owner_params, receiver.args))).apply(ty)


class _Lowering:
    """One body's operators as calls. A node two parents share (a comparison
    chain's operand, the place of `x op= v`) is rebuilt once and stays shared."""

    def __init__(self, noted: Dict[int, Tuple[rast.Expr, str, bool]]) -> None:
        self.noted = noted
        self.rebuilt: Dict[int, Tuple[rast.Node, rast.Node]] = {}

    def node(self, node: rast.Node) -> rast.Node:
        seen = self.rebuilt.get(id(node))
        if seen is not None:
            return seen[1]
        new = map_child_nodes(node, self.node, self.node, lambda ty: ty)
        entry = self.noted.get(id(node))
        if entry is not None:
            new = self._call(new, entry[1], entry[2])
        self.rebuilt[id(node)] = (node, new)
        return new

    @staticmethod
    def _call(expr: rast.Expr, method: str, lent: bool) -> rast.MethodCall:
        if isinstance(expr, rast.UnaryOp):
            return rast.MethodCall(expr.span, expr.operand, method, [], operator='-')
        arg = rast.UnaryOp(expr.right.span, '@', expr.right) if lent else expr.right
        return rast.MethodCall(expr.span, expr.left, method, [arg], operator=expr.op)


def lower_operators(module: rast.Module) -> bool:
    """Rewrite every operator `module.typed` noted into its method call. True when
    any was: the module then needs typing again."""
    operators = module.typed.operators
    for fn, noted in operators.values():
        fn.body = _Lowering(noted).node(fn.body)
    return bool(operators)
