"""
Ritz Abstract Syntax Tree

AST node definitions for ritz0.

RERITZ Extensions:
    The AST supports both legacy and RERITZ syntax. Key additions:
    - Borrow enum for parameter passing semantics (CONST, MUTABLE, MOVE)
    - Param.borrow field for tracking how parameters are passed
    - RefType used for both legacy (&T, &mut T) and RERITZ (@T, @&T) references

    See RERITZ.md for full specification.
"""

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Dict, List, Optional, Any, Tuple, Union
from tokens import Span


# ============================================================================
# RERITZ: Parameter Passing Semantics
# ============================================================================

class Borrow(Enum):
    """Parameter passing semantics for RERITZ.

    In RERITZ syntax:
        x: T     -> CONST (const borrow, caller retains ownership)
        x:& T    -> MUTABLE (mutable borrow, caller retains ownership)
        x:= T    -> MOVE (ownership transfers to callee)

    In legacy syntax, this is inferred from the type:
        x: &T    -> CONST (immutable reference)
        x: &mut T -> MUTABLE (mutable reference)
        x: T     -> MOVE (ownership transfer for non-Copy types)

    For Copy types (i32, f64, bool, etc.), CONST and MOVE are equivalent
    (pass by value). MUTABLE means pass by reference.
    """
    CONST = auto()    # : T  - const borrow (default, read-only access)
    MUTABLE = auto()  # :& T - mutable borrow (read-write access)
    MOVE = auto()     # := T - move ownership to callee


# ============================================================================
# Type Parameter with optional trait bounds
# ============================================================================

@dataclass
class TypeParam:
    """A generic type parameter with optional trait bounds.

    Examples:
        T           -> TypeParam("T", [])
        T: Drop     -> TypeParam("T", ["Drop"])
        T: Drop + Clone -> TypeParam("T", ["Drop", "Clone"])
    """
    name: str
    bounds: List[str] = field(default_factory=list)

    def has_bounds(self) -> bool:
        return len(self.bounds) > 0


# Base class for all AST nodes
@dataclass
class Node:
    span: Span


# ============================================================================
# Types
# ============================================================================

@dataclass
class Type(Node):
    """Base class for type expressions."""
    pass


@dataclass
class NamedType(Type):
    """A simple named type like i32, bool, MyStruct, or generic instantiation like Vec<i32>."""
    name: str
    # Generic args like Vec<T> or Vec<i32, *u8>
    args: List['Type'] = field(default_factory=list)
    # Spelled `[T]`: the built-in Span, even in a file that declares a
    # private `Span` of its own (import_resolver._rename_uses leaves it).
    slice_sugar: bool = field(default=False, compare=False)

    def is_generic_instantiation(self) -> bool:
        return len(self.args) > 0


@dataclass
class RefType(Type):
    """A reference type.

    Legacy syntax: &T (immutable) or &mut T (mutable)
    RERITZ syntax: @T (immutable) or @&T (mutable)

    The 'mutable' field indicates whether the reference allows mutation.
    """
    inner: Type
    mutable: bool


@dataclass
class PtrType(Type):
    """A raw pointer type: *T (immutable) or *mut T (mutable).

    `shared` marks the type inferred for `@x`, which is an `@T` (AGAST #2335),
    and `mut_ref` the one inferred for `@&x`, an `@&T` (AGAST #2445).  Neither is
    part of the type's identity: `*T` also has mutable False, `*mut T` True.
    """
    inner: Type
    mutable: bool
    shared: bool = field(default=False, compare=False)
    mut_ref: bool = field(default=False, compare=False)


@dataclass
class SliceType(Type):
    """A slice type: [T].

    DEPRECATED as a surface type. `[T]` is sugar for `Span<T>` — both denote
    the same non-owning `{ ptr, len }` view — and the front-end now desugars
    it at construction time via `make_slice_type()` (AGAST #1285). Nothing in
    the pipeline produces a `SliceType`: not the parser, not the `[]T` metadata
    read path, and not a cached `.rzi` interface, whose key hashes this file and
    the parser, so a pre-desugaring pickle is never returned.

    READ-ONLY, for legacy importers: the class is kept so third-party tooling
    that names `rast.SliceType` still imports. No pass handles it (AGAST #1294
    removed every arm), and codegen rejects it: `mangle_type_name`,
    `_type_to_name_suffix` and `_ritz_type_to_llvm` raise on it. Do not add
    an arm for it; construct `make_slice_type()` instead.
    test_slice_type_retired.py pins this.
    """
    inner: Type


def make_slice_type(span: 'Span', inner: Type) -> 'NamedType':
    """Build the type denoted by the slice syntax `[T]`.

    `[T]` is surface sugar for `Span<T>`: a non-owning `{ ptr, len }` view.
    Desugaring here — rather than in each consumer — means name resolution,
    type checking, monomorphization, name mangling and LLVM lowering all see
    exactly one type, so a slice works anywhere a `Span<T>` works (including
    as a generic type argument, e.g. `Result<[u8], E>`).
    """
    return NamedType(span, 'Span', [inner], slice_sugar=True)


@dataclass
class ArrayType(Type):
    """A fixed-size array type: [N]T.

    Size can be:
    - An integer literal (resolved)
    - A constant expression (to be resolved during const evaluation)

    After const evaluation, size should always be an int.
    """
    size: Union[int, 'Expr']
    inner: Type


