"""`box_future(f(args))`: an async fn's future built in a heap block
(LANGUAGE_SPEC §16.6, ritzlib/async/boxed.ritz).

A generated future's type can't be written, so no Ritz fn can take one by
value.  Each async fn that a `box_future` names gets a companion instead,

    fn f$boxed(x: T) -> BoxFuture<R>

and `box_future(f(a))` becomes the call `f$boxed(a)`: what it moves, lends,
infers and returns is then judged as for any call.  A method's companion is a
method of each impl (and a signature of each trait) that declares it async, so
`box_future(c.m(a))` is `c.m$boxed(a)` and dispatches as `c.m(a)` does.

rewrite_box_future runs once names are resolved and before anything is typed.
It gives a companion the body

    var __future = f(x)
    unreachable()

which moves the params and, for a generic `f`, names the instance that is
boxed.  Once `f` is lowered and `f$Future` has a layout, build gives it the
body that is emitted:

    let __at: *f$Block = malloc(sizeof(f$Block)) as *f$Block
    if __at != null
        (*__at).future = f(x)           # built in place
    BoxFuture<R> { at: __at as *FutureHead<R>, drop_at: f$unbox }

with `struct f$Block { future: f$Future }` and `fn f$unbox(at: *u8)`, which
drops the future at `at`.  ritz1's twin is ritz1/src/boxed_future.ritz.
"""

import copy
from typing import Dict, List, Optional, Set, Tuple

import ritz_ast as rast
from async_transform_v2 import future_type_name
from enum_from import rewrite_scoped

BOX_FUTURE = 'box_future'
BOX_TYPE = 'BoxFuture'
MODULE = 'ritzlib/async/boxed.ritz'

BOXED_SUFFIX = '$boxed'
BLOCK_SUFFIX = '$Block'
UNBOX_SUFFIX = '$unbox'
HELD = '__future'
AT = '__at'

NOT_ASYNC = ("`box_future` takes a call of an async fn, `box_future(f(..))`: "
             "it builds that call's future on the heap")


def as_written(message: str) -> str:
    """`message`, about a companion's call, naming the fn the source calls."""
    return message.replace(BOXED_SUFFIX, '')


def discarded(fn: rast.FnDef, kind: str, name: str) -> str:
    """What a discarded call of `fn` calls: the `kind` `name`, or for a
    companion the `box_future` the source wrote."""
    return f"fn '{BOX_FUTURE}'" if fn.boxes_future else f"{kind} '{name}'"


def _ungroup(expr: rast.Expr) -> rast.Expr:
    while isinstance(expr, rast.Grouped):
        expr = expr.expr
    return expr


def _result(fn) -> rast.Type:
    """`BoxFuture<R>` for an async fn or signature `-> R`."""
    inner = copy.deepcopy(fn.ret_type) if fn.ret_type is not None else rast.TupleType(fn.span, [])
    return rast.NamedType(fn.span, BOX_TYPE, [inner])


def _companion(fn: rast.FnDef, call: rast.Expr, builtin: rast.FnDef) -> rast.FnDef:
    """`fn`'s companion, whose body asks for `call`'s future.  It is declared
    where `fn` is, as visible, and `[[must_use]]` as `builtin` is."""
    span = fn.span
    made = rast.FnDef(
        span, fn.name + BOXED_SUFFIX, copy.deepcopy(fn.params), _result(fn),
        rast.Block(span, [rast.VarStmt(span=span, name=HELD, type=None, value=call)],
                   rast.Call(span, rast.Ident(span, 'unreachable'), [])),
        type_params=list(fn.type_params), type_param_bounds=dict(fn.type_param_bounds),
        is_pub=fn.is_pub, attrs=list(builtin.attrs), boxes_future=True)
    made.generated = True
    if getattr(fn, 'source_file', None):
        made.source_file = fn.source_file
    return made


def _of_fn(fn: rast.FnDef, builtin: rast.FnDef) -> rast.FnDef:
    type_args = [rast.NamedType(fn.span, name, []) for name in fn.type_params]
    return _companion(fn, rast.Call(fn.span, rast.Ident(fn.span, fn.name),
                                    [rast.Ident(fn.span, p.name) for p in fn.params], type_args), builtin)


def _of_method(impl: rast.ImplBlock, fn: rast.FnDef, builtin: rast.FnDef) -> rast.FnDef:
    names = [p.name for p in fn.params]
    owner = names.pop(0) if names and names[0] == 'self' else impl.type_name
    return _companion(fn, rast.MethodCall(fn.span, rast.Ident(fn.span, owner), fn.name,
                                          [rast.Ident(fn.span, n) for n in names], fn.span), builtin)


