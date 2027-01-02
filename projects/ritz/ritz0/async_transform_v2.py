"""
True Async Function Transformation for ritz0 (v2)

An async fn becomes three items:

    struct fetch$Future             # the header (FUTURE_HEADER: the poll fn
        __poll: fn(*u8) -> bool     # first, then the state, -1 once finished),
        __state: i32                # __result (the fn's declared type; none
        __result: i32               # for a unit fn), the params, every local,
        ...                         # each await result, and `__awaited`
    fn fetch(x: i32) -> fetch$Future             # the future in state 0
    fn fetch$poll(self: *fetch$Future) -> bool   # true once Ready

(`$` is not an identifier character, so no source can spell these names:
AGAST #3606.  The doc's examples write them as the compiler does.)

A poll answers `bool` (LARB R78, AGAST #3728): false while Pending, true once
the body has finished, having stored its value in `__result`.  `await` polls
until true, then reads the field, so any result type comes back whole.

The futures a body awaits are never alive together: one is built, polled to its
end and read before the next is built.  They share one place, `__awaited`, of
the generated overlaid struct `fetch$Awaited { __future_0, __future_1, .. }`,
each of whose fields starts at its first byte.  Which of them it holds is told
by `__state`: the child of the await whose resume state that is, else none.

The header is the same in every future (LARB R79, AGAST #4006), so a
`@&Future` reaches any of them: `future_poll(f)` calls `f.__poll(f)`.  A
finished future's `__state` is -1, and its poll answers true at once, without
running the body again: `await p` of a held future an executor already drove
only reads its result.

With no await the poll runs the body once: Ready at once.  With one, the body
is lowered to a control-flow graph of states (AGAST #3727), and the poll is a
dispatch loop over them:

    async fn sum_to(n: i32) -> i32
        var s: i32 = 0
        var i: i32 = 0
        while i < n
            s += await dbl(i)
            i += 1
        s

    fn sum_to$poll(self: *sum_to$Future) -> bool
        while true
            if (*self).__state == 0           # entry
                (*self).s = 0
                (*self).i = 0
                (*self).__state = 1
                continue
            if (*self).__state == 1           # loop head
                if (*self).i < (*self).n  { state = 2 } else { state = 4 }
                continue
            if (*self).__state == 2           # build the awaited future
                (*self).__awaited.__future_0 = dbl((*self).i)
                (*self).__state = 3
                continue
            if (*self).__state == 3           # resume point: poll it
                if !dbl$poll(@(*self).__awaited.__future_0)
                    return false              # Pending: resume here next poll
                (*self).s = (*self).s + (*self).__awaited.__future_0.__result
                (*self).i = (*self).i + 1
                (*self).__state = 1
                continue
            if (*self).__state == 4
                (*self).__result = (*self).s  # Ready
                return true
        false

How a poll answers (Pending / Ready) is PollAbi's alone.
"""

import copy
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from typing import Iterator, List, Dict, NamedTuple, Set, Optional, Tuple, Union
import let_rules
import operator_rules
import ritz_ast as rast
from builtin_types import PRIMITIVES
from const_eval import fold_literal_i64
from match_place import Matched, place_of, write_reaches
from monomorph_core import mangle_generic_name
from tail_value import never_completes
from move_state import field_path
from name_resolver import BUILTIN_ENUM_VARIANTS


# The names of the items an async fn generates.  `$` is not an identifier
# character (lexer.py: DOLLAR_OUTSIDE_ASM), so no Ritz source can spell them:
# they are the compiler's alone and can't clash with a user's `fetch_poll` or
# `fetch_Future`.  The spelling lives here and nowhere else.
FUTURE_SUFFIX = '$Future'
POLL_SUFFIX = '$poll'
AWAITED_SUFFIX = '$Awaited'

# The future's field holding the child it is awaiting, of type `<fn>$Awaited`.
AWAITED_FIELD = '__awaited'


def future_type_name(fn_name: str) -> str:
    """`async fn fetch`'s generated future type: `fetch$Future`."""
    return fn_name + FUTURE_SUFFIX


def poll_fn_name(fn_name: str) -> str:
    """`async fn fetch`'s generated poll fn: `fetch$poll`."""
    return fn_name + POLL_SUFFIX


def awaited_type_name(fn_name: str) -> str:
    """The type of `async fn fetch`'s place for the futures it awaits."""
    return fn_name + AWAITED_SUFFIX


def async_fn_of_future_type(name: str) -> Optional[str]:
    """The async fn whose generated future `name` is, or None.

    Only this module's own inferences produce such a name; no source can."""
    if name.endswith(FUTURE_SUFFIX):
        return name[:-len(FUTURE_SUFFIX)]
    return None


@dataclass
class AwaitPoint:
    """Represents a single await expression in an async function."""
    index: int                    # 0-based index of this await
    expr: rast.Await             # The await expression
    span: Optional[rast.Span] = None


@dataclass
class AsyncFnAnalysis:
    """Analysis results for an async function."""
    fn_def: rast.FnDef
    await_points: List[AwaitPoint]
    all_locals: Dict[str, rast.Type]  # name -> type for all locals
    cross_await_locals: Set[str]      # locals that live across await points
    # The futures this fn's future holds: each awaited async fn or method,
    # and each future kept in a local, by symbol, with where it is asked for.
    contains: List[Tuple[str, Optional[rast.Span]]] = field(default_factory=list)
    # The locals each `if` or `match` emitted whole for its value declares, by
    # the node's id: the poll's own (AsyncAnalyzer._poll_locals).
    operand_locals: Dict[int, Set[str]] = field(default_factory=dict)


class UntypedAsyncLocal(Exception):
    """An untyped local in an async fn whose type the transform cannot infer
    (AGAST #3762).  Every local of an async fn that awaits lives in its future
    struct, which needs the local's type before emission works it out; the
    emitter reports this located, as an EmitError."""

    def __init__(self, fn_name: str, local: str, span: Optional[rast.Span]):
        self.span = span
        super().__init__(
            f"cannot infer the type of `{local}`, which `{fn_name}`'s future holds "
            f"across an `await`: give `{local}` a type (`let {local}: T = ...`)")


# Operators whose value is a bool, whatever their operands.
_BOOL_BINOPS = frozenset(('==', '!=', '<', '<=', '>', '>=', '&&', '||', 'and', 'or'))
_BOOL_UNOPS = frozenset(('!', 'not'))
_INT_ARITH_OPS = frozenset(('+', '-', '*', '/', '%', '&', '|', '^', '<<', '>>'))


def _untyped_int_literal(expr: rast.Expr) -> bool:
    """`5` or `-5`: a literal that takes the other operand's type (LARB R21)."""
    if isinstance(expr, rast.UnaryOp) and expr.op == '-':
        expr = expr.operand
    return isinstance(expr, rast.IntLit)


def _literal_operand(expr: rast.Expr) -> bool:
    """The emitter's `_literal_operand_value`: a literal, or an operator over
    literals that folds (AGAST #4082), so `(0 - 1) ^ w` is w's type."""
    return _untyped_int_literal(expr) or fold_literal_i64(expr) is not None


def _literal_only(expr: rast.Expr) -> bool:
    """Whether `expr` is built from literals alone: it has no effects, and
    beside each neighbour it takes that neighbour's type."""
    expr = _ungroup(expr)
    if isinstance(expr, rast.UnaryOp):
        return expr.op in ('-', '~') and _literal_only(expr.operand)
    if isinstance(expr, rast.BinOp):
        return expr.op not in _BOOL_BINOPS and _literal_only(expr.left) and _literal_only(expr.right)
    return isinstance(expr, (rast.IntLit, rast.CharLit, rast.FloatLit))


def poll_source_refusal(called: str, name: str) -> str:
    """The words for `await called(..)` of a sync fn or method `name` that is no
    poll source (AGAST #4558, #4604); ritz1's al_not_source says the same."""
    return (f"`await {called}(..)`: a poll source returns `Option<T>` (`None` while Pending, "
            f"`Some(v)` when Ready); `{name}` does not")


def poll_source_unknown() -> str:
    """The words for awaiting a poll source whose declared type the lowering
    can't find, a fn pointer's call say (AGAST #4604); ritz1's al_source_fn."""
    return ("`await`: the poll source's type is unknown; a poll source is a call of a fn "
            "or method declared to return `Option<T>`")


class DeclSigs(dict):
    """Declared fns by name, as a plain dict, plus what an awaited method call
    takes to read (AGAST #4604): inherent and trait methods by `(type, name)`,
    enums by name, for a monomorphised `Option$T`'s `Some` payload, and
    structs and aliases by name, for a receiver that is a field path.

    `async_methods` is each async method's flattened fn name, the symbol its
    future and poll are named after, by `(type, name)`; `by_symbol` is the
    method of each.  Whoever names symbols fills them (the emitter)."""

    def __init__(self, fns=None, methods=None, enums=None, structs=None, aliases=None):
        super().__init__(fns or {})
        self.methods: Dict[Tuple[str, str], rast.FnDef] = methods or {}
        self.enums: Dict[str, rast.EnumDef] = enums or {}
        self.structs: Dict[str, rast.StructDef] = structs or {}
        self.aliases: Dict[str, rast.Type] = aliases or {}
        self.async_methods: Dict[Tuple[str, str], str] = {}
        self.by_symbol: Dict[str, rast.FnDef] = {}
        # Is a type move-only (§13.1)?  The emitter's MoveTypes answers; with
        # none, no local is owned and nothing is dropped.
        self.move_only = None
        # `retype(fn, old, new)`: in async fn `fn`, the expression `new` is
        # `old` rewritten, and has its type.  The emitter's typing table
        # takes it; with none, a rewritten expression is untyped.
        self.retype = None

    @classmethod
    def of_module(cls, module: rast.Module) -> 'DeclSigs':
        items = module.items
        methods = {}
        for impl in items:
            if isinstance(impl, rast.ImplBlock):
                for owner in impl_owners(impl):
                    for m in impl.methods:
                        methods[(owner, m.name)] = m
        return cls({i.name: i for i in items if isinstance(i, rast.FnDef)},
                   methods,
                   {i.name: i for i in items if isinstance(i, rast.EnumDef)},
                   {i.name: i for i in items if isinstance(i, rast.StructDef)},
                   {i.name: i.target for i in items if isinstance(i, rast.TypeAlias)})



def impl_owners(impl: rast.ImplBlock) -> List[str]:
    """The type names a receiver of `impl`'s methods may carry: the impl's
    own, and for an impl on one instantiation (`impl Size for Span<u8>`) the
    instance's (`Span$u8`), which is how a receiver's type spells it."""
    owners = [impl.type_name]
    ty = impl.impl_type
    if not impl.type_params and isinstance(ty, rast.NamedType) and ty.args:
        owners.append(mangle_generic_name(ty.name, ty.args))
    return owners


def _receiver_type_name(ty: Optional[rast.Type],
                        aliases: Optional[Dict[str, rast.Type]] = None) -> Optional[str]:
    """The type a method receiver of type `ty` (`S`, `*S`, `@S`, an alias of
    one) names; an instance by its mangled name (`Wrap$Canned`)."""
    aliases = aliases or {}
    hops = 0
    while True:
        if isinstance(ty, (rast.PtrType, rast.RefType)):
            ty = ty.inner
        elif (isinstance(ty, rast.NamedType) and not ty.args and ty.name in aliases
              and hops < len(aliases)):
            ty = aliases[ty.name]
            hops += 1
        else:
            break
    if not isinstance(ty, rast.NamedType):
        return None
    return mangle_generic_name(ty.name, ty.args) if ty.args else ty.name


def receiver_type(recv: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                  fn_sigs: Dict[str, rast.FnDef]) -> Optional[rast.Type]:
    """The type of a method receiver whose type the declarations alone tell:
    a local or parameter, a dereference of one, or a field path from one
    (`self.inner`, `a.b.c`).  None for anything else.

    Read from declarations, not from the typing pass: a future's layout must
    be the same in the module that defines the async fn and in each that
    imports it, and an importer does not type the bodies it imports."""
    recv = _ungroup(recv)
    if isinstance(recv, rast.Ident):
        return local_types.get(recv.name)
    if isinstance(recv, rast.UnaryOp) and recv.op == '*':
        inner = receiver_type(recv.operand, local_types, fn_sigs)
        return inner.inner if isinstance(inner, (rast.PtrType, rast.RefType)) else None
    if isinstance(recv, rast.Field):
        aliases = getattr(fn_sigs, 'aliases', {})
        owner = _receiver_type_name(receiver_type(recv.expr, local_types, fn_sigs), aliases)
        struct = getattr(fn_sigs, 'structs', {}).get(owner)
        if struct is None:
            return None
        for name, ty in struct.fields:
            if name == recv.field:
                return ty
    return None


def _substituted(ty: rast.Type, args: Dict[str, rast.Type]) -> rast.Type:
    """`ty` with each type parameter in `args` replaced by its argument."""
    if isinstance(ty, rast.NamedType):
        if ty.name in args and not ty.args:
            return args[ty.name]
        return rast.NamedType(ty.span, ty.name, [_substituted(a, args) for a in ty.args])
    if isinstance(ty, (rast.PtrType, rast.RefType)):
        return type(ty)(ty.span, _substituted(ty.inner, args), ty.mutable)
    if isinstance(ty, rast.ArrayType):
        return rast.ArrayType(ty.span, ty.size, _substituted(ty.inner, args))
    return ty


def _variant_fields(ty: Optional[rast.Type], variant: str,
                    fn_sigs: Dict[str, rast.FnDef]) -> Optional[List[rast.Type]]:
    """The payload types of `variant` in the enum `ty` names, under any
    reference or alias: an instance's as it declares them, a generic enum's
    with `ty`'s arguments for its parameters.  None when `ty` is no enum the
    declarations hold, or has no such variant."""
    aliases = getattr(fn_sigs, 'aliases', {})
    hops = 0
    while True:
        if isinstance(ty, (rast.PtrType, rast.RefType)):
            ty = ty.inner
        elif (isinstance(ty, rast.NamedType) and not ty.args and ty.name in aliases
              and hops < len(aliases)):
            ty = aliases[ty.name]
            hops += 1
        else:
            break
    if not isinstance(ty, rast.NamedType):
        return None
    # The built-in carriers, written generic: declared by no module's text.
    builtin = {('Option', 1): {'Some': [0], 'None': []},
               ('Result', 2): {'Ok': [0], 'Err': [1]}}.get((ty.name, len(ty.args)))
    if builtin is not None:
        return [ty.args[i] for i in builtin[variant]] if variant in builtin else None
    enums = getattr(fn_sigs, 'enums', {})
    enum = enums.get(mangle_generic_name(ty.name, ty.args)) if ty.args else None
    args: Dict[str, rast.Type] = {}
    if enum is None:
        enum = enums.get(ty.name)
        if enum is None or len(enum.type_params) != len(ty.args):
            return None
        args = dict(zip(enum.type_params, ty.args))
    found = [v for v in enum.variants if v.name == variant]
    if len(found) != 1:
        return None
    return [_substituted(f, args) for f in found[0].fields]


def arm_binding_types(m: rast.Match, local_types: Dict[str, Optional[rast.Type]],
                      fn_sigs: Dict[str, rast.FnDef], infer) -> List[Dict[str, rast.Type]]:
    """For each arm of `m`, the types of the names its pattern binds to a
    variant's payload, where the declarations tell them: the scrutinee's type
    is a place's (receiver_type) or what `infer` gives, and a payload's is
    its variant's field's.  A lending match (`match @&place`) binds each as an
    `@&T` into the place.  A name whose type is not told is left out."""
    scrut = _ungroup(m.expr)
    if isinstance(scrut, rast.UnaryOp) and scrut.op in ('@', '&', '@&', '&mut'):
        scrut = _ungroup(scrut.operand)
    ty = receiver_type(scrut, local_types, fn_sigs) or infer(scrut)
    out: List[Dict[str, rast.Type]] = []
    for arm in m.arms:
        bound: Dict[str, rast.Type] = {}
        pat = arm.pattern
        fields = (_variant_fields(ty, pat.name, fn_sigs)
                  if isinstance(pat, rast.VariantPattern) and not pat.field_names else None)
        if fields is not None and len(fields) == len(pat.fields):
            for sub, field_ty in zip(pat.fields, fields):
                if isinstance(sub, rast.IdentPattern):
                    lent = rast.RefType(span=sub.span, inner=field_ty, mutable=True)
                    bound[sub.name] = lent if m.lends_payload else field_ty
        out.append(bound)
    return out


def _building(store: rast.AssignStmt) -> rast.AssignStmt:
    """`store`, of a child future into its field, marked `builds_in_place`:
    the child's constructor writes the field itself.  Its arguments are
    evaluated before it runs and none can name the field or reach another child in the same place, so
    nothing reads the field while it is written."""
    store.builds_in_place = True
    return store


@contextmanager
def _bound(types: Dict[str, Optional[rast.Type]], names: Dict[str, rast.Type]):
    """`types` with an arm's `names` in scope, then as it was."""
    missing = object()
    before = {n: types.get(n, missing) for n in names}
    types.update(names)
    try:
        yield
    finally:
        for n, ty in before.items():
            if ty is missing:
                types.pop(n, None)
            else:
                types[n] = ty


def method_owner(call: rast.MethodCall, local_types: Dict[str, Optional[rast.Type]],
                 fn_sigs: Dict[str, rast.FnDef]) -> Optional[str]:
    """The type whose method `call` names: its receiver's (receiver_type),
    or for `Type.f(..)` the type itself.  None when the receiver's type is
    not told."""
    recv = _ungroup(call.expr)
    methods = getattr(fn_sigs, 'methods', {})
    if (isinstance(recv, rast.Ident) and recv.name not in local_types
            and (recv.name, call.method) in methods):
        return recv.name
    return _receiver_type_name(receiver_type(recv, local_types, fn_sigs),
                               getattr(fn_sigs, 'aliases', {}))


def async_method_of(inner: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                    fn_sigs: Dict[str, rast.FnDef]) -> Optional[Tuple[str, rast.FnDef]]:
    """The async method a call `recv.m(..)` builds the future of: its
    flattened fn name and its declaration.  None for any other expression."""
    if not isinstance(inner, rast.MethodCall):
        return None
    owner = method_owner(inner, local_types, fn_sigs)
    symbol = getattr(fn_sigs, 'async_methods', {}).get((owner, inner.method))
    if symbol is None:
        return None
    return symbol, fn_sigs.by_symbol[symbol]


def awaited_async(inner: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                  fn_sigs: Dict[str, rast.FnDef],
                  async_functions: Set[str]) -> Optional[Tuple[str, Optional[rast.FnDef], str]]:
    """The async fn or async method whose call `inner` is: its symbol (what
    its future and poll are named after), its declaration when one is known,
    and the name a diagnostic shows.  None when `inner` is anything else."""
    if isinstance(inner, rast.Call) and isinstance(inner.func, rast.Ident):
        name = inner.func.name
        if name in async_functions:
            return name, fn_sigs.get(name), name
        return None
    found = async_method_of(inner, local_types, fn_sigs)
    if found is None:
        return None
    return found[0], found[1], found[1].name


def scrutinee_untyped(fn_name: str) -> str:
    """The words for a `match` whose arms bind a name and await, over a
    scrutinee the lowering cannot type: the future has no field to keep it."""
    return (f"cannot infer the type of the `match`'s scrutinee, which `{fn_name}`'s future "
            f"holds across an `await`: match a typed local (`let v: T = ...`)")


def lent_place_untyped(fn_name: str) -> str:
    """The same for a lending match: the future keeps a reference to the
    place, so it is the place whose type must be told."""
    return (f"cannot infer the type of the place this `match` lends, which `{fn_name}`'s future "
            f"keeps a reference to across an `await`: bind the reference to a typed local "
            f"(`let p: @&T = ..`) and write `match @&*p`")