@dataclass
class FnType(Type):
    """A function type: fn(A, B) -> C."""
    params: List[Type]
    ret: Optional[Type]
    # Calling convention of a call through a value of this type (LANGUAGE_SPEC
    # §17.7): None is the C convention; "win64" is set by a
    # `[[callconv = "win64"]]` fn-type alias.
    callconv: Optional[str] = None
    # Indices of `name:& T` params: a slot that borrows a bare
    # place and is physically a `*T`. Only the emitter's type of a fn named
    # as a value (`let f = lb`) has them; `fn(...)` written as a type has no
    # way to spell one. Calls through it read them; the value itself keeps
    # the fn's own LLVM type, so lowering the FnType never sees them.
    lent: Tuple[int, ...] = ()


@dataclass
class VectorType(Type):
    """A SIMD vector type: vec<N, T>.

    Represents a fixed-size SIMD vector, e.g., vec<4, i32> for SSE2 __m128i.

    Common vector types:
    - vec<2, i64>  = v2i64 = __m128i (2 x 64-bit integers)
    - vec<4, i32>  = v4i32 = __m128i (4 x 32-bit integers)
    - vec<8, i16>  = v8i16 = __m128i (8 x 16-bit integers)
    - vec<16, i8>  = v16i8 = __m128i (16 x 8-bit integers)

    These map directly to LLVM IR vector types like <4 x i32>.
    """
    count: int  # Number of elements (e.g., 4 for v4i32)
    inner: Type  # Element type (e.g., i32)


@dataclass
class TupleType(Type):
    """A tuple type: (T1, T2, ...).

    Anonymous heterogeneous product type with numeric indexing.
    Elements accessed by index: tuple.0, tuple.1, etc.

    Examples:
        (i32, f64)  -> TupleType([i32, f64])
        (i32,)      -> TupleType([i32])  # single element (trailing comma)
        ()          -> TupleType([])     # unit type
    """
    elements: List[Type]


# ============================================================================
# Expressions
# ============================================================================

@dataclass
class Expr(Node):
    """Base class for expressions."""
    pass


@dataclass
class IntLit(Expr):
    """Integer literal."""
    value: int


@dataclass
class FloatLit(Expr):
    """Float literal."""
    value: float


@dataclass
class StringLit(Expr):
    """String literal.

    `value` is the literal's bytes everywhere: `{{` / `}}` stay two braces.
    `print_value` is what `print` / `eprint` write, with each pair collapsed
    to one brace; that escape belongs to print interpolation, not to the
    literal (AGAST #1913, LANGUAGE_SPEC section 2). None means "same as value".

    `interp` is set when the literal holds matched `{expr}` placeholders: the
    raw (parts, expression strings) split. The literal itself is still plain
    bytes; the parser turns it into an InterpString only as the argument of
    print / eprint (AGAST #2102, ritz1's rule).
    """
    value: str
    print_value: Optional[str] = None
    interp: Optional[Tuple[List[str], List[str]]] = None
    # The span of the first `{` whose `}` lies only past an escaped quote
    # (Token.quoted_brace), which the print builtins refuse.
    quoted_brace: Optional[Span] = field(default=None, compare=False, repr=False)
    # Set by the emitter when the slot this literal lands in is `Span<u8>`:
    # the literal is then a `Span$u8` over its bytes, whether or not a
    # StrView struct is registered. A slot visit always
    # rewrites it, so a body shared between two instantiations can't keep a
    # stale type. A `*u8` slot is never this literal's type:
    # `_literal_into_slot` refuses it instead of coercing (LARB R3).
    as_span: bool = field(default=False, compare=False, repr=False)


@dataclass
class CStringLit(Expr):
    """C-string literal: c"hello".

    Produces *u8 type (null-terminated C string).
    Does not support interpolation.
    """
    value: str


# There is no SpanStringLit (s"..."): bare StringLit
# produces StrView, which is layout-compatible with Span<u8>.


@dataclass
class InterpString(Expr):
    """Interpolated string: "Hello, {name}!"

    Only ever the single argument of a print / eprint call: interpolation is
    those builtins' rule, not the literal's (AGAST #2102). Anywhere else the
    same text is a plain StringLit.

    Contains alternating string parts and expressions.
    parts = ["Hello, ", "!"]
    exprs = [Ident("name")]

    For "a {x} b {y} c": parts = ["a ", " b ", " c"], exprs = [x, y]
    For "{x}": parts = ["", ""], exprs = [x]
    """
    parts: List[str]   # String fragments (always len(exprs) + 1)
    exprs: List[Expr]  # Interpolated expressions
    # each placeholder's format spec, `{x:08x}` -> "08x"; "" for
    # none. Parallel to exprs (empty when built without specs).
    specs: List[str] = field(default_factory=list)


@dataclass
class CharLit(Expr):
    """Character literal (u8 value)."""
    value: int  # ASCII/byte value 0-255


@dataclass
class BoolLit(Expr):
    """Boolean literal."""
    value: bool


@dataclass
class NullLit(Expr):
    """Null pointer literal. Type must be inferred from context."""
    pass


@dataclass
class Ident(Expr):
    """Identifier."""
    name: str
    # name_resolver: a param, local or pattern binding in scope has this name.
    names_local: bool = field(default=False, compare=False)


def is_noop_pass(node) -> bool:
    """Whether `node` is the no-op `pass`, not a read of a binding of that
    name (LANGUAGE_SPEC §2.4).  Valid once name_resolver has run."""
    return isinstance(node, Ident) and node.name == 'pass' and not node.names_local


