"""
What a reference may not do to a by-value slot, and a value to a reference slot
(LANGUAGE_SPEC §13.2-13.4, LARB ruling R1, AGAST #2336, #2337).

The wording is shared: ritz1 prints the same strings (ownership.ritz), and
ritz0/test_ref_into_value.py and test_value_into_ref.py hold all three compilers
to them.
"""

import ritz_ast as rast

# An `@T`, `@&T` or `*T` where a `T` goes. There's no implicit deref.
REF_INTO_VALUE = "a reference or pointer doesn't fit a by-value slot: write `*` to read through it"

# `@x` where a `T` goes: x already is one.
ADDR_INTO_VALUE = "`@x` doesn't fit a by-value slot: drop the `@`"

# A `T` where an `@T`, `@&T` or `*T` goes, `:&` params included. A reference is
# always written, and only a place into a `:&` param is borrowed for you.
VALUE_INTO_SHARED_REF = "a value doesn't fit a reference slot: write `@x` to borrow it"
VALUE_INTO_MUT_REF = "a value doesn't fit a reference slot: write `@&x` to borrow it"

# `@&h` of an `h: *C` where an `@&*D` goes. A `*C` can't be stored through it.
REF_TO_OTHER_POINTER = "a reference to one pointer type doesn't fit a reference to another"

# `@x` or `@&x` where an `@U`, `@&U` or `*U` of another `U` goes: the reference
# would be reinterpreted. Exactly the same type, not the same width:
# `@&u32` doesn't fit `@&i32` either.
REF_TO_OTHER_TYPE = "a reference to one type doesn't fit a reference to another: cast it with `as`"

# `*r`, `r.f`, `p[i]` or a by-value `self` of a move-only value, by value.
MOVE_OUT_OF_REF = "cannot move out of a reference"

# `fn drop(self)`: its own `self` would drop when it returned, and call it again.
DROP_BY_VALUE = "`drop` can't take `self` by value: it would drop itself: write `self: @&T`"

# `T.m(x)` where `m` takes `self`, however it's spelled: a type isn't a receiver,
# and `T.m()` is only for a method without `self`. The hint
# names the two spellings the language has (LANGUAGE_SPEC §5.4, LARB R10), with
# the type's name in lower case for the receiver: `c` for a `C`. A by-value
# `self` takes `c`, any other `self` `@&c`. ritz1 prints the same words
# (emitter_expr_call.ritz, static_call_of_self_error).
def static_call_of_self(method: str, type_name: str, by_value: bool) -> str:
    recv = type_name.lower()
    arg = recv if by_value else f"@&{recv}"
    return (f"Static method call Type.method() but method '{method}' expects 'self' parameter: "
            f"write `{recv}.{method}()` or `{type_name}_{method}({arg})`")


# `W_bump(w)` of a method of `impl<T> W<T>`: only a non-generic impl's methods
# have R10's free name (LANGUAGE_SPEC §5.4, LARB R37).
# `params` is the impl's `T, U`; the receiver is the type's name in lower case.
def generic_method_free_call(method: str, type_name: str, params) -> str:
    return (f"`{method}` is a method of generic `{type_name}<{', '.join(params)}>`: "
            f"call it as `{type_name.lower()}.{method}()`")


# A `$` in source outside an `asm` body: it's no identifier character, so a
# monomorph's `W$i32_bump` can't be written (LANGUAGE_SPEC §2.5, LARB R37).
DOLLAR_OUTSIDE_ASM = "`$` isn't part of a name: it's written only in an `asm` body"


# The receiver of a method whose `self` is a pointer to a pointer (`self: **C`),
# when it isn't a place one level short of `self` to borrow, or `self`'s type
# (LANGUAGE_SPEC §5.4): a call result, or a `C` for a `**C`.
RECEIVER_SHORT_OF_SELF = "a receiver of a pointer `self` must be a place one level short of it, or have its levels"

# `p.f = v`, `p[i] = v` or `*p = v` through an `@T`, or a chain of fields from one.
WRITE_THROUGH_SHARED = "cannot write through an `@T`: make it `@&T`"

# An `@T` where an `@&T` goes: a value, or a receiver of a `self: @&T` method.
SHARED_INTO_MUT = "an `@T` doesn't fit an `@&T` slot: make it `@&T`"

