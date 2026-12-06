"""A call through a fn pointer whose type is an alias has the aliased fn's
return type in ritz0's checker.

`type HostResolver = fn(StrView) -> Result<Vec<IpAddr>, E>` named a
parameter's type in projects/grab/lib/fetch.ritz. The checker looked the
parameter's type up without resolving the alias, typed `resolve(name)` as
unknown, and then could not bind a `match` arm's payload on it ("undefined
variable"), where the same parameter spelled `fn(..) -> ..` compiled. An
unknown type also let a wrong use of the result through, which is what this
checks: it runs the checker alone.
"""

from parser import parse
from type_checker import TypeChecker


def _errors(source: str) -> list:
    return [str(e) for e in TypeChecker().check(parse(source))]


def test_a_call_through_an_aliased_fn_type_is_checked_as_its_return_type():
    source = (
        "type Pick = fn(i32) -> i32\n\n"
        "fn use_alias(f: Pick) -> bool\n"
        "    let b: bool = f(4)\n"
        "    b\n"
    )
    assert _errors(source) == ["<stdin>:4:5: cannot initialize bool with i32"]

