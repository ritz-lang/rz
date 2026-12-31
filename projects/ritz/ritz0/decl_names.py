"""The names a declaration's text says: what its meaning depends on.

Two `pub` types of one text are one definition only where each name in the
text means one declaration (LANGUAGE_SPEC §15.3): import_resolver compares
them, and the parser keys a type whose text names something private to its
file.  ritz1's same_decl.ritz reads the same names from the tokens.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

import ritz_ast as rast

TYPE_DECLS = (rast.StructDef, rast.EnumDef, rast.TypeAlias)


def names_in(decl: rast.Item) -> list[str]:
    """Each type or const the text of `decl`, a type or a const, names, in
    source order, repeats included.  Its own type parameters are not names of
    declarations, and neither is a field's or a variant's name."""
    params = set(getattr(decl, "type_params", None) or ())
    return [name for name in _names(decl) if name not in params]


def _names(node) -> Iterator[str]:
    if isinstance(node, (list, tuple)):
        for child in node:
            yield from _names(child)
        return
    if not hasattr(node, "__dataclass_fields__"):
        return
    # `[T]` is the built-in Span whatever `Span` the file sees.
    if isinstance(node, (rast.NamedType, rast.Ident)) and not getattr(node, "slice_sugar", False):
        yield node.name
    for attr in node.__dataclass_fields__:
        if attr not in ("span", "attrs", "type_params", "type_param_bounds"):
            yield from _names(getattr(node, attr, None))


def own_types(items: Iterable[rast.Item]) -> list[rast.Item]:
    """The `pub` types of one file's `items` whose text says, itself or
    through another of the file's declarations, a name private to the file:
    another file's of the same text is another type."""
    declared: dict[str, list[rast.Item]] = {}
    for item in items:
        if isinstance(item, (*TYPE_DECLS, rast.ConstDef)):
            declared.setdefault(item.name, []).append(item)
    own = []
    for group in declared.values():
        for item in group:
            if item.is_pub and isinstance(item, TYPE_DECLS) and _reaches_private(item, declared):
                own.append(item)
    return own


def _reaches_private(item: rast.Item, declared: dict[str, list[rast.Item]]) -> bool:
    todo, reached = [item], {item.name}
    while todo:
        for name in names_in(todo.pop()):
            if name in reached:
                continue
            reached.add(name)
            for decl in declared.get(name, ()):
                if not decl.is_pub:
                    return True
                todo.append(decl)
    return False