def receiver_untyped(method: str) -> str:
    """The words for `await recv.method(..)` whose receiver the lowering
    cannot type, so cannot tell an async method from a poll source."""
    return (f"`await` of `.{method}(..)`: the receiver's type is not known here; bind the "
            f"receiver to a typed local (`let r: T = ..`) and write `await r.{method}(..)`")


def _path(expr: rast.Expr) -> Optional[str]:
    """`a.b.c` as written, for a receiver that is a name or a field path."""
    expr = _ungroup(expr)
    if isinstance(expr, rast.Ident):
        return expr.name
    if isinstance(expr, rast.Field):
        base = _path(expr.expr)
        return f"{base}.{expr.field}" if base is not None else None
    return None


def poll_source_fn(inner: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                   fn_sigs: Dict[str, rast.FnDef]) -> Optional[Tuple[rast.FnDef, str, str]]:
    """The sync fn or method a poll source `inner` calls, with the call as an
    `await` names it (`src`, `s.poll`) and the callee's own name; None when no
    declaration says (a fn pointer's call, a receiver of untold type)."""
    if isinstance(inner, rast.Call) and isinstance(inner.func, rast.Ident):
        name = inner.func.name
        fn = fn_sigs.get(name)
        if name in local_types or fn is None or fn.type_params or inner.type_args:
            return None
        return fn, name, name
    if isinstance(inner, rast.MethodCall):
        owner = method_owner(inner, local_types, fn_sigs)
        methods = getattr(fn_sigs, 'methods', {})
        fn = methods.get((owner, inner.method)) if owner is not None else None
        if fn is None or fn.type_params:
            return None
        shown = _path(inner.expr)
        called = f"{shown}.{inner.method}" if shown is not None else inner.method
        return fn, called, inner.method
    return None


def poll_source_type(inner: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                     fn_sigs: Dict[str, rast.FnDef]) -> Optional[Tuple[rast.Type, rast.Type]]:
    """A poll source's `(Option<T>, T)`, from its callee's declared return
    type (AGAST #4604); None when it has none or it is no `Option`."""
    found = poll_source_fn(inner, local_types, fn_sigs)
    if found is None:
        return None
    ret = found[0].ret_type
    value = PollAbi.source_value_type(ret, getattr(fn_sigs, 'enums', {}))
    return (ret, value) if value is not None else None


def check_poll_source(inner: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                      fn_sigs: Dict[str, rast.FnDef], span) -> Tuple[rast.Type, rast.Type]:
    """A poll source's `(Option<T>, T)`, or refused at the await `span`: its
    callee isn't declared here, or doesn't return an `Option` (#4558, #4604)."""
    found = poll_source_fn(inner, local_types, fn_sigs)
    if found is None:
        if (isinstance(inner, rast.MethodCall)
                and method_owner(inner, local_types, fn_sigs) is None):
            raise AsyncLoweringError(receiver_untyped(inner.method), span)
        raise AsyncLoweringError(poll_source_unknown(), span)
    typed = poll_source_type(inner, local_types, fn_sigs)
    if typed is None:
        raise AsyncLoweringError(poll_source_refusal(found[1], found[2]), span)
    return typed


def poll_source_outside_async() -> str:
    """The words for awaiting a poll source outside an async fn (AGAST #4558)."""
    return ("`await` of a poll source outside an async fn: a poll source can only be awaited "
            "in an async fn, which can suspend while it is Pending")


def _async_decl(fn_sigs: Dict[str, rast.FnDef], symbol: str) -> Optional[rast.FnDef]:
    """The async fn, or async method, of the symbol `symbol`."""
    by_symbol = getattr(fn_sigs, 'by_symbol', {})
    fn = by_symbol.get(symbol) or fn_sigs.get(symbol)
    return fn if fn is not None and fn.is_async else None


def held_future_fn(expr: rast.Expr, local_types: Dict[str, Optional[rast.Type]],
                   fn_sigs: Dict[str, rast.FnDef]) -> Optional[Tuple[str, rast.FnDef]]:
    """The async fn or async method whose future the local `expr` holds
    (`var p = f(args)`, `var p = c.m(args)`, LARB R79): its symbol and its
    declaration, or None."""
    if not isinstance(expr, rast.Ident):
        return None
    symbol = future_symbol(local_types.get(expr.name))
    fn = _async_decl(fn_sigs, symbol) if symbol is not None else None
    return (symbol, fn) if fn is not None else None


def future_symbol(ty: Optional[rast.Type]) -> Optional[str]:
    """The symbol of the async fn whose future the type `ty` is, or None."""
    if not isinstance(ty, rast.NamedType) or ty.args:
        return None
    return async_fn_of_future_type(ty.name)


class AsyncAnalyzer:
    """Analyzes an async function to find await points."""

    def __init__(self, fn_sigs: Optional[Dict[str, rast.FnDef]] = None,
                 async_functions: Optional[Set[str]] = None):
        self.await_points: List[AwaitPoint] = []
        self.current_locals: Dict[str, rast.Type] = {}
        self.await_index = 0
        # Declared fns by name, for an untyped `let y = f(x)`.
        self.fn_sigs: Dict[str, rast.FnDef] = fn_sigs if fn_sigs is not None else {}
        # The async fns an `await f(..)` polls as futures, as the generator
        # tells them (its _is_async_call); any other call is a poll source.
        self.async_functions: Set[str] = (async_functions if async_functions is not None else
                                          {n for n, f in self.fn_sigs.items() if f.is_async})

    def _infer_type(self, expr: rast.Expr) -> Optional[rast.Type]:
        """The type of an untyped local's value, or None when it takes more
        than the async fn's own signature, its locals and declared fns' return
        types to tell (AGAST #3762).  Mirrors the emitter's inference for an
        untyped `let` (`_infer_ritz_type`) on the forms it covers."""
        span = getattr(expr, 'span', None)
        if isinstance(expr, rast.IntLit):
            return rast.NamedType(span, 'i64')
        if isinstance(expr, rast.BoolLit):
            return rast.NamedType(span, 'bool')
        if isinstance(expr, rast.FloatLit):
            return rast.NamedType(span, 'f64')
        if isinstance(expr, rast.CharLit):
            return rast.NamedType(span, 'u8')
        if isinstance(expr, rast.Ident):
            return self.current_locals.get(expr.name)
        if isinstance(expr, rast.Await):
            # An async fn's declared result (LARB R78); a
            # hand-written poll source's T, from its `-> Option<T>`.
            inner = expr.expr
            while isinstance(inner, rast.Grouped):
                inner = inner.expr
            if isinstance(inner, rast.Call) and isinstance(inner.func, rast.Ident):
                fn = self.fn_sigs.get(inner.func.name)
                if fn is not None and fn.is_async:
                    return fn.ret_type
            method = async_method_of(inner, self.current_locals, self.fn_sigs)
            if method is not None:
                return method[1].ret_type
            held = held_future_fn(inner, self.current_locals, self.fn_sigs)
            if held is not None:
                return held[1].ret_type
            typed = poll_source_type(inner, self.current_locals, self.fn_sigs)
            return typed[1] if typed is not None else None
        operator = self._operator_result(expr)
        if operator is not None:
            return operator
        if isinstance(expr, rast.MethodCall):
            # A bare call of an async method is the method's future.
            method = async_method_of(expr, self.current_locals, self.fn_sigs)
            if method is not None:
                return rast.NamedType(span, future_type_name(method[0]))
            return None
        if isinstance(expr, rast.Cast):
            return expr.target
        if isinstance(expr, rast.Field) and expr.field.isdigit():
            held = self._unaliased(self._infer_type(_ungroup(expr.expr)))
            index = int(expr.field)
            known = isinstance(held, rast.TupleType) and index < len(held.elements)
            return held.elements[index] if known else None
        if isinstance(expr, rast.Match) and expr.try_of is not None:
            # A lowered `e?`: e's Ok / Some payload, as the
            # type checker gives `?` (_check_try_op).
            return carrier_payload(self._infer_type(_ungroup(expr.expr)),
                                   getattr(self.fn_sigs, 'enums', {}))
        if isinstance(expr, rast.BinOp):
            if expr.op in _BOOL_BINOPS:
                return rast.NamedType(span, 'bool')
            if expr.op not in _INT_ARITH_OPS:
                return None
            # An all-literal operand (`0 - 1`) is one literal too.
            if (expr.op not in ('<<', '>>') and _literal_operand(expr.left)
                    and not _literal_operand(expr.right)):
                return self._infer_type(expr.right)
            return self._infer_type(expr.left)
        if isinstance(expr, rast.UnaryOp):
            if expr.op in _BOOL_UNOPS:
                return rast.NamedType(span, 'bool')
            if expr.op in ('-', '~'):
                return self._infer_type(expr.operand)
            return None
        if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident) and not expr.type_args:
            fn = self.fn_sigs.get(expr.func.name)
            if fn is None or fn.type_params or expr.func.name in self.current_locals:
                return None
            if fn.is_async:
                # A bare call is the fn's future.
                return rast.NamedType(span, future_type_name(fn.name))
            return fn.ret_type
        return None

    def _unaliased(self, ty: Optional[rast.Type]) -> Optional[rast.Type]:
        """`ty`, or what the type alias it names stands for."""
        aliases = getattr(self.fn_sigs, 'aliases', {})
        for _ in aliases:
            if not (isinstance(ty, rast.NamedType) and not ty.args and ty.name in aliases):
                break
            ty = aliases[ty.name]
        return ty

    def _check_destructured(self, let: rast.LetTupleStmt, ty: Optional[rast.Type]) -> None:
        """Refuse a `let (a, b) = v` whose value, of type `ty`, is no tuple
        of as many elements as it has names (None: not known here)."""
        ty = self._unaliased(ty)
        if ty is None:
            raise AsyncLoweringError(let_rules.tuple_untyped(self.fn_def.name), let.span)
        if isinstance(ty, rast.TupleType):
            if len(ty.elements) != len(let.names):
                raise AsyncLoweringError(let_rules.tuple_arity(len(ty.elements), len(let.names)), let.span)
            return
        named = isinstance(ty, rast.NamedType) and ty.name not in PRIMITIVES
        raise AsyncLoweringError(
            let_rules.tuple_pattern_on_struct(ty.name.split('$', 1)[0]) if named else let_rules.NOT_A_TUPLE,
            let.paren_span or let.span)

    def _move_part(self, let: rast.LetStmt, ty: Optional[rast.Type]) -> None:
        """A destructured tuple's element moves into its name, as the move
        checker marks a field that does."""
        move_only = getattr(self.fn_sigs, 'move_only', None)
        if ty is not None and move_only is not None and move_only(ty):
            let.value.moves_field = True
            self.fn_def.field_moves = (getattr(self.fn_def, 'field_moves', None) or set()) | {
                field_path(let.value)}

    def _operator_result(self, expr: rast.Expr) -> Optional[rast.Type]:
        """`a * b`'s type when `a` is a struct (§7.13): what its `mul` returns. An
        imported body keeps the operator, this module's own has the call it means."""
        if isinstance(expr, rast.BinOp) and expr.op in operator_rules.BINARY and not expr.wrapping:
            operand, method = expr.left, operator_rules.BINARY[expr.op][1]
        elif isinstance(expr, rast.UnaryOp) and expr.op == '-':
            operand, method = expr.operand, operator_rules.NEG[1]
        elif isinstance(expr, rast.MethodCall) and expr.operator is not None:
            operand, method = expr.expr, expr.method
        else:
            return None
        ty = self._infer_type(operand) or receiver_type(operand, self.current_locals, self.fn_sigs)
        if not isinstance(ty, rast.NamedType):
            return None
        owner = _receiver_type_name(ty, getattr(self.fn_sigs, 'aliases', {}))
        found = getattr(self.fn_sigs, 'methods', {}).get((owner, method))
        return found.ret_type if found is not None else None

    def analyze(self, fn_def: rast.FnDef) -> AsyncFnAnalysis:
        """Analyze an async function."""
        if not fn_def.is_async:
            raise ValueError(f"Function {fn_def.name} is not async")

        self.fn_def = fn_def
        self.await_points = []
        self.current_locals = {}
        self.await_index = 0
        self.untyped: List[Tuple[str, Optional[rast.Span]]] = []
        self.operand_locals: Dict[int, Set[str]] = {}
        self.contains: List[Tuple[str, Optional[rast.Span]]] = []

        # Add parameters as locals
        for param in fn_def.params:
            self.current_locals[param.name] = param.type

        # Walk the function body
        if fn_def.body:
            self._analyze_block(fn_def.body)

        # A local in a re-entered block that dies before it crosses a state
        # boundary stays a poll local: the emitter's own block-end drop then
        # frees it once per run.
        poll_locals = self._poll_locals(fn_def.body) if self.await_points else set()
        if self.await_points:
            for name, span in self.untyped:
                if name.startswith(TUPLE_LOCAL):
                    raise AsyncLoweringError(let_rules.tuple_untyped(fn_def.name), span)
                if name not in poll_locals:
                    raise UntypedAsyncLocal(fn_def.name, name, span)

        # Otherwise a local lives in the future: a state ends at each await,
        # and a loop or branch may reach any local from another.
        cross_await = (set(self.current_locals) - poll_locals
                       if self.await_points else set())

        return AsyncFnAnalysis(
            fn_def=fn_def,
            await_points=self.await_points,
            all_locals=dict(self.current_locals),
            cross_await_locals=cross_await,
            contains=self.contains,
            operand_locals=self.operand_locals,
        )

    def _poll_locals(self, body: rast.Block) -> Set[str]:
        """The locals that may stay locals of the poll rather than fields of
        the future (AGAST #4527).

        A local declared in a block the machine re-enters (a loop body, or a
        `defer` body, which runs at every exit edge) becomes one field, so
        each run overwrites the last value and nothing drops it.  One that
        is dead before any state boundary in the same activation crosses no
        `await` and can stay a poll local: the emitter's normal block-end
        drop then frees it once per run.

        So does a local of an `if` or a `match` that is an operand and awaits
        nothing: the operand is emitted whole, in one state, and no block of
        the lowering would drop a field for it.  A local anywhere else, or
        one live across a boundary, stays a field."""
        ok: Dict[str, bool] = {}
        self.operand_locals = {}

        def record(name: str, reentered: bool, crosses: bool):
            ok[name] = ok.get(name, True) and reentered and not crosses

        def walk_block(block: rast.Block, reentered: bool, deferred: Optional[bool]):
            """`deferred`: whether a `defer` of this block or one around it
            is active; None in a statement that stays whole, where nothing
            is a state edge and a `defer` is the emitter's to run."""
            for i, stmt in enumerate(block.stmts):
                if isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.name != DISCARD:
                    # A value that is lowered is stored from a state of its
                    # own, which only a field outlives.
                    crosses = stmt.value is not None and _lowered(stmt.value, deferred)
                    if not crosses:
                        # A tuple's `_` element is read nowhere, and drops
                        # where the named ones do.
                        crosses = (getattr(stmt, 'unnamed_part', False)
                                   or _crosses_after(stmt.name, block.stmts[i + 1:], block.expr, deferred))
                    record(stmt.name, reentered, crosses)
                walk_node(stmt, reentered, deferred if _lowered(stmt, deferred) else None)
                if isinstance(stmt, rast.DeferStmt) and deferred is not None:
                    deferred = True

        def walk_node(node, reentered: bool, deferred: Optional[bool]):
            if isinstance(node, rast.Block):
                walk_block(node, reentered, deferred)
            elif isinstance(node, rast.WhileStmt):
                walk_node(node.cond, reentered, deferred)
                walk_block(node.body, True, deferred)
            elif isinstance(node, rast.ForStmt):
                walk_node(node.iter, reentered, deferred)
                walk_block(node.body, True, deferred)
            elif isinstance(node, rast.DeferStmt):
                # A `defer` body is one synchronous region: it runs whole at
                # each exit edge, so its own locals never cross a state.
                walk_block(node.body, True, None)
            else:
                for child in _child_nodes(node):
                    if _is_whole_operand(node, child):
                        own = set(_declared_names(child))
                        if own:
                            self.operand_locals[id(child)] = own
                        for name in own:
                            ok.setdefault(name, True)
                    else:
                        walk_node(child, reentered, deferred)

        if body is not None:
            walk_block(body, False, False)
        return {name for name, is_poll in ok.items() if is_poll}

    def _check_source(self, aw: rast.Await):
        """Refuse, at the await, a poll source with no declared `Option<T>`
        (AGAST #4558, #4604), here in source order and before an untyped
        local it would have typed is reported."""
        inner = _ungroup(aw.expr)
        called = awaited_async(inner, self.current_locals, self.fn_sigs, self.async_functions)
        if called is not None:
            self.contains.append((called[0], aw.span))
            return
        if held_future_fn(inner, self.current_locals, self.fn_sigs) is not None:
            return
        check_poll_source(inner, self.current_locals, self.fn_sigs, aw.span)

    def _analyze_block(self, block: rast.Block):
        """Analyze a block for await points."""
        for stmt in block.stmts:
            self._analyze_stmt(stmt)
        if block.expr:
            self._analyze_expr(block.expr)

    def _analyze_stmt(self, stmt: rast.Stmt):
        """Analyze a statement."""
        if isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.name == DISCARD:
            # `_` binds nothing: the future holds no field for it, so it
            # needs no type.
            if stmt.value:
                self._analyze_expr(stmt.value)
        elif isinstance(stmt, (rast.LetStmt, rast.VarStmt)):
            # An untyped binding takes its value's type: an await's is the
            # awaited fn's result (R78), anything else's is
            # inferred.
            # Left as None, the local got no field in the future struct while
            # the constructor still set it.  Inferred before the value is
            # walked, so an await in it is not yet a local.
            local_type = stmt.type
            if local_type is None and stmt.value is not None:
                local_type = self._infer_type(stmt.value)
            destructures = getattr(stmt, 'destructures', None)
            if destructures is not None:
                self._check_destructured(destructures, local_type)
            if getattr(stmt, 'tuple_part', False):
                self._move_part(stmt, local_type)
            if local_type is None:
                self.untyped.append((stmt.name, stmt.span))
            if stmt.value:
                self._analyze_expr(stmt.value)
            self.current_locals[stmt.name] = local_type
            kept = future_symbol(local_type)
            if kept is not None:
                self.contains.append((kept, stmt.span))
        elif isinstance(stmt, rast.ExprStmt):
            self._analyze_expr(stmt.expr)
        elif isinstance(stmt, rast.AssignStmt):
            self._analyze_expr(stmt.value)
        elif isinstance(stmt, rast.ReturnStmt):
            if stmt.value:
                self._analyze_expr(stmt.value)
        # Note: Ritz uses If as expression, not IfStmt
        # If statements come as ExprStmt containing If expression
        elif isinstance(stmt, rast.WhileStmt):
            self._analyze_expr(stmt.cond)
            self._analyze_block(stmt.body)
        elif isinstance(stmt, rast.DeferStmt):
            self._analyze_block(stmt.body)
        elif isinstance(stmt, rast.ForStmt):
            self._analyze_expr(stmt.iter)
            self._analyze_block(stmt.body)
        elif isinstance(stmt, rast.UnsafeBlock):
            self._analyze_block(stmt.body)
        elif isinstance(stmt, rast.AssertStmt):
            self._analyze_expr(stmt.condition)

    def _analyze_expr(self, expr: rast.Expr):
        """Analyze an expression, recording await points."""
        if isinstance(expr, rast.Await):
            # An await nested in the awaited expression runs first.
            self._analyze_expr(expr.expr)
            self._check_source(expr)
            self.await_points.append(AwaitPoint(index=self.await_index, expr=expr,
                                                span=getattr(expr, 'span', None)))
            self.await_index += 1

        elif isinstance(expr, rast.BinOp):
            if not expr.shares_left:
                self._analyze_expr(expr.left)
            self._analyze_expr(expr.right)
        elif isinstance(expr, rast.UnaryOp):
            self._analyze_expr(expr.operand)
        elif isinstance(expr, rast.Call):
            if not isinstance(expr.func, rast.Ident):
                self._analyze_expr(expr.func)
            for arg in expr.args:
                self._analyze_expr(arg)
        elif isinstance(expr, rast.MethodCall):
            self._analyze_expr(expr.expr)
            for arg in expr.args:
                self._analyze_expr(arg)
        elif isinstance(expr, rast.Field):
            self._analyze_expr(expr.expr)
        elif isinstance(expr, rast.Index):
            self._analyze_expr(expr.expr)
            self._analyze_expr(expr.index)
        elif isinstance(expr, rast.If):
            self._analyze_expr(expr.cond)
            self._analyze_block(expr.then_block)
            if expr.else_block:
                self._analyze_block(expr.else_block)
        elif isinstance(expr, rast.Block):
            self._analyze_block(expr)
        elif isinstance(expr, rast.Cast):
            self._analyze_expr(expr.expr)
        elif isinstance(expr, rast.Match):
            self._analyze_expr(expr.expr)
            bound = arm_binding_types(expr, self.current_locals, self.fn_sigs, self._infer_type)
            for arm, names in zip(expr.arms, bound):
                # An arm's names are typed while it is walked, and are no
                # locals of the fn.
                with _bound(self.current_locals, names):
                    if arm.guard:
                        self._analyze_expr(arm.guard)
                    if arm.body:
                        self._analyze_expr(arm.body)
        elif isinstance(expr, rast.StructLit):
            for f in expr.fields:
                if isinstance(f, tuple):
                    self._analyze_expr(f[1])
                else:
                    self._analyze_expr(f.value)
        else:
            # A literal's elements, a string's placeholders: each in order.
            for child in _child_nodes(expr):
                self._analyze_expr(child)


