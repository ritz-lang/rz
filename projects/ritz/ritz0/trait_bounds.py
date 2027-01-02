"""Trait bounds: `<T: A + B>` on a fn, struct, enum or impl (LANGUAGE_SPEC
§11.5, LARB R55, AGAST #3468).

A bound is a check only: it doesn't change method lookup (methods on `T` are
found after substitution, §11.4).  Two rules, each located:

  * An unknown trait is an error at the bound, whether or not the generic is
    used: check_unknown_bound_traits, run with the type-name check.
  * When the generic is instantiated, each type argument needs an impl of
    each trait, exact (`impl Area for Sq`) or through a generic impl
    (`impl<T> Drop for Box<T>` covers every `Box<..>`, §12.2), else an error
    at the type argument (at the call when inferred): bound_error.  Run by
    monomorph, which is where every instance, inferred or transitive, is
    known.  ritz1's half is ritz1/src/trait_bound.ritz, on Sema (#3469).

`Send` and `Sync` are marker traits: a type opts in with `impl Send for T`
and a boundary that requires `T: Send` then refuses every type that did not.
Ritz has no `unsafe`, so thread safety is a promise the type's module makes,
never one the compiler infers from its fields.  The scalars carry no sharing
state and are both without an impl.
"""

from typing import Dict, Iterator, List, Optional, Tuple

import ritz_ast as rast
from monomorph_core import GenericInferError, TypeSubstitution, resolve_alias

# Traits the compiler knows without a `trait` declaration (§7.8, §7.13, §13.6).
COMPILER_TRAITS = frozenset((
    "Drop", "Deref", "DerefMut", "Index", "IndexMut", "IndexSet", "Send", "Sync",
    "Add", "Sub", "Mul", "Neg"))

# The marker traits.  They have no methods: an impl says only that a value
# may cross a thread boundary (`Send`) or be shared across one (`Sync`).
MARKER_TRAITS = frozenset(("Send", "Sync"))

# Scalars are the values a thread boundary can always take: no heap, no
# sharing.  `StrView` is not one: it borrows bytes a boundary cannot see.
SCALAR_TYPES = frozenset((
    "i8", "i16", "i32", "i64", "i128", "u8", "u16", "u32", "u64", "u128",
    "isize", "usize", "f32", "f64", "bool"))


class TraitBoundError(GenericInferError):
    """A type argument without an impl its parameter's bound requires.
    The message carries `file:line:column`."""


def unsatisfied(arg_name: str, trait: str, param: str, generic: str) -> str:
    return f"`{arg_name}` doesn't implement `{trait}`, which `{param}` of `{generic}` requires"


def unknown_trait(trait: str, param: str) -> str:
    return f"unknown trait `{trait}` in the bound on `{param}`"


def trait_arity(trait: str, want: int, got: int) -> str:
    noun = "type argument" if want == 1 else "type arguments"
    return f"trait `{trait}` takes {want} {noun}, not {got}"


def second_impl(type_spelling: str, trait: str) -> str:
    return (f"`{type_spelling}` already implements `{trait}`: "
            f"a type implements a generic trait once (§12.3)")


