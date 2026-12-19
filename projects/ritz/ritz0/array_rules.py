"""What an array store may not do (LANGUAGE_SPEC §3.3, LARB ruling R5, AGAST #2343).

The wording is shared: ritz1 prints the same string (ref_check.ritz), and
ritz0/test_array_store_rule.py holds all three compilers to it.
"""

# A non-literal `[N]T1` where a `[N]T2` goes. A literal takes the slot's element
# type; anything else has one already, and converting it is a loop you write.
ELEMENT_MISMATCH = "an array only fits a slot of the same element type: write a loop to convert it"

# `@v` / `@&v` of a `Vec<T1>` where a `Span<T2>` / `[T2]` goes: the same rule,
# since the Span would view the Vec's buffer at T2's stride. ritz1 prints the
# same words (emitter_call_lower.ritz), in every slot a Span is built in.
VEC_ELEMENT_MISMATCH = "a Vec only fits a Span of the same element type: write a loop to convert it"

# A non-literal `[M]T` let, var or assigned into a local `[N]T`, M not N, is refused
# as ritz1 words it (emitter_stmt.ritz). ritz0 once accepted the `let`
# form and bound the `[M x T]` value under the `[N]T` name; the `var` and assign
# forms it refused only in llvmlite's words.
LENGTH_MISMATCH = "array length does not match the local array's length"


def no_method(method: str) -> str:
    """`xs.len()` on an `[N]T`, or through a pointer or reference to one: an
    array has no methods, and its one member is the length. ritz1 prints the
    same words, from emitter_expr_call.ritz."""
    return f"no method `{method}` on an array: its only member is `.len`, its length"


def literal_length(count: int, slot: str) -> str:
    """An array literal or fill of `count` elements landing in `slot`, an `[N]T`
    with N not `count` (LARB R42, AGAST #3315). Nothing is zero-filled, and a
    longer one is refused the same. ritz1 prints the same words, from
    ast_helpers.ritz (AGAST #3383)."""
    return f"an array literal of {count} element{'' if count == 1 else 's'} for a `{slot}`"

# A whole `[N]T` where a `*U` goes, `U` not `[N]T`, or alone as a
# statement. ritz1's own words, from emitter_expr_access.ritz, which
# refuses it at every slot: ritz0 says the same at the same place rather than a
# second wording for it. No "in ritz1": all three print it.
WHOLE_ARRAY_NOT_A_VALUE = ('a whole array is not a value here (index it, copy it '
                           'into an array of the same type, or take its address with @)')

# A whole `[N]T` where a `*U` goes, `U` not an array: the general
# words' "take its address with @" leads to a second refusal there (`@a` is a
# `*[N]T`, REF_TO_OTHER_TYPE), so the pointer slot has its own, naming the form
# that fits. ritz1 prints the same words, from ref_check.ritz. Into a `*[M]U`
# it's still the general words: `@a[0]` doesn't fit that either.
WHOLE_ARRAY_INTO_POINTER = ('a whole array is not a pointer: '
                            '`@a[0]` points at its first element')

# A `*[N]T` value where a Span goes.  A raw pointer vouches for nothing, so
# the view is borrowed in writing.  ritz1 prints the same words, from
# ref_value.ritz.
RAW_ARRAY_POINTER_INTO_SPAN = ("a `*[N]T` doesn't fit a Span slot: "
                               "write `@*p` to borrow the array it points at")

# Ends the refusal of `p[lo..hi]` with `p` a `*[N]T`, `@[N]T` or `@&[N]T`: an
# array doesn't slice, so neither does a pointer to one (LANGUAGE_SPEC §3.4),
# and this is the way to a slice of it.  ritz1 prints the same words, from
# emitter_expr_access.ritz.
ARRAY_POINTER_SLICE_HINT = ": `let s: [T] = p` makes a Span of the array, and a Span slices"