@dataclass
class AsyncStateMachine:
    """Generated state machine for an async function."""
    original_fn: rast.FnDef
    future_struct: rast.StructDef
    constructor_fn: rast.FnDef
    poll_fn: rast.FnDef
    num_states: int
    # `NAME$Awaited`, the overlaid struct of the futures the body awaits; None
    # when it awaits none.
    awaited_struct: Optional[rast.StructDef] = None
    # `impl Drop for NAME$Future`: what a future dropped unfinished holds.
    drop_impl: Optional[rast.ImplBlock] = None

    def structs(self) -> List[rast.StructDef]:
        """The types it declares."""
        return [s for s in (self.awaited_struct, self.future_struct) if s is not None]


class AsyncLoweringError(Exception):
    """An async fn body the state machine can't lower (AGAST #3727): an await
    in a place it has no resume point for yet (#4013).  Located; the emitter
    reports it as an EmitError."""

    def __init__(self, message: str, span: Optional[rast.Span]):
        self.span = span
        super().__init__(message)


def _unplaced(what: str, span: Optional[rast.Span]) -> AsyncLoweringError:
    return AsyncLoweringError(
        f"`await` inside {what} in an async fn is not supported yet (AGAST #4013)", span)


class PollAbi:
    """How a poll fn answers: Pending, or Ready with its result stored.

    LARB R78 (AGAST #3728): every poll returns `bool`, true once the body has
    finished, having written the result into the future's `__result` field,
    of the fn's declared type (a unit fn's future has none).  `await` polls
    until true, then reads the field.  The old i32 answer, -1 for Pending,
    narrowed an i64 / pointer / struct result and could not tell a genuine -1
    from Pending.  The state machine asks only this class."""

    RET_TYPE = 'bool'
    RESULT = '__result'
    STATE = '__state'
    # The header's first field: the future's own poll, `fn(*u8) -> bool`.
    POLL = '__poll'
    # `__state` once the body has finished.
    DONE = -1

    # An awaited expression that is not an async fn's call is a hand-written
    # poll source, evaluated again at each poll: an `Option<i32>`, `None`
    # while Pending and `Some(v)` once Ready.  The status is the Option's, so
    # every i32 is a genuine result, -1 and -4096 among them.
    # The source may be any `Option<T>`, and
    # the await's value is its T, read from the callee's declared return type.
    # ritz1 lowers it alike (async_lower.ritz's al_lower_await).
    SOURCE_TYPE = 'Option'

    def __init__(self, span: rast.Span, fn_name: Optional[str] = None):
        self.span = span
        # The async fn whose poll this is: a narrowing in the store of its
        # result names `fn_name`, not `*self.__result`.
        self.fn_name = fn_name

    def _bool(self, value: bool) -> rast.Expr:
        return rast.BoolLit(span=self.span, value=value)

    def _state(self, span) -> rast.Field:
        """`(*self).__state`."""
        return rast.Field(span=span, field=self.STATE,
                          expr=rast.UnaryOp(span=span, op='*', operand=rast.Ident(span=span, name='self')))

    def _done(self, span) -> rast.Expr:
        return rast.BinOp(span=span, op='-', left=rast.IntLit(span=span, value=0),
                          right=rast.IntLit(span=span, value=-self.DONE))

    def finish(self, span) -> rast.Stmt:
        """Mark this future finished: a later poll is true at once."""
        return rast.AssignStmt(span=span, target=self._state(span), value=self._done(span))

    def finished_guard(self, span) -> rast.Stmt:
        """A poll's first statement: a finished future is Ready, its body
        not run again (LARB R79)."""
        return rast.ExprStmt(span=span, expr=rast.If(
            span=span, cond=rast.BinOp(span=span, op='==', left=self._state(span), right=self._done(span)),
            then_block=rast.Block(span=span, stmts=[rast.ReturnStmt(span=span, value=self._bool(True))], expr=None),
            else_block=None))

    @classmethod
    def header(cls, span) -> List[Tuple[str, rast.Type]]:
        """FUTURE_HEADER: every future's first fields, in this order."""
        byte_ptr = rast.PtrType(span=span, inner=rast.NamedType(span=span, name='u8'), mutable=False)
        return [(cls.POLL, rast.FnType(span=span, params=[byte_ptr], ret=rast.NamedType(span=span, name=cls.RET_TYPE))),
                (cls.STATE, rast.NamedType(span=span, name='i32'))]

    def not_ready(self, polled: rast.Expr) -> rast.Expr:
        """Whether an inner generated poll's answer, `polled`, is Pending."""
        return rast.UnaryOp(span=self.span, op='!', operand=polled)

    @classmethod
    def source_value_type(cls, ty: Optional[rast.Type],
                          enums: Dict[str, rast.EnumDef]) -> Optional[rast.Type]:
        """The T of a poll source's type `ty`, `Option<T>` as written or the
        monomorphised `Option$T` an import of ritzlib.option has made it by
        now (its `Some` payload); None for any other type (AGAST #4604)."""
        if not isinstance(ty, rast.NamedType):
            return None
        if ty.name == cls.SOURCE_TYPE and len(ty.args) == 1:
            return ty.args[0]
        if ty.args or not ty.name.startswith(cls.SOURCE_TYPE + '$'):
            return None
        enum = enums.get(ty.name)
        some = [v for v in enum.variants if v.name == 'Some'] if enum is not None else []
        if len(some) != 1 or len(some[0].fields) != 1:
            return None
        return some[0].fields[0]

    def expr_is_pending(self, answer: rast.Expr) -> rast.Expr:
        """Whether an awaited poll source's `answer` is Pending: `answer.is_none()`."""
        return rast.MethodCall(span=self.span, expr=answer, method='is_none', args=[])

    def expr_value(self, answer: rast.Expr) -> rast.Expr:
        """A Ready poll source's value: `answer.unwrap()`, read once it is not None."""
        return rast.MethodCall(span=self.span, expr=answer, method='unwrap', args=[])

    def pending(self) -> rast.Stmt:
        """Return Pending from this poll."""
        return rast.ReturnStmt(span=self.span, value=self._bool(False))

    def unreachable(self) -> rast.Expr:
        """The poll's value after its dispatch loop, which never ends."""
        return self._bool(False)

    def result_field(self, future: rast.Expr, span) -> rast.Field:
        """`future.__result`."""
        return rast.Field(span=span, expr=future, field=self.RESULT)

    def _store_then_true(self, result: Optional[rast.Field], value: Optional[rast.Expr],
                         span, leaving: Tuple[rast.Stmt, ...] = ()) -> rast.Block:
        """`{ result = value; return true }`; a unit fn's value only runs.
        `leaving` runs as the return goes (`leave`): the drops of the locals
        the return leaves behind."""
        stmts: List[rast.Stmt] = []
        if value is not None:
            if result is not None:
                stmts.append(rast.AssignStmt(span=span, target=result, value=value,
                                             lowered_return=self.fn_name))
            elif not isinstance(value, (rast.IntLit, rast.BoolLit, rast.Ident, rast.Field)):
                stmts.append(rast.ExprStmt(span=span, expr=value))
        stmts.append(self.finish(span))
        stmts.append(self.answer_ready(span, leaving))
        return rast.Block(span=span, stmts=stmts, expr=None)

    def answer_ready(self, span, after=()) -> rast.Stmt:
        """`return true`, and `after` once the poll's own locals are gone."""
        return self.leave(rast.ReturnStmt(span=span, value=rast.BoolLit(span=span, value=True)), after)

    @staticmethod
    def leave(jump: rast.Stmt, after) -> rast.Stmt:
        """`jump` out of a state, a `return` or the dispatch loop's
        `continue`, with `after`: what the future drops and the `defer`s
        that run at this exit.  The emitter runs them once it has dropped
        the locals of the poll the jump leaves: those were declared later
        than anything the future holds here, so they go first (§13.6)."""
        after = list(after)
        return rast.Leave(span=jump.span, after=after, jump=jump) if after else jump

    def ready(self, result: Optional[rast.Field], value: Optional[rast.Expr], span,
              leaving: Tuple[rast.Stmt, ...] = ()) -> rast.Stmt:
        """Return Ready from this poll, `value` stored in `result` (None for a
        unit fn)."""
        return rast.ExprStmt(span=span, expr=self._store_then_true(result, value, span, leaving))

    def ready_expr(self, result: Optional[rast.Field], value: Optional[rast.Expr], span,
                   leaving: Tuple[rast.Stmt, ...] = ()) -> rast.Expr:
        """`return` as an expression (a match arm's): Ready, as `ready`."""
        return self._store_then_true(result, value, span, leaving)


def _child_nodes(node):
    """`node`'s direct children, in field (evaluation) order: expressions,
    statements and blocks, not types or patterns.  An operand a comparison
    chain shares is the earlier link's child alone."""
    for f in fields(node):
        if f.name == 'left' and isinstance(node, rast.BinOp) and node.shares_left:
            continue
        val = getattr(node, f.name)
        items = val if isinstance(val, (list, tuple)) else (val,)
        for item in items:
            # A struct literal's field is a (name, value) pair.
            if isinstance(item, tuple):
                item = item[-1]
            if isinstance(item, rast.Node) and not isinstance(item, (rast.Type, rast.Pattern)):
                yield item


def _taking_as(call, built):
    """`built`, the call that runs in `call`'s place, takes `call`'s operands
    as the move checker marked them (`operands_key`): the emitter gives up
    the ones it held for the call once `built` is complete."""
    key = getattr(call, 'operands_key', None)
    if key is not None:
        built.operands_key = key
    return built


def _ident_names(node, into: Set[str]) -> None:
    """Every name `node` reads or writes, into `into`."""
    if isinstance(node, rast.Ident):
        into.add(node.name)
    for child in _child_nodes(node):
        _ident_names(child, into)


def _first_await(node) -> Optional[rast.Await]:
    if isinstance(node, rast.Await):
        return node
    for child in _child_nodes(node):
        found = _first_await(child)
        if found is not None:
            return found
    return None


def _has_await(node) -> bool:
    return _first_await(node) is not None


def _has_return(node) -> bool:
    """Whether `node` holds a `return` (which leaves the whole fn, and so
    runs every active `defer`, however deeply it sits)."""
    if isinstance(node, (rast.ReturnStmt, rast.ReturnExpr)):
        return True
    return any(_has_return(child) for child in _child_nodes(node))


class _IfTyper(AsyncAnalyzer):
    """_infer_type that also reads through a value `if` and a block's tail,
    for an awaiting `if` operand's `__if_K` field (AGAST #4190).  ritz1's
    al_value_type.  Only that field's type: an untyped `let`'s is unchanged."""

    def _infer_type(self, expr: rast.Expr) -> Optional[rast.Type]:
        expr = _ungroup(expr)
        if isinstance(expr, rast.Block):
            return None if expr.expr is None else self._infer_type(expr.expr)
        if isinstance(expr, rast.If):
            if expr.else_block is None:
                return None
            # The first arm whose value isn't a bare literal (`7`, which takes
            # the other arm's type); else the first arm that answers (`i64`).
            arms = (expr.then_block, expr.else_block)
            for arm in arms:
                if not _untyped_int_literal(_tail_value(arm)):
                    ty = self._infer_type(arm)
                    if ty is not None:
                        return ty
            for arm in arms:
                ty = self._infer_type(arm)
                if ty is not None:
                    return ty
            return None
        return super()._infer_type(expr)


def _tail_value(expr: rast.Expr) -> Optional[rast.Expr]:
    """A block's value, read through blocks and parentheses."""
    expr = _ungroup(expr)
    while isinstance(expr, rast.Block):
        expr = None if expr.expr is None else _ungroup(expr.expr)
    return expr


def _escaping_jump(node) -> Optional[rast.Node]:
    """A `break` / `continue` in `node` that leaves it for an enclosing loop."""
    if isinstance(node, (rast.BreakStmt, rast.ContinueStmt, rast.BreakExpr, rast.ContinueExpr)):
        return node
    if isinstance(node, (rast.WhileStmt, rast.ForStmt)):
        return None  # its own jumps are its own
    for child in _child_nodes(node):
        found = _escaping_jump(child)
        if found is not None:
            return found
    return None


def _mentions(node, name: str) -> bool:
    """Whether `node` reads or writes the local `name` (AGAST #4527)."""
    if isinstance(node, rast.Ident):
        return node.name == name
    return any(_mentions(child, name) for child in _child_nodes(node))


def _has_jump(node) -> bool:
    """Whether `node` holds a `break` or a `continue`, its own loops' too."""
    if isinstance(node, (rast.BreakStmt, rast.ContinueStmt, rast.BreakExpr, rast.ContinueExpr)):
        return True
    return any(_has_jump(child) for child in _child_nodes(node))


def _has_defer(node) -> bool:
    if isinstance(node, rast.DeferStmt):
        return True
    return any(_has_defer(child) for child in _child_nodes(node))


def _defers_return(node, deferred: Optional[bool]) -> bool:
    """Whether a `return` in `node` runs a `defer` from a state of its own:
    one active around `node` (`deferred`) or one `node` holds.  A `return`
    statement is Ready where it stands; one inside its value is not."""
    if isinstance(node, rast.ExprStmt):
        node = node.expr
    if isinstance(node, (rast.ReturnStmt, rast.ReturnExpr)):
        node = node.value
    if node is None or not _has_return(node):
        return False
    return bool(deferred) or _has_defer(node)


def _is_whole_operand(parent, child) -> bool:
    """Whether `child` of `parent` is an `if` or a `match` emitted whole for
    its value: an operand, a condition or a scrutinee, that holds no `await`.
    One that is a statement, a statement's whole value or the value of a
    block or an arm is not: the lowering may give its blocks states."""
    if not isinstance(child, (rast.If, rast.Match)) or _has_await(child):
        return False
    if isinstance(parent, rast.If):
        return child is parent.cond
    if isinstance(parent, rast.Match):
        return child is parent.expr
    return not isinstance(parent, (rast.Stmt, rast.Block, rast.MatchArm, rast.ReturnExpr,
                                   rast.Grouped))


def _declared_names(node) -> Iterator[str]:
    """The name of each `let` and `var` in `node`."""
    if isinstance(node, (rast.LetStmt, rast.VarStmt)) and node.name != DISCARD:
        yield node.name
    for child in _child_nodes(node):
        yield from _declared_names(child)


def _lowered(node, deferred: Optional[bool]) -> bool:
    """Whether `node` may be lowered rather than kept whole: it holds an
    `await`, a jump, or a `return` that runs a `defer`.  A jump lowers what
    holds it in a loop that is lowered, and a loop is lowered once a local
    it declares lives in the future, which only an `await`, a jump or such a
    `return` inside it makes one do: with none of them, `node` stays whole.
    (The other way it is a conservative answer: lowered keeps a field.)"""
    return _has_await(node) or _has_jump(node) or _defers_return(node, deferred)


def _uses_across(node, name: str, split: bool, deferred: Optional[bool]) -> bool:
    """Whether `node` uses `name` in a state other than the one before it.

    A `defer` body runs at exits, after any await on the way out; a
    statement that is lowered may read the name in a state of its own.
    Otherwise only a use after an earlier split crosses (a conservative
    answer: crossing keeps a field)."""
    if isinstance(node, rast.DeferStmt):
        return _mentions(node.body, name)
    return (split or _lowered(node, deferred)) and _mentions(node, name)


def _crosses_after(name: str, stmts: List[rast.Stmt], tail: Optional[rast.Expr],
                   deferred: Optional[bool]) -> bool:
    """Whether `name`, declared before `stmts`, is used after a state
    boundary in the same activation (AGAST #4527).  `deferred` as
    AsyncAnalyzer._poll_locals has it where `name` is declared."""
    split = False
    for stmt in stmts:
        if isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.name == name:
            return False  # a redeclaration shadows it; its own decl is checked
        if _uses_across(stmt, name, split, deferred):
            return True
        if _lowered(stmt, deferred):
            split = True
        if isinstance(stmt, rast.DeferStmt) and deferred is not None:
            deferred = True
    return tail is not None and (split or _lowered(tail, deferred)) and _mentions(tail, name)


def _range_of(it: rast.Expr) -> Optional[rast.Range]:
    """A `for`'s iterable as the range the emitter loops over (its
    _normalize_for_iter_expr); None for an array, Vec or other iterable."""
    if isinstance(it, rast.Range):
        return it if it.start is not None and it.end is not None else None
    if isinstance(it, rast.BinOp):
        if it.op == 'as':
            return _range_of(it.left)
        if isinstance(it.left, rast.Range):
            # `for i in 0..n - 1` parses as (0..n) - 1.
            r = it.left
            return _range_of(rast.Range(r.span, r.start, rast.BinOp(it.span, it.op, r.end, it.right), r.inclusive))
    if isinstance(it, rast.Cast):
        return _range_of(it.expr)
    return None


def _ungroup(expr: rast.Expr) -> rast.Expr:
    while isinstance(expr, rast.Grouped):
        expr = expr.expr
    return expr


_INT_NAMES = frozenset(('i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64', 'isize', 'usize'))


def _zero_of(ty: Optional[rast.Type], span) -> Optional[rast.Expr]:
    """A scalar type's zero: 0, false or a null pointer; None for any other."""
    if isinstance(ty, rast.PtrType):
        return rast.NullLit(span=span)
    if isinstance(ty, rast.NamedType) and ty.name in _INT_NAMES:
        return rast.IntLit(span=span, value=0)
    if isinstance(ty, rast.NamedType) and ty.name == 'bool':
        return rast.BoolLit(span=span, value=False)
    return None


# The name that binds nothing (LANGUAGE_SPEC §4.3, "One meaning per name").
DISCARD = '_'


def _discarding(let: rast.Stmt) -> rast.Stmt:
    """`let _ = v`, in a block of its own: nothing can name the value, so it
    is dropped where the statement ends."""
    return rast.ExprStmt(span=let.span, expr=rast.Block(span=let.span, stmts=[let], expr=None))


def _pattern_names(pat) -> Set[str]:
    """The names a match pattern binds."""
    if isinstance(pat, rast.IdentPattern):
        return {pat.name}
    names: Set[str] = set()
    if isinstance(pat, rast.VariantPattern):
        for sub in pat.fields:
            names |= _pattern_names(sub)
    elif isinstance(pat, rast.StructPattern):
        for _, sub in pat.fields:
            names |= _pattern_names(sub)
    return names


