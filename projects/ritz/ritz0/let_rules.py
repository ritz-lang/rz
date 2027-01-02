"""Diagnostics for a typed binding, shared by ritz0, ritz1 and their tests.

ritz1 spells these out in `ritz1/src/let_check.ritz`: keep them identical.
"""

import ritz_ast as rast
from monomorph_core import mangle_generic_name


def type_spelling(ty: rast.Type) -> str:
    """Source spelling of a declared type: a named type by its name (an
    instance by its mangled one, `Span$i32`, as ritz1 names it), a pointer,
    reference or array by its parts.  The type inferred for `@x` is a PtrType
    marked `shared` (`mut_ref` for `@&x`): the `@T` (`@&T`) it is."""
    if isinstance(ty, rast.PtrType):
        sigil = "@&" if ty.mut_ref else "@" if ty.shared else "*"
        return sigil + type_spelling(ty.inner)
    if isinstance(ty, rast.RefType):
        return ("@&" if ty.mutable else "@") + type_spelling(ty.inner)
    if isinstance(ty, rast.ArrayType):
        size = ty.size.value if isinstance(ty.size, rast.IntLit) else ty.size
        return f"[{size}]{type_spelling(ty.inner)}"
    if isinstance(ty, rast.TupleType):
        return "(" + ", ".join(type_spelling(e) for e in ty.elements) + ")"
    if isinstance(ty, rast.FnType):
        ret = f" -> {type_spelling(ty.ret)}" if ty.ret else ""
        return "fn(" + ", ".join(type_spelling(p) for p in ty.params) + ")" + ret
    if getattr(ty, "args", None):
        return mangle_generic_name(ty.name, ty.args)
    name = getattr(ty, "name", None)
    return name if isinstance(name, str) else str(ty)


def async_call_without_await(name: str, declared: str, fn: str) -> str:
    """`let name: declared = fn(..)` for an async `fn`: the call is fn's
    future, so the binding is missing an `await` (ritz1: async_lower.ritz)."""
    return (f"`{name}` is declared `{declared}` but `{fn}(...)` is an async fn call, "
            f"which without `await` is its future: write `await {fn}(...)`")


def another_struct(name: str, declared: str, actual: str) -> str:
    """`let name: declared = <a struct of type actual>` (AGAST #2293).

    A struct of one type is never a struct of another, and an enum is a type
    of its own as a struct is: there is no conversion, and reading one as the
    other would reinterpret its bytes.
    """
    return f"`{name}` is declared `{declared}` but its initialiser is a `{actual}`"


def initialiser_type(name: str, declared: str, actual: str) -> str:
    """`let name: declared = <a value of type actual>`."""
    return f"`{name}` is declared `{declared}` but its initialiser has type `{actual}`"


def another_struct_return(declared: str, actual: str) -> str:
    """`return c` / a tail `c` of a struct of type actual from a `-> declared` fn (AGAST #3293).

    The same rule as another_struct, at the return slot.
    """
    return f"the fn is declared `-> {declared}` but its return value is a `{actual}`"


VALUE_RETURNED_BY_PROCEDURE = (
    "`return <value>` in a fn with no return type: declare it (`-> T`), "
    "or return a call with no value")


def another_struct_assign(name: str, declared: str, actual: str) -> str:
    """`name = <a struct of type actual>` into a `declared` local (AGAST #3294)."""
    return f"`{name}` is declared `{declared}` but the value assigned is a `{actual}`"


def another_struct_field(field: str, declared: str, actual: str) -> str:
    """`v.field = <a struct of type actual>` into a `declared` field (AGAST #3294)."""
    return f"field `{field}` is declared `{declared}` but the value assigned is a `{actual}`"


def another_struct_argument(param: str, declared: str, actual: str) -> str:
    """`g(<a struct of type actual>)` for a `param: declared` parameter (AGAST #3294)."""
    return another_argument(f"`{param}`", declared, actual)


def another_argument(param: str, declared: str, actual: str) -> str:
    """The same for `param` as it is shown: a name in backticks, or its number
    in a `fn(..)` type, which names no parameters."""
    return f"parameter {param} is declared `{declared}` but its argument is a `{actual}`"


def tuple_pattern_on_struct(struct: str) -> str:
    """`let (a, b) = s` where `s` is a named struct (LARB R67, AGAST #3499).

    A `(…)` pattern destructures tuples only: binding a struct's fields by
    position silently rebinds them when a field is added.  `struct` is the
    struct's name without type arguments.
    """
    return f"`{struct}` is a struct, not a tuple: read its fields"


def tuple_arity(elements: int, names: int) -> str:
    """`let (a, b) = v` with another number of names than `v` has elements."""
    return f"Tuple destructuring mismatch: expected {elements} elements, got {names} names"


NOT_A_TUPLE = "`let (..) = ..` destructures a tuple, and this value is not one"


def tuple_untyped(fn_name: str) -> str:
    """`let (a, b) = v` in an async fn that awaits, which can't tell v's type."""
    return (f"cannot infer the type of the tuple `let (..) = ..` destructures, which `{fn_name}`'s future "
            f"holds across an `await`: bind it to a typed local first (`let t: (A, B) = ..`)")