# `@p` or `@&p` of a `p: *[N]T`, `@[N]T` or `@&[N]T` where a Span goes:
# a pointer to the pointer, not a view of the array.  `p` itself is one
# (LANGUAGE_SPEC §3.4).  ritz1 prints the same words, from ref_value.ritz.
ARRAY_POINTER_ADDR_INTO_SPAN = ('`@p` of a pointer to an array doesn\'t fit a Span slot: '
                                'write `p`, which already points at the array')

# `[]` through a reference to anything else (LARB R9).  ritz1 prints
# the same words, from index_through.ritz.
NOT_A_BUFFER = ('a reference is one value, not a buffer: '
                '`[]` needs an array, Vec, Span or String behind it')


def ref_arith(op: str, pointee: str) -> str:
    """`p + i`, `p - i`, `p += i`, `p -= i` or `p - q` with `p` an `@T` / `@&T`
    and T not an array (AGAST #3037, LARB R16).  `op` is `+` or `-`, `pointee`
    is T as Ritz spells it.  ritz1 prints the same words, from
    emitter_expr_arith.ritz."""
    return ('a reference is one value, not a buffer: '
            f'`{op}` needs a `*T`; write `(p as *{pointee}) {op} 1`')

# `(*v)[i]` with `v` a Vec, Span, String or struct value, not a pointer to one.
# ritz0 raised a Python AttributeError, ritz1 failed at clang.
# ritz1 prints the same words, from index_through.ritz.
NOT_A_POINTER = '`*x` needs `x` to be a pointer or a reference: this one is a value'

# `p[i] = b` with `p` a `*[N]T`, `@[N]T` or `@&[N]T` and `b` a whole `[N]T` (
# LARB R9).  `p[i]` is element i, a T; ritz0 stored `b` at stride `[N]T`, a row
# on.  ritz1 prints the same words, from index_through.ritz.
ELEMENT_NOT_ARRAY = ('`p[i]` is one element of the array behind `p`, '
                     'not the whole array: `*p = a` stores the array')

# `*a = v` on an `a:& [N]T` param: `*a` reads the array,
# and `a = v` is how to store it.  ritz1 prints the same words, from
# emitter_stmt.ritz.  ritz0 refused it only by raising a Python ValueError.
BORROW_DEREF_STORE = ('cannot store through `*a` of an `a:& [N]T` param '
                      '(assign to `a`, it is the array)')

# `[v; n]` with n > 1 of a move-only `v`: one value copied into n
# elements, each of which would drop it. ritz1 prints the same words, from
# ref_check.ritz.
FILL_MOVE_ONLY = ('`[v; n]` copies `v` into every element: '
                  'a move-only value fills one, `[v; 1]`')

# A by-value read of a move-only `a[i]`, or of a move-only field of one, with
# `a` an array held by value (Rust's E0508): the array still drops
# every element, so the value would have two owners. ritz1 prints the same
# words, from ownership.ritz.
MOVE_OUT_OF_ELEMENT = ('cannot move out of an array element: '
                       'the array still drops it; borrow it with `@a[i]`')


def uninitialised_drop_array(name: str) -> str:
    """`var a: [2]S` with no `=`, S with drop glue (LARB R39, AGAST #3376):
    an element store drops the old element, so every one must hold a value.
    ritz1 prints the same words (#3377)."""
    return f"`{name}` must be initialised: its elements have `drop`"

# `[]T` anywhere but the whole type of a `let`, `var` or `const` whose value is
# an array literal or fill (LANGUAGE_SPEC §3.3): the length is the literal's
# count, so without one there is nothing to take it from. At the `[`. ritz1
# prints the same words, from ast_type_syntax.ritz.
INFERRED_LENGTH = ('`[]T` takes its length from an array literal: '
                   'only a binding initialised with one can have it')

# An array literal or fill in a `[T]` / `Span<T>` slot that is neither a call's
# argument nor a `let` or `var`'s value (LANGUAGE_SPEC §3.4): its copy ends with
# the statement, and the view would outlive it. ritz1 prints the same words,
# from ref_value.ritz.
LITERAL_SPAN_ESCAPES = ('an array literal fits a `[T]` slot only as a call\'s argument '
                        'or a `let` or `var`\'s value: anywhere else its copy would be gone')
