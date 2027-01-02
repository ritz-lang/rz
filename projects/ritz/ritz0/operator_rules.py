"""What `+`, `-`, `*` and unary `-` on a struct may do (LANGUAGE_SPEC §7.13, LARB
ruling R85).

A struct opts into an operator with a compiler-known trait: `Add`, `Sub`, `Mul` or
`Neg`. ritz1 prints the same words (operator_call.ritz and struct_operand.ritz), and
tests/test_struct_operators.py holds all three compilers to them.
"""

from typing import Dict, List, Optional, Set, Tuple

import ritz_ast as rast
from monomorph_core import resolve_alias
from trait_bounds import type_name

# Operator -> its trait and that trait's method.
BINARY = {'+': ('Add', 'add'), '-': ('Sub', 'sub'), '*': ('Mul', 'mul')}
NEG = ('Neg', 'neg')
METHODS = dict([*BINARY.values(), NEG])

# A struct ritzlib declares that the language gives a meaning of its own.
BUILT_IN = ('Vec', 'Span', 'String', 'StrView')

NUMBERS = frozenset(('i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64',
                     'isize', 'usize', 'f32', 'f64'))


def struct_operand(op: str, struct: str, unary: bool = False) -> str:
    """`s + 1` on a struct with no `Add`, `s / 2` on any struct."""
    trait = NEG[0] if unary and op == '-' else None if unary else BINARY.get(op, (None,))[0]
    fix = "read one of its fields"
    if trait is not None and struct.split('<', 1)[0] not in BUILT_IN:
        fix += f", or implement `{trait}`"
    return f"`{op}` on struct `{struct}`: a struct is not an integer ({fix})"


def takes_right(op: str, struct: str, want: str, got: str) -> str:
    """`v + 1`: nothing converts."""
    return f"`{op}` on struct `{struct}` takes `{want}` on its right, not `{got}`"


def takes_left(op: str, struct: str) -> str:
    """`1 + v`, and `r + v` with `r` a reference, which is read as `*r`."""
    return f"`{op}` on struct `{struct}` takes `{struct}` on its left too"


def left_picks(struct: str, left: str, right: str) -> str:
    """`2.0 * v`: the left operand picks the impl."""
    return f"the `Mul` of `{struct}` takes it on the left: write `{right} * {left}`"


def impl_on_other(trait: str, target: str) -> str:
    return f"`{target}` can't implement `{trait}`: only a struct of your own can (§7.13)"


def impl_shape(trait: str, target: str) -> str:
    want = {
        'Neg': f"fn neg(self: @{target}) -> {target}`",
        'Mul': f"fn mul(self: @{target}, other: K) -> R`, `K` a number or an `@` of a struct",
    }.get(trait, f"fn {METHODS[trait]}(self: @{target}, other: @{target}) -> {target}`")
    return f"`impl {trait} for {target}` needs one method, `{want} (§7.13)"


def impl_result(trait: str) -> str:
    return (f"the result of `{trait}` is owned: it can't be a reference, a view, "
            f"an `Option` or a `Result` (§7.13)")


class _Types:
    """What a check of an impl's signature asks of the module's types."""

    def __init__(self, module: rast.Module) -> None:
        self.structs: Dict[str, rast.StructDef] = {}
        self.enums: Dict[str, rast.EnumDef] = {}
        for item in module.items:
            if isinstance(item, rast.StructDef):
                self.structs.setdefault(item.name, item)
            elif isinstance(item, rast.EnumDef):
                self.enums.setdefault(item.name, item)

    def holds_view(self, ty: rast.Type, seen: Set[str]) -> bool:
        """A reference, a StrView, a Span, or a type holding one."""
        ty = resolve_alias(ty)
        if isinstance(ty, rast.RefType):
            return True
        if isinstance(ty, rast.ArrayType):
            return self.holds_view(ty.inner, seen)
        if isinstance(ty, rast.TupleType):
            return any(self.holds_view(t, seen) for t in ty.elements)
        if not isinstance(ty, rast.NamedType) or ty.name in seen:
            return False
        if ty.name in ('StrView', 'Span') or any(self.holds_view(a, seen) for a in ty.args):
            return True
        seen.add(ty.name)
        if ty.name in self.structs:
            return any(self.holds_view(t, seen) for _name, t in self.structs[ty.name].fields)
        if ty.name in self.enums:
            return any(self.holds_view(t, seen)
                       for v in self.enums[ty.name].variants for t in v.fields)
        return False

    def is_owned(self, ty: rast.Type) -> bool:
        ty = resolve_alias(ty)
        if isinstance(ty, rast.PtrType):
            return False
        if isinstance(ty, rast.NamedType) and ty.name in ('Option', 'Result'):
            return False
        return not self.holds_view(ty, set())


def _is_lent(param: rast.Param, target: Optional[str]) -> bool:
    """`param: @T`, T spelled `target`, or any struct for None."""
    if param.borrow == rast.Borrow.MUTABLE:
        return False
    ty = resolve_alias(param.type)
    if not isinstance(ty, rast.RefType) or ty.mutable:
        return False
    if target is not None:
        return type_name(resolve_alias(ty.inner)) == target
    inner = resolve_alias(ty.inner)
    return isinstance(inner, rast.NamedType) and inner.name not in NUMBERS | {'bool'}


def _is_number(param: rast.Param, type_params: List[str]) -> bool:
    """A number by value, or a type parameter, which an instance makes one."""
    if param.borrow == rast.Borrow.MUTABLE:
        return False
    ty = resolve_alias(param.type)
    return (isinstance(ty, rast.NamedType) and not ty.args
            and (ty.name in NUMBERS or ty.name in type_params))


def _has_shape(impl: rast.ImplBlock, target: str) -> bool:
    if len(impl.methods) != 1:
        return False
    method = impl.methods[0]
    arity = 1 if impl.trait_name == 'Neg' else 2
    if (method.name != METHODS[impl.trait_name] or method.is_async
            or len(method.params) != arity or method.ret_type is None
            or not _is_lent(method.params[0], target)):
        return False
    if impl.trait_name == 'Mul':
        other = method.params[1]
        return _is_lent(other, None) or _is_number(other, impl.type_params or [])
    return (type_name(resolve_alias(method.ret_type)) == target
            and all(_is_lent(p, target) for p in method.params[1:]))


def check_operator_impls(module: rast.Module) -> List[str]:
    """One located error per `impl Add` (`Sub`, `Mul`, `Neg`) the operator can't
    call, at the trait's name. An impl loaded from an interface carries no
    `trait_span` and was judged when its own module compiled."""
    types = None
    errors = []
    for impl in module.items:
        if (not isinstance(impl, rast.ImplBlock) or impl.trait_name not in METHODS
                or getattr(impl, 'trait_span', None) is None):
            continue
        types = types or _Types(module)
        target = type_name(impl.impl_type) if impl.impl_type is not None else impl.type_name
        message = None
        if impl.type_name not in types.structs or impl.type_name in BUILT_IN:
            message = impl_on_other(impl.trait_name, target)
        elif not _has_shape(impl, target):
            message = impl_shape(impl.trait_name, target)
        elif not types.is_owned(impl.methods[0].ret_type):
            message = impl_result(impl.trait_name)
        if message is not None:
            errors.append(f"{impl.trait_span}: {message}")
    return errors