# `@&x` of a place behind an `@T`, or `@x` of one where an `@&T` or `:&` goes.
BORROW_THROUGH_SHARED = "cannot borrow through an `@T` as mutable: make it `@&T`"

# `@x` where an `@&T` or `:&` goes: `@x` is shared, and mutation is written
# (LANGUAGE_SPEC §13.3).
ADDR_INTO_MUT = "`@x` is shared and doesn't fit an `@&T` or `:&` slot: write `@&x`"

# A return or tail that definitely refers to a local root (LANGUAGE_SPEC §13.5,
# LARB ruling R2). `name` is the root, however it was reached.
def returns_local(name: str) -> str:
    return f"cannot return a reference to local `{name}`: it ends with the fn"


# A view used after the value it borrows from is gone (LANGUAGE_SPEC §13.5):
# `view` is the binding read, `root` the local it borrows from, `how` what ended
# it: "dropped at F:L:C (end of match arm)", "moved at F:L:C" or "reassigned at
# F:L:C".  `scrutinee` names the match whose arm bound `root` by value, when that
# match is on a plain name: borrowing it in place is the fix.  ritz1 prints the
# same words (view_life.ritz).
def view_outlives(view: str, root: str, how: str, scrutinee: str = "") -> str:
    if scrutinee:
        hint = f"bind the scrutinee by reference (`match @{scrutinee}`) or keep `{root}` alive"
    else:
        hint = f"keep `{root}` alive while `{view}` is used"
    return f"`{view}` borrows from `{root}`, which is {how}; {hint}"


# A fn's value that is, or holds, a view of a local root (LANGUAGE_SPEC §13.5),
# located where `name` was lent.  ritz1 prints the same words (view_life.ritz).
def view_escapes(name: str, is_param: bool) -> str:
    if is_param:
        return (f"cannot return a view of parameter `{name}`: it ends with the fn; "
                f"take `{name}` by `@` or `@&`, or return an owned value")
    return f"cannot return a view of local `{name}`: it ends with the fn; return an owned value"


# `@x` of a `let`'s own storage where an `@&T` or `:&` goes: the emitter's wording
# for `@&x` of one, since both ask for the same thing.
def let_into_mut(name: str) -> str:
    return immutable_into_mut(name, False)


# A `let` and a match binding (LANGUAGE_SPEC §8.2) are immutable: a write into
# one's own storage, or a mutable borrow of it, is refused.  `arm` picks the
# match binding's wording, whose fix is a `var` to move the value into.
# ritz1 prints the same words (let_check.ritz, let_error_*).
def _immutable(name: str, arm: bool) -> tuple:
    if arm:
        return f"match binding `{name}`", "move it into a `var` first"
    return f"`let` binding `{name}`", "declare it `var`"


def assign_to_immutable(name: str, arm: bool) -> str:
    what, fix = _immutable(name, arm)
    return f"cannot assign to {what}; {fix}"


def assign_through_immutable(name: str, arm: bool) -> str:
    what, fix = _immutable(name, arm)
    return f"cannot assign through {what}; {fix}"


def immutable_into_mut(name: str, arm: bool) -> str:
    what, fix = _immutable(name, arm)
    return f"cannot borrow {what} as mutable; {fix}"


# A call's by-value result is no place (LARB R9):
# a store into it is lost when the statement ends. `mk().x = 1`, `mk().n[1] = 3`,
# `mk().x += 1`.
STORE_INTO_TEMP = "a store into a call's temporary is lost: bind the call to a local first"

# `mk().bump()` with `self: @&T` or `self:& T`: R1 exception 4's auto-ref makes
# it the same store. A read-only method (`mk().get()`) is a read and stays.
MUT_SELF_ON_TEMP = "a method that writes `self` can't take a call's temporary: bind the call to a local first"

# `@mk()`, `@&mk()`, `@mk().f`, `@mk().n[1]` anywhere but directly as a call's
# argument, where the temporary lives until that call returns.
ADDR_OF_TEMP = "`@` of a call's temporary outlives it: bind the call to a local first, or pass it straight to a call"

# `@S { n: 1 }`, `@[1, 2]`: a literal is a temporary too, lent only to the
# call it is passed straight to; anywhere else it outlives it.
ADDR_OF_LIT_TEMP = "`@` of a literal's temporary outlives it: bind the literal to a local first, or pass it straight to a call"

