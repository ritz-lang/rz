"""LARB R54 (AGAST #3466): a name in `import m { … }` must be one `m` defines.

LANGUAGE_SPEC §15.1. Each name in the list must be declared at the top level
of `m`, or re-exported by one of `m`'s `pub import`s; otherwise it is an
error at the name:

    main.ritz:1:17: `nope` is not defined in a

What `m` reaches only through its own plain `import` doesn't count. Private
types and consts do (type privacy isn't enforced). A private fn in the list
gets §15.2's error, at the import rather than at a call:

    main.ritz:1:17: `helper` is private to a.ritz; mark it `pub` (#3413)
    /abs/a.ritz:1:1: note: `helper` is declared here

The list also filters: what it leaves out is hidden, and a use of it is
import_visibility's error.

Only the compiled file's own imports are checked. Every file is compiled on
its own, so each import is checked once, in the file that writes it.
"""

import os
import weakref
from typing import Dict, List, Optional, Tuple

import ritz_ast as rast

# A defined name: the declaring item and the file it's declared in.
Defined = Dict[str, Tuple[rast.Item, str]]

_DECLARATIONS = (rast.FnDef, rast.ExternFn, rast.StructDef, rast.EnumDef,
                 rast.ConstDef, rast.VarDef, rast.TypeAlias, rast.TraitDef)
# A trait's name and a type's are two names (LANGUAGE_SPEC §15.3): asking
# which type, or which trait, a module defines looks at its own kind alone.
TYPE_DECLARATIONS = (rast.StructDef, rast.EnumDef, rast.TypeAlias)
TRAIT_DECLARATIONS = (rast.TraitDef,)


class _Definitions:
    """Memoised `defined(path, kinds)`: the names a module declares or
    re-exports, of the declarations `kinds` names."""

    def __init__(self, resolver):
        # A proxy: the resolver keeps this memo, and a strong reference back
        # would leave the closure's modules for a full collection to free.
        self.resolver = weakref.proxy(resolver)
        self.memo: Dict[Tuple[str, tuple], Defined] = {}
        self.active: set = set()

    def defined(self, path: str, kinds: tuple = _DECLARATIONS) -> Defined:
        key = (path, kinds)
        if key in self.memo:
            return self.memo[key]
        if key in self.active:  # a `pub import` cycle: nothing more here
            return {}
        self.active.add(key)
        try:
            names = self._collect(path, kinds)
        finally:
            self.active.discard(key)
        self.memo[key] = names
        return names

    def _collect(self, path: str, kinds: tuple) -> Defined:
        names: Defined = {}
        module = self.resolver.load_module(path)
        for item in module.items:
            if not isinstance(item, kinds):
                continue
            # A private const is renamed for its own file; R54
            # counts it under the name its file wrote.
            name = getattr(item, 'original_name', item.name)
            # [[target_os]] variants share a name: a `pub` one wins, so the
            # private-fn error needs every variant private.
            seen = names.get(name)
            if seen is None or (not _is_pub(seen[0]) and _is_pub(item)):
                names[name] = (item, path)
        for item in module.items:
            if not (isinstance(item, rast.Import) and item.is_pub):
                continue
            target = self.resolver._resolve_import_path(item.path, path)
            if target is None:
                continue  # `m`'s own compile reports the missing module
            reexported = self.defined(target, kinds)
            wanted = item.items if item.items else list(reexported)
            for name in wanted:
                # A name `m`'s `pub import t { x }` lists that `t` doesn't
                # define is `m`'s error, reported when `m` is compiled.
                if name in reexported and name not in names:
                    names[name] = reexported[name]
        return names


def _is_pub(item: rast.Item) -> bool:
    return bool(getattr(item, 'is_pub', False))


def _private_fn(item: rast.Item) -> bool:
    """§15.2's private fn, with `_check_private_call`'s exemptions: an
    `extern fn` (not a FnDef) and `fn .. = extern` declare a symbol defined
    elsewhere; a generated fn has no declaration of its own to mark."""
    return (isinstance(item, rast.FnDef) and not item.is_pub
            and not getattr(item, 'is_decl', False)
            and not getattr(item, 'generated', False))


def check_selective_imports(imports: List[rast.Import], resolver,
                            from_file: str) -> List[str]:
    """One error per name, in source order, for the selective imports of
    `from_file` (already resolved by `resolver`)."""
    errors: List[str] = []
    definitions = _Definitions(resolver)
    for imp in imports:
        if not imp.items:
            continue
        target = resolver._resolve_import_path(imp.path, from_file)
        if target is None:
            continue  # _process_import already refused it
        defined = definitions.defined(target)
        spans: List[Optional[rast.Span]] = list(imp.item_spans or [])
        spans += [imp.span] * (len(imp.items) - len(spans))
        for name, span in zip(imp.items, spans):
            entry = defined.get(name)
            if entry is None:
                errors.append(f"{span}: `{name}` is not defined in "
                              f"{'.'.join(imp.path)}")
                continue
            item, decl_file = entry
            if _private_fn(item):
                message = (f"{span}: `{name}` is private to "
                           f"{os.path.basename(decl_file)}; mark it `pub` "
                           f"(#3413)")
                decl = item.span
                if decl is not None and not decl.file.startswith('<'):
                    message += (f"\n{decl_file}:{decl.line}:{decl.column}: "
                                f"note: `{name}` is declared here")
                errors.append(message)
    return errors