def check_trait_args(module: rast.Module) -> List[str]:
    """A generic trait (§12.3) is given as many arguments as it declares, at
    each bound and each impl, and a type implements one once: its methods are
    found by name (§12.2), so a second impl would define each of them again.
    A trait the compiler knows takes none; an unknown one is reported
    elsewhere.  An impl loaded from an interface carries no `trait_span` and
    was judged when its own module compiled."""
    arity = {name: 0 for name in COMPILER_TRAITS}
    arity.update((item.name, len(item.type_params or ())) for item in module.items
                 if isinstance(item, rast.TraitDef))
    errors = []
    for bounds, owner in _bounded(module.items):
        for traits in bounds.values():
            for trait in traits:
                want = arity.get(str(trait))
                got = len(getattr(trait, "args", ()))
                if want is not None and want != got:
                    span = getattr(trait, "span", None) or owner.span
                    errors.append(f"{span}: {trait_arity(trait, want, got)}")
    seen = set()
    for item in module.items:
        if not isinstance(item, rast.ImplBlock) or not item.trait_name:
            continue
        want = arity.get(item.trait_name)
        where = getattr(item, "trait_span", None)
        if want is None or where is None:
            continue
        got = len(item.trait_args or ())
        if want != got:
            errors.append(f"{where}: {trait_arity(item.trait_name, want, got)}")
        elif want > 0:
            key = (item.type_name, item.trait_name)
            if key in seen:
                errors.append(f"{where}: {second_impl(item.type_name, item.trait_name)}")
            seen.add(key)
    return errors


def _bounded(items) -> Iterator[Tuple[dict, rast.Node]]:
    """(type_param_bounds, owner) for every item that can carry bounds."""
    for item in items:
        if isinstance(item, (rast.FnDef, rast.StructDef, rast.EnumDef)):
            yield item.type_param_bounds or {}, item
        elif isinstance(item, rast.ImplBlock):
            yield item.type_param_bounds or {}, item
            for method in item.methods:
                yield method.type_param_bounds or {}, method


def check_unknown_bound_traits(module: rast.Module) -> List[str]:
    """One located error per bound naming no trait the module declares (an
    import counts) or the compiler knows."""
    known = set(COMPILER_TRAITS)
    known.update(item.name for item in module.items if isinstance(item, rast.TraitDef))
    errors = []
    for bounds, owner in _bounded(module.items):
        for param, traits in bounds.items():
            for trait in traits:
                if trait in known:
                    continue
                span = getattr(trait, "span", None) or owner.span
                errors.append(f"{span}: {unknown_trait(trait, param)}")
    return errors


