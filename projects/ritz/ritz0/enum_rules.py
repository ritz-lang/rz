"""Enum conversion rules shared by ritz0's checker and its tests.

`n as E`, an integer to an enum, is refused for every enum (LARB R19, AGAST
#3040): an integer may name no variant, and `as` would make a value no
`match` covers.  ritz1 says the same words (emitter_expr.ritz,
int_as_enum_refused).
"""


def int_as_enum(enum_name: str) -> str:
    return (f"an integer can't be converted to enum `{enum_name}` with `as`: "
            f"it may name no variant; `match` on it")


def payload_mismatch(variant: str, slot: str, found: str) -> str:
    """A variant constructor's argument of another type than its payload slot:
    `Err(e)` with `e: i64` in a `Result<i32, Errno>`.  ritz1 says the same
    words for an integer local (ritz1/src/payload_type.ritz)."""
    return f"`{variant}`'s payload is `{slot}` but this argument has type `{found}`"


# `Some(v)`, `None`, `Ok(v)` or `Err(v)` in a slot of another type.  ritz1 says
# the same words (ritz1/src/literal_slot.ritz).
NO_ENUM_CONTEXT = ("variant constructor has no enum context: the parameter or slot it goes "
                   "into is not an Option/Result")