def _lends_bound_payload(m: rast.Match) -> bool:
    """Some arm of `m` takes the address of what its pattern binds."""
    def lends(node, names: Set[str]) -> bool:
        if isinstance(node, rast.UnaryOp) and node.op in ('@', '&'):
            place = place_of(node.operand)
            if place is not None and place.root in names:
                return True
        return any(lends(child, names) for child in _child_nodes(node))
    return any(lends(arm.body, _pattern_names(arm.pattern)) for arm in m.arms)


def _renamed_pattern(pat: rast.Pattern, names: Dict[str, str]) -> rast.Pattern:
    """`pat` binding each name in `names` as what it maps to, and no other:
    the match inside binds those."""
    if isinstance(pat, rast.IdentPattern):
        return replace(pat, name=names[pat.name]) if pat.name in names else rast.WildcardPattern(pat.span)
    new = copy.copy(pat)
    if isinstance(pat, rast.VariantPattern):
        new.fields = [_renamed_pattern(sub, names) for sub in pat.fields]
    return new


class _ArmPlace(NamedTuple):
    """What an arm binds of a place its match only borrows (§8.2): a copy,
    and the payload in the place, which `ref` refers to."""
    ref: str
    matched: Matched
    move_only: bool   # no copy of it is made: every mention is the place's


def _is_mut_borrow(p: rast.Param) -> bool:
    """`p` is spelled `name:& T`: `name` is the caller's place (§13.4)."""
    return p.borrow == rast.Borrow.MUTABLE


def _param_field_type(p: rast.Param) -> rast.Type:
    """The future field param `p` lives in.  A `name:& T` param keeps the
    caller's place, an `@&T`, across every await (AGAST #5023): a `T` field
    held a copy, so a write through `name` never reached the caller."""
    if _is_mut_borrow(p):
        return rast.RefType(span=p.type.span, inner=p.type, mutable=True)
    return p.type


class SimpleBodyTransformer:
    """Rewrites async fn code to run inside its poll fn.

    A name that lives in the future struct (a param, or a local that outlives
    a state boundary) reads and writes `(*self).name`, wherever it appears: a
    `while` condition, an assignment's target, a match arm (AGAST #3727: only
    let/var/return/expression statements were rewritten, so `while i < n` with
    a param `n` was "Unknown identifier: n").  A let of such a local is an
    assignment to its field.  An await already driven by a state reads its
    stored result, and a `return` is the poll's Ready.
    """

    def __init__(self, fields: Set[str], local_fields: Set[str], abi: PollAbi, unit: bool,
                 await_results: Optional[Dict[int, str]] = None, borrows: Optional[Set[str]] = None):
        self.fields = set(fields)
        self.local_fields = set(local_fields)
        # The `name:& T` params: each field holds the caller's
        # place as an `@&T`, so the name reads and writes `*(*self).name`.
        self.borrows = borrows if borrows is not None else set()
        self.abi = abi
        self.unit = unit
        self.await_results = await_results if await_results is not None else {}
        # Told of each expression rewritten to one of its own kind: the
        # rewritten one has the type the typing pass gave the original.
        self.same_type = lambda old, new: None
        # The links of a chain that start a state: the operand they share is
        # read from its field, by id.
        self.split_links: Set[int] = set()
        # A name read through another field: an awaiting `for`'s var.
        self.renames: Dict[str, str] = {}
        # The live flag of each owned local the future holds (§16.5), by the
        # local's name: a field that is true while the local owns a value.
        self.flags: Dict[str, str] = {}
        # The live flag of each field path moved out of an owned local on
        # some path (the move checker's `field_moves`), by local and path:
        # true while the local still owns that part.
        self.part_flags: Dict[str, Dict[str, str]] = {}
        # The same for what a lowered `match` arm binds, by binding: the
        # flag of the scrutinee the arm's names are parts of.
        self.arm_flags: Dict[str, str] = {}
        # The flags of the values the code rewritten since the last placed
        # statement moves (the move checker marked each such use,
        # `moves_binding`): cleared just before the statement that holds the
        # move, so no exit after it drops what is gone.  Before, not after:
        # the statement itself may leave, and a flag still set there would
        # drop a moved value.
        self.clears: List[str] = []
        # The same lists of the statements around the block or arm being
        # rewritten, outermost first.
        self.enclosing: List[List[str]] = []
        # A statement can leave from inside itself (a `?`), with its flags
        # cleared already.  Each such exit rewritten so far: the statements
        # that set a flag again there, and how far each list around it had
        # filled.  What a list gains later was not yet moved at the exit.
        self.exits: List[Tuple[List[rast.Stmt], List[Tuple[List[str], int]], object]] = []
        # The calls and literals being rewritten that hold an operand while a
        # later one can still exit (the move checker's `operands_key`), and
        # the flags of the locals each has been handed so far (`moves_late`):
        # a local stays its own until the call or literal is complete (§13.6).
        self.takers: List[int] = []
        self.limbo: Dict[int, List[str]] = {}
        # The locals each `if` or `match` emitted whole for its value declares
        # (AsyncFnAnalysis.operand_locals): the poll's own, though the future
        # may hold another of the name.
        self.operand_locals: Dict[int, Set[str]] = {}
        # What a `return` rewritten in place leaves behind: the drops of the
        # owned locals in scope, from the lowering that knows the scopes.
        self.leaving = None
        # An awaited value nothing takes, by its await's id: the poll local
        # that owns it where it is read (_CfgBuilder._bind_awaited).
        self.await_locals: Dict[int, str] = {}
        # What the arms being lowered bind of a place they only borrow, by
        # name; the names read in that place while an address is rewritten;
        # and those some state has to bind there (_CfgBuilder._arm_states).
        self.arm_places: Dict[str, _ArmPlace] = {}
        self.in_place: Set[str] = set()
        self.placed: Set[str] = set()

    def self_field(self, name: str, span) -> rast.Field:
        """(*self).name"""
        return rast.Field(
            span=span,
            expr=rast.UnaryOp(span=span, op='*', operand=rast.Ident(span=span, name='self')),
            field=name
        )

    def awaited_field(self, name: str, span) -> rast.Field:
        """(*self).__awaited.name"""
        return rast.Field(span=span, expr=self.self_field(AWAITED_FIELD, span), field=name)

    def _shadowed(self, names: Set[str], node):
        """`node` rewritten with `names` (a pattern's or a `for`'s own) left alone."""
        hidden = names & self.fields
        self.fields -= hidden
        arms = {n: self.arm_flags.pop(n) for n in names if n in self.arm_flags}
        try:
            return self._rewrite_fields(node)
        finally:
            self.fields |= hidden
            self.arm_flags.update(arms)

    def _flag_of(self, name: str) -> Optional[str]:
        """The live flag of the value `name` stands for here, if it has one."""
        if name in self.renames:
            return None
        return self.flags.get(name) if name in self.fields else self.arm_flags.get(name)

    def _note_move(self, node: rast.Ident):
        """A use that moves `node`'s value: its live flag goes."""
        flag = self._flag_of(node.name)
        if flag is None:
            return
        if flag not in self.clears:
            self.clears.append(flag)
        key = getattr(node, 'moves_late', None)
        if key in self.takers:
            self.limbo.setdefault(key, []).append(flag)

    def _note_part_move(self, node: rast.Field):
        """A use that moves a field out of an owned local (the move
        checker's `moves_field`): that part's live flag goes."""
        path = field_path(node)
        if path is None or path[0] in self.renames or path[0] not in self.fields:
            return
        flag = self.part_flags.get(path[0], {}).get(path[1])
        if flag is None:
            return
        if flag not in self.clears:
            self.clears.append(flag)
        key = getattr(node, 'moves_late', None)
        if key in self.takers:
            self.limbo.setdefault(key, []).append(flag)

    def parts_of(self, name: str, span) -> Dict[str, rast.Expr]:
        """The part flags of the owned local `name`, as places, by path."""
        return {path: self.self_field(flag, span) for path, flag in self.part_flags.get(name, {}).items()}

    def mark_whole(self, stmt, new) -> None:
        """`x = v` of an owned local: the store's drop of the old value
        skips the parts moved out of it, and `x` then owns all of `v`."""
        target = _ungroup(stmt.target)
        if isinstance(target, rast.Ident) and target.name in self.fields and target.name in self.flags:
            parts = self.parts_of(target.name, stmt.span)
            if parts:
                new.part_flags = parts

    def _place_written(self, name: str, use: rast.Expr) -> bool:
        """The place payload `name` is in, or the one that is in, may have
        been written by `use`."""
        while name in self.arm_places:
            matched = self.arm_places[name].matched
            if write_reaches(matched, use):
                return True
            place = place_of(matched.scrutinee)
            if place is None:
                return False
            name = place.root
        return False

    def _placed_root(self, place: rast.Expr) -> Optional[str]:
        """The arm's name that `place`, whose address is taken, starts at,
        when that is the payload in the matched place, not its copy (§8.2)."""
        root = place
        while isinstance(root, (rast.Field, rast.Index, rast.Grouped)):
            root = root.expr
        if not isinstance(root, rast.Ident) or root.name not in self.arm_places:
            return None
        return None if self._place_written(root.name, place) else root.name

    @contextmanager
    def _reading_place(self, name: str):
        """While an address is rewritten: `name` is read in the matched place."""
        outer, self.in_place = self.in_place, self.in_place | {name}
        try:
            yield
        finally:
            self.in_place = outer

    def _enter(self):
        """Code that runs only on some paths (a block, an arm, a
        short-circuit operand) clears its own flags, so a value moved on one
        path stays live on the others."""
        self.enclosing.append(self.clears)
        self.clears = []

    def _leave(self):
        self.clears = self.enclosing.pop()

    def _rewrite_short_circuit(self, node: rast.BinOp) -> rast.BinOp:
        """`l && r` / `l || r` kept whole: what `r` moves is moved only when
        `r` runs, so `r` becomes a block that clears those flags first."""
        new = copy.copy(node)
        new.left = self.rewrite(node.left)
        self._enter()
        right = self.rewrite(node.right)
        moved = self.take_clears(node.right.span)
        self._leave()
        new.right = rast.Block(span=node.right.span, stmts=moved, expr=right) if moved else right
        return self._relinked(node, new)

    def take_clears(self, span) -> List[rast.Stmt]:
        """`flag = false` for each value moved since the last call.  An exit
        rewritten meanwhile finds those flags cleared: it sets again the ones
        moved after it, whose values were still the fn's there."""
        flags, self.clears = self.clears, []
        pending = []
        for revived, seen, at in self.exits:
            later = [n for level, n in seen if level is flags]
            if later:
                revived.extend(self.set_flag(flag, True, at) for flag in flags[later[0]:])
            seen = [(level, n) for level, n in seen if level is not flags]
            if seen:
                pending.append((revived, seen, at))
        self.exits = pending
        return [self.set_flag(flag, False, span) for flag in flags]

    def set_flag(self, flag: str, live: bool, span) -> rast.Stmt:
        return rast.AssignStmt(span=span, target=self.self_field(flag, span),
                               value=rast.BoolLit(span=span, value=live))

    def live_flag(self, stmt: Union[rast.AssignStmt, rast.AssignExpr]) -> Optional[rast.Expr]:
        """The live flag of the owned local `stmt` assigns to, as a place;
        None when it assigns to anything else."""
        target = stmt.target
        while isinstance(target, rast.Grouped):
            target = target.expr
        if isinstance(target, rast.Ident) and target.name in self.fields and target.name in self.flags:
            return self.self_field(self.flags[target.name], stmt.span)
        return None

    def mark_part(self, written: rast.Expr, target: rast.Expr) -> None:
        """Give the rewritten store target `target` the flag its old value's
        drop reads, when `written` names a part of an owned local."""
        flag = self.part_live_flag(written)
        if flag is None:
            return
        path = field_path(_ungroup(written))
        part = self.part_flags.get(path[0], {}).get(path[1]) if path is not None else None
        if part is not None:
            # A part moved out holds no old value to drop, and is the
            # local's again once stored.
            part_place = self.self_field(part, written.span)
            flag = rast.BinOp(span=written.span, op='and', left=flag, right=part_place)
            _ungroup(target).reowns_part = self.self_field(part, written.span)
        _ungroup(target).live_flag = flag

    def part_live_flag(self, target: rast.Expr) -> Optional[rast.Expr]:
        """The live flag of the local that the store `target` writes a part
        of (`x.f = v`, `x.xs[i] = v`), as a place; None when the poll drops
        no such local.  A step through a reference or a pointer is the
        emitter's to tell: it reads the flag only for the local's own
        storage."""
        root = _ungroup(target)
        while isinstance(root, (rast.Field, rast.Index)):
            root = _ungroup(root.expr)
        if root is target or not isinstance(root, rast.Ident):
            return None
        flag = self._flag_of(root.name)
        return None if flag is None else self.self_field(flag, target.span)

    def _rewrite_block(self, node: rast.Block) -> rast.Block:
        """A block kept whole: each statement, and before it the clearing
        of the flags of what it moves.  A nested block clears its own, so a
        value moved on one branch stays live on the other."""
        new = copy.copy(node)
        self._enter()
        new.stmts = []
        for stmt in node.stmts:
            out = self.rewrite(stmt)
            new.stmts.extend(self.take_clears(stmt.span))
            if out is not None:
                new.stmts.append(out)
        if node.expr is not None:
            new.expr = self.rewrite(node.expr)
            new.stmts.extend(self.take_clears(node.expr.span))
        self._leave()
        return new

    def _rewrite_arm(self, node: rast.MatchArm) -> rast.MatchArm:
        """A match arm kept whole.  What an arm with no block of its own
        moves is moved only when the arm is taken: its body becomes a block
        that clears the flags first.  A guard's moves are the match's."""
        names = _pattern_names(node.pattern)
        if node.guard is not None or isinstance(node.body, rast.Block):
            return self._shadowed(names, node)
        self._enter()
        new = self._shadowed(names, node)
        moved = self.take_clears(node.span)
        self._leave()
        if moved:
            new.body = rast.Block(span=node.span, stmts=moved, expr=new.body)
        return new

    def rewrite(self, node):
        if isinstance(node, list):
            out = [self.rewrite(n) for n in node]
            return [n for n in out if n is not None]
        if isinstance(node, tuple):
            return tuple(self.rewrite(n) for n in node)
        if not isinstance(node, rast.Node) or isinstance(node, (rast.Type, rast.Pattern)):
            return node
        with self.taking(node), self._operand_scope(node):
            new = self._rewrite_node(node)
        if new is not node and type(new) is type(node) and isinstance(node, rast.Expr):
            self.same_type(node, new)
        return new

    @contextmanager
    def _operand_scope(self, node: rast.Node):
        """While `node` is rewritten, a name it declares as an operand emitted
        whole is no field.  Nothing else can be meant by it there: a local
        can't reuse a name bound earlier in scope ("No shadowing")."""
        own = self.operand_locals.get(id(node), set())
        fields_, locals_ = own & self.fields, own & self.local_fields
        self.fields -= fields_
        self.local_fields -= locals_
        try:
            yield
        finally:
            self.fields |= fields_
            self.local_fields |= locals_

    @contextmanager
    def taking(self, node: rast.Node):
        """While the operands of `node` are rewritten: a call or literal the
        move checker gave an `operands_key` holds what it is handed until it
        is complete."""
        key = getattr(node, 'operands_key', None)
        if key is None:
            yield
            return
        self.takers.append(key)
        try:
            yield
        finally:
            self.takers.pop()
            self.limbo.pop(key, None)

    def _rewrite_node(self, node: rast.Node):
        if id(node) in self.await_locals:
            return rast.Ident(span=node.span, name=self.await_locals[id(node)])
        if id(node) in self.await_results:
            # A state drove it (an await, or a short-circuit `&&` / `||`
            # whose right operand awaits): its value is stored.  An operand
            # its call holds until complete (the move checker's `hold_type`)
            # is held where it is read.
            stored = self.self_field(self.await_results[id(node)], node.span)
            if getattr(node, 'hold_type', None) is not None:
                stored.hold_type, stored.held_for = node.hold_type, node.held_for
            return stored
        if isinstance(node, rast.Ident):
            if node.name in self.renames:
                return self.self_field(self.renames[node.name], node.span)
            if getattr(node, 'moves_binding', False):
                self._note_move(node)
            bound = self.arm_places.get(node.name)
            if bound is not None and (bound.move_only or node.name in self.in_place):
                self.placed.add(node.name)
                return rast.UnaryOp(span=node.span, op='*', operand=rast.Ident(span=node.span, name=bound.ref))
            if node.name in self.fields:
                field = self.self_field(node.name, node.span)
                if node.name in self.borrows:
                    return rast.UnaryOp(span=node.span, op='*', operand=field)
                return field
            return node
        if isinstance(node, rast.Await):
            return self.rewrite(node.expr)
        if isinstance(node, rast.UnaryOp) and node.op in ('@', '&'):
            name = self._placed_root(node.operand)
            if name is not None:
                with self._reading_place(name):
                    return self._rewrite_fields(node)
        if isinstance(node, rast.Match) and _lends_bound_payload(node):
            name = self._placed_root(node.expr)
            if name is not None:
                new = self._rewrite_fields(node)
                with self._reading_place(name):
                    new.expr = self.rewrite(node.expr)
                return new
        if isinstance(node, rast.Field) and getattr(node, 'moves_field', False):
            self._note_part_move(node)
        if isinstance(node, (rast.LetStmt, rast.VarStmt)) and node.name in self.local_fields:
            # The local lives in the future struct.  One with no value is
            # zeroed if a scalar, as it always was (ritz1 alike); an array or
            # struct (`var buf: [32]u8`) is only its field.
            if node.value is None:
                value = _zero_of(node.type, node.span)
                if value is None:
                    return None
            else:
                value = self.rewrite(node.value)
            return rast.AssignStmt(span=node.span, target=self.self_field(node.name, node.span), value=value)
        if isinstance(node, (rast.LetStmt, rast.VarStmt)) and node.name == DISCARD:
            return _discarding(self._rewrite_fields(node))
        if isinstance(node, rast.ReturnStmt):
            return self.ready(self.rewrite(node.value) if node.value else None, node.span)
        if isinstance(node, rast.ReturnExpr):
            value = self.rewrite(node.value) if node.value else None
            return self.abi.ready_expr(self.result(node.span), value, node.span, self._leaving(node.span))
        if isinstance(node, rast.MatchArm):
            return self._rewrite_arm(node)
        if isinstance(node, rast.Block):
            return self._rewrite_block(node)
        if isinstance(node, rast.BinOp) and node.op in ('&&', '||', 'and', 'or') and (self.flags or self.arm_flags):
            return self._rewrite_short_circuit(node)
        if isinstance(node, (rast.AssignStmt, rast.AssignExpr)):
            new = self._rewrite_fields(node)
            live = self.live_flag(node)
            if live is not None:
                new.live_flag = live
                self.mark_whole(node, new)
            self.mark_part(node.target, new.target)
            return new
        if isinstance(node, rast.ForStmt):
            new = copy.copy(node)
            new.iter = self.rewrite(node.iter)
            new.body = self._shadowed({node.var}, node.body)
            return new
        return self._rewrite_fields(node)

    def _rewrite_fields(self, node):
        new = copy.copy(node)
        for f in fields(node):
            val = getattr(node, f.name)
            if isinstance(val, list) and val and isinstance(val[0], tuple):
                # A struct literal's (name, value) pairs.
                setattr(new, f.name, [(k, self.rewrite(v)) for k, v in val])
            else:
                setattr(new, f.name, self.rewrite(val))
        return self._relinked(node, new)

    def _relinked(self, node, new):
        """`new`, `node` rewritten, with its comparison chain's links as
        `node` had them, unless a state now runs between them."""
        if id(node) in self.split_links:
            new.shares_left = False
        else:
            rast.relink_chain(new)
        return new

    def result(self, span) -> Optional[rast.Field]:
        """`(*self).__result`, where the poll stores its value; None for a unit fn."""
        if self.unit:
            return None
        return self.abi.result_field(rast.UnaryOp(span=span, op='*', operand=rast.Ident(span=span, name='self')),
                                     span)

    def ready(self, value: Optional[rast.Expr], span) -> rast.Stmt:
        """`return value` from the async fn: Ready, `value` in its result field
        (a unit fn's only runs).  `value` is rewritten already, so what it
        moved is not among the locals the return drops."""
        return self.abi.ready(self.result(span), value, span, self._leaving(span))

    def _leaving(self, span) -> Tuple[rast.Stmt, ...]:
        """What a `return` rewritten in place runs once its value is stored:
        the drops of what the future owns in scope.  The statement holding
        it has cleared the flags of all it moves, so first the flags are set
        again of what is still the fn's here: a local handed to a call or
        literal that is not yet complete, and (take_clears) one the
        statement moves only later."""
        drops = tuple(self.leaving(span)) if self.leaving is not None else ()
        if not drops:
            return drops
        revived = [self.set_flag(flag, True, span)
                   for key in self.takers for flag in self.limbo.get(key, ())]
        self.exits.append((revived, [(level, len(level)) for level in (*self.enclosing, self.clears)], span))
        return (rast.ExprStmt(span=span, expr=rast.Block(span=span, stmts=revived, expr=None)),) + drops

    # The names earlier callers used.
    def transform(self, block: rast.Block) -> rast.Block:
        return self.rewrite(block)

    def _transform_expr(self, expr: rast.Expr) -> rast.Expr:
        return self.rewrite(expr)

    def _transform_stmt(self, stmt: rast.Stmt) -> Optional[rast.Stmt]:
        return self.rewrite(stmt)