class TraitImpls:
    """Which types implement which traits: exactly (`impl Area for Sq`, by
    type name) or through a generic impl (`impl<T> Drop for Box<T>`, by the
    generic type's name, with the impl's own bounds)."""

    def __init__(self, items):
        # type name -> trait -> the trait's arguments (`[]` for a plain trait)
        self.exact: Dict[str, Dict[str, List[rast.Type]]] = {}
        self.generic: Dict[Tuple[str, str], rast.ImplBlock] = {}
        for item in items:
            if isinstance(item, rast.ImplBlock) and item.trait_name:
                if item.type_params:
                    self.generic[(item.type_name, item.trait_name)] = item
                else:
                    self.exact.setdefault(item.type_name, {})[item.trait_name] = \
                        list(item.trait_args or ())

    def implements(self, ty: rast.Type, trait: str) -> bool:
        """Does `ty` implement `trait`, with the arguments `trait.args`, if
        any, already substituted (§12.3)?"""
        want = [type_name(resolve_alias(a)) for a in getattr(trait, "args", ())]
        ty = resolve_alias(ty)
        if (trait in MARKER_TRAITS and isinstance(ty, rast.NamedType)
                and not ty.args and ty.name in SCALAR_TYPES):
            return True
        if not isinstance(ty, rast.NamedType):
            return False  # a pointer, array or tuple has no impls (§12.2)
        if not ty.args:
            got = self.exact.get(ty.name, {}).get(str(trait))
            return got is not None and _spelled(got) == want
        impl = self.generic.get((ty.name, str(trait)))
        if impl is None:
            return False
        # An impl covers every instantiation (§12.2): `impl<T> G<T>`, each
        # arg one of its params, so the impl's own bounds are on ty's args,
        # and its trait's arguments are spelled in them.
        sub = TypeSubstitution(dict(zip(impl.type_params, ty.args)))
        if _spelled([sub.apply(a) for a in impl.trait_args or ()]) != want:
            return False
        return self.unmet(impl.type_params, ty.args, impl.type_param_bounds or {}) is None

    def trait_args_of(self, ty: rast.Type, trait: str) -> Optional[List[rast.Type]]:
        """The arguments `ty`'s impl gives the generic trait `trait`
        (`[i64]` for `impl Conv<i64> for S`), substituted for a generic
        impl's; None without an impl.  A type implements a generic trait
        once (§12.3), so there is one answer."""
        ty = resolve_alias(ty)
        if not isinstance(ty, rast.NamedType):
            return None
        if not ty.args:
            return self.exact.get(ty.name, {}).get(str(trait))
        impl = self.generic.get((ty.name, str(trait)))
        if impl is None:
            return None
        sub = TypeSubstitution(dict(zip(impl.type_params, ty.args)))
        return [sub.apply(a) for a in impl.trait_args or ()]

    def bind_from_bounds(self, params: List[str], bounds: dict, bound: dict) -> None:
        """Bind each parameter a bound names as a trait argument (`T` of
        `A: Conv<T>`) from the impl of its bound type, once that type is
        known (§12.3): `get(@s)` is `get<i64, S>` with `impl Conv<i64> for
        S`.  Extends `bound` in place; a parameter already bound is kept."""
        changed = True
        while changed:
            changed = False
            for param in params:
                if param not in bound:
                    continue
                for trait in bounds.get(param, ()):
                    written = getattr(trait, "args", ())
                    given = self.trait_args_of(bound[param], trait) if written else None
                    for want, got in zip(written, given or ()):
                        if (isinstance(want, rast.NamedType) and not want.args
                                and want.name in params and want.name not in bound):
                            bound[want.name] = got
                            changed = True

    def unmet(self, params: List[str], args: List[rast.Type],
              bounds: dict) -> Optional[Tuple[int, str, str]]:
        """The first (arg index, param, trait) whose bound `args` misses; the
        trait is spelled with its arguments, substituted (`Conv<bool>`)."""
        sub = TypeSubstitution(dict(zip(params, args)))
        for i, (param, arg) in enumerate(zip(params, args)):
            for trait in bounds.get(param, ()):
                trait_args = [sub.apply(a) for a in getattr(trait, "args", ())]
                if not self.implements(arg, rast.BoundName(trait, getattr(trait, "span", None),
                                                           trait_args)):
                    if trait_args:
                        return i, param, f"{trait}<{', '.join(_spelled(trait_args))}>"
                    return i, param, str(trait)
        return None


def _spelled(types: List[rast.Type]) -> List[str]:
    return [type_name(resolve_alias(t)) for t in types]


def type_name(ty: rast.Type) -> str:
    """`ty` as written: `Box<i64>`, `@Sq`, `[4]u8`."""
    if isinstance(ty, rast.NamedType):
        if ty.args:
            return f"{ty.name}<{', '.join(type_name(a) for a in ty.args)}>"
        return ty.name
    if isinstance(ty, rast.RefType):
        return ("@&" if ty.mutable else "@") + type_name(ty.inner)
    if isinstance(ty, rast.PtrType):
        return "*" + type_name(ty.inner)
    if isinstance(ty, rast.ArrayType):
        return f"[{ty.size}]{type_name(ty.inner)}"
    return str(ty)


def bound_error(impls: TraitImpls, generic: str, params: List[str], args: List[rast.Type],
                bounds: dict, written: Optional[List[rast.Type]]) -> Optional[TraitBoundError]:
    """The error for the first unmet bound, at the type argument as written
    (`written`, the instance's first use; an inferred one's span is its
    call's), else None."""
    if not bounds:
        return None
    miss = impls.unmet(params, args, bounds)
    if miss is None:
        return None
    i, param, trait = miss
    where = None
    if written is not None and i < len(written):
        where = getattr(written[i], "span", None)
    if where is None:
        where = getattr(args[i], "span", None)
    return TraitBoundError(unsatisfied(type_name(args[i]), trait, param, generic), where)