@dataclass
class Grouped(Expr):
    """Parenthesized expression for preserving grouping in constant expressions."""
    expr: Expr


@dataclass
class QualifiedIdent(Expr):
    """Qualified identifier: alias::name.

    Used with import aliases to access namespaced items:
        import ritzlib.sys as sys
        sys::write(...)  # QualifiedIdent(qualifier='sys', name='write')
    """
    qualifier: str  # The namespace/alias prefix
    name: str       # The item name


@dataclass
class BinOp(Expr):
    """Binary operation: a + b, a && b, etc.

    `a +% b` is `BinOp('+', wrapping=True)`, and so for `-%` and `*%` (LARB
    R63, AGAST #3485): every rule for `+` applies to it, and the few that
    differ (a wider slot doesn't widen it; it needs integers) read the flag.

    `a < b < c` is `a < b and b < c` (LANGUAGE_SPEC §7.2), nested to the
    right. Its second `b` is the first one's node, and that link has
    `shares_left`: `b`'s value is already computed, so nothing evaluates,
    moves or awaits it again.
    """
    op: str
    left: Expr
    right: Expr
    wrapping: bool = False
    shares_left: bool = False


def compound_read(stmt: 'AssignStmt') -> Optional[Expr]:
    """The `x` that `x op= v` reads, once it's `x = x op v` or, on a struct,
    `x = x.add(@v)` (§7.13); None for a plain assignment."""
    value = stmt.value
    if stmt.op is None:
        return None
    if isinstance(value, BinOp):
        return value.left
    if isinstance(value, MethodCall) and value.operator is not None:
        return value.expr
    return None


def next_chain_link(node: BinOp) -> Optional[BinOp]:
    """The link after `node.left` when `node` is the `and` of a comparison
    chain; None for any other operator."""
    link = node.right
    if isinstance(link, BinOp) and not link.shares_left:
        link = link.left
    if isinstance(link, BinOp) and link.shares_left:
        return link
    return None


def relink_chain(node: Expr) -> None:
    """After a pass rebuilt `node`'s operands: a chain's next link names the
    rebuilt operand it shares."""
    link = next_chain_link(node) if isinstance(node, BinOp) else None
    if link is not None:
        link.left = node.left.right


@dataclass
class UnaryOp(Expr):
    """Unary operation: -x, !x, &x, *x."""
    op: str
    operand: Expr


@dataclass
class Call(Expr):
    """Function call: foo(a, b) or foo<T>(a, b)."""
    func: Expr
    args: List[Expr]
    type_args: List[Type] = None  # Generic type arguments like <i32, *u8>

    def __post_init__(self):
        if self.type_args is None:
            self.type_args = []

    def is_generic_call(self) -> bool:
        return len(self.type_args) > 0


@dataclass
class Index(Expr):
    """Index operation: a[i]. `bracket` is where the `[` is: the errors for
    indexing a struct are located there (LANGUAGE_SPEC §7.8)."""
    expr: Expr
    index: Expr
    bracket: Optional[Span] = None


@dataclass
class SliceExpr(Expr):
    """Slice operation: a[start:end], a[:end], a[start:], a[:]

    Python-style slicing syntax. None for start means 0, None for end means len.
    """
    expr: Expr
    start: Optional[Expr]  # None means from beginning (0)
    end: Optional[Expr]    # None means to end (len)
    inclusive: bool = False  # `start..=end`: `end` is in the slice


@dataclass
class Field(Expr):
    """Field access: a.b. `name_span` is where `b` is: the errors for a field
    neither the struct nor its `Deref` target has are located there (§7.7).
    `bare_carrier`: a bare `None` the import resolver wrote `E.None`, which an
    `Option` slot still builds as its own (LANGUAGE_SPEC §10)."""
    expr: Expr
    field: str
    name_span: Optional[Span] = None
    bare_carrier: bool = False


@dataclass
class MethodCall(Expr):
    """Method call: a.foo(b) - sugar for Type_foo(a, b). `name_span` is where
    `foo` is (§7.7's errors).  `bare_carrier`: a bare `Some(x)` / `Ok(x)` /
    `Err(x)` the import resolver wrote `E.Some(x)`, which the carrier's slot
    still builds as its own (LANGUAGE_SPEC §10)."""
    expr: Expr
    method: str
    args: List[Expr]
    name_span: Optional[Span] = None
    bare_carrier: bool = False
    # The operator this call was written as, on a struct (§7.13): `a + b` is
    # `a.add(@b)` with `operator='+'`.
    operator: Optional[str] = None


@dataclass
class If(Expr):
    """If expression: if cond then_block else else_block."""
    cond: Expr
    then_block: 'Block'
    else_block: Optional['Block']


@dataclass
class Block(Expr):
    """Block expression: sequence of statements, optional final expression."""
    stmts: List['Stmt']
    expr: Optional[Expr]  # trailing expression (value of block)
    # A trailing child block's statements (§7.12): the parser splices them
    # into the enclosing block, never leaving one in the tree.
    child_splice: bool = field(default=False, compare=False, repr=False)