@dataclass
class _Owned:
    """A value the future owns, in the block it lives in: an owned local (in
    the block that declares it) or the scrutinee a lowered `match` arm binds
    (in the arm).  Its drop runs at each exit of that block, in turn with
    the block's `defer`s, if its live flag is still set there."""
    place: str   # the field holding the value
    type: rast.Type
    span: Optional[rast.Span]
    flag: Optional[str]    # the field holding its live flag; None for an awaited future
    # The live flag of each field path the body may move out of it, by path.
    parts: Dict[str, str] = field(default_factory=dict)
    # An awaited future's: the one state it is held in, its await's resume state.
    waits_in: Optional[int] = None


@dataclass
class _Loop:
    head: int   # the state that tests the condition: `continue` goes here
    exit: int   # the state after the loop: `break` goes here
    scope: int = 0  # the loop body's defer-scope index: `break`/`continue` run from it


def _part_places(rw: 'SimpleBodyTransformer', owned: _Owned) -> Optional[Dict[str, rast.Expr]]:
    """The part flags of `owned`, as places, by path; None when it has none."""
    return {path: rw.self_field(flag, owned.span) for path, flag in owned.parts.items()} or None


class _CfgBuilder:
    """Lowers an async fn body that awaits to a control-flow graph of states.

    Each state is a straight run of statements that ends by jumping to
    another state (`(*self).__state = N; continue` in the poll's dispatch
    loop), returning Ready, or returning Pending at a resume point.  An await
    is its own state: it polls the awaited future, kept in the future struct,
    and returns Pending until it is Ready, so the next poll resumes there.
    Everything between awaits runs in the states that reach it, once (AGAST
    #3727: the old lowering ran each await once, in order, and then only the
    body's tail).  Loops and branches are ordinary edges between states, so
    an await in a `while` runs on every pass and only the taken arm's do.

    A statement with no await (and no `break`/`continue` out of a loop that
    has one) is kept whole, rewritten in place: no state is spent on it.
    """

    def __init__(self, gen: 'TrueAsyncGenerator', rewriter: SimpleBodyTransformer):
        self.gen = gen
        self.rw = rewriter
        self.abi = rewriter.abi
        self.span = gen.dummy_span
        self.blocks: List[List[rast.Stmt]] = []
        self.closed: Set[int] = set()
        self.cur: Optional[int] = None
        self.n_awaits = 0
        # The awaited values nothing takes that no statement has read yet:
        # poll local -> (the field holding the value, its type, the await's span).
        self._unbound: Dict[str, Tuple[str, rast.Type, object]] = {}
        self.n_shorts = 0
        self.n_chains = 0
        self.n_ifs = 0
        self.n_fors = 0
        self.n_matches = 0
        # The `defer`s registered so far in each enclosing block, innermost
        # last.  A deferred body runs on every exit edge of its block: the
        # state machine can't leave that to the emitter, whose drop scopes
        # don't span the states the block's exit does.  An owned local the
        # future holds is dropped the same way (_Owned), so drops and defers
        # run in one reverse order.
        self.defer_scopes: List[list] = []
        # What the block just left drops and defers, not yet placed: the
        # jump out of the state takes it (`goto`), and anything else placed
        # first comes after it, in a state of its own (_part).
        self.parting: List[rast.Stmt] = []
        self.owned: Dict[str, rast.Type] = gen.owned
        self.rw.leaving = self._leaving
        # Fields the lowering adds: the live flags, then awaited futures,
        # await results, short-circuit values, range-`for` vars and ends and
        # binding `match`es' scrutinees, in the order lowering meets them.
        self.extra_fields: List[Tuple[str, rast.Type]] = []
        # Each value the future may hold, by its live flag (or its field, when
        # it has none), in the order the
        # lowering first meets it: the future's own drop (drop_impl) drops
        # the live ones in reverse.
        self.held: Dict[str, _Owned] = {}
        # The futures the body awaits, in the order lowering meets them.
        self.awaited: List[Tuple[str, rast.Type]] = []
        for flag in gen.flags.values():
            self._add_field(flag, self._bool())
        for parts in gen.part_flags.values():
            for flag in parts.values():
                self._add_field(flag, self._bool())
        self.rw.flags = {name: gen.flags[name] for name in self.owned}
        self.rw.part_flags = {name: gen.part_flags[name] for name in self.owned if name in gen.part_flags}

    # -- states ------------------------------------------------------------

    def new_block(self) -> int:
        self.blocks.append([])
        return len(self.blocks) - 1

    def _at(self) -> int:
        """The open state, or a fresh (unreachable) one after a jump."""
        if self.cur is None:
            self.cur = self.new_block()
        return self.cur

    def emit(self, stmt: Optional[rast.Stmt]):
        if stmt is not None:
            self._part()
            block = self.blocks[self._at()]
            block.extend(self.rw.take_clears(stmt.span))
            block.extend(self._bind_awaited((stmt,)))
            block.append(stmt)

    def _part(self):
        """Run what the block just left drops and defers before anything
        more is placed: from a jump to a fresh state, so that the locals of
        the poll that the block declared are dropped first."""
        if self.parting:
            after, self.parting = self.parting, []
            here, fresh = self._at(), self.new_block()
            self.blocks[here].extend([self._set_state(fresh),
                                      self.abi.leave(rast.ContinueStmt(span=self.span), after)])
            self.closed.add(here)
            self.cur = fresh

    def _close(self, *stmts: rast.Stmt):
        self._part()
        b = self._at()
        self.blocks[b].extend(self.rw.take_clears(self.span))
        self.blocks[b].extend(self._bind_awaited(stmts))
        self.blocks[b].extend(stmts)
        self.closed.add(b)
        self.cur = None

    def _bind_awaited(self, stmts) -> List[rast.Stmt]:
        """An awaited value nothing takes (the move checker's `drop_temp`) is
        a temporary, as a call's is.  It waits in its field until every await
        of its expression has answered; the statement that then reads it
        reads a poll local instead, bound here just before it.  The local
        owns the value, so it is dropped once, where the state's block is
        left, and never while a later state could still read it."""
        if not self._unbound:
            return []
        read: Set[str] = set()
        for stmt in stmts:
            _ident_names(stmt, read)
        lets = []
        for local in [n for n in self._unbound if n in read]:
            field, ty, span = self._unbound.pop(local)
            lets.append(rast.LetStmt(span=span, name=local, type=copy.deepcopy(ty),
                                     value=self.rw.self_field(field, span)))
        return lets

    def _set_state(self, target: int) -> rast.Stmt:
        return rast.AssignStmt(span=self.span, target=self.rw.self_field('__state', self.span),
                               value=rast.IntLit(span=self.span, value=target))

    def goto(self, target: int):
        after, self.parting = self.parting, []
        self._close(self._set_state(target), self.abi.leave(rast.ContinueStmt(span=self.span), after))

    def branch(self, cond: rast.Expr, then_b: int, else_b: int):
        jump = rast.If(span=self.span, cond=cond,
                       then_block=rast.Block(span=self.span, stmts=[self._set_state(then_b)], expr=None),
                       else_block=rast.Block(span=self.span, stmts=[self._set_state(else_b)], expr=None))
        self._close(rast.ExprStmt(span=self.span, expr=jump), rast.ContinueStmt(span=self.span))

    def ret(self, value: Optional[rast.Expr], span):
        """Return Ready from the poll.  A Ready leaves every block, so every
        active `defer` runs, innermost first, after `value` is stored."""
        if not any(self.defer_scopes):
            self._close(self.rw.ready(value, span))
            return
        self._emit_ready_value(value, span)
        self._close(self.abi.finish(span), self.abi.answer_ready(span, self._exits(0)))

    def _emit_ready_value(self, value: Optional[rast.Expr], span):
        """Store a Ready's value in `__result`, without finishing: PollAbi's
        `_store_then_true` minus the finish, so defers can run in between."""
        if value is None:
            return
        result = self.rw.result(span)
        if result is not None:
            self.emit(rast.AssignStmt(span=span, target=result, value=value,
                                      lowered_return=self.abi.fn_name))
        elif not isinstance(value, (rast.IntLit, rast.BoolLit, rast.Ident, rast.Field)):
            self.emit(rast.ExprStmt(span=span, expr=value))

    def _has_active_defers(self) -> bool:
        """Is a `defer` active?  An owned local alone is not one: a `return`
        in a statement kept whole drops it in place (_leaving)."""
        return any(isinstance(entry, rast.DeferStmt)
                   for scope in self.defer_scopes for entry in scope)

    def _exits(self, from_index: int) -> List[rast.Stmt]:
        """What leaving every block from `from_index` inward runs: its
        defers, innermost block first and, within one, in reverse order
        (LARB §13.7), and the drop of each value the future owns there in
        the same order, if it is still live.  Each deferred block is
        rewritten afresh: the same body runs at several exits, and a rewrite
        must not be shared between them."""
        out: List[rast.Stmt] = []
        for scope in reversed(self.defer_scopes[from_index:]):
            for entry in reversed(scope):
                if isinstance(entry, _Owned):
                    out.append(self._drop(entry))
                else:
                    out.extend(self.rw.rewrite(entry.body).stmts)
        return out

    def _run_exit_defers(self, from_index: int):
        """Leave every block from `from_index` inward at a state edge: what
        that runs goes with the jump that follows (`parting`)."""
        self._at()
        self.parting.extend(self._exits(from_index))

    def _bool(self) -> rast.Type:
        return rast.NamedType(span=self.span, name='bool')

    def _drop(self, owned: _Owned) -> rast.Stmt:
        """`if flag { drop place; flag = false }`: the value is dropped by
        the first exit that finds it live, and by no other."""
        span = owned.span
        drop = rast.DropPlace(span=span, place=self.rw.self_field(owned.place, span),
                              type=copy.deepcopy(owned.type), field_flags=_part_places(self.rw, owned))
        return rast.ExprStmt(span=span, expr=rast.If(
            span=span, cond=self.rw.self_field(owned.flag, span),
            then_block=rast.Block(span=span, stmts=[drop, self.rw.set_flag(owned.flag, False, span)], expr=None),
            else_block=None))

    def _leaving(self, span) -> List[rast.Stmt]:
        """What a `return` rewritten in place runs as it goes: every block's
        exits.  A `return` statement under a defer is lowered; a `?` inside
        an operand is one this serves."""
        return self._exits(0)

    def _own(self, name: str, span, live: bool = True):
        """`name`, an owned local, is declared here and lives to the end of
        the block being lowered: `live`, with a value."""
        flag = self.rw.flags[name]
        self.emit(self.rw.set_flag(flag, live, span))
        parts = self.rw.part_flags.get(name, {})
        for part in parts.values():
            self.emit(self.rw.set_flag(part, True, span))
        self.defer_scopes[-1].append(self._hold(_Owned(name, self.owned[name], span, flag, dict(parts))))

    def _hold(self, owned: _Owned) -> _Owned:
        """Note `owned` as a value the future may hold where it suspends."""
        self.held.setdefault(owned.flag or owned.place, owned)
        return owned

    def _declares_owned(self, node) -> bool:
        """Does `node` declare a local the future owns in a block of its
        own: an `if` or a `match` that is a statement or a statement's whole
        value, a `while` or an `unsafe` block?  Such a block is lowered, so
        its exits drop the local.  Told by declarations alone (the flags), as
        the future's layout is: lowering a `match` may add its scrutinee's
        field."""
        held = self.gen.flags
        if isinstance(node, (rast.LetStmt, rast.VarStmt, rast.AssignStmt, rast.ReturnStmt)):
            return isinstance(node.value, (rast.If, rast.Match)) and self._declares_owned(node.value)
        if isinstance(node, rast.Block):
            return (any(isinstance(s, (rast.LetStmt, rast.VarStmt)) and s.name in held
                        or self._declares_owned(s) for s in node.stmts)
                    or isinstance(node.expr, (rast.If, rast.Match)) and self._declares_owned(node.expr))
        if isinstance(node, rast.ExprStmt):
            return isinstance(node.expr, (rast.If, rast.Match)) and self._declares_owned(node.expr)
        if isinstance(node, rast.If):
            return (self._declares_owned(node.then_block)
                    or node.else_block is not None and self._declares_owned(node.else_block))
        if isinstance(node, rast.Match):
            # A match whose scrutinee's field could not be typed stays whole.
            return (any(isinstance(arm.body, rast.Block) and self._declares_owned(arm.body) for arm in node.arms)
                    and (not any(_pattern_names(arm.pattern) for arm in node.arms)
                         or self._scrutinee_type(node) is not None))
        if isinstance(node, (rast.WhileStmt, rast.UnsafeBlock)):
            return self._declares_owned(node.body)
        return False

    def _scrutinee_type(self, m: rast.Match) -> Optional[rast.Type]:
        """The type of `m`'s scrutinee as the future's field for it holds it:
        a match of a borrowed place (`match @&place`, `match @place`) is the
        reference to the place, whose type the declarations tell
        (receiver_type)."""
        locals_ = self.gen._locals()
        scrut = _ungroup(m.expr)
        if m.lends_payload or (isinstance(scrut, rast.UnaryOp) and scrut.op == '@'):
            place = receiver_type(scrut.operand, locals_, self.gen.fn_sigs)
            if place is not None:
                return rast.RefType(span=m.expr.span, inner=copy.deepcopy(place),
                                    mutable=m.lends_payload)
            if m.lends_payload:
                return None
        inf = AsyncAnalyzer(self.gen.fn_sigs)
        inf.current_locals = locals_
        return inf._infer_type(_ungroup(m.expr))

    def _matched(self, m: rast.Match, slot: str) -> rast.Expr:
        """What a state of `m` matches: the scrutinee's field `slot`, or for
        a lending match the place that field refers to, lent again."""
        field = self.rw.self_field(slot, m.span)
        if not m.lends_payload:
            return field
        place = rast.UnaryOp(span=m.expr.span, op='*', operand=field)
        return rast.UnaryOp(span=m.expr.span, op=m.expr.op, operand=place)

    def _borrows_enum(self, m: rast.Match, ty: rast.Type) -> bool:
        """`m`, whose scrutinee is of type `ty`, matches an enum it borrows
        and binds copies of its payloads (`match @place`, `match r`)."""
        if m.lends_payload or not isinstance(ty, (rast.RefType, rast.PtrType)):
            return False
        name = _receiver_type_name(ty, getattr(self.gen.fn_sigs, 'aliases', {}))
        if name is None:
            return False
        enums = getattr(self.gen.fn_sigs, 'enums', {})
        family = name.split('$', 1)[0]
        return name in enums or family in enums or family in BUILTIN_ENUM_VARIANTS

    def _place_bindings(self, m: rast.Match, arm: int, ty: rast.Type,
                        bound: Dict[str, rast.Type]) -> Dict[str, _ArmPlace]:
        """What arm number `arm` of `m` binds of the enum `ty` refers to."""
        pattern = m.arms[arm].pattern
        whole = {}
        if isinstance(pattern, rast.IdentPattern):
            if _variant_fields(ty, pattern.name, self.gen.fn_sigs) is not None:
                return {}   # a unit variant: it binds nothing
            whole[pattern.name] = ty.inner
        return {n: _ArmPlace(f"{n}$at", Matched(m.arms[arm], m.expr),
                             self.gen._move_only(whole.get(n) or bound.get(n)))
                for n in _pattern_names(pattern)}

    def _arm_in_place(self, m: rast.Match, slot: str, arm: int, body: List[rast.Stmt],
                      names: Dict[str, str]) -> List[rast.Stmt]:
        """`body`, a state of `m`'s arm number `arm`, where each of `names`
        is also bound, as what it maps to, to an `@&` of the payload in the
        place the field `slot` refers to.  The arm is taken untested, as a
        lending match's is (_arm_states)."""
        if not names:
            return body
        lending = copy.copy(m)
        lending.arms = [replace(a, pattern=_renamed_pattern(a.pattern, names)) if j == arm else a
                        for j, a in enumerate(m.arms)]
        place = rast.UnaryOp(span=m.expr.span, op='*', operand=self.rw.self_field(slot, m.span))
        again = self._rematch(lending, rast.UnaryOp(span=m.expr.span, op='@&', operand=place),
                              lambda j: body if j == arm else [])
        again.expr.takes_arm = arm
        return [again]

    def _arm_states(self, m: rast.Match, slot: str, arm: int, body: List[rast.Stmt]) -> rast.Stmt:
        """`body`, a state of `m`'s arm number `arm`, inside the match that
        binds the arm's names.

        A copied scrutinee is the future's own: matched again, the same arm
        is taken.  A lent place is the caller's, and the arm may write it:
        one that is done with its payload gives the place another variant and
        goes on.  Its later states take the arm untested (`takes_arm`), and
        bind its names where they were, as the one match of an ordinary fn
        leaves them."""
        again = self._rematch(m, self._matched(m, slot), lambda j: body if j == arm else [])
        if m.lends_payload:
            again.expr.takes_arm = arm
        return again

    def _lower_return_tail(self, tail: rast.Expr, loop: Optional[_Loop]):
        """The body's (or a block's) tail value when a `defer` is active: the
        value is evaluated and stored, then the defers run, then Ready."""
        if self.gen.fn_def.ret_type is not None:
            self.lower_value(tail, ('result', tail.span), loop)
        else:
            self.lower_value(tail, None, loop)
        if self.cur is not None:
            self._close(self.abi.finish(self.span), self.abi.answer_ready(tail.span, self._exits(0)))

    def _add_field(self, name: str, ty: rast.Type) -> str:
        self.extra_fields.append((name, ty))
        self.rw.fields.add(name)
        return name

    def _add_awaited(self, k: int, symbol: str, span) -> rast.Field:
        """The place of await `k`'s child, a future of the async fn `symbol`."""
        if not self.awaited:
            self._add_field(AWAITED_FIELD, self.gen._make_named_type(awaited_type_name(self.gen.symbol)))
        name = f"__future_{k}"
        self.awaited.append((name, self.gen._make_named_type(future_type_name(symbol))))
        return self.rw.awaited_field(name, span)

    # -- statements --------------------------------------------------------

    def lower_body(self, body: rast.Block):
        self.cur = self.new_block()  # state 0
        # The function body is a block like any other: a defer in it runs at
        # its exits, which include the tail's Ready.
        self._lower_block(body, None, ('return',))

    def _lower_block(self, block: rast.Block, loop: Optional[_Loop], dest):
        """A whole block: its statements, its tail value into `dest`, then its
        fall-through defers.  A tail going to `return` stores its value before
        the defers run, and then leaves every enclosing block's defers to run:
        the fn's Ready."""

        self.defer_scopes.append([])
        if not self.blocks[0] and len(self.defer_scopes) == 1:
            # The fn's own block: an owned param is its first local.
            for param in self.gen.fn_def.params:
                if param.name in self.owned:
                    self._own(param.name, param.span)
        self._lower_stmts(block.stmts, loop)
        if block.expr is not None:
            if dest == ('return',) and any(self.defer_scopes):
                self._lower_return_tail(block.expr, loop)
            else:
                self.lower_value(block.expr, dest, loop)
        elif dest == ('return',) and self.cur is not None:
            self.ret(None, block.span)  # leaves the fn: every defer runs
        if self.cur is not None:
            self._run_exit_defers(len(self.defer_scopes) - 1)
        self.defer_scopes.pop()

    def _lower_stmts(self, stmts: List[rast.Stmt], loop: Optional[_Loop]):
        for stmt in stmts:
            self.lower_stmt(stmt, loop)

    def _needs_lowering(self, node, loop: Optional[_Loop]) -> bool:
        if _has_await(node) or (loop is not None and _escaping_jump(node) is not None):
            return True
        if self.gen.flags and self._declares_owned(node):
            return True
        if not _has_return(node):
            return False
        # A `return` runs every active defer, which the emitter can't see
        # across states: lower the statement that holds it.  A `defer` of
        # its own runs before what the future drops at that `return`: kept
        # whole, the emitter would run it after (_leaving).
        return self._has_active_defers() or (any(self.defer_scopes) and _has_defer(node))

    def lower_stmt(self, stmt: rast.Stmt, loop: Optional[_Loop]):
        if isinstance(stmt, rast.DeferStmt):
            # Nothing runs at the `defer`: its body runs at each exit of this
            # block, which _run_exit_defers places on every edge.
            jump = _first_await(stmt.body)
            if jump is not None:
                raise AsyncLoweringError(
                    "`await` inside a `defer` in an async fn is not supported yet (AGAST #4013)",
                    jump.span)
            self.defer_scopes[-1].append(stmt)
            return
        if not self._needs_lowering(stmt, loop):
            self.emit(self.rw.rewrite(stmt))
            if isinstance(stmt, rast.ReturnStmt):
                self.closed.add(self._at())
                self.cur = None
            elif isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.name in self.owned:
                self._own(stmt.name, stmt.span, live=stmt.value is not None)
            return

        if isinstance(stmt, (rast.LetStmt, rast.VarStmt)) and stmt.name == DISCARD:
            self.lower_value(stmt.value, ('discard', stmt), loop)
        elif isinstance(stmt, (rast.LetStmt, rast.VarStmt)):
            self.lower_value(stmt.value, ('field', stmt.name, stmt.span, stmt.name), loop)
            if stmt.name in self.owned and self.cur is not None:
                self._own(stmt.name, stmt.span)
        elif isinstance(stmt, rast.AssignStmt):
            target = self.hoist(stmt.target)
            self.rw.mark_part(stmt.target, target)
            self.lower_value(stmt.value, ('assign', stmt, target), loop)
        elif isinstance(stmt, rast.ReturnStmt):
            if stmt.value is None:
                self.ret(None, stmt.span)
            else:
                self.lower_value(stmt.value, ('return',), loop)
        elif isinstance(stmt, rast.ExprStmt):
            self.lower_value(stmt.expr, None, loop)
        elif isinstance(stmt, rast.WhileStmt):
            self._lower_while(stmt)
        elif isinstance(stmt, rast.BreakStmt):
            self._run_exit_defers(loop.scope)
            self.goto(loop.exit)
        elif isinstance(stmt, rast.ContinueStmt):
            self._run_exit_defers(loop.scope)
            self.goto(loop.head)
        elif isinstance(stmt, rast.UnsafeBlock):
            self.lower_value(stmt.body, None, loop)
        elif isinstance(stmt, rast.ForStmt):
            self._lower_for(stmt)
        else:
            raise _unplaced("this statement", self._culprit(stmt))

    def _culprit(self, node) -> Optional[rast.Span]:
        found = _first_await(node) or _escaping_jump(node) or node
        return found.span

    def _lower_while(self, stmt: rast.WhileStmt):
        head = self.new_block()
        self.goto(head)
        self.cur = head
        cond = self.hoist(stmt.cond)  # its awaits re-run on every pass
        body, exit_b = self.new_block(), self.new_block()
        self.branch(cond, body, exit_b)
        self.cur = body
        # `break` / `continue` leave the body block: its defers run from there.
        self._lower_block(stmt.body, _Loop(head, exit_b, len(self.defer_scopes)), None)
        if self.cur is not None:
            self.goto(head)
        self.cur = exit_b

    def _for_type(self, rng: rast.Range) -> Optional[rast.Type]:
        """An awaiting `for`'s var's type: its start's, unless that is a bare
        literal (`0..n`) or untold; then its end's.  ritz1's al_for_type."""
        inf = AsyncAnalyzer(self.gen.fn_sigs)
        inf.current_locals = self.gen._locals()
        start, end = _ungroup(rng.start), _ungroup(rng.end)
        ty = None if _untyped_int_literal(start) else inf._infer_type(start)
        return ty if ty is not None else inf._infer_type(end)

    def _lower_for(self, stmt: rast.ForStmt):
        """`for v in a..b` (AGAST #4188): `v` and the end are future fields,
        `__for_K` and `__for_end_K`, the end evaluated once; then a `while
        __for_K < __for_end_K` whose `continue` goes to the increment."""
        rng = _range_of(stmt.iter)
        if rng is None:
            raise _unplaced("a `for` over an iterable", self._culprit(stmt))
        ty = self._for_type(rng)
        if ty is None:
            raise AsyncLoweringError(
                f"cannot infer the type of `{stmt.var}`, which `{self.gen.fn_def.name}`'s future holds "
                f"across an `await`: cast a bound of its range (`0..(n as i64)`)", stmt.span)
        k = self.n_fors
        self.n_fors += 1
        var = self._add_field(f"__for_{k}", ty)
        end = self._add_field(f"__for_end_{k}", ty)
        self.emit(rast.AssignStmt(span=stmt.span, target=self.rw.self_field(var, stmt.span),
                                  value=self.hoist(rng.start)))
        self.emit(rast.AssignStmt(span=stmt.span, target=self.rw.self_field(end, stmt.span),
                                  value=self.hoist(rng.end)))
        head = self.new_block()
        self.goto(head)
        self.cur = head
        cond = rast.BinOp(span=stmt.span, op='<=' if rng.inclusive else '<',
                          left=self.rw.self_field(var, stmt.span), right=self.rw.self_field(end, stmt.span))
        body, incr, exit_b = self.new_block(), self.new_block(), self.new_block()
        self.branch(cond, body, exit_b)
        self.cur = body
        # A nested `for` can't reuse the name, so no outer rename is hidden.
        self.rw.renames[stmt.var] = var
        loop = _Loop(incr, exit_b, len(self.defer_scopes))
        self._lower_block(stmt.body, loop, None)
        del self.rw.renames[stmt.var]
        if self.cur is not None:
            self.goto(incr)
        self.cur = incr
        self.emit(rast.AssignStmt(span=stmt.span, target=self.rw.self_field(var, stmt.span), value=rast.BinOp(
            span=stmt.span, op='+', left=self.rw.self_field(var, stmt.span),
            right=rast.IntLit(span=stmt.span, value=1))))
        self.goto(head)
        self.cur = exit_b

    # -- values ------------------------------------------------------------

    def lower_value(self, expr: rast.Expr, dest, loop: Optional[_Loop]):
        """Evaluate `expr` into `dest`: None (discarded), ('return',),
        ('result', span) (a Ready's value, before its defers and finish),
        ('field', local, span), ('discard', stmt) (a `let _`'s) or
        ('assign', stmt, target)."""
        while isinstance(expr, rast.Grouped):
            expr = expr.expr
        if not self._needs_lowering(expr, loop):
            if never_completes(expr):
                # A value emitted whole that never gets past its `return`
                # (an `Err(e) => return Err(e)` arm beside one that awaits)
                # gives `dest` nothing, and is Ready: no jump may follow it.
                self.deliver(self.rw.rewrite(expr), None)
                if self.cur is not None:
                    self.closed.add(self.cur)
                    self.cur = None
            else:
                self.deliver(self.rw.rewrite(expr), dest)
        elif isinstance(expr, rast.If):
            cond = self.hoist(expr.cond)
            then_b, else_b, join = self.new_block(), self.new_block(), self.new_block()
            self.branch(cond, then_b, else_b)
            self.cur = then_b
            self.lower_value(expr.then_block, dest, loop)
            if self.cur is not None:
                self.goto(join)
            self.cur = else_b
            if expr.else_block is not None:
                self.lower_value(expr.else_block, dest, loop)
            if self.cur is not None:
                self.goto(join)
            self.cur = join
        elif isinstance(expr, rast.Block):
            self._lower_block(expr, loop, dest)
        elif isinstance(expr, rast.Match) and any(self._needs_lowering(arm.body, loop) for arm in expr.arms):
            self._lower_match(expr, dest, loop)
        elif isinstance(expr, rast.BreakExpr) and loop is not None:
            self._run_exit_defers(loop.scope)
            self.goto(loop.exit)  # an arm's `break`
        elif isinstance(expr, rast.ContinueExpr) and loop is not None:
            self._run_exit_defers(loop.scope)
            self.goto(loop.head)
        elif isinstance(expr, rast.Await):
            self.lower_await(expr, dest)
        elif isinstance(expr, rast.ReturnExpr):
            # An arm's `return` (`Err(e) => return Err(e)`, a lowered `?`'s)
            # under an active defer: Ready, as a `return`
            # statement is, through the defers.
            if expr.value is None:
                self.ret(None, expr.span)
            else:
                self.lower_value(expr.value, ('return',), loop)
        elif not _has_await(expr) and _escaping_jump(expr) is not None:
            # A jump out of the loop, from an operand (`1 + if c ...`), where
            # it can't be a state edge.
            raise AsyncLoweringError(
                "`break` / `continue` inside an expression of an async fn's loop that awaits "
                "is not supported yet (AGAST #4013)", _escaping_jump(expr).span)
        else:
            # Its awaits in states; a `return` inside it (an operand's `?`,
            # under a defer) is Ready where it stands (_leaving).
            self.deliver(self.hoist(expr), dest)

    def _rematch(self, m: rast.Match, scrut: rast.Expr, bodies, owns: bool = False) -> rast.Stmt:
        """`m`'s arms over `scrut`, arm j running `bodies(j)`: the same
        patterns, so the same arm is taken and the match stays exhaustive.
        `owns`: this match is the one that takes a scrutinee `m` owns.  A
        match of the scrutinee's field only reads it, each time it runs: one
        that owned it would drop what its arm leaves, once for every state."""
        new = copy.copy(m)
        new.expr = scrut
        if not owns:
            new.owns_scrutinee = None
        new.arms = [rast.MatchArm(span=arm.span, pattern=arm.pattern, guard=None,
                                  body=rast.Block(span=arm.span, stmts=bodies(j), expr=None))
                    for j, arm in enumerate(m.arms)]
        return rast.ExprStmt(span=m.span, expr=new)

    def _lower_match(self, m: rast.Match, dest, loop: Optional[_Loop]):
        """A `match` whose arms await, or jump out of the loop (AGAST #4189):
        each arm is a state, entered by matching the scrutinee once.

        An arm's names are bound by the match, which a later state of the arm
        doesn't run.  When an arm binds one, the scrutinee is a future field,
        `__match_K`, and each of that arm's states runs inside a match of it
        over the same patterns (a pattern binds no `mut` name, and has no
        guard, so the same arm is taken with the same values):

            __match_K = scrutinee
            match __match_K { p0 => -> A0, p1 => -> A1 }
          A1: match __match_K { p0 => {}, p1 => { ...A1's statements } }

        A lending match (`match @&place`) binds references into the place,
        not copies: the future keeps the borrow, `__match_K = @&place`, and
        each state matches `@&*__match_K`, the place lent again, taking its
        arm untested (_arm_states).

        A match of a borrowed enum (`match @place`, `match r`) binds copies,
        taken as the arm starts, and `@c` is the payload in the place until
        the arm writes it.  The future keeps both, the borrow in `__match_K`
        and a copy of the enum, `__copy_K`, which each state matches.  The
        copy owns nothing, so a move-only payload is read in the place.

        A scrutinee the match owns (the move checker's `owns_scrutinee`) is
        the arm's to drop: `__live_match_K` is set with it, cleared where the
        arm moves a name it binds, and the arm's exits drop the scrutinee if
        it is still set.  An arm that binds nothing drops it as it begins.
        The flag is a field whenever the scrutinee's type is move-only, owned
        or not: the future's layout is told by declarations alone."""
        names = [_pattern_names(arm.pattern) for arm in m.arms]
        typer = AsyncAnalyzer(self.gen.fn_sigs)
        typer.current_locals = self.gen._locals()
        bound = arm_binding_types(m, typer.current_locals, self.gen.fn_sigs, typer._infer_type)
        scrut = self.hoist(m.expr)
        slot = live = None
        owned = getattr(m, 'owns_scrutinee', None)
        if any(names):
            ty = self._scrutinee_type(m)
            if ty is None:
                refusal = lent_place_untyped if m.lends_payload else scrutinee_untyped
                raise AsyncLoweringError(refusal(self.gen.fn_def.name), m.expr.span)
            slot = self._add_field(f"__match_{self.n_matches}", ty)
            if self.gen._move_only(ty):
                live = self._add_field(f"__live_match_{self.n_matches}", self._bool())
            self.n_matches += 1
            self.emit(rast.AssignStmt(span=m.span, target=self.rw.self_field(slot, m.span), value=scrut))
            matched = slot
            borrows = self._borrows_enum(m, ty)
            if borrows:
                matched = self._add_field(f"__copy_{self.n_matches - 1}", copy.deepcopy(ty.inner))
                self.emit(rast.AssignStmt(
                    span=m.span, target=self.rw.self_field(matched, m.span),
                    value=rast.UnaryOp(span=m.expr.span, op='*', operand=self.rw.self_field(slot, m.span))))
            scrut = self._matched(m, matched)
            if owned is None:
                live = None
            if live is not None:
                self.emit(self.rw.set_flag(live, True, m.span))
        entries = [self.new_block() for _ in m.arms]
        join = self.new_block()
        self._close(self._rematch(m, scrut, lambda j: [self._set_state(entries[j])], owns=slot is None),
                    rast.ContinueStmt(span=self.span))
        for i, arm in enumerate(m.arms):
            first = len(self.blocks)
            self.cur = entries[i]
            held = self._hold(_Owned(slot, ty, arm.span, live)) if live is not None else None
            outer_flags = dict(self.rw.arm_flags)
            if held is not None and names[i]:
                self.defer_scopes.append([held])
                self.rw.arm_flags.update((n, live) for n in names[i])
            elif held is not None:
                # An arm that binds nothing can't reach the scrutinee.
                self.emit(self._drop(held))
            # The arm's names are its own, not a field or a `for` var.
            hidden = names[i] & self.rw.fields
            self.rw.fields -= hidden
            renamed = {n: self.rw.renames.pop(n) for n in names[i] if n in self.rw.renames}
            outer_places, outer_placed = self.rw.arm_places, self.rw.placed
            if names[i] and borrows:
                self.rw.arm_places = {**outer_places, **self._place_bindings(m, i, ty, bound[i])}
            self.rw.placed = set()
            try:
                with _bound(self.gen.arm_types, bound[i]):
                    self.lower_value(arm.body, dest, loop)
                at = {n: self.rw.arm_places[n].ref for n in self.rw.placed & names[i]}
            finally:
                self.rw.arm_places = outer_places
                self.rw.placed = outer_placed | (self.rw.placed - names[i])
                self.rw.fields |= hidden
                self.rw.renames.update(renamed)
            if held is not None and names[i]:
                if self.cur is not None:
                    self.parting.append(self._drop(held))
                self.defer_scopes.pop()
                self.rw.arm_flags = outer_flags
            if self.cur is not None:
                self.goto(join)
            if names[i]:
                # A nested match's states are wrapped already: this match
                # goes around, so its names are in scope there too.
                for b in [entries[i]] + list(range(first, len(self.blocks))):
                    body = [self._arm_states(m, matched, i, self.blocks[b])]
                    self.blocks[b] = self._arm_in_place(m, slot, i, body, at)
        self.cur = join

    def deliver(self, value: rast.Expr, dest):
        if dest is None:
            # A value nobody reads: keep it only for its effects.
            if not isinstance(value, (rast.IntLit, rast.Field, rast.Ident)):
                self.emit(rast.ExprStmt(span=value.span, expr=value))
        elif dest[0] == 'return':
            self.ret(value, value.span)
        elif dest[0] == 'result':
            # A Ready's value store on its own: the defers run after it, so
            # the finish and return true come later.
            self.emit(rast.AssignStmt(span=dest[1], target=self.rw.result(dest[1]), value=value,
                                      lowered_return=self.abi.fn_name))
        elif dest[0] == 'discard':
            let = copy.copy(dest[1])
            let.value = value
            self.emit(_discarding(let))
        elif dest[0] == 'field':
            _, name, span, *let = dest
            self.emit(rast.AssignStmt(span=span, target=self.rw.self_field(name, span), value=value,
                                      lowered_let=let[0] if let else None))
        else:
            _, stmt, target = dest
            new = copy.copy(stmt)
            new.target, new.value = target, value
            live = self.rw.live_flag(stmt)
            if live is not None:
                new.live_flag = live
                self.rw.mark_whole(stmt, new)
            self.emit(new)

    def hoist(self, expr: rast.Expr) -> rast.Expr:
        """Drive each await in `expr` in its own state, in evaluation order,
        storing its result; then `expr` rewritten to read the results."""
        self._hoist(expr, None)
        return self.rw.rewrite(expr)

    def _hoist(self, node, under: Optional[str]):
        if isinstance(node, rast.Await):
            if under is not None:
                raise _unplaced(under, node.span)
            # An await in the awaited expression runs first.
            k, ty = self.n_awaits, self.gen._await_type(node)
            tmp = self._add_field(f"__await_result_{k}", ty)
            self.lower_await(node, ('field', tmp, node.span))
            self.rw.await_results[id(node)] = tmp
            if getattr(node, 'drop_temp', None) is not None:
                local = f"__awaited_{k}"
                self.rw.await_locals[id(node)] = local
                self._unbound[local] = (tmp, ty, node.span)
                # A part moved out of it (`(await f()).a`) is moved out of
                # the local: the poll keeps a flag for that path.
                self.gen.await_moves |= {(local, path) for path in getattr(node, 'temp_moved', None) or ()}
            return
        if isinstance(node, rast.If):
            if under is None and node.else_block is not None and _has_await(node):
                self._if_value(node)
                return
            self._hoist(node.cond, under)
            for arm in (node.then_block, node.else_block):
                if arm is not None:
                    self._hoist(arm, under or "an `if` inside an expression")
            return
        if isinstance(node, rast.Match):
            self._hoist(node.expr, under)
            for arm in node.arms:
                self._hoist(arm, under or "a `match` inside an expression")
            return
        if isinstance(node, rast.BinOp) and node.op in ('&&', '||', 'and', 'or'):
            if under is None and _has_await(node.right):
                self._short_circuit(node)
                return
        if isinstance(node, rast.MethodCall) and node.method == 'unwrap_or':
            # Its default runs only on None / Err; an await there has no state.
            self._hoist(node.expr, under)
            for arg in node.args:
                self._hoist(arg, under or "the default of an `unwrap_or`")
            return
        if isinstance(node, rast.Block):
            under = under or "a block inside an expression"
        for child in _child_nodes(node):
            self._hoist(child, under)

    def _short_circuit(self, node: rast.BinOp):
        """`l && r` / `l || r` whose `r` awaits (AGAST #4013): `r`, and its
        awaits, run only when `l` doesn't decide the value.

            __short_K = l
            if __short_K { -> R } else { -> J }    # `||`: the arms swap
          R: __short_K = r                         # r's awaits in states
          J: ... the expression reads __short_K"""
        self._hoist(node.left, None)
        link = rast.next_chain_link(node)
        if link is not None:
            self._split_chain(node.left, link)
        tmp = self._add_field(f"__short_{self.n_shorts}", self.gen._make_named_type('bool'))
        self.n_shorts += 1
        self.emit(rast.AssignStmt(span=node.span, target=self.rw.self_field(tmp, node.span),
                                  value=self.rw.rewrite(node.left)))
        rhs, join = self.new_block(), self.new_block()
        known = self.rw.self_field(tmp, self.span)
        if node.op in ('&&', 'and'):
            self.branch(known, rhs, join)
        else:
            self.branch(known, join, rhs)
        self.cur = rhs
        self.emit(rast.AssignStmt(span=node.span, target=self.rw.self_field(tmp, node.span),
                                  value=self.hoist(node.right)))
        self.goto(join)
        self.cur = join
        self.rw.await_results[id(node)] = tmp

    def _split_chain(self, first: rast.BinOp, link: rast.BinOp):
        """`link` runs in a later state than `first`, so the operand they
        share is kept in a field.  `first`'s other operand is too: it runs
        before the shared one.  ritz1's al_split_chain."""
        self.rw.split_links.add(id(link))
        for operand in (first.left, first.right):
            self._keep_operand(operand)
        kept = self.rw.await_results.get(id(first.right))
        if kept is not None:
            self.rw.await_results[id(link.left)] = kept

    def _keep_operand(self, operand: rast.Expr):
        """`__chain_K = operand`, which every later read of it reads."""
        if _literal_only(operand) or id(operand) in self.rw.await_results:
            return
        ty = self._value_type(operand)
        if ty is None:
            raise AsyncLoweringError(
                f"cannot infer the type of the comparison chain's operand, which "
                f"`{self.gen.fn_def.name}`'s future holds across an `await`: bind it to a typed "
                f"`let` first", operand.span)
        tmp = self._add_field(f"__chain_{self.n_chains}", ty)
        self.n_chains += 1
        self.emit(rast.AssignStmt(span=operand.span, target=self.rw.self_field(tmp, operand.span),
                                  value=self.rw.rewrite(operand)))
        self.rw.await_results[id(operand)] = tmp

    def _value_type(self, node: rast.Expr) -> Optional[rast.Type]:
        typer = _IfTyper(self.gen.fn_sigs)
        typer.current_locals = self.gen._locals()
        return typer._infer_type(node)

    def _if_value(self, node: rast.If):
        """A value `if` that is an operand and awaits (AGAST #4190): each arm
        runs in states of its own, its awaits only when it is taken, and
        writes the value to a field the expression reads.  #4013's
        _short_circuit, with two arms.

            if c { -> T } else { -> E }    # c's awaits first
          T: __if_K = then-value           # its awaits in states
          E: __if_K = else-value
          J: ... the expression reads __if_K"""
        jump = _escaping_jump(node)
        if jump is not None:
            # An arm's `break` would leave the dispatch loop, not the user's.
            raise AsyncLoweringError(
                "`break` / `continue` inside an expression of an async fn's loop that awaits "
                "is not supported yet (AGAST #4013)", jump.span)
        ty = self._value_type(node)
        if ty is None:
            raise AsyncLoweringError(
                f"cannot infer the type of the `if`'s value, which `{self.gen.fn_def.name}`'s future holds "
                f"across an `await`: cast an arm (`x as i32`)", node.span)
        self._hoist(node.cond, None)
        tmp = self._add_field(f"__if_{self.n_ifs}", ty)
        self.n_ifs += 1
        then_b, else_b, join = self.new_block(), self.new_block(), self.new_block()
        self.branch(self.rw.rewrite(node.cond), then_b, else_b)
        for entry, arm in ((then_b, node.then_block), (else_b, node.else_block)):
            self.cur = entry
            self.lower_value(arm, ('field', tmp, node.span), None)
            if self.cur is not None:
                self.goto(join)
        self.cur = join
        self.rw.await_results[id(node)] = tmp

    def lower_await(self, aw: rast.Await, dest):
        """`await inner` into `dest`: a resume point.

        An async fn's call builds its future into a field once; the resume
        state polls it until it answers true (LARB R78), so a Pending one is
        polled again on the next poll, not rebuilt, and then reads its
        `__result`.  Any other awaited expression is a hand-written poll
        source, evaluated again at each poll until it is not -1."""
        k = self.n_awaits
        self.n_awaits += 1
        inner = aw.expr
        while isinstance(inner, rast.Grouped):
            inner = inner.expr
        held = self.gen._held_future(inner)
        if held is not None:
            # A held future (LARB R79): polled where it is, not rebuilt.  A
            # finished one answers true at once, and is only read.
            self._resume_on(held[0], held[1].name, self.hoist(inner), aw, dest)
            return
        method = self.gen._async_method(inner)
        if method is not None:
            # `recv.m(args)` stays a method call, so the receiver is lent as
            # any method call lends it; what it builds is `m`'s future.
            symbol, decl = method
            fut = self._add_awaited(k, symbol, self.span)
            with self.rw.taking(inner):
                recv = self.hoist(inner.expr)
                args = [self.hoist(a) for a in inner.args]
            self.emit(_building(rast.AssignStmt(
                span=aw.span, target=copy.deepcopy(fut),
                value=_taking_as(inner, rast.MethodCall(
                    span=inner.span, expr=recv, method=inner.method, args=args,
                    name_span=inner.name_span)))))
            self._resume_on(symbol, decl.name, fut, aw, dest, built=True)
            return
        if self.gen._is_async_call(inner):
            fn_name = inner.func.name
            fut = self._add_awaited(k, fn_name, self.span)
            with self.rw.taking(inner):
                args = [self.hoist(a) for a in inner.args]
            # The call keeps its source spans: it is the user's call of `foo`,
            # so a private `foo` of another file is refused here, at `foo`
            # (LARB R45a).  `foo$poll` is the compiler's own call.
            # The build takes the await's span: the emitter locates code per
            # statement, and a call with no !dbg location makes LLVM strip
            # the module's debug info.  The resume state is emitted
            # next, so `foo$poll` inherits the location.
            self.emit(_building(rast.AssignStmt(
                span=aw.span, target=copy.deepcopy(fut),
                value=_taking_as(inner, rast.Call(
                    span=inner.span, func=rast.Ident(span=inner.func.span, name=fn_name), args=args)))))
            self._resume_on(fn_name, fn_name, fut, aw, dest, built=True)
            return
        source_type, _ = self.gen._poll_source(inner, aw)
        answer = f"__poll_{k}"
        polled = self.hoist(inner)
        resume = self.new_block()
        self.goto(resume)
        self.cur = resume
        # The await's span locates the poll source's call.
        self.emit(rast.LetStmt(span=aw.span, name=answer,
                               type=copy.deepcopy(source_type), value=polled))
        self.emit(rast.ExprStmt(span=self.span, expr=rast.If(
            span=self.span, cond=self.abi.expr_is_pending(rast.Ident(span=self.span, name=answer)),
            then_block=rast.Block(span=self.span, stmts=[self.abi.pending()], expr=None), else_block=None)))
        if dest is None:
            # Nobody takes the value: the answer keeps it, and drops it
            # where this state's block is left.
            return
        # The value moves on to `dest`, so the answer no longer owns it:
        # dropped there too, it would be freed under its new owner.
        taken = rast.Ident(span=self.span, name=answer)
        taken.moves_binding = True
        self.deliver(self.abi.expr_value(taken), dest)

    def _hold_future(self, fut: rast.Field, symbol: str, span, resume: int):
        """The future an await built at `fut`: one dropped while it waits
        drops it.  It waits in the state `resume` and no other, so that state
        is its flag: in any other the place holds nothing, or another child."""
        self._hold(_Owned(fut.field, self.gen._make_named_type(future_type_name(symbol)), span, None,
                          waits_in=resume))

    def _resume_on(self, symbol: str, fn_name: str, fut: rast.Expr, aw: rast.Await, dest,
                   built: bool = False):
        """A resume state polling the future of the async fn `symbol` (shown
        as `fn_name`), the place `fut`, until true (Pending until then), then
        `fut.__result` into `dest`.  `built`: the await built the future, so
        nothing else can read its result; one nobody takes is dropped here.
        A future kept in a local keeps its result, which `await` reads."""
        polled = rast.Call(span=self.span, func=rast.Ident(span=self.span, name=poll_fn_name(symbol)),
                           args=[rast.UnaryOp(span=self.span, op='@', operand=fut)])
        resume = self.new_block()
        if built:
            self._hold_future(fut, symbol, aw.span, resume)
        self.goto(resume)
        self.cur = resume
        self.emit(rast.ExprStmt(span=self.span, expr=rast.If(
            span=self.span, cond=self.abi.not_ready(polled),
            then_block=rast.Block(span=self.span, stmts=[self.abi.pending()], expr=None), else_block=None)))
        if self.gen._async_ret_type(symbol) is None:
            # A unit fn's future has no result to deliver.
            if dest is None:
                return
            if dest == ('return',) and self.rw.unit:
                self.ret(None, aw.span)
                return
            raise AsyncLoweringError(f"`await {fn_name}(..)` has no value: `{fn_name}` is a unit async fn",
                                     aw.span)
        if dest is None:
            ty = self.gen._async_ret_type(symbol)
            if built and self.gen._move_only(ty):
                self.emit(rast.DropPlace(span=aw.span, place=self.abi.result_field(fut, self.span),
                                         type=copy.deepcopy(ty)))
            return
        self.deliver(self.abi.result_field(fut, self.span), dest)

    # -- the poll body -----------------------------------------------------

    def dispatch(self) -> rast.Block:
        """`while true` over `if (*self).__state == N` for each state."""
        assert not self.parting, "a block's exits were never placed"
        arms = []
        for i, stmts in enumerate(self.blocks):
            if i not in self.closed:
                stmts = stmts + [self.abi.pending()]  # unreachable: nothing jumps here
            arms.append(rast.ExprStmt(span=self.span, expr=rast.If(
                span=self.span,
                cond=rast.BinOp(span=self.span, op='==', left=self.rw.self_field('__state', self.span),
                                right=rast.IntLit(span=self.span, value=i)),
                then_block=rast.Block(span=self.span, stmts=stmts, expr=None), else_block=None)))
        loop = rast.WhileStmt(span=self.span, cond=rast.BoolLit(span=self.span, value=True),
                              body=rast.Block(span=self.span, stmts=arms, expr=None))
        return rast.Block(span=self.span, stmts=[loop], expr=self.abi.unreachable())


