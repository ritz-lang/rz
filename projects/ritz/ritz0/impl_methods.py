"""A type has one method of each name (LANGUAGE_SPEC §12.2).

Every method of `T` is the symbol `T_<name>`, whichever impl block, inherent
or trait, defines it, so a second definition is refused at its `fn`:

    main.ritz:6:5: `P.eq` is already defined at main.ritz:4

A concrete instantiation of a built-in target (`impl Size for Span<u8>`,
R36's revisit) is its own type.  Two files' types of one name are two, but a
method's symbol carries its type's text, not its file (§15.3), so where the
text is the same their methods of one name are refused too: the link could
hold only one. Runs after target filtering, so
twins gated to different targets never meet. Two impls of one generic trait
are §12.3's error, not this one. ritz1 says the same
(ritz1/src/impl_methods.ritz).
"""

from pathlib import Path

import ritz_ast as rast
from monomorph_core import mangle_type_name


def _target(impl: rast.ImplBlock) -> str:
    """The type whose symbols the impl's methods are: the concrete type for
    an impl with no parameters of its own, else the generic type's name."""
    if impl.type_params or impl.impl_type is None:
        return impl.type_name
    return mangle_type_name(impl.impl_type)


def _second_generic_trait_impl(first: rast.ImplBlock, again: rast.ImplBlock) -> bool:
    """Two impls of one generic trait: §12.3's "already implements" says
    that, at the second impl's trait (trait_bounds.check_trait_args)."""
    return bool(again.trait_args) and first.trait_name == again.trait_name


def check_duplicate_methods(module: rast.Module) -> list[str]:
    """One located error per method that repeats a name its type already
    has, in module order."""
    seen: dict[tuple[str, str], tuple[rast.ImplBlock, rast.FnDef]] = {}
    keys = {item.name: item.decl_key for item in module.items
            if isinstance(item, (rast.StructDef, rast.EnumDef)) and not item.type_params}
    of_symbol: dict[tuple[int, str], tuple[rast.ImplBlock, rast.FnDef]] = {}
    errors = []
    for impl in module.items:
        if not isinstance(impl, rast.ImplBlock):
            continue
        target = _target(impl)
        for method in impl.methods:
            first_impl, first = seen.setdefault((target, method.name), (impl, method))
            if first is method:
                errors += _alike_type_error(impl, method, keys, of_symbol)
                continue
            if _second_generic_trait_impl(first_impl, impl):
                continue
            at = f"{Path(first.span.file).name}:{first.span.line}"
            errors.append(f"{method.span}: `{impl.type_name}.{method.name}` "
                          f"is already defined at {at}")
    return errors


def _alike_type_error(impl: rast.ImplBlock, method: rast.FnDef, keys: dict[str, int],
                      of_symbol: dict[tuple[int, str], tuple[rast.ImplBlock, rast.FnDef]]
                      ) -> list[str]:
    """The error for `method` when another file's type, of the same name and
    text, has one of its name."""
    key = keys.get(impl.type_name)
    if not key:
        return []
    first_impl, first = of_symbol.setdefault((key, method.name), (impl, method))
    if first_impl.type_name == impl.type_name:
        return []
    written = getattr(method, 'symbol_type', None) or impl.type_name
    at = f"{Path(first.span.file).name}:{first.span.line}"
    return [f"{method.span}: `{written}.{method.name}` and {at}'s have one symbol: the two "
            f"files' `{written}` say the same, so one program can't hold both methods"]


def check_async_agreement(module: rast.Module) -> list[str]:
    """One located error per method of an `impl Trait for T` that is async
    where the trait's is not, or the other way round (§16.4): what a call
    through a bound `S: Trait` gives, a future or a value, is the trait's to
    say, so every impl must agree with it."""
    traits = {item.name: item for item in module.items if isinstance(item, rast.TraitDef)}
    errors = []
    for impl in module.items:
        if not isinstance(impl, rast.ImplBlock) or impl.trait_name not in traits:
            continue
        trait = traits[impl.trait_name]
        # One of two traits of a name is renamed apart (import_resolver's
        # _settle_trait_twins): shown as its file wrote it.
        written = getattr(trait, 'written_name', impl.trait_name)
        declared = {sig.name: sig for sig in trait.methods}
        for method in impl.methods:
            sig = declared.get(method.name)
            if sig is None or sig.is_async == method.is_async:
                continue
            if sig.is_async:
                errors.append(f"{method.span}: `{method.name}` is an `async fn` in trait "
                              f"`{written}`, so `{impl.type_name}`'s must be too")
            else:
                errors.append(f"{method.span}: `{method.name}` is not an `async fn` in trait "
                              f"`{written}`, so `{impl.type_name}`'s can't be")
    return errors