@dataclass
class StructLit(Expr):
    """Struct literal: MyStruct { field: value } or MyStruct<T> { field: value }."""
    name: str
    fields: List[tuple[str, Expr]]
    type_args: List[Type] = None  # Generic type arguments like <i32>
    # `Msg` of a qualified named variant literal `Msg.V { .. }`:
    # named_variants.py rewrites every such literal.
    qualifier: str | None = None

    def __post_init__(self):
        if self.type_args is None:
            self.type_args = []

    def is_generic_instantiation(self) -> bool:
        return len(self.type_args) > 0


@dataclass
class ArrayLit(Expr):
    """Array literal: [a, b, c]."""
    elements: List[Expr]


@dataclass
class ArrayFill(Expr):
    """Array fill expression: [value; count].

    Creates an array with `count` copies of `value`.
    Example: [0; 8] creates [0, 0, 0, 0, 0, 0, 0, 0]

    `count` is an int, or a constant expression (`[0; N]`) until
    ConstEvalPass folds it, as it does an ArrayType's size.
    """
    value: Expr
    count: Union[int, 'Expr']


@dataclass
class TupleLit(Expr):
    """A tuple literal: (expr1, expr2, ...).

    Anonymous heterogeneous product value. Elements evaluated left-to-right.

    Examples:
        (1, 2.0)    -> TupleLit([IntLit(1), FloatLit(2.0)])
        (x,)        -> TupleLit([Ident("x")])  # single element (trailing comma)
        ()          -> TupleLit([])            # unit value
    """
    elements: List[Expr]


@dataclass
class Match(Expr):
    """Match expression."""
    expr: Expr
    arms: List['MatchArm']
    # The instance a bare constructor scrutinee of a generic user enum builds
    # (`match Hold(5)` is a `W<i64>`), which monomorph infers from its payload;
    # None for any other scrutinee.
    ctor_type: Optional[Type] = None
    # A `?` in an async fn, lowered to this match: the async
    # fn's declared result type.  The emitter checks the scrutinee's carrier
    # against it as it would `?`'s against a plain fn's (§14.2); None for a
    # match written in the source.
    try_of: Optional[Type] = None
    # The arm this match takes, untested: a later state of that arm of a
    # match in an async fn (§16.2), which binds the arm's names again, lent
    # from a place the arm may have written since.  None for any other match.
    takes_arm: Optional[int] = None

    @property
    def lends_payload(self) -> bool:
        """`match @&place`: each payload binding is an `@&T` into the place,
        not a copy (LANGUAGE_SPEC §8.2, "Lending a Payload")."""
        return isinstance(self.expr, UnaryOp) and self.expr.op in ('@&', '&mut')


@dataclass
class MatchArm(Node):
    """A single arm in a match expression."""
    pattern: 'Pattern'
    guard: Optional[Expr]
    body: Expr


@dataclass
class TryOp(Expr):
    """Try operator: expr?"""
    expr: Expr


@dataclass
class Range(Expr):
    """Range expression: start..end."""
    start: Optional[Expr]
    end: Optional[Expr]
    inclusive: bool  # .. vs ..=


@dataclass
class Cast(Expr):
    """Type cast: expr as Type."""
    expr: Expr
    target: Type
    # Where the `as` is, for an error about the conversion itself (`n as E`);
    # None for a cast the compiler built.
    as_span: Optional[Span] = None


@dataclass
class TypeExpr(Expr):
    """A type in expression position: the operand of `sizeof([8]u8)`.

    Only `sizeof` produces one (AGAST #2124). A type that also reads as an
    expression (`i32`, `Pair`, `*u8`) stays an Ident / UnaryOp and is resolved
    as a type by the emitter; this node carries the forms that don't
    (`[N]T`), and monomorph's substitution of `sizeof(T)`.
    """
    ty: Type


@dataclass
class Await(Expr):
    """Await expression: await expr."""
    expr: Expr


@dataclass
class HeapExpr(Expr):
    """Heap allocation expression: heap expr.

    A raw allocation of type *T (T inferred from expr), freed with free();
    not a Box<T> (STDLIB_REFERENCE, box).
    """
    expr: Expr


@dataclass
class ContinueExpr(Expr):
    """Continue as an expression (for use in match arms).

    Has the never type (!) since it diverges.
    """
    pass


@dataclass
class BreakExpr(Expr):
    """Break as an expression (for use in match arms).

    Has the never type (!) since it diverges.
    """
    pass


@dataclass
class ReturnExpr(Expr):
    """Return as an expression (for use in match arms).

    Has the never type (!) since it diverges.
    """
    value: Optional[Expr] = None


@dataclass
class AssignExpr(Expr):
    """Assignment as an expression (for use in match arms).

    Evaluates to the assigned value. Used for side-effect assignments:
        Some(x) => self.field = x
    """
    target: Expr
    value: Expr


# ============================================================================
# Patterns
# ============================================================================

@dataclass
class Pattern(Node):
    """Base class for patterns."""
    pass


@dataclass
class WildcardPattern(Pattern):
    """Wildcard pattern: _."""
    pass


@dataclass
class IdentPattern(Pattern):
    """Identifier pattern: x, mut x."""
    name: str
    mutable: bool


@dataclass
class LitPattern(Pattern):
    """Literal pattern: 42, "hello", true, '('.

    `is_char` marks a pattern written as a char literal (`'(' =>`): it is an
    integer literal pattern typed u8 (§2.6, LARB R72, AGAST #4196), so it
    compares exactly as `40` does and only a u8 scrutinee takes it.
    """
    value: Any
    is_char: bool = False


