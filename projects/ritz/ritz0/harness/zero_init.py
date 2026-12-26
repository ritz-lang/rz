"""Initialisers for generated programs: a `var` must be written before it's
read (LANGUAGE_SPEC §13.6), and storing an array's elements doesn't count."""

import re

_ARRAY = re.compile(r"\[([^\[\]]+)\](.+)")
_LOCAL = re.compile(r"^( +var \w+: )([^=\n#]+)$", re.MULTILINE)


def zero(ty: str) -> str:
    """The zero value of a scalar, pointer, struct or array type, as written."""
    array = _ARRAY.fullmatch(ty)
    if array:
        elem = zero(array[2])
        # `[[` opens an attribute.
        return f"[{' ' if elem.startswith('[') else ''}{elem}; {array[1]}]"
    if ty.startswith("*"):
        return "null"
    if ty in ("f32", "f64"):
        return "0.0"
    if ty == "StrView":
        return '""'
    if ty == "bool":
        return "false"
    return "0" if ty[0].islower() else f"{ty} {{}}"


def zero_locals(program: str) -> str:
    """`program` with every local declared without a value given its zero."""
    return _LOCAL.sub(lambda m: f"{m[1]}{m[2]} = {zero(m[2])}", program)
