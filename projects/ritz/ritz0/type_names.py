"""A type name that names nothing is refused, at the name (AGAST #3932).

`struct P` / `name: Nope` and `let q: Nope = 0` compiled under ritz0, which
laid `Nope` out as an opaque `{ i8 }`, and ritz1 emitted `%Nope` IR clang
refused with no source location.  Every compiler now says
"unknown type `Nope`" where the name is written, the words #3264 uses for an
`impl` on one.

The walk is name_resolver's (it runs in full as _check_names, after this),
keeping only its type-name findings: known is a primitive, a SIMD vector, a
built-in type, a struct, enum, alias or trait of the merged module (an
import counts), an item's own type parameter, or a module-qualified name.
Beyond name_resolver's walk, an enum variant's payload and an alias's target
are type positions too.  An `impl`'s target is check_unknown_impl_targets's
(builtin_types.py), which runs first.  ritz1's half is sema_type.ritz.
"""

import let_rules
from builtin_types import PRIMITIVES
import ritz_ast as rast
from name_resolver import NameResolver
from qualified_access import coloncolon_removed


def unknown_type(name: str) -> str:
    qualifier, colons, item = name.partition("::")
    return coloncolon_removed(qualifier, item) if colons else f"unknown type `{name}`"


def not_a_struct(name: str) -> str:
    return f"`{name}` is not a struct: a struct literal names a struct"


class _TypeNames(NameResolver):
    """name_resolver's walk, reporting only type names that resolve to nothing."""

    def __init__(self, module_names=None):
        super().__init__(module_names)
        self.unknown: list[str] = []
        self.async_fns: set[str] = set()
        self.alias_targets: dict[str, rast.Type] = {}

    def resolve(self, module):
        self.async_fns = {item.name for item in module.items
                          if isinstance(item, rast.FnDef) and item.is_async}
        self.alias_targets = {item.name: item.target for item in module.items
                              if isinstance(item, rast.TypeAlias)}
        return super().resolve(module)

    def _names_struct(self, name: str) -> bool:
        """True when `name` is a struct, or an alias that comes to one."""
        seen = set()
        while name in self.alias_targets and name not in seen:
            seen.add(name)
            target = self.alias_targets[name]
            if not isinstance(target, rast.NamedType):
                return False
            name = target.name
        return name in self.structs

    def _check_stmt(self, stmt, scope):
        # `let f: Nope = g()` for an async g: the binding misses an `await`,
        # which says more than that `Nope` names nothing (ritz1 judges the
        # call first too, in async_lower.ritz).
        call = getattr(stmt, "value", None)
        if (isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.type is not None
                and isinstance(call, rast.Call) and isinstance(call.func, rast.Ident)
                and call.func.name in self.async_fns and not scope.contains(call.func.name)):
            before = len(self.unknown)
            self._check_type(stmt.type)
            if len(self.unknown) > before:
                del self.unknown[before:]
                self.unknown.append(f"{stmt.span}: " + let_rules.async_call_without_await(
                    stmt.name, let_rules.type_spelling(stmt.type), call.func.name))
                self._check_expr(call, scope)
                scope.locals.add(stmt.name)
                return
        super()._check_stmt(stmt, scope)

    def _check_type_name(self, name, span):
        before = len(self.errors)
        super()._check_type_name(name, span)
        if len(self.errors) > before:
            self.unknown.append(
                f"{span}: {unknown_type(name)}" if span else unknown_type(name)
            )

    def _check_expr(self, expr, scope):
        # A struct literal builds a struct: its name may be no enum, trait,
        # primitive or alias of another type, however known.
        if isinstance(expr, rast.StructLit) and (
                expr.qualifier is None or expr.qualifier in self.module_names):
            name = expr.name
            if not self._names_struct(name) and name not in self.type_params and (
                    name in self.type_aliases or name in self.enums
                    or name in self.traits or name in PRIMITIVES):
                self.unknown.append(f"{expr.span}: {not_a_struct(name)}")
        super()._check_expr(expr, scope)

    def _check_type(self, type_node):
        # name_resolver's walk stops at a reference and a tuple.
        if isinstance(type_node, rast.RefType):
            self._check_type(type_node.inner)
        elif isinstance(type_node, rast.TupleType):
            for elem in type_node.elements:
                self._check_type(elem)
        else:
            super()._check_type(type_node)

    def _check_impl(self, impl):
        # The target is builtin_types.check_unknown_impl_targets's to judge.
        with self._generic(impl.type_params):
            for method in impl.methods:
                self._check_function(method)

    def _check_item(self, item):
        if isinstance(item, rast.EnumDef):
            with self._generic(getattr(item, "type_params", None)):
                for variant in item.variants:
                    for ty in getattr(variant, "fields", None) or ():
                        self._check_type(ty)
        elif isinstance(item, rast.TypeAlias):
            with self._generic(getattr(item, "type_params", None)):
                self._check_type(item.target)
        else:
            super()._check_item(item)


def check_unknown_type_names(module: rast.Module, module_names=None) -> list[str]:
    """One located error per written type name nothing declares."""
    checker = _TypeNames(module_names)
    checker.resolve(module)
    return checker.unknown