@dataclass
class VariantPattern(Pattern):
    """Enum variant pattern: Some(x), None, Type.Variant(x)."""
    name: str
    fields: List[Pattern]
    qualifier: str = None  # Optional type qualifier for Type.Variant patterns
    # `V { b, a }` (docs/ENUM_VARIANTS.md §4): the names as
    # written, parallel to `fields`.  named_variants.py reorders `fields` into
    # declaration order and clears this, so later passes see a positional
    # pattern.
    field_names: List[str] = None


@dataclass
class OrPattern(Pattern):
    """Or-pattern `A | B | C` (LANGUAGE_SPEC §8.2, AGAST #4450): the arm is
    taken when any alternative matches.  Only a match arm's top-level pattern
    is one, and an alternative binds nothing: the emitter refuses a binding,
    `_` and a payload list (patterns.py, _refuse_or_alternatives)."""
    alternatives: List[Pattern]


@dataclass
class StructPattern(Pattern):
    """Struct pattern: Point { x, y }."""
    name: str
    fields: List[tuple[str, Pattern]]


# ============================================================================
# Statements
# ============================================================================

@dataclass
class Stmt(Node):
    """Base class for statements."""
    pass


@dataclass
class LetStmt(Stmt):
    """Let binding: let x = expr, let x: T = expr."""
    name: str
    type: Optional[Type]
    value: Optional[Expr]
    # Where the name is; `span` is the `let`.
    name_span: Optional[Span] = field(default=None, compare=False, repr=False)


@dataclass
class LetTupleStmt(Stmt):
    """Tuple destructuring: let (a, b, c) = expr."""
    names: List[str]
    value: Expr
    # Where each name is.
    name_spans: List[Span] = field(default_factory=list, compare=False, repr=False)
    # Where the pattern's `(` is: R67's refusal points there.
    paren_span: Optional[Span] = field(default=None, compare=False, repr=False)


@dataclass
class VarStmt(Stmt):
    """Var binding (mutable): var x = expr."""
    name: str
    type: Optional[Type]
    value: Optional[Expr]
    # Where the name is; `span` is the `var`.
    name_span: Optional[Span] = field(default=None, compare=False, repr=False)


@dataclass
class ExprStmt(Stmt):
    """Expression statement."""
    expr: Expr
    # An `add_child` call a trailing child block made (§7.12): a child
    # already, never wrapped as one again.
    added_child: bool = field(default=False, compare=False, repr=False)


@dataclass
class AssignStmt(Stmt):
    """Assignment: x = expr, a[i] = expr, s.field = expr.

    `x op= y` arrives as `x = x op y`, with `op` its operator ('+', ...). Most
    paths only need the desugared value; a struct's `m[k] op= x` calls
    `index_mut` once (LANGUAGE_SPEC §7.8), so it needs to know.
    """
    target: Expr
    value: Expr
    op: Optional[str] = None
    # The `let`/`var` name this store stands for, when an async fn's lowering
    # turned `let v: T = e` into `*self.v = e`: diagnostics name `v`.
    lowered_let: Optional[str] = field(default=None, compare=False, repr=False)
    # The async fn whose result this store is, when its lowering turned
    # `return e` into `*self.__result = e`: diagnostics say
    # "`f` returns `T`", as for a plain fn's `return`.
    lowered_return: Optional[str] = field(default=None, compare=False, repr=False)


@dataclass
class ReturnStmt(Stmt):
    """Return statement: return expr."""
    value: Optional[Expr]


@dataclass
class WhileStmt(Stmt):
    """While loop: while cond block."""
    cond: Expr
    body: Block


@dataclass
class ForStmt(Stmt):
    """For loop: for x in iter block."""
    var: str
    iter: Expr
    body: Block
    # Where the loop variable is; `span` is the `for`.
    var_span: Optional[Span] = field(default=None, compare=False, repr=False)


@dataclass
class BreakStmt(Stmt):
    """Break statement."""
    pass


@dataclass
class ContinueStmt(Stmt):
    """Continue statement."""
    pass


@dataclass
class Leave(Stmt):
    """`jump`, a `return` or a `continue`, with `after` run once the scopes
    the jump leaves have been dropped and before control goes.  No source
    spells it: an async fn's poll drops what its future holds after the
    locals of the poll that are still alive at the same exit, which were
    declared later (LANGUAGE_SPEC §16.5).
    """
    after: List[Stmt]
    jump: Stmt


@dataclass
class DropPlace(Stmt):
    """Drop the value at `place`, of type `type`, here.  No source spells it:
    an async fn's poll drops each owned local its future holds where the
    local's block is left (LANGUAGE_SPEC §16.5), which the emitter's drop
    scopes, one per fn activation, cannot see across the poll's states.
    """
    place: Expr
    type: Type
    # The live flag of each field path moved out of the value on some path,
    # as a place: the drop skips a part whose flag is clear.
    field_flags: Optional[Dict[str, Expr]] = None


@dataclass
class DeferStmt(Stmt):
    """`defer <stmt>` or `defer` + an indented block (LANGUAGE_SPEC §13.7).

    `body` holds the deferred statements; its `expr` is always None (a trailing
    expression is kept as an ExprStmt, since its value is discarded). Nothing
    is evaluated at the `defer`: the emitter runs `body` at each exit of the
    enclosing block, interleaved with that block's drops. `span` is the
    `defer` keyword, where every defer error is located.
    """
    body: 'Block'