class TrueAsyncGenerator:
    """
    Generates the state machine for an async function: its future struct
    (state, params, locals, inner futures), a constructor that stands for the
    fn, and `NAME$poll`, which runs the body from its current state to the
    next Pending await or to its end (Ready).

    When async_functions is provided, recognizes calls to async functions
    and generates proper foo() + foo$poll() sequences.
    """

    def __init__(self, analysis: AsyncFnAnalysis, async_functions: Optional[Set[str]] = None,
                 fn_sigs: Optional[Dict[str, rast.FnDef]] = None, symbol: Optional[str] = None):
        self.analysis = analysis
        # The payload names of the match arms the lowering is inside, typed.
        self.arm_types: Dict[str, rast.Type] = {}
        # Declared fns by name: an awaited async fn's result type (R78).
        self.fn_sigs: Dict[str, rast.FnDef] = fn_sigs if fn_sigs is not None else {}
        self.fn_def = analysis.fn_def
        # What the future and the poll are named after: the fn's name, or
        # for a method its flattened fn name (`Counter_bump..`); a method's
        # constructor keeps the method's own name, in its impl.
        self.symbol = symbol or self.fn_def.name
        self.dummy_span = rast.Span(0, 0, 0, 0)
        # Set of known async function names (for await transformation)
        self.async_functions = async_functions or set()
        self.abi = PollAbi(self.dummy_span, self.fn_def.name)

    def generate(self) -> AsyncStateMachine:
        """Generate the complete state machine."""
        param_names = [p.name for p in self.fn_def.params]
        # Locals live in the future only when there is an await to live across.
        local_fields = ({n for n in self.analysis.cross_await_locals if n not in param_names}
                        if self.analysis.await_points else set())
        rewriter = SimpleBodyTransformer(set(param_names) | local_fields, local_fields, self.abi,
                                         unit=self.fn_def.ret_type is None,
                                         borrows={p.name for p in self.fn_def.params if _is_mut_borrow(p)})
        rewriter.operand_locals = self.analysis.operand_locals
        retype = getattr(self.fn_sigs, 'retype', None)
        if retype is not None:
            rewriter.same_type = lambda old, new: retype(self.fn_def, old, new)

        extra: List[Tuple[str, rast.Type]] = []
        self.owned: Dict[str, rast.Type] = {}
        self.flags: Dict[str, str] = {}
        self.part_flags: Dict[str, Dict[str, str]] = {}
        # The field paths moved out of the poll's locals that hold awaited
        # values (_CfgBuilder._hoist).
        self.await_moves: Set[Tuple[str, str]] = set()
        # What the future holds, each with its live flag, in the order the
        # body declares it; its drop drops the live ones in reverse.
        held: List[_Owned] = []
        awaited: List[Tuple[str, rast.Type]] = []
        if not self.analysis.await_points:
            body = self._straight_body(rewriter)
            num_states = 1
            for p in self._owned_params():
                self.flags[p.name] = f"__live_{p.name}"
                extra.append((self.flags[p.name], rast.NamedType(span=p.span, name='bool')))
                held.append(_Owned(p.name, p.type, p.span, self.flags[p.name]))
        else:
            self.owned, self.flags, self.part_flags = self._owned_locals(local_fields)
            cfg = _CfgBuilder(self, rewriter)
            cfg.lower_body(self.fn_def.body)
            body = cfg.dispatch()
            extra = cfg.extra_fields
            num_states = len(cfg.blocks)
            held = list(cfg.held.values())
            awaited = cfg.awaited

        fields_ = PollAbi.header(self.dummy_span)
        if self.fn_def.ret_type is not None:
            # Where the poll leaves its value (LARB R78).
            fields_.append((PollAbi.RESULT, self.fn_def.ret_type))
        fields_ += [(p.name, _param_field_type(p)) for p in self.fn_def.params]
        for name in sorted(local_fields):
            ty = self.analysis.all_locals.get(name)
            if ty is not None:
                fields_.append((name, ty))
        fields_ += extra
        future_name = future_type_name(self.symbol)
        future_struct = rast.StructDef(span=self.dummy_span, name=future_name, fields=fields_)

        awaited_struct = None
        if awaited:
            awaited_struct = rast.StructDef(span=self.dummy_span, name=awaited_type_name(self.symbol),
                                            fields=awaited, overlaid=True)

        flags = [name for name, _ in extra if name.startswith('__live')]
        return AsyncStateMachine(
            original_fn=self.fn_def,
            future_struct=future_struct,
            awaited_struct=awaited_struct,
            constructor_fn=self._generate_constructor(future_name, flags),
            poll_fn=self._generate_poll_fn(future_name, body),
            num_states=num_states,
            drop_impl=self._generate_drop_impl(future_name, rewriter, held),
        )

    def _generate_drop_impl(self, future_name: str, rw: SimpleBodyTransformer,
                            held: List[_Owned]) -> rast.ImplBlock:
        """`impl Drop for NAME$Future` (LANGUAGE_SPEC §16.5): a future
        dropped before it finishes drops what it holds, once.  With an await,
        that is each value whose live flag is set, the last met first, so the
        locals live at its suspension point go before its params.  A body
        with no await runs whole in its first poll, which takes its params
        and clears their flags: one never polled holds only them.  A
        finished future holds nothing: its poll dropped all of it, and
        `await` takes its result."""
        span = self.dummy_span
        stmts: List[rast.Stmt] = []

        for owned in reversed(held):
            # Located at the value: a drop is a call, which needs a line.
            at = owned.span or self.fn_def.span
            if owned.waits_in is not None:
                place = rw.awaited_field(owned.place, at)
                holds = rast.BinOp(span=at, op='==', left=rw.self_field('__state', at),
                                   right=rast.IntLit(span=at, value=owned.waits_in))
            else:
                place, holds = rw.self_field(owned.place, at), rw.self_field(owned.flag, at)
            gone = rast.DropPlace(span=at, place=place, type=copy.deepcopy(owned.type),
                                  field_flags=_part_places(rw, owned))
            stmts.append(rast.ExprStmt(span=at, expr=rast.If(
                span=at, cond=holds,
                then_block=rast.Block(span=at, stmts=[gone], expr=None), else_block=None)))
        self_param = rast.Param(span=span, name='self', type=rast.PtrType(
            span=span, inner=self._make_named_type(future_name), mutable=True))
        method = rast.FnDef(span=self.fn_def.span, name='drop', params=[self_param], ret_type=None,
                            body=rast.Block(span=span, stmts=stmts, expr=None), is_async=False)
        return rast.ImplBlock(span=span, trait_name='Drop', type_name=future_name, methods=[method],
                              impl_type=self._make_named_type(future_name))

    def _move_only(self, ty: Optional[rast.Type]) -> bool:
        judge = getattr(self.fn_sigs, 'move_only', None)
        return ty is not None and judge is not None and bool(judge(ty))

    def _owned_params(self) -> List[rast.Param]:
        """The params the fn owns: by value, of a move-only type."""
        return [p for p in self.fn_def.params
                if not _is_mut_borrow(p) and self._move_only(p.type)]

    def _owned_locals(self, local_fields: Set[str]) -> Tuple[Dict[str, rast.Type], Dict[str, str],
                                                            Dict[str, Dict[str, str]]]:
        """The locals and by-value params of a move-only type that live in
        the future and that the poll drops (§16.5), by name with their
        types; the live flag of each, a `bool` field of the future; and the
        flag of each part it may move out (_movable_parts), by local and path.

        The flags are told by declarations alone: a module that imports the
        fn lays its future out from the same text, without the move
        checker's word on its body.  So a name declared more than once has
        none (one field serves every declaration, but for one in an operand
        emitted whole, which is the poll's own), and is not dropped."""
        declared: Dict[str, int] = {p.name: 1 for p in self.fn_def.params}
        todo = [self.fn_def.body]
        while todo:
            at = todo.pop()
            if isinstance(at, (rast.LetStmt, rast.VarStmt)):
                declared[at.name] = declared.get(at.name, 0) + 1
            todo.extend(child for child in _child_nodes(at) if id(child) not in self.analysis.operand_locals)
        held = {p.name: p.type for p in self._owned_params()}
        for name in sorted(local_fields):
            ty = self.analysis.all_locals.get(name)
            if self._move_only(ty):
                held[name] = ty
        held = {name: ty for name, ty in held.items() if declared.get(name) == 1}
        parts: Dict[str, Dict[str, str]] = {}
        for name, path in sorted(self._movable_parts(held)):
            parts.setdefault(name, {})[path] = f"__live_{name}${path.replace('.', '$')}"
        return held, {name: f"__live_{name}" for name in held}, parts

    def _movable_parts(self, held: Dict[str, rast.Type]) -> Set[Tuple[str, str]]:
        """Each field path the body names on a `held` local whose type is
        move-only: the parts it may move out, each with a live flag.  Told by
        the text and the declarations, as the layout is: an importer's move
        checker can't see the callees private to the fn's file, so it would
        miss a move into one.  A part never moved keeps its flag set."""
        part_type = getattr(self.fn_sigs, 'part_type', None)
        found: Set[Tuple[str, str]] = set()
        if part_type is None:
            return found
        todo = [self.fn_def.body]
        while todo:
            at = todo.pop()
            todo.extend(_child_nodes(at))
            path = field_path(at) if isinstance(at, rast.Field) else None
            if path is None or path[0] not in held:
                continue
            ty: Optional[rast.Type] = held[path[0]]
            steps = path[1].split('.')
            for i, step in enumerate(steps):
                ty = part_type(ty, step)
                if not self._move_only(ty):
                    break
                found.add((path[0], '.'.join(steps[:i + 1])))
        return found

    def _make_named_type(self, name: str) -> rast.NamedType:
        return rast.NamedType(span=self.dummy_span, name=name)

    def _make_ident(self, name: str) -> rast.Ident:
        return rast.Ident(span=self.dummy_span, name=name)

    def _async_ret_type(self, symbol: str) -> Optional[rast.Type]:
        """An awaited async fn's declared result type; None for a unit fn."""
        fn = getattr(self.fn_sigs, 'by_symbol', {}).get(symbol) or self.fn_sigs.get(symbol)
        if fn is None and symbol == self.symbol:
            fn = self.fn_def
        return fn.ret_type if fn is not None else None

    def _locals(self) -> Dict[str, Optional[rast.Type]]:
        """The fn's params and locals by name, with their types, and the
        names of the match arms being lowered (arm_binding_types)."""
        types = {p.name: p.type for p in self.fn_def.params}
        types.update(self.analysis.all_locals)
        types.update(self.arm_types)
        return types

    def _async_method(self, inner: rast.Expr) -> Optional[Tuple[str, rast.FnDef]]:
        """The async method `inner` calls: its symbol and its declaration."""
        return async_method_of(inner, self._locals(), self.fn_sigs)

    def _await_type(self, aw: rast.Await) -> rast.Type:
        """The type of `aw`'s value: an async fn's declared result type (R78);
        a hand-written poll source's T, of its `Option<T>` (AGAST #4604)."""
        inner = aw.expr
        while isinstance(inner, rast.Grouped):
            inner = inner.expr
        if self._is_async_call(inner):
            ty = self._async_ret_type(inner.func.name)
            if ty is None:
                raise AsyncLoweringError(
                    f"`await {inner.func.name}(..)` has no value: `{inner.func.name}` is a unit async fn", aw.span)
            return ty
        method = self._async_method(inner)
        if method is not None:
            name = method[1].name
            if method[1].ret_type is None:
                raise AsyncLoweringError(
                    f"`await {name}(..)` has no value: `{name}` is a unit async fn", aw.span)
            return method[1].ret_type
        held = self._held_future(inner)
        if held is not None and held[1].ret_type is not None:
            return held[1].ret_type
        return self._poll_source(inner, aw)[1]

    def _poll_source(self, inner: rast.Expr, aw: rast.Await) -> Tuple[rast.Type, rast.Type]:
        """A poll source's `(Option<T>, T)`, from the declared return type of
        the fn or method it calls (AGAST #4604); refused at the await when
        there is none, or it is no `Option` (#4558).  The analyzer has
        refused these already, in source order."""
        return check_poll_source(inner, self._locals(), self.fn_sigs, aw.span)

    def _held_future(self, expr: rast.Expr) -> Optional[Tuple[str, rast.FnDef]]:
        """The async fn whose future the local or param `expr` holds: its
        symbol and its declaration."""
        return held_future_fn(expr, self._locals(), self.fn_sigs)

    def _is_async_call(self, expr: rast.Expr) -> bool:
        """Check if expr is a call to a known async function."""
        if isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident):
            return expr.func.name in self.async_functions
        return False

    def _generate_constructor(self, future_name: str, flags: List[str]) -> rast.FnDef:
        """The fn itself: its future, in state 0 with its params, holding
        only its owned params (their live `flags` set).  Every other field
        is zeroed, as ritz1 builds it: a flag clear, a future it awaits not
        built yet, so a future dropped before its first poll drops only its
        params.  The locals are written before they are read."""
        span = self.fn_def.span
        fut = '__fut'
        parts: List[Tuple[str, rast.Expr]] = [
            (PollAbi.POLL, self._make_ident(poll_fn_name(self.symbol))),
            ('__state', rast.IntLit(span=span, value=0))]
        for param in self.fn_def.params:
            # Located at the param: the drop the emitter keeps for a param
            # that is not moved on some path is a call, which needs a line.
            value: rast.Expr = rast.Ident(span=param.span, name=param.name)
            if _is_mut_borrow(param):
                # The caller's place, not a copy of its value.
                value = rast.UnaryOp(span=param.span, op='@&', operand=value)
            else:
                # A by-value param moves into the future, which owns it from
                # here: the constructor must not drop it on its way out.
                value.moves_binding = True
            parts.append((param.name, value))
        owned = [p.name for p in self._owned_params() if p.name in self.flags]
        holds = {self.flags[name] for name in owned}
        holds |= {flag for name in owned for flag in self.part_flags.get(name, {}).values()}
        parts += [(flag, rast.BoolLit(span=span, value=True)) for flag in flags if flag in holds]
        # The future is the fn's result, built where the caller wants it:
        # a frame's copy of it would be as large as everything it holds.
        building = rast.VarStmt(span=span, name=fut, type=self._make_named_type(future_name),
                                value=rast.StructLit(span=span, name=future_name, fields=parts))
        building.is_result = True
        stmts: List[rast.Stmt] = [building]

        # The constructor stands for the async fn itself, so it carries its
        # declaration span: a privacy refusal's note points there.
        return rast.FnDef(
            span=self.fn_def.span,
            name=self.fn_def.name,
            params=self.fn_def.params,
            ret_type=self._make_named_type(future_name),
            body=rast.Block(span=span, stmts=stmts, expr=self._make_ident(fut)),
            is_async=False
        )

    def _generate_poll_fn(self, future_name: str, body: rast.Block) -> rast.FnDef:
        """`NAME$poll(self: *NAME$Future)`, answering as PollAbi says."""
        self_param = rast.Param(
            span=self.dummy_span,
            name='self',
            type=rast.PtrType(span=self.dummy_span, inner=self._make_named_type(future_name), mutable=True)
        )
        body = rast.Block(span=body.span, stmts=[self.abi.finished_guard(self.dummy_span)] + body.stmts,
                          expr=body.expr)
        poll = rast.FnDef(
            span=self.dummy_span,
            name=poll_fn_name(self.symbol),
            params=[self_param],
            ret_type=self._make_named_type(PollAbi.RET_TYPE),
            body=body,
            is_async=False,
            is_async_poll=True,
        )
        # The locals the poll keeps as its own are the fn's: the field paths
        # the move checker saw moved out of them hold for the poll too.
        poll.field_moves = (getattr(self.fn_def, 'field_moves', None) or set()) | self.await_moves
        return poll

    def _straight_body(self, rewriter: SimpleBodyTransformer) -> rast.Block:
        """A body with no await runs whole on the first poll: Ready at once,
        its tail value stored in `__result` (LARB R78).  A unit fn's tail
        (`pass` parses as one) is a statement, and its poll is true too
        (AGAST #1395: even an empty body).

        The body runs once, in one poll, so an owned param moves out of the
        future into a local of the poll at its start: the emitter then drops
        it, or not, as it does any local of a fn (§16.5).  Its flag goes as
        it moves: the future no longer holds it."""
        owned = self._owned_params()
        rewriter.fields -= {p.name for p in owned}
        transformed = rewriter.rewrite(self.fn_def.body)
        taken: List[rast.Stmt] = []
        for p in owned:
            taken.append(rast.VarStmt(span=p.span, name=p.name, type=p.type,
                                      value=rewriter.self_field(p.name, p.span)))
            taken.append(rewriter.set_flag(f"__live_{p.name}", False, p.span))
        transformed.stmts[:0] = taken
        tail = transformed.expr
        if tail is not None and not rast.is_noop_pass(tail):
            if self.fn_def.ret_type is not None:
                transformed.stmts.append(rast.AssignStmt(span=tail.span, target=rewriter.result(tail.span),
                                                         value=tail, lowered_return=self.fn_def.name))
            else:
                transformed.stmts.append(rast.ExprStmt(span=tail.span, expr=tail))
        transformed.stmts.append(self.abi.finish(self.dummy_span))
        transformed.expr = rast.BoolLit(span=self.dummy_span, value=True)
        return transformed