# `@(a + 1)`: a value that is no place, and no temporary either (ritz1:
# "cannot take address").
ADDR_OF_VALUE = "cannot take the address of a value with no place: bind it to a local first"

# `@N` of a `const N: i32`: a const scalar is inlined at every use, so it has
# no storage to point at (LARB R48, spec §4.3).  A const array's `@A` is fine.
CONST_SCALAR_ADDR = "cannot take the address of const `{}`; a const scalar has no storage"


# `x.m(...)` on a user type with no `m` in an `impl` for it (or a trait impl):
# method syntax reaches only impl methods, ritzlib's types included since the
# UFCS tables went (LARB R66). A free `foo_m` is not a method.
# `free_call` is the call to write instead, when there is a
# free fn `<lowercased type>_<m>` to call. ritz1 prints the same words
# (emitter_expr_call.ritz, refuse_no_method).
def no_method(method: str, type_name: str, free_call: str | None = None) -> str:
    # A generic instance (`W$i32`) has no `impl W$i32` to name,
    # and StrView's impl is ritzlib's.
    if "$" in type_name or type_name == "StrView":
        return f"no method `{method}` on `{type_name}`"
    hint = f"declare it in `impl {type_name}`"
    if free_call:
        hint += f", or call `{free_call}`"
    return f"no method `{method}` on `{type_name}`: {hint}"


# `h.f(1)` where `H` has both a method `f` and a `fn(...)` field `f` (LARB R41,
# LANGUAGE_SPEC §5.5): neither is preferred silently. `call` is the
# parenthesised call that reaches the field, `(h.f)(1)`.
def method_and_field(method: str, type_name: str, call: str) -> str:
    return (f"`{method}` is both a method and a field of `{type_name}`: "
            f"write `{call}` for the field")


def render_lent(expr: rast.Expr) -> str:
    """`expr` as written, in an error that quotes an operand or a lent argument
    (`@make(5)`). Names, numbers, calls, fields, elements and `@` / `@&` print as
    themselves, anything else as `..`. ritz1's diag_eprint_lent agrees."""
    if isinstance(expr, rast.Ident):
        return expr.name
    if isinstance(expr, (rast.IntLit, rast.FloatLit)):
        return str(expr.value)
    if isinstance(expr, rast.UnaryOp) and expr.op in ('@', '@&', '&', '&mut'):
        op = {'&': '@', '&mut': '@&'}.get(expr.op, expr.op)
        return op + render_lent(expr.operand)
    if isinstance(expr, rast.Call):
        return f"{render_lent(expr.func)}({', '.join(render_lent(a) for a in expr.args)})"
    if isinstance(expr, rast.MethodCall):
        args = ', '.join(render_lent(a) for a in expr.args)
        return f"{render_lent(expr.expr)}.{expr.method}({args})"
    if isinstance(expr, rast.Field):
        return f"{render_lent(expr.expr)}.{expr.field}"
    if isinstance(expr, rast.Index):
        return f"{render_lent(expr.expr)}[{render_lent(expr.index)}]"
    if isinstance(expr, rast.StructLit):
        return f"{expr.name} {{ .. }}"
    return ".."


# A call whose result is or holds a reference can't take a lent temporary:
# the temporary drops as the call returns, so the result would point at a
# dropped value. `arg` is the argument as
# written, `@make(5)`.
def lent_temp_escapes(arg: str) -> str:
    return (f"this call returns a reference, and `{arg}` lends a temporary "
            f"that's dropped when the call returns: bind it to a local first")


# A by-value read of a move-only global, or of a move-only field of one (LARB
# R34, spec §13.2; Rust's E0507). A global is never dropped and any
# function may read it, so nothing can track what moved out. `path` is the place
# as written, `G` or `G.t`: the borrow to write instead.
def move_out_of_global(name: str, path: str) -> str:
    return f"cannot move out of global `{name}`: borrow it with `@{path}`"


def lent_payload(ty: rast.Type, lend: bool) -> rast.Type:
    """A payload binding's type: `ty`, or an `@&ty` into the scrutinee's
    place when the match lends it (`match @&place`, LANGUAGE_SPEC §8.2)."""
    if not lend or (isinstance(ty, rast.NamedType) and ty.name == 'unknown'):
        return ty
    return rast.RefType(ty.span, ty, mutable=True)