@dataclass
class AssertStmt(Stmt):
    """Assert statement (only allowed in @test functions)."""
    condition: 'Expr'
    message: Optional[str] = None


@dataclass
class AsmOperand:
    """An operand of an `asm` block (LANGUAGE_SPEC §18.6).

    Either named in a clause, `(in|out|inout) name (: reg)?`, or only in the
    text as `{name}`, which makes it an input.  Direction is declared, never
    guessed from the instructions.

    Attributes:
        name: The local, parameter or global it names
        direction: 'in', 'out' or 'inout'
        span: Where it is named: the clause's name, else the text's `{`
        reg: The x86_64 register it is pinned to (64-bit name), or None
        in_clause: True if a clause names it
        text_span: Where the text first names it (its `{`), or None
    """
    name: str
    direction: str
    span: 'Span'
    reg: Optional[str] = None
    in_clause: bool = False
    text_span: Optional['Span'] = None


@dataclass
class AsmStmt(Stmt):
    """Inline assembly statement (LANGUAGE_SPEC §18.6, LARB R50).

    Syntax:
        asm <arch> (<clause>, ...)?:
            <assembly text lines>

    Example:
        asm x86_64 (out result):
            movw {port}, %dx
            inb %dx, %al
            movb %al, {result}

    Attributes:
        arch: Target architecture (only x86_64 is defined)
        arch_span: Where the architecture is named
        lines: The body's lines, as written (comments dropped), with spans
        operands: Clause operands in clause order, then text-only inputs in
            the order the text first names them
        clobbers: Registers named by `clobber` clauses (64-bit names)
        first_clause: The first clause's span, or None without clauses
        volatile: Always True: a block has side effects
    """
    arch: str
    arch_span: Optional['Span'] = None
    lines: List[tuple] = field(default_factory=list)
    operands: List[AsmOperand] = field(default_factory=list)
    clobbers: List[str] = field(default_factory=list)
    first_clause: Optional['Span'] = None
    volatile: bool = True

    @property
    def template(self) -> str:
        """The body's text, its lines joined with newlines."""
        return '\n'.join(text for text, _ in self.lines)


@dataclass
class UnsafeBlock(Stmt):
    """Unsafe block for raw pointer operations.

    Syntax:
        unsafe
            <statements>

    Example:
        unsafe
            let ptr = 0xB8000 as *u16
            *ptr = (0x0F << 8) | (char as u16)

    Raw pointer operations (dereference, cast to pointer, pointer arithmetic)
    are only allowed inside unsafe blocks. This makes unsafe code explicit
    and auditable.

    Attributes:
        body: Block containing the unsafe statements
    """
    body: 'Block'


# ============================================================================
# Items (top-level declarations)
# ============================================================================

class Item(Node):
    """Base class for top-level items.

    Items track their source file for separate compilation:
        item.source_file: Path to the source file where this item is defined.
                         Set by the import resolver. None for items from the
                         main compilation unit before import resolution.

    Note: source_file is not a dataclass field to avoid inheritance issues
    with required fields in subclasses. Set it as: item.source_file = path
    """
    pass


@dataclass
class Param(Node):
    """Function parameter.

    In RERITZ mode, borrow specifies how the parameter is passed:
        x: T     -> borrow=CONST (const borrow, read-only)
        x:& T    -> borrow=MUTABLE (mutable borrow, read-write)
        x:= T    -> borrow=MOVE (ownership transfer)

    In legacy mode, borrow is always CONST and the type itself
    indicates borrowing (&T, &mut T, or owned T).
    """
    name: str
    type: Type
    borrow: Borrow = Borrow.CONST  # Default: const borrow


@dataclass
class Attr:
    """Attribute for functions, structs, etc.

    Legacy syntax: @test, @inline, @packed
    RERITZ syntax: [[test]], [[inline]], [[packed]]
    Key-value syntax: [[target_os = "linux"]]

    The AST representation is the same regardless of syntax.
    """
    name: str
    args: List[str] = None  # For @attr(arg1, arg2) or [[attr("arg")]]
    value: str = None  # For [[attr = "value"]] syntax
    # Where the attribute's name was written, for located errors.
    span: Span = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        if self.args is None:
            self.args = []


@dataclass
class FnDef(Item):
    """Function definition."""
    name: str
    params: List[Param]
    ret_type: Optional[Type]
    body: Block
    attrs: List[Attr] = None
    is_extern: bool = False
    is_async: bool = False  # async fn
    # Generated `NAME$poll` of an async fn (async_transform_v2). Its Ready
    # `return` squeezes the result through PollAbi's i32 until LARB
    # R78) stores it in the future instead, so §7.5's return check
    # leaves it alone: R78's store is an assignment, which that check covers.
    is_async_poll: bool = False
    is_pub: bool = False    # pub fn - exported from module
    type_params: List[str] = None  # Generic type parameters like <T, U>
    type_param_bounds: dict = None  # Trait bounds: {"T": ["Drop", "Clone"]}
    # Declaration only, `fn ... = extern` (LANGUAGE_SPEC §5.3):
    # the body lives in another object; `body` is an empty Block and is
    # never emitted, so a call declares the fn as an import of it would.
    is_decl: bool = False
    # Generated `NAME$boxed` of an async fn that `box_future` names
    # (boxed_future.py): its body is made once the fn it boxes is lowered.
    boxes_future: bool = False

    def __post_init__(self):
        if self.attrs is None:
            self.attrs = []
        if self.type_params is None:
            self.type_params = []
        if self.type_param_bounds is None:
            self.type_param_bounds = {}

    def has_attr(self, name: str) -> bool:
        return any(a.name == name for a in self.attrs)

    def get_attr_value(self, name: str) -> Optional[str]:
        """Get the value of a key-value attribute like [[target_os = "linux"]]."""
        for a in self.attrs:
            if a.name == name and a.value is not None:
                return a.value
        return None

    def is_generic(self) -> bool:
        return len(self.type_params) > 0

    def get_bounds(self, param: str) -> List[str]:
        """Get trait bounds for a type parameter."""
        return self.type_param_bounds.get(param, [])