def analyze_async_function(fn_def: rast.FnDef,
                           fn_sigs: Optional[Dict[str, rast.FnDef]] = None,
                           async_functions: Optional[Set[str]] = None) -> AsyncFnAnalysis:
    """Convenience function to analyze an async function."""
    analyzer = AsyncAnalyzer(fn_sigs, async_functions)
    return analyzer.analyze(fn_def)


# A lowered `?`'s binders.  `$` is no identifier character
# (FUTURE_SUFFIX above), so no source name can clash with one.
TRY_BINDER = '__try$'


def _carrier(ty: Optional[rast.Type]) -> Optional[str]:
    """'Option' or 'Result' for a type of that carrier, written generic
    (`Option<T>`) or monomorphised already (`Option$T`); else None."""
    if not isinstance(ty, rast.NamedType):
        return None
    for name in ('Option', 'Result'):
        if ty.name == name or ty.name.startswith(name + '$'):
            return name
    return None


def carrier_payload(ty: Optional[rast.Type],
                    enums: Dict[str, rast.EnumDef]) -> Optional[rast.Type]:
    """The T a `?` on a `ty` yields: its `Ok` / `Some` payload, the first
    type argument as written or, monomorphised, the variant's field in the
    instance `enums` declares; None for any other type."""
    carrier = _carrier(ty)
    if carrier is None:
        return None
    if ty.args:
        return ty.args[0]
    enum = enums.get(ty.name)
    ok = 'Some' if carrier == 'Option' else 'Ok'
    found = [v for v in enum.variants if v.name == ok] if enum is not None else []
    if len(found) != 1 or len(found[0].fields) != 1:
        return None
    return found[0].fields[0]


