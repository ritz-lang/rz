"""A struct or enum that contains itself by value is refused, at the field.

`struct A { b: B }` / `struct B { a: A }` has no finite size: ritz0 died in
the layout with a RecursionError, and ritz1 emitted IR clang refused,
unlocated.  A part held by value is a field's type, an array element (a
`[0]T` holds no T), a tuple element and an enum variant's payload; a
pointer, a reference, `Box` and `Vec` hold their T behind a pointer and end
the walk.  Every type the compiler accepts is then finite, so the walks over
a type's by-value parts (drop glue, move paths) need no depth cap.

A generic template is judged with its parameters as opaque names, so
`struct P<T> { q: Q<T> }` / `struct Q<T> { p: P<T> }` is refused whether
or not it is used.  ritz1's half is value_cycle.ritz.
"""

from typing import Iterator, Optional

import ritz_ast as rast
from move_state import MoveTypes, _subst, _type_key


def contains_itself(name: str, through: str) -> str:
    return (f"`{name}` contains itself by value through `{through}`; "
            f"hold it behind a pointer, Box or Vec")


class _ValueCycles:
    def __init__(self, module: rast.Module):
        self.types = MoveTypes(module)
        self.params: frozenset = frozenset()

    def parts(self, ty: Optional[rast.Type]) -> Iterator[rast.Type]:
        """The types `ty` holds by value."""
        ty = self.types.resolve(ty)
        if isinstance(ty, rast.ArrayType):
            if ty.size != 0:
                yield ty.inner
        elif isinstance(ty, rast.TupleType):
            yield from ty.elements
        elif isinstance(ty, rast.NamedType) and ty.name not in self.params:
            if ty.name in self.types.structs:
                for _name, field_ty in self.types.struct_fields(ty):
                    yield field_ty
            elif ty.name in self.types.enums:
                ed = self.types.enums[ty.name]
                subst = dict(zip(ed.type_params or [], ty.args))
                for variant in ed.variants:
                    for field_ty in variant.fields or ():
                        yield _subst(field_ty, subst)
            elif ty.name in ('Option', 'Result'):
                yield from ty.args

    def reaches(self, start: rast.Type, target: str) -> bool:
        """Does `start`, or a type it holds by value, have the key `target`?"""
        seen: set[str] = set()
        stack = [start]
        while stack:
            ty = stack.pop()
            key = _type_key(self.types.resolve(ty))
            if key == target:
                return True
            if key in seen:
                continue
            seen.add(key)
            stack.extend(self.parts(ty))
        return False

    def judge(self, name: str, type_params, holders) -> Optional[str]:
        """The error for the type `name`, whose by-value slots are `holders`
        ((what the error names, its type) in declaration order), or None."""
        self.params = frozenset(type_params or ())
        args = [rast.NamedType(None, p, []) for p in type_params or ()]
        target = _type_key(rast.NamedType(None, name, args))
        for through, ty in holders:
            if self.reaches(ty, target):
                where = f"{ty.span}: " if ty.span else ""
                return where + contains_itself(name, through)
        return None


def check_value_cycles(module: rast.Module) -> list[str]:
    """One located error per struct or enum that contains itself by value."""
    checker = _ValueCycles(module)
    errors = []
    for item in module.items:
        if isinstance(item, rast.StructDef):
            found = checker.judge(item.name, item.type_params, item.fields)
        elif isinstance(item, rast.EnumDef):
            found = checker.judge(item.name, item.type_params,
                                  [(v.name, t) for v in item.variants for t in v.fields or ()])
        else:
            continue
        if found:
            errors.append(found)
    return errors