@dataclass
class ExternFn(Item):
    """External function declaration."""
    name: str
    params: List[Param]
    ret_type: Optional[Type]
    varargs: bool = False
    is_pub: bool = False  # pub extern fn - exported from module
    # `[[callconv = "win64"]]` (LANGUAGE_SPEC §17.7); None = C.
    callconv: Optional[str] = None


@dataclass
class StructDef(Item):
    """Struct definition."""
    name: str
    fields: List[tuple[str, Type]]
    is_pub: bool = False  # pub struct - exported from module
    type_params: List[str] = None  # Generic type parameters like <T, U>
    type_param_bounds: dict = None  # Trait bounds: {"T": ["Drop", "Clone"]}
    attrs: List[Attr] = None  # Attributes like [[packed]]
    # The declaration's token-text hash: the type's identity in a method
    # symbol (`T_m__<key>`), which a declaration-only header reproduces.
    decl_key: int = 0
    # Every field starts at the struct's first byte, so it is as large as the
    # largest and holds one of them at a time.  Only the compiler makes one
    # (async_transform_v2: the futures an async fn awaits).
    overlaid: bool = False

    def __post_init__(self):
        if self.type_params is None:
            self.type_params = []
        if self.type_param_bounds is None:
            self.type_param_bounds = {}
        if self.attrs is None:
            self.attrs = []

    def has_attr(self, name: str) -> bool:
        return any(a.name == name for a in self.attrs)

    def get_attr_value(self, name: str) -> Optional[str]:
        """Get the value of a key-value attribute like [[target_os = "linux"]]."""
        for a in self.attrs:
            if a.name == name and a.value is not None:
                return a.value
        return None

    def is_generic(self) -> bool:
        return len(self.type_params) > 0

    def get_bounds(self, param: str) -> List[str]:
        """Get trait bounds for a type parameter."""
        return self.type_param_bounds.get(param, [])


@dataclass
class EnumDef(Item):
    """Enum definition.

    For generic enums like Option<T>, type_params contains ['T'].
    """
    name: str
    variants: List['Variant']
    is_pub: bool = False  # pub enum - exported from module
    type_params: List[str] = field(default_factory=list)
    type_param_bounds: dict = field(default_factory=dict)  # Trait bounds
    # `enum E: u64` (LANGUAGE_SPEC §10.4): the representation
    # type of a fieldless enum -- the type of its discriminants and of
    # `E.from`'s parameter.  None when the enum declares none.
    repr: Optional['Type'] = None
    # The declaration's token-text hash (see StructDef.decl_key).
    decl_key: int = 0

    def is_generic(self) -> bool:
        return len(self.type_params) > 0

    def discriminants(self) -> List[int]:
        """Each variant's discriminant, in declaration order (§10.4).

        An explicit `= N` wins; any other variant takes the previous one + 1,
        the first 0.  Without explicit ones that is the declaration index,
        which is also the variant's tag.
        """
        out = []
        for v in self.variants:
            if v.discriminant is not None:
                out.append(v.discriminant)
            else:
                out.append(out[-1] + 1 if out else 0)
        return out

    def get_bounds(self, param: str) -> List[str]:
        """Get trait bounds for a type parameter."""
        return self.type_param_bounds.get(param, [])


@dataclass
class Variant(Node):
    """Enum variant.

    Covers all three declaration forms. `fields` is always the positional
    payload; the form only affects how it was written:

        Stop                    -> fields=[],            field_names=[]
        Reload(i32)             -> fields=[i32],         field_names=[]
        SetViewport             -> fields=[u32, u32],    field_names=['width',
            width: u32                                                'height']
            height: u32

    Field names are sugar: a struct-style variant has exactly the same tag and
    payload layout as the tuple variant with the same field types, so it can
    still be matched positionally. See docs/ENUM_VARIANTS.md.
    """
    name: str
    fields: List[Type]  # empty for unit variants
    # Parallel to `fields` for struct-style variants; empty for bare and
    # tuple variants. When non-empty, len(field_names) == len(fields).
    field_names: List[str] = field(default_factory=list)
    # Explicit `= N` (LANGUAGE_SPEC §10.4), else None.
    discriminant: Optional[int] = None

    def is_struct_variant(self) -> bool:
        """True if this variant was declared with named fields."""
        return bool(self.field_names)

    def field_index(self, name: str) -> int:
        """Index of a named field, or -1 if this variant has no such field."""
        if name in self.field_names:
            return self.field_names.index(name)
        return -1


