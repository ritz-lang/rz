"""The built-in `unreachable("why")` (LANGUAGE_SPEC §19.2).

A call to it stops the program: it writes `<file>:<line>:<col>: unreachable`
and, when given, `: <why>` to stderr and exits 1 (a freestanding target stops
through `ritz_platform_fatal`). It never returns, so it diverges as `return`
does: it ends its block, an arm of it fits any type, and a fn whose tail it
is leaves no value gap. That is judged from the AST alone, which is why it
is a built-in and not a ritzlib fn: the reachability and tail-value walks see
no types, and only the compiler knows the call's location.

ritz1's twin is ritz1/src/unreachable_call.ritz.
"""

from typing import Optional, Tuple

import ritz_ast as rast

NAME = 'unreachable'
TOO_MANY = 'unreachable takes at most one message'
NOT_LITERAL = 'an unreachable message is a "..." literal'
CSTRING = NOT_LITERAL + ': drop the `c`'


def is_unreachable_call(expr) -> bool:
    """Whether `expr` is a call to the built-in."""
    return (isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident)
            and expr.func.name == NAME)


def shape_error(call: rast.Call) -> Optional[Tuple[str, rast.Node]]:
    """(message, node to locate it at) when the call's arguments are not
    nothing or one `"..."` literal; None when they are."""
    if len(call.args) > 1:
        return TOO_MANY, call
    if not call.args or isinstance(call.args[0], rast.StringLit):
        return None
    if isinstance(call.args[0], rast.CStringLit):
        return CSTRING, call.args[0]
    return NOT_LITERAL, call.args[0]


def stop_message(call: rast.Call) -> str:
    """What the stop writes after its location."""
    if call.args:
        return f"{NAME}: {call.args[0].value}"
    return NAME
