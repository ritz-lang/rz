"""A variant as a fn value (LANGUAGE_SPEC §10.2).

`Msg.Count`, where `Count(i32)` is a variant of the non-generic enum `Msg`
and nothing calls it, is the fn value of `Msg.Count`'s constructor: a
`fn(i32) -> Msg`.  This pass, run on the merged module after import
resolution, rewrites each such `E.V` into the name of a generated fn

    fn E__V(a0: T0, a1: T1, ..) -> E
        E.V(a0, a1, ..)

and adds that fn to the module, once, marked `generated` so each object that
uses it defines its own internal copy (as `E__from`, §10.4).  Every later
pass sees an ordinary fn named as a value.  ritz1 does the same: its
monomorph walk rewrites the name (rewrite_variant_fn_value) and main.ritz
generates the fn (add_variant_fns).

A unit variant stays a value of its enum, a generic enum's variant is left
to the usual refusal, and a local or param named like the enum makes `E.V`
that binding's field.
"""

from typing import Dict

import ritz_ast as rast
from enum_from import rewrite_scoped


def variant_fn_name(enum_name: str, variant_name: str) -> str:
    """The generated constructor fn of `enum_name.variant_name`: the same
    symbol in both compilers."""
    return f"{enum_name}__{variant_name}"


def _constructor(enum: rast.EnumDef, variant: rast.Variant, span) -> rast.FnDef:
    params = [rast.Param(span, f"a{i}", ty) for i, ty in enumerate(variant.fields)]
    args = [rast.Ident(span, p.name) for p in params]
    build = rast.MethodCall(span, rast.Ident(span, enum.name), variant.name, args, span)
    fn = rast.FnDef(span, variant_fn_name(enum.name, variant.name), params,
                    rast.NamedType(span, enum.name, []), rast.Block(span, [], build))
    fn.generated = True
    return fn


def rewrite_variant_fns(module: rast.Module) -> None:
    """Rewrite each `E.V` fn value in place and add the fns it names."""
    enums = {it.name: it for it in module.items
             if isinstance(it, rast.EnumDef) and not it.type_params}
    if not enums:
        return
    made: Dict[str, rast.FnDef] = {}

    def rewrite(x, shadowed):
        if not (isinstance(x, rast.Field) and isinstance(x.expr, rast.Ident)
                and x.expr.name in enums and not shadowed(x.expr.name)):
            return x
        enum = enums[x.expr.name]
        variant = next((v for v in enum.variants if v.name == x.field), None)
        if variant is None or not variant.fields:
            return x
        name = variant_fn_name(enum.name, variant.name)
        if name not in made:
            made[name] = _constructor(enum, variant, enum.span)
        return rast.Ident(x.span, name)

    rewrite_scoped(module, rewrite)
    module.items.extend(made.values())