def lower_try_ops(fn_def: rast.FnDef, retype=None) -> rast.FnDef:
    """`fn_def` with each `e?` in its body a match that returns early
    (AGAST #5022), as §14.2 defines it:

        e?   ->   match e                       match e
                      Ok(__try$K) => __try$K        Some(__try$K) => __try$K
                      Err(__try$K) =>               None => return None
                          return Err(__try$K)

    the form the async fn's declared result type picks: the Option form for
    an Option, else the Result form, whose carrier check refuses a fn that
    returns neither.  The poll fn the
    body becomes returns `bool`, so `?`'s own early return can't be its; a
    `return` the state machine already lowers to Ready, its value in
    `__result`, after the active defers.  The match carries the declared type
    (`try_of`): the emitter checks the scrutinee's carrier against it with
    `?`'s own refusals.  An `await` in `e` is one more await point.

    The body is rebuilt, so `retype` (DeclSigs.retype) is told of each
    expression's copy: it has the original's type."""
    if fn_def.body is None:
        return fn_def
    counter = [0]
    option = _carrier(fn_def.ret_type) == 'Option'

    def binder(span) -> Tuple[rast.IdentPattern, rast.Ident]:
        name = f"{TRY_BINDER}{counter[0]}"
        counter[0] += 1
        return (rast.IdentPattern(span=span, name=name, mutable=False),
                rast.Ident(span=span, name=name))

    def lowered(op: rast.TryOp) -> rast.Match:
        span = op.span
        ok_pat, ok_val = binder(span)
        if option:
            arms = [
                rast.MatchArm(span=span, guard=None, body=ok_val,
                              pattern=rast.VariantPattern(span=span, name='Some', fields=[ok_pat])),
                rast.MatchArm(span=span, guard=None,
                              pattern=rast.IdentPattern(span=span, name='None', mutable=False),
                              body=rast.ReturnExpr(span=span, value=rast.Ident(span=span, name='None'))),
            ]
        else:
            err_pat, err_val = binder(span)
            arms = [
                rast.MatchArm(span=span, guard=None, body=ok_val,
                              pattern=rast.VariantPattern(span=span, name='Ok', fields=[ok_pat])),
                rast.MatchArm(span=span, guard=None,
                              pattern=rast.VariantPattern(span=span, name='Err', fields=[err_pat]),
                              body=rast.ReturnExpr(span=span, value=rast.Call(
                                  span=span, func=rast.Ident(span=span, name='Err'), args=[err_val]))),
            ]
        match = rast.Match(span=span, expr=op.expr, arms=arms, try_of=fn_def.ret_type)
        # The move checker's word on the `?`'s value is the match's: a
        # temporary nobody takes, or an operand its call holds (§13.6).
        for mark in ('drop_temp', 'hold_type', 'held_for'):
            if getattr(op, mark, None) is not None:
                setattr(match, mark, getattr(op, mark))
        return match

    def walk(node):
        if isinstance(node, list):
            return [walk(n) for n in node]
        if isinstance(node, tuple):
            return tuple(walk(n) for n in node)
        if not isinstance(node, rast.Node) or isinstance(node, (rast.Type, rast.Pattern)):
            return node
        new = copy.copy(node)
        for f in fields(node):
            setattr(new, f.name, walk(getattr(node, f.name)))
        # Children first: `f(g()?)?`'s inner `?` is inside the outer's operand.
        rast.relink_chain(new)
        if isinstance(new, rast.TryOp):
            new = lowered(new)
        if retype is not None and isinstance(node, rast.Expr):
            retype(fn_def, node, new)
        return new

    out = copy.copy(fn_def)
    out.body = walk(fn_def.body)
    return out


# The local a destructured tuple is kept in, and the name its `_` elements take.
TUPLE_LOCAL = '__tuple$'


def lower_tuple_lets(fn_def: rast.FnDef) -> rast.FnDef:
    """`fn_def` with each `let (a, _, b) = v` in an awaiting body a `let` of
    the tuple and one per element:

        let __tuple$K = v
        let a = __tuple$K.0
        let __tuple$K$1 = __tuple$K.1
        let b = __tuple$K.2

    so each name is a local like any other, which the future holds across an
    `await`.  A `_` element has a name too: it drops where the others do.  A
    tuple literal needs no local of its own: each name takes its element."""
    if fn_def.body is None or not _has_await(fn_def.body):
        return fn_def
    count = 0

    def split(let: rast.LetTupleStmt) -> List[rast.Stmt]:
        nonlocal count
        held = f"{TUPLE_LOCAL}{count}"
        count += 1
        literal = _ungroup(let.value)
        elements = (literal.elements if isinstance(literal, rast.TupleLit)
                    and len(literal.elements) == len(let.names) else None)
        out: List[rast.Stmt] = []
        if elements is None:
            whole = rast.LetStmt(span=let.span, name=held, type=None, value=let.value)
            whole.destructures = let
            out.append(whole)
        for i, name in enumerate(let.names):
            span = let.span
            if elements is None:
                span = let.name_spans[i] if i < len(let.name_spans) else span
                value = rast.Field(span=span, expr=rast.Ident(span=span, name=held), field=str(i))
            else:
                value = elements[i]
            unnamed = name == DISCARD
            part = rast.LetStmt(span=span, name=f"{held}${i}" if unnamed else name, type=None, value=value)
            part.tuple_part = elements is None
            part.unnamed_part = unnamed
            out.append(part)
        return out

    def walk(node) -> None:
        if isinstance(node, rast.Block):
            node.stmts = [s for stmt in node.stmts
                          for s in (split(stmt) if isinstance(stmt, rast.LetTupleStmt) else (stmt,))]
        for child in _child_nodes(node):
            walk(child)

    # lower_try_ops copied every node of the body, so it is this fn's to change.
    walk(fn_def.body)
    return fn_def


def analyze_for_lowering(fn_def: rast.FnDef, async_functions: Optional[Set[str]] = None,
                         fn_sigs: Optional[Dict[str, rast.FnDef]] = None) -> AsyncFnAnalysis:
    """An async fn or async method analysed for `generate_from`: its `?`
    lowered, its awaits and locals found, and the futures its own future
    holds (`contains`).

    Raises UntypedAsyncLocal for an untyped local it cannot type.
    """
    lowered = lower_tuple_lets(lower_try_ops(fn_def, getattr(fn_sigs, 'retype', None)))
    return analyze_async_function(lowered, fn_sigs, async_functions)


def generate_from(analysis: AsyncFnAnalysis, async_functions: Optional[Set[str]] = None,
                  fn_sigs: Optional[Dict[str, rast.FnDef]] = None,
                  symbol: Optional[str] = None) -> AsyncStateMachine:
    """The state machine of an analysed async fn.  `symbol` is a method's
    flattened fn name: its future is `symbol$Future` and its poll
    `symbol$poll`, while its constructor keeps the method's name."""
    return TrueAsyncGenerator(analysis, async_functions, fn_sigs, symbol).generate()


def generate_state_machine(fn_def: rast.FnDef, async_functions: Optional[Set[str]] = None,
                           fn_sigs: Optional[Dict[str, rast.FnDef]] = None) -> AsyncStateMachine:
    """Generate a TRUE state machine for an async function.

    Args:
        fn_def: The async function definition to transform
        async_functions: Set of known async function names (for await transformation)
        fn_sigs: Declared fns by name, to type an untyped `let y = f(x)` (AGAST #3762)

    Raises UntypedAsyncLocal for an untyped local it cannot type.
    """
    return generate_from(analyze_for_lowering(fn_def, async_functions, fn_sigs),
                         async_functions, fn_sigs)


def self_await(futures: List[Tuple[str, str, List[Tuple[str, Optional[rast.Span]]]]]
               ) -> Optional[Tuple[str, Optional[rast.Span]]]:
    """The first async fn whose future would contain itself, as a message and
    where to report it, or None.

    `futures` is each async fn in declaration order: its symbol, the name a
    diagnostic shows, and the futures its own holds (AsyncFnAnalysis.contains).
    A future is a struct with a field for each future it awaits, so a fn that
    awaits itself, directly or through others, has no layout.  Each
    instantiation of a generic is a fn of its own here, so the rule is judged
    per instantiation.

    A cycle is reported at the last of its fns to be declared, the one whose
    await closes it, at that fn's first `await` on the cycle."""
    shown = {symbol: name for symbol, name, _ in futures}
    held = {symbol: contains for symbol, _, contains in futures}
    declared: Set[str] = set()
    for start, name, contains in futures:
        declared.add(start)
        # Breadth first, through the fns declared so far: the shortest way
        # back to `start`.
        via: Dict[str, Tuple[Optional[str], Optional[rast.Span]]] = {}
        todo = []
        for callee, span in contains:
            if callee in declared and callee not in via:
                via[callee] = (None, span)
                todo.append(callee)
        while todo and start not in via:
            at = todo.pop(0)
            for callee, _ in held.get(at, ()):
                if callee in declared and callee not in via:
                    via[callee] = (at, via[at][1])
                    todo.append(callee)
        if start not in via:
            continue
        through = []
        at = via[start][0]
        while at is not None:
            through.append(f"`{shown.get(at, at)}`")
            at = via[at][0]
        through.reverse()
        if not through:
            how = ""
        elif len(through) == 1:
            how = f" through {through[0]}"
        else:
            how = f" through {', '.join(through[:-1])} and {through[-1]}"
        return (f"async fn `{name}` awaits itself{how}, so its future would contain itself",
                via[start][1])
    return None


# ============================================================================
# Tests
# ============================================================================

def _test_basic():
    """Test basic async function transformation."""
    from parser import parse

    code = """
async fn simple(x: i32) -> i32
    x + 1
"""
    module = parse(code)
    fn = module.items[0]

    sm = generate_state_machine(fn)

    assert sm.future_struct.name == "simple$Future"
    assert sm.constructor_fn.name == "simple"
    assert sm.poll_fn.name == "simple$poll"
    print("✓ Basic test passed")


def _test_with_await():
    """Test async function with await."""
    from parser import parse

    code = """
async fn fetch(x: i32) -> i32
    let a: i32 = await get_value(x)
    a + 1
"""
    module = parse(code)
    fn = module.items[0]

    analysis = analyze_async_function(fn)
    assert len(analysis.await_points) == 1

    sm = generate_state_machine(fn)
    assert sm.num_states == 2  # entry, and the await's resume point
    print("✓ Await test passed")


if __name__ == '__main__':
    _test_basic()
    _test_with_await()
    print("All tests passed!")