@dataclass
class ConstDef(Item):
    """Constant definition: const STDIN: i32 = 0."""
    name: str
    type: Type
    value: Expr
    is_pub: bool = False  # pub const - exported from module
    attrs: list = None  # [[target_os = "linux"]], etc.

    def __post_init__(self):
        if self.attrs is None:
            self.attrs = []

    def has_attr(self, name: str) -> bool:
        """Check if this constant has a specific attribute."""
        return any(attr.name == name for attr in self.attrs)

    def get_attr_value(self, name: str):
        """Get the value of a key=value attribute, or None if not present."""
        for attr in self.attrs:
            if attr.name == name:
                return attr.value
        return None


@dataclass
class VarDef(Item):
    """Module-level mutable variable: var counter: i32 = 0."""
    name: str
    type: Optional[Type]
    value: Optional[Expr]
    is_pub: bool = False  # pub var - exported from module
    # `extern var NAME: T` (LANGUAGE_SPEC §5.3): a data symbol
    # defined in another object (a linker symbol, say); `value` is None and
    # the module emits only `@NAME = external global T`.
    is_extern: bool = False
    # Where the `=` is, for R38's "a global needs a type".
    eq_span: Optional[Span] = None
    # `let g = ...` at module level (LARB R60, §4.3): parsed so it can be
    # refused at the `let` with a located error, never a parse error.
    is_let: bool = False
    attrs: List[Attr] = field(default_factory=list)

    def has_attr(self, name: str) -> bool:
        return any(a.name == name for a in self.attrs)


@dataclass
class Import(Item):
    """Import statement with optional alias and selective imports.

    Variants:
        import ritzlib.sys           -> path=[ritzlib,sys], all pub items to namespace
        import ritzlib.sys as sys   -> path=[ritzlib,sys], alias='sys', qualified access
        import ritzlib.sys { a, b } -> path=[ritzlib,sys], items=['a','b'], selective
        import ritzlib.sys { a } as x -> path=[ritzlib,sys], items=['a'], alias='x'
        pub import ritzlib.sys      -> is_pub=True, re-exports imported items
    """
    path: List[str]
    alias: Optional[str] = None        # Namespace alias: import x as alias
    items: Optional[List[str]] = None  # Selective imports: { item1, item2 }
    is_pub: bool = False               # pub import re-exports items
    # Where each name in `items` is, for R54's "`x` is not defined in m".
    # None when the import isn't parsed (cached stubs).
    item_spans: Optional[List[Span]] = None


@dataclass
class TypeAlias(Item):
    """Type alias: type IntOrStr = i32 | *u8."""
    name: str
    target: Type
    is_pub: bool = False  # pub type - exported from module
    # The declaration's token-text hash (see StructDef.decl_key).
    decl_key: int = 0


@dataclass
class StaticAssert(Item):
    """Compile-time assertion: static_assert(SIZE == 16, "wrong size")."""
    condition: 'Expr'
    message: Optional[str] = None


class BoundName(str):
    """A trait named in a bound, `T: Area` (§11.5): the name, plus where it
    is written, since an unknown trait is an error at the bound (AGAST
    #3468).  A str, so every reader of `type_param_bounds` is unchanged."""

    def __new__(cls, name: str, span=None, args=None):
        self = super().__new__(cls, name)
        self.span = span
        self.args = args or []   # `T` of `A: Conv<T>`, a generic trait's (§12.3)
        return self


@dataclass
class TraitMethodSig(Node):
    """A method signature in a trait definition (no body)."""
    name: str
    params: List[Param]  # First param is self: *Self or self: Self
    ret_type: Optional[Type]
    is_async: bool = False  # `async fn`: every impl's method is async too (§16.4)


@dataclass
class TraitDef(Item):
    """Trait definition: trait Printable { fn print(self: *Self) -> i32 }."""
    name: str
    methods: List[TraitMethodSig]
    is_pub: bool = False  # pub trait - exported from module
    type_params: List[str] = field(default_factory=list)  # `T` of `trait Conv<T>` (§12.3)


@dataclass
class ImplBlock(Item):
    """Impl block: impl Trait for Type { fn method(...) { ... } }.

    When trait_name is None, this is an inherent impl (methods on the type itself).
    Example: impl Point { fn new(x: i32, y: i32) -> Point { ... } }

    For generic impls: impl<T> Drop for Box<T> { ... }
    - type_params contains ["T"]
    - type_name is "Box" with type_args ["T"] (stored in impl_type)

    For bounded generic impls: impl<T: Drop> Container<T> { ... }
    - type_param_bounds contains {"T": ["Drop"]}
    """
    trait_name: Optional[str]  # None for inherent impl
    type_name: str  # Base type name (e.g., "Box" for Box<T>)
    methods: List[FnDef]
    type_params: List[str] = field(default_factory=list)  # e.g., ["T"] for impl<T>
    impl_type: Optional[Type] = None  # Full type with args, e.g., Box<T>
    type_param_bounds: dict = field(default_factory=dict)  # Trait bounds
    # [[target_os]] / [[target_arch]]: the block exists only on that target.
    attrs: List[Attr] = field(default_factory=list)
    trait_args: List[Type] = field(default_factory=list)  # `i64` of `impl Conv<i64> for S`

    def get_bounds(self, param: str) -> List[str]:
        """Get trait bounds for a type parameter."""
        return self.type_param_bounds.get(param, [])

    def get_attr_value(self, name: str) -> Optional[str]:
        """The value of a key-value attribute like [[target_os = "linux"]]."""
        for a in self.attrs:
            if a.name == name and a.value is not None:
                return a.value
        return None


@dataclass
class Module(Node):
    """A complete source file."""
    items: List[Item]
