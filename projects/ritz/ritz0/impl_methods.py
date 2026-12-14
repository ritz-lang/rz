"""A type has one method of each name (LANGUAGE_SPEC §12.2).

Every method of `T` is the symbol `T_<name>`, whichever impl block, inherent
or trait, defines it, so a second definition is refused at its `fn`:

    main.ritz:6:5: `P.eq` is already defined at main.ritz:4

A concrete instantiation of a built-in target (`impl Size for Span<u8>`,
R36's revisit) is its own type. Runs after target filtering, so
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
    errors = []
    for impl in module.items:
        if not isinstance(impl, rast.ImplBlock):
            continue
        target = _target(impl)
        for method in impl.methods:
            first_impl, first = seen.setdefault((target, method.name), (impl, method))
            if first is method or _second_generic_trait_impl(first_impl, impl):
                continue
            at = f"{Path(first.span.file).name}:{first.span.line}"
            errors.append(f"{method.span}: `{impl.type_name}.{method.name}` "
                          f"is already defined at {at}")
    return errors