def _add_to_methods(module: rast.Module, names: Set[str], builtin: rast.FnDef) -> None:
    """The companion of each async method named in `names`."""
    for item in module.items:
        if isinstance(item, rast.ImplBlock):
            item.methods += [_of_method(item, m, builtin) for m in item.methods
                             if m.is_async and m.name in names]
        elif isinstance(item, rast.TraitDef):
            item.methods += [rast.TraitMethodSig(s.span, s.name + BOXED_SUFFIX,
                                                 copy.deepcopy(s.params), _result(s))
                             for s in item.methods if s.is_async and s.name in names]


def _async_method_names(module: rast.Module) -> Set[str]:
    return {m.name for item in module.items
            if isinstance(item, (rast.ImplBlock, rast.TraitDef))
            for m in item.methods if m.is_async}


def _is_builtin(item: rast.Item) -> bool:
    return (isinstance(item, rast.FnDef) and item.name == BOX_FUTURE
            and (getattr(item, 'source_file', None) or '').endswith(MODULE))


def rewrite_box_future(module: rast.Module) -> List[str]:
    """Rewrite each `box_future(..)` in place and add the companions it
    names; the located errors."""
    builtin = next((item for item in module.items if _is_builtin(item)), None)
    if builtin is None:
        return []
    fns = {i.name: i for i in module.items if isinstance(i, rast.FnDef) and i.is_async}
    methods = _async_method_names(module)
    errors: List[str] = []
    boxed_fns: Dict[str, rast.FnDef] = {}
    boxed_methods: Set[str] = set()

    def rewrite(x, shadowed):
        if not (isinstance(x, rast.Call) and isinstance(x.func, rast.Ident)
                and x.func.name == BOX_FUTURE and not shadowed(BOX_FUTURE)):
            return x
        call = _ungroup(x.args[0]) if len(x.args) == 1 else None
        if isinstance(call, rast.Call) and isinstance(call.func, rast.Ident):
            name = call.func.name
            if name in fns and name != 'main' and not shadowed(name):
                boxed_fns[name] = fns[name]
                return rast.Call(call.span, rast.Ident(call.func.span, name + BOXED_SUFFIX),
                                 call.args, call.type_args)
        elif isinstance(call, rast.MethodCall) and call.method in methods:
            boxed_methods.add(call.method)
            return rast.MethodCall(call.span, call.expr, call.method + BOXED_SUFFIX, call.args,
                                   call.name_span)
        errors.append(f"{x.span}: {NOT_ASYNC}")
        return x

    rewrite_scoped(module, rewrite)
    if not errors:
        module.items.extend(_of_fn(fn, builtin) for fn in boxed_fns.values())
        _add_to_methods(module, boxed_methods, builtin)
    return errors


def boxed_call(fn: rast.FnDef) -> rast.Expr:
    """The call whose future the companion `fn` boxes."""
    return fn.body.stmts[0].value


def _named(span, name: str) -> rast.NamedType:
    return rast.NamedType(span, name, [])


def _ptr(span, name: str) -> rast.PtrType:
    return rast.PtrType(span, _named(span, name), False)


def build(fn: rast.FnDef, symbol: str, head: rast.Type) -> Tuple[rast.StructDef, rast.FnDef]:
    """Give the companion `fn` of the lowered async fn `symbol` the body that
    is emitted.  `head` is the type of BoxFuture<R>'s `at`.  Answers the block
    struct and the drop it names."""
    span = fn.span
    block, unbox = symbol + BLOCK_SUFFIX, symbol + UNBOX_SUFFIX
    call = boxed_call(fn)

    def at():
        return rast.Ident(span, AT)

    room = rast.Call(span, rast.Ident(span, 'sizeof'), [rast.TypeExpr(span, _named(span, block))])
    place = rast.LetStmt(span=span, name=AT, type=_ptr(span, block), value=rast.Cast(
        span, rast.Call(span, rast.Ident(span, 'malloc'), [room]), _ptr(span, block)))
    store = rast.AssignStmt(span=span, value=call, target=rast.Field(
        span=span, expr=rast.UnaryOp(span=span, op='*', operand=at()), field='future'))
    store.builds_in_place = True
    built = rast.ExprStmt(span=span, expr=rast.If(
        span=span, cond=rast.BinOp(span=span, op='!=', left=at(), right=rast.NullLit(span)),
        then_block=rast.Block(span, [store], None), else_block=None))
    box = rast.StructLit(span=span, name=fn.ret_type.name, fields=[
        ('at', rast.Cast(span, at(), copy.deepcopy(head))),
        ('drop_at', rast.Ident(span, unbox))])
    fn.body = rast.Block(span, [place, built], box)

    future = _named(span, future_type_name(symbol))
    whole = rast.UnaryOp(span=span, op='*', operand=rast.Cast(
        span, at(), rast.PtrType(span, copy.deepcopy(future), True)))
    drop = rast.FnDef(span, unbox, [rast.Param(span, AT, _ptr(span, 'u8'))], None,
                      rast.Block(span, [rast.DropPlace(span=span, place=whole, type=future)], None))
    drop.generated = True
    return rast.StructDef(span, block, [('future', future)]), drop
