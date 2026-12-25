"""Definite initialisation of a `var` with no initialiser (LANGUAGE_SPEC §13.6).

`var x: T` is written by its *parts*: T's fields, followed down through every
struct and tuple to the first part of another kind. A part must be written on
every path before it's read, and reading `x` whole reads them all. An array is
one part: storing an element doesn't write it, so only a whole-array store
does. A part with drop glue is uninit_rules.py's, which the move checker
applies with its own bookkeeping.

A `@&x`, a `:&` argument, and an `@x` that lands in anything but an `@T`
parameter hand the place over to code that may write it, so the parts it
covers count as written from there. An array's element hands over the array.

view_life.py walks a fn's body and keeps which parts are still unwritten;
ritz1's twin is init_parts.ritz.
"""

from dataclasses import dataclass
from typing import List, Optional

import ritz_ast as rast
from uninit_rules import unwritten_use

# `StrView` and `Span<T>` are written by field with or without their ritzlib
# declaration in scope.
_VIEW_FIELDS = ('ptr', 'len')


@dataclass(frozen=True)
class Part:
    path: str           # dotted, below the binding; "" when it can't be split
    is_array: bool


def parts_of(types, ty: Optional[rast.Type], prefix: str = "") -> List[Part]:
    """The parts of a binding of type `ty` below `prefix`, in declaration
    order. `types` is the checker's MoveTypes."""
    ty = types.resolve(ty)
    if ty is None or isinstance(ty, rast.ArrayType) and ty.size == 0:
        return []

    def below(name: str) -> str:
        return f"{prefix}.{name}" if prefix else name

    if isinstance(ty, rast.TupleType):
        fields = [(str(i), t) for i, t in enumerate(ty.elements)]
    elif isinstance(ty, rast.NamedType) and ty.name in ('StrView', 'Span'):
        return [Part(below(name), False) for name in _VIEW_FIELDS]
    elif (isinstance(ty, rast.NamedType) and ty.name in types.structs
            and not types._is_param(ty) and not types.has_own_drop(ty)):
        fields = types.struct_fields(ty)
    elif types.is_move_only(ty):
        return []
    else:
        return [Part(prefix, isinstance(ty, rast.ArrayType))]
    return [part for name, t in fields for part in parts_of(types, t, below(name))]


@dataclass(frozen=True)
class Place:
    """A place rooted in a binding with parts: `steps` are its Field and
    Index nodes, outermost last."""
    binding: object
    span: Optional[rast.Span]
    steps: List[rast.Expr]

    def _fields(self) -> List[str]:
        """The field names down to the first index."""
        out: List[str] = []
        for step in self.steps:
            if not isinstance(step, rast.Field):
                break
            out.append(step.field)
        return out

    def _covered(self) -> List[int]:
        """The indexes of the parts in this place, or of the one it's in."""
        names = self._fields()
        for n in range(len(names), -1, -1):
            path = '.'.join(names[:n])
            found = [i for i, part in enumerate(self.binding.parts)
                     if not path or part.path == path or part.path.startswith(path + '.')]
            if found:
                # Above the first try, a sibling of what's named (a part with
                # drop glue) isn't it.
                if n < len(names) and self.binding.parts[found[0]].path != path:
                    return []
                return found
        return []

    def mask(self) -> int:
        return sum(1 << (self.binding.first_part + i) for i in self._covered())

    def first_unwritten(self, unwritten: int) -> Optional[Part]:
        """The part to name in the error for reading this place, if any."""
        for i in self._covered():
            if unwritten >> (self.binding.first_part + i) & 1:
                return self.binding.parts[i]
        return None

    def is_array_len(self) -> bool:
        """`a.len` of an array: its type says it."""
        names = self._fields()
        if not names or names[-1] != 'len':
            return False
        path = '.'.join(names[:-1])
        return any(part.is_array and part.path == path for part in self.binding.parts)


def read_before_write(name: str, part: Part) -> str:
    place = f"{name}.{part.path}" if part.path else name
    said = unwritten_use(place, name)
    if part.is_array:
        return f"{said}; an element store doesn't write the array: give it one, as `[0; N]`"
    return said
