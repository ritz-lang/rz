"""
A view must not outlive the value it borrows from (LANGUAGE_SPEC §13.5's second
rule, AGAST #6246).

A **view type** is `StrView`, `Span<T>`, `@T` or `@&T`, or a struct, enum,
tuple, array or generic argument holding one. A raw `*T` isn't one.

A value **borrows from** a local root `x` (a by-value local or parameter) when
it's `@x`, `@&x` or `@x.f`, or a view-typed result of a call given a receiver
or argument rooted in `x`: lent to a reference `self`, a `:&` parameter or an
`@`. A view-typed argument or receiver passes on what it borrows instead: a
slice of a `StrView` borrows what the `StrView` does. Borrowing follows `let`
and `var`, arm and block tails, Option/Result/tuple/struct literals, and
assignment (a field or element store adds to its root's, a whole store
replaces it).

A type that holds views can own what they're in. A `Vec<StrView>` owns its
StrViews and views their text, so a `Span<StrView>` of it borrows from it and a
`StrView` out of it doesn't: what a value keeps of its borrows goes by its type.

A root goes when its block, match arm or loop body ends, when it's moved (the
move checker's `moves_binding`), or when it's assigned. A read of a binding
that borrows from a gone root, on any path, is an error at the read naming
both. The walk is flow-sensitive: branches join, a path that leaves (`return`,
`break`, `continue`) joins nothing after it, and a loop body runs until what
reaches its head stops changing, so a view read at the top of an iteration
sees the last iteration's root.

A value that leaves the fn (a `return`, or the tail) is read after every local
ended, so one that borrows from a local is an error there, when the borrow is
sure (`_lends`).

Not checked: a view stored through a reference or pointer, in a global, or by
a callee (`v.push(s.as_view())`); a part of a root moved out (`h.s`); `defer`
bodies. ritz1's twin is view_life.ritz, and test_view_outlives_root.py holds
all three compilers to the same words.
"""

from dataclasses import dataclass
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

import ritz_ast as rast
from match_place import Matched, write_reaches
from move_state import OwnershipError, _is_lending_param, _type_key
from ref_rules import returned_view_outlives, view_outlives


@dataclass(eq=False)
class _Binding:
    name: str
    ty: Optional[rast.Type]
    # A match payload bound by value: the scrutinee to name in the hint.
    scrutinee: str = ""
    # A payload of `match @x`: a reference into x, whatever its type reads.
    # A `:&` param too, into the caller's place.
    lent: bool = False
    # The match that bound it, for a payload.
    matched: Optional[Matched] = None
    # Where its scope ends, as _Gone.how.
    end: str = ""
    # The type of the place lent, once it has been: `ty` isn't always known.
    root_ty: Optional[rast.Type] = None


@dataclass(frozen=True)
class _Gone:
    """Where a root went: `how` is view_outlives's ("dropped at F:L:C (end
    of block)"), `scrutinee` the match it was bound by value from."""
    how: str
    scrutinee: str = ""
    # A move still in flight: where the value lands decides (`_settle`,
    # `_reroot`), so it isn't gone yet.
    pending: bool = False


class _Borrow(NamedTuple):
    root: _Binding
    gone: Optional[_Gone] = None      # None while the root lives
    # It came through a call that may have lent something else (`_lends`).
    maybe: bool = False

    @property
    def pending(self) -> bool:
        return self.gone is not None and self.gone.pending


# What a value borrows from, in the order the roots were met, so reports are
# stable.
Roots = Tuple[_Borrow, ...]
State = Dict[_Binding, Roots]

NONE: Roots = ()


def _union(*sets: Roots) -> Roots:
    out: List = []
    for s in sets:
        for entry in s:
            if entry not in out:
                out.append(entry)
    return tuple(out)


def _strip(roots: Roots) -> Roots:
    """`roots` less the moves in flight."""
    return tuple(e for e in roots if not e.pending)


def _at(span) -> str:
    return f"{span.file}:{span.line}:{span.column}"


class _Scope:
    def __init__(self, parent: Optional['_Scope'], end: str = ""):
        self.parent = parent
        self.end = end
        self.names: Dict[str, _Binding] = {}

    def lookup(self, name: str) -> Optional[_Binding]:
        scope = self
        while scope is not None:
            if name in scope.names:
                return scope.names[name]
            scope = scope.parent
        return None


class ViewLife:
    """One walk per fn body, after the move checker (whose types, method
    tables and `moves_binding` marks it reads)."""

    def __init__(self, mc):
        self.mc = mc
        self.types = mc.types
        self.errors: List[OwnershipError] = []
        self.state: Optional[State] = {}
        self.scope = _Scope(None)
        self._fn: Optional[rast.FnDef] = None
        self._reported: Set[Tuple[int, _Gone]] = set()
        # Per open loop: the states at its `break`s and `continue`s.
        self._loops: List[Dict[str, List[State]]] = []
        # The expressions whose value leaves the fn, by id: what ends the locals
        # there ("" for a tail, whose scopes end one by one).
        self._leaving: Dict[int, str] = {}

    def check(self, module: rast.Module) -> List[OwnershipError]:
        for item in module.items:
            if isinstance(item, rast.FnDef):
                self._check_fn(item)
            elif isinstance(item, rast.ImplBlock):
                for m in item.methods:
                    self._check_fn(m)
        return self.errors

    # ---- types ---------------------------------------------------------------

    def _type(self, expr: rast.Expr) -> Optional[rast.Type]:
        ty = self.mc.typed.type_of(expr, within=self._fn) if self.mc.typed else None
        if isinstance(ty, rast.NamedType) and ty.name == 'unknown':
            return None
        return self.types.resolve(ty)

    def _is_view(self, ty: Optional[rast.Type], seen: Optional[Set[str]] = None) -> bool:
        """A view type, or one holding a view (see the module docstring)."""
        ty = self.types.resolve(ty)
        if isinstance(ty, rast.RefType):
            return True
        if isinstance(ty, rast.ArrayType):
            return self._is_view(ty.inner, seen)
        if isinstance(ty, rast.TupleType):
            return any(self._is_view(t, seen) for t in ty.elements)
        if not isinstance(ty, rast.NamedType) or self.types._is_param(ty):
            return False
        if ty.name in ('StrView', 'Span'):
            return True
        seen = set() if seen is None else seen
        if ty.name in seen:
            return False
        seen.add(ty.name)
        if any(self._is_view(a, seen) for a in ty.args):
            return True
        if ty.name in self.types.structs:
            return any(self._is_view(t, seen) for _n, t in self.types.struct_fields(ty))
        ed = self.types.enums.get(ty.name)
        if ed is not None:
            return any(self._is_view(t, seen) for v in ed.variants for t in v.fields)
        return False

    def _may_view(self, ty: Optional[rast.Type]) -> bool:
        """A sink of this type keeps what its value borrows: a view type, or
        one the typing pass couldn't name."""
        if isinstance(ty, rast.NamedType) and not ty.args:
            # `Some(x)` is typed a bare `Option`: its payload isn't known.
            d = self.types.structs.get(ty.name) or self.types.enums.get(ty.name)
            if d is not None and getattr(d, 'type_params', None):
                return True
        return ty is None or self._is_view(ty)

    @staticmethod
    def _is_ref(ty: Optional[rast.Type]) -> bool:
        return isinstance(ty, (rast.RefType, rast.PtrType))

    # ---- state ---------------------------------------------------------------

    def _copy(self) -> Optional[State]:
        return None if self.state is None else dict(self.state)

    @staticmethod
    def _join(states) -> Optional[State]:
        live = [s for s in states if s is not None]
        if not live:
            return None
        out: State = {}
        for s in live:
            for b, roots in s.items():
                out[b] = _union(out.get(b, NONE), roots)
        return out

    def _kill(self, root: _Binding, gone: _Gone, *pending: Roots) -> List[Roots]:
        """`root` is gone: so is every borrow of it, in the state and in
        `pending` (values in flight, an arm's tail); those come back."""
        def kill(roots: Roots) -> Roots:
            return tuple(e._replace(gone=gone) if e.root is root and e.gone is None else e
                         for e in roots)
        if self.state is not None:
            for b in list(self.state):
                self.state[b] = kill(self.state[b])
        return [kill(p) for p in pending]

    def _settle(self, roots: Roots) -> Roots:
        """A value that leaves the fn's locals (a call's argument, a return):
        a root moved in it is gone for every view of it."""
        for e in roots:
            if e.pending:
                self._kill(e.root, _Gone(e.gone.how))
        return _strip(roots)

    def _reroot(self, roots: Roots, owner: _Binding) -> Roots:
        """A value stored in local `owner`: a root moved in it now lives as
        long as `owner` does, and so do the views of it (the heap a `String`
        or `Vec` owns moves with it)."""
        moved = [e.root for e in roots if e.pending]
        def move(rs: Roots) -> Roots:
            return _union(tuple(e._replace(root=owner) if e.root in moved and e.gone is None else e
                                for e in rs))
        if moved and self.state is not None:
            for b in list(self.state):
                self.state[b] = move(self.state[b])
        return move(_strip(roots))

    def _use(self, b: _Binding, expr: rast.Ident) -> None:
        if self.state is None or not self.state.get(b):
            return
        for root, gone, _ in self._narrow(self.state[b], self._type(expr)):
            if gone is None or gone.pending:
                continue
            key = (id(b), gone)
            if key not in self._reported:
                self._reported.add(key)
                self.errors.append(OwnershipError(
                    view_outlives(b.name, root.name, gone.how, gone.scrutinee), expr.span))
            return

    # ---- scopes --------------------------------------------------------------

    def _define(self, name: str, ty: Optional[rast.Type], roots: Roots) -> _Binding:
        b = _Binding(name, ty, end=self.scope.end)
        self.scope.names[name] = b
        if self.state is not None:
            self.state[b] = roots
        return b

    def _push(self, span, why: str) -> None:
        """Enter a scope whose last line is at `span`."""
        self.scope = _Scope(self.scope, f"dropped at {_at(span)} ({why})")

    def _pop(self, tail: Roots = NONE) -> Roots:
        """Leave a scope: its bindings are dropped, for every borrow of them,
        `tail` included."""
        scope = self.scope
        self.scope = scope.parent
        for b in scope.names.values():
            if any(e.root is b and e.pending for e in tail):
                continue      # moved out as the scope's value
            gone = _Gone(b.end, b.scrutinee)
            tail = self._kill(b, gone, tail)[0]
            if self.state is not None:
                self.state.pop(b, None)
        return tail

    @staticmethod
    def _last_span(block: rast.Block):
        if block.expr is not None:
            return block.expr.span
        if block.stmts:
            return block.stmts[-1].span
        return block.span

    # ---- fns, blocks, statements ---------------------------------------------

    def _check_fn(self, fn: rast.FnDef) -> None:
        if fn.body is None or self.mc.typed is None:
            return
        impl = self.mc.method_impl.get(id(fn))
        self.types.set_params(
            list(fn.type_params or []) + list((impl.type_params or []) if impl else []))
        self._fn = fn
        self.state = {}
        self.scope = _Scope(None, f"dropped at {_at(self._last_span(fn.body))} (end of fn)")
        self._leaving = {}
        try:
            for p in fn.params:
                b = self._define(p.name, p.type, NONE)
                b.lent = getattr(p, 'borrow', None) == rast.Borrow.MUTABLE
            self._leaves_fn(fn.body, "")
            self._settle(self._block(fn.body))
        finally:
            self.types.set_params(())
            self._fn = None

    def _block(self, block: rast.Block) -> Roots:
        """The statements of `block`, in the current scope; its tail's roots."""
        for stmt in block.stmts:
            self._stmt(stmt)
        if block.expr is not None:
            return self._expr(block.expr)
        return NONE

    def _scoped_block(self, block: rast.Block, why: str) -> Roots:
        self._push(self._last_span(block), why)
        return self._pop(self._block(block))

    # ---- values that leave the fn --------------------------------------------

    def _leaves_fn(self, expr: Optional[rast.Expr], how: str) -> None:
        """`expr` is the fn's value: note the expressions it may come from,
        through `if` and `match` arms and block tails."""
        if isinstance(expr, rast.Grouped):
            self._leaves_fn(expr.expr, how)
        elif isinstance(expr, rast.Block):
            self._leaves_fn(expr.expr, how)
        elif isinstance(expr, rast.If):
            self._leaves_fn(expr.then_block, how)
            self._leaves_fn(expr.else_block, how)
        elif isinstance(expr, rast.Match):
            for arm in expr.arms:
                self._leaves_fn(arm.body, how)
        elif expr is not None:
            self._leaving[id(expr)] = how

    def _check_leaving(self, expr: rast.Expr, roots: Roots, how: str) -> None:
        """`expr`'s value leaves the fn, which ends every local: an error if
        it borrows from one that doesn't leave with it. A fn that returns an
        `@T` is type_refs' to check (§13.5's return rule)."""
        ret = self.types.resolve(self._fn.ret_type)
        if self.state is None or isinstance(ret, rast.RefType) or not self._is_view(ret):
            return
        moved = [e.root for e in roots if e.pending]
        for root, gone, maybe in self._narrow(roots, ret):
            if gone is not None or maybe or root in moved:
                continue
            end = _Gone(how or root.end, root.scrutinee)
            key = (id(expr), end)
            if key not in self._reported:
                self._reported.add(key)
                name = expr.name if isinstance(expr, rast.Ident) else ""
                self.errors.append(OwnershipError(
                    view_outlives(name, root.name, end.how, end.scrutinee) if name
                    else returned_view_outlives(root.name, end.how, end.scrutinee), expr.span))
            return

    def _stmt(self, stmt: rast.Stmt) -> None:
        if isinstance(stmt, (rast.LetStmt, rast.VarStmt)):
            roots = self._expr(stmt.value) if stmt.value is not None else NONE
            ty = stmt.type or (self._type(stmt.value) if stmt.value is not None else None)
            b = self._define(stmt.name, ty, NONE)
            roots = self._reroot(roots, b)
            if self.state is not None and self._may_view(self.types.resolve(ty)):
                self.state[b] = roots
        elif isinstance(stmt, rast.LetTupleStmt):
            roots = self._settle(self._expr(stmt.value))
            for name in stmt.names:
                self._define(name, None, roots)
        elif isinstance(stmt, rast.ExprStmt):
            self._settle(self._expr(stmt.expr))
        elif isinstance(stmt, rast.AssertStmt):
            self._settle(self._expr(stmt.condition))
        elif isinstance(stmt, rast.ReturnStmt):
            self._leaves_fn(stmt.value, f"dropped at {_at(stmt.span)} (return)")
            self._settle(self._expr(stmt.value))
            self.state = None
        elif isinstance(stmt, rast.AssignStmt):
            self._assign(stmt.target, stmt.value)
        elif isinstance(stmt, rast.WhileStmt):
            self._loop(stmt.body, cond=stmt.cond)
        elif isinstance(stmt, rast.ForStmt):
            roots = self._settle(self._expr(stmt.iter))
            self._loop(stmt.body, var=stmt.var, var_roots=roots)
        elif isinstance(stmt, rast.BreakStmt):
            self._leave('breaks')
        elif isinstance(stmt, rast.ContinueStmt):
            self._leave('continues')
        # `defer` and `asm`: not checked (module docstring).

    def _leave(self, kind: str) -> None:
        if self._loops and self.state is not None:
            self._loops[-1][kind].append(dict(self.state))
        self.state = None

    def _assign(self, target: rast.Expr, value: rast.Expr) -> None:
        roots = self._expr(value)
        if isinstance(target, rast.Ident):
            b = self.scope.lookup(target.name)
            if b is None:
                self._settle(roots)
                return
            self._kill(b, _Gone(f"reassigned at {_at(target.span)}"))
            roots = self._reroot(roots, b)
            if self.state is not None:
                self.state[b] = roots if self._may_view(self.types.resolve(b.ty)) else NONE
            return
        # A store into a part of a local adds to what it borrows.
        self._walk_place(target)
        b = self._place_root(target)
        if b is None or b.lent or self._is_ref(self.types.resolve(b.ty)) or self._through_pointer(target):
            self._settle(roots)
            return
        roots = self._reroot(roots, b)
        if self.state is not None and self._may_view(self._type(target)):
            self.state[b] = _union(self.state.get(b, NONE), roots)

    def _walk_place(self, target: rast.Expr) -> None:
        """The reads in a store's target, `a[i].f`: its index and the base
        behind a reference, not the root it writes into."""
        while isinstance(target, (rast.Field, rast.Index, rast.Grouped)):
            if isinstance(target, rast.Index):
                self._expr(target.index)
            target = target.expr
        if not isinstance(target, rast.Ident):
            self._expr(target)

    def _loop(self, body: rast.Block, cond: Optional[rast.Expr] = None,
              var: Optional[str] = None, var_roots: Roots = NONE) -> None:
        """A loop: its body runs until the state at its head stops growing."""
        head = self._copy()
        exits: List[Optional[State]] = []
        for _ in range(8):
            self.state = dict(head) if head is not None else None
            frame: Dict[str, List[State]] = {'breaks': [], 'continues': []}
            self._loops.append(frame)
            try:
                if cond is not None:
                    self._expr(cond)
                exits = [self._copy()] if cond is not None else []
                self._push(self._last_span(body), "end of loop body")
                if var is not None:
                    self._define(var, None, var_roots)
                self._block(body)
                self._pop()
            finally:
                self._loops.pop()
            new_head = self._join([head, self.state] + frame['continues'])
            exits = exits + frame['breaks']
            if new_head == head:
                break
            head = new_head
        if cond is None and var is None:
            self.state = self._join(exits)          # `loop`: only a break leaves
        else:
            self.state = self._join([head] + exits)

    # ---- expressions ---------------------------------------------------------

    def _expr(self, expr: Optional[rast.Expr]) -> Roots:
        """Walk `expr`, reporting reads of dangling views; what it borrows."""
        if expr is None:
            return NONE
        walk = self.EXPRS.get(type(expr))
        if walk is None:
            self._children(expr)
            return NONE
        roots = walk(self, expr)
        how = self._leaving.get(id(expr))
        if how is not None:
            self._check_leaving(expr, roots, how)
        return roots

    def _children(self, node) -> None:
        """Every expression under a kind with no rule of its own."""
        for f in getattr(node, '__dataclass_fields__', {}):
            child = getattr(node, f)
            for c in (child if isinstance(child, list) else [child]):
                if isinstance(c, rast.Block):
                    self._scoped_block(c, "end of block")
                elif isinstance(c, rast.Expr):
                    self._settle(self._expr(c))

    def _ident(self, expr: rast.Ident) -> Roots:
        b = self.scope.lookup(expr.name)
        if b is None:
            return NONE
        self._use(b, expr)
        roots = self.state.get(b, NONE) if self.state is not None else NONE
        if roots:
            ty = self._type(expr)
            roots = self._narrow(roots, ty) if self._may_view(ty) else NONE
        if getattr(expr, 'moves_binding', False):
            roots = _union(roots, (_Borrow(b, _Gone(f"moved at {_at(expr.span)}", pending=True)),))
        return roots

    def _place_root(self, place: rast.Expr) -> Optional[_Binding]:
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            place = place.expr
        if isinstance(place, rast.Ident):
            return self.scope.lookup(place.name)
        return None

    def _lent(self, place: rast.Expr, targets=None) -> Roots:
        """What `@place` borrows from: its root, or what a reference root
        refers to. Walks the place. `targets`: what a view of it views, which
        decides for a root that holds views (`_lends_own`)."""
        roots = self._expr(place)
        root = place
        while isinstance(root, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            root = root.expr
        b = self.scope.lookup(root.name) if isinstance(root, rast.Ident) else None
        if b is None:
            return roots
        root_ty = self.types.resolve(b.ty) if b.ty is not None else self._type(root)
        if (b.lent and not self._reads_copy(b, place)) or self._is_ref(root_ty) or self._through_pointer(place):
            return roots
        b.root_ty = root_ty
        if self._is_view(root_ty) and not self._lends_own(root_ty, targets):
            return roots
        return _union(roots, (_Borrow(b),))

    def _reads_copy(self, b: Optional[_Binding], use: rast.Expr) -> bool:
        """`@b` at `use` is lent payload `b`'s own copy: its place, or the
        place that is in, may have been written by then."""
        while b is not None and b.matched is not None and b.lent:
            if write_reaches(b.matched, use):
                return True
            root = self._root_ident(b.matched.scrutinee)
            b = self.scope.lookup(root.name) if isinstance(root, rast.Ident) else None
        return False

    def _through_pointer(self, place: rast.Expr) -> bool:
        """A step of `place` reads through a reference or pointer."""
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            if self._is_ref(self._type(place.expr)):
                return True
            place = place.expr
        return isinstance(place, rast.UnaryOp) and place.op == '*'

    def _through_span(self, place: rast.Expr) -> bool:
        """A step of `place` is an element of a `Span`: the viewed storage's."""
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped)):
            ty = self._type(place.expr)
            if isinstance(place, rast.Index) and isinstance(ty, rast.NamedType) and ty.name == 'Span':
                return True
            place = place.expr
        return False

    @staticmethod
    def _root_ident(place: rast.Expr) -> rast.Expr:
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped)):
            place = place.expr
        return place

    def _lent_payload(self, expr: rast.Expr) -> bool:
        b = self.scope.lookup(expr.name) if isinstance(expr, rast.Ident) else None
        return b is not None and b.lent

    def _unary(self, expr: rast.UnaryOp) -> Roots:
        if expr.op in ('@', '@&', '&', '&mut'):
            return self._lent(expr.operand)
        roots = self._expr(expr.operand)
        return roots if expr.op == '*' else self._settle(roots)

    def _arg(self, arg: rast.Expr, param: Optional[rast.Param], targets) -> Roots:
        """What argument `arg` of a call whose result views `targets` can lend
        it: a place lent to a `:&` param or as `@place`, if that place can
        hold what the result views, else what the argument's value borrows."""
        place = None
        if isinstance(arg, rast.UnaryOp) and arg.op in ('@', '@&', '&', '&mut'):
            place = arg.operand
        elif param is not None and getattr(param, 'borrow', None) == rast.Borrow.MUTABLE \
                and not self._is_ref(self._type(arg)):
            place = arg
        if place is not None and self._can_hold(self._type(place), targets):
            return self._lent(place, targets)
        return self._expr(place if place is not None else arg)

    # ---- what a view views ---------------------------------------------------
    #
    # The call rule goes by type, as §13.5's return rule does: `@x` lends a
    # view-typed result only if x's type can hold what that result views. A
    # `StrView` views `u8`s, a `Span<T>` and an `@T` view `T`s.

    def _targets(self, ty: Optional[rast.Type], seen: Optional[Set[str]] = None):
        """The types a value of `ty` views, or None when that isn't known."""
        ty = self.types.resolve(ty)
        if ty is None:
            return None
        if isinstance(ty, rast.RefType):
            return [ty.inner]
        if isinstance(ty, rast.ArrayType):
            return self._targets(ty.inner, seen)
        if isinstance(ty, rast.TupleType):
            return self._merge_targets([self._targets(t, seen) for t in ty.elements])
        if not isinstance(ty, rast.NamedType) or self.types._is_param(ty):
            return []
        if ty.name == 'StrView':
            return [rast.NamedType(ty.span, 'u8', [])]
        if ty.name == 'Span':
            return list(ty.args[:1]) if ty.args else None
        seen = set() if seen is None else seen
        if ty.name in seen:
            return []
        seen.add(ty.name)
        parts = [self._targets(a, seen) for a in ty.args]
        if ty.name in self.types.structs:
            parts += [self._targets(t, seen) for _n, t in self.types.struct_fields(ty)]
        ed = self.types.enums.get(ty.name)
        if ed is not None:
            if ed.type_params and not ty.args:
                return None
            parts += [self._targets(t, seen) for v in ed.variants for t in v.fields
                      if not (isinstance(t, rast.NamedType) and t.name in (ed.type_params or []))]
        return self._merge_targets(parts)

    @staticmethod
    def _merge_targets(parts):
        if any(p is None for p in parts):
            return None
        return [t for p in parts for t in p]

    def _can_hold(self, ty: Optional[rast.Type], targets) -> bool:
        """Can a place of type `ty` hold one of `targets`? Unknown: yes."""
        if targets is None or ty is None:
            return True
        return any(self._holds(ty, t, set()) for t in targets)

    def _holds(self, ty: Optional[rast.Type], target: rast.Type, seen: Set[str]) -> bool:
        ty = self.types.resolve(ty)
        target = self.types.resolve(target)
        if ty is None or target is None:
            return True
        if isinstance(target, rast.NamedType) and (target.name == 'unknown' or self.types._is_param(target)):
            return True
        if _type_key(ty) == _type_key(target):
            return True
        if isinstance(ty, (rast.RefType, rast.PtrType, rast.ArrayType)):
            return self._holds(ty.inner, target, seen)
        if isinstance(ty, rast.TupleType):
            return any(self._holds(t, target, seen) for t in ty.elements)
        if not isinstance(ty, rast.NamedType):
            return False
        if ty.name == 'unknown' or self.types._is_param(ty):
            return True
        if ty.name in ('String', 'StrView'):
            return isinstance(target, rast.NamedType) and target.name == 'u8'
        if ty.name in seen:
            return False
        seen.add(ty.name)
        if any(self._holds(a, target, seen) for a in ty.args):
            return True
        if ty.name in self.types.structs:
            return any(self._holds(t, target, seen) for _n, t in self.types.struct_fields(ty))
        ed = self.types.enums.get(ty.name)
        if ed is not None:
            return any(self._holds(t, target, seen) for v in ed.variants for t in v.fields)
        return False

    # A type holding views can own what they're in: a `Vec<StrView>` owns its
    # StrViews, and views the u8s in them. A `Span<StrView>` of it views the Vec;
    # a `StrView` out of it views what the element did.

    def _lends_own(self, ty: Optional[rast.Type], targets) -> bool:
        """A view of `targets` lent by a place of view type `ty` is of the
        place's own storage: it owns one of them, and views none like it."""
        viewed = self._targets(ty)
        if targets is None or viewed is None:
            return False
        kinds = {_type_key(self.types.resolve(t)) for t in viewed}
        return self._owns_any(ty, [t for t in targets if _type_key(self.types.resolve(t)) not in kinds])

    def _owns_any(self, ty: Optional[rast.Type], targets) -> bool:
        return any(self._owns(ty, t, set()) for t in targets)

    def _owns(self, ty: Optional[rast.Type], target: rast.Type, seen: Set[str]) -> bool:
        """`_holds`, but not through a view or a raw pointer, and nothing
        unknown. A generic owner's elements are its arguments."""
        ty = self.types.resolve(ty)
        target = self.types.resolve(target)
        if ty is None or target is None or isinstance(ty, rast.RefType):
            return False
        if _type_key(ty) == _type_key(target):
            return True
        if isinstance(ty, rast.ArrayType):
            return self._owns(ty.inner, target, seen)
        if isinstance(ty, rast.TupleType):
            return any(self._owns(t, target, seen) for t in ty.elements)
        if not isinstance(ty, rast.NamedType) or ty.name in ('StrView', 'Span') or ty.name in seen:
            return False
        if ty.name == 'String':
            return isinstance(target, rast.NamedType) and target.name == 'u8'
        seen.add(ty.name)
        if any(self._owns(a, target, seen) for a in ty.args):
            return True
        if ty.name in self.types.structs:
            return any(self._owns(t, target, seen) for _n, t in self.types.struct_fields(ty))
        ed = self.types.enums.get(ty.name)
        return ed is not None and any(self._owns(t, target, seen) for v in ed.variants for t in v.fields)

    def _narrow(self, roots: Roots, ty: Optional[rast.Type]) -> Roots:
        """`roots` for a value of type `ty` taken out of what borrowed them:
        one that holds views stays only if a view like `ty` is of its own
        storage."""
        if not any(self._is_view(e.root.root_ty) for e in roots):
            return roots
        targets = self._targets(ty)
        return tuple(e for e in roots if e.pending or not self._is_view(e.root.root_ty)
                     or self._lends_own(e.root.root_ty, targets))

    @staticmethod
    def _builds_variant(func: rast.Expr) -> bool:
        """`Some(x)`, `Ok(x)`, `Err(x)`: the value holds what it's given."""
        return isinstance(func, rast.Ident) and func.name in ('Some', 'Ok', 'Err')

    def _call_args(self, args, params, result: Optional[rast.Type]) -> List[Roots]:
        """What each of a call's arguments lends its result."""
        targets = self._targets(result)
        lent = []
        for i, arg in enumerate(args):
            param = params[i] if params is not None and i < len(params) else None
            lent.append(self._narrow(self._settle(self._arg(arg, param, targets)), result))
        return lent

    def _lends(self, given, lent: List[Roots], result: Optional[rast.Type], reads: bool = False) -> Roots:
        """What a call's result borrows, `given` arguments that lent it `lent`,
        as sure as the signature makes it. Which argument the result views isn't
        said, so a second that could have lent it leaves none sure. Nor is it
        said that text isn't a literal, or a copy the callee keeps
        (`intern(pool, s.as_view())`): only a method that `reads` its receiver
        and returns the view itself is sure to be of it (`s.as_view()`)."""
        if not self._may_view(result):
            return NONE
        targets = self._targets(result)
        lenders = [i for i, g in enumerate(given) if self._can_hold(self._type(g), targets)]
        text = targets is not None and all(_type_key(self.types.resolve(t)) == 'u8' for t in targets)
        sure = lenders[0] if targets and len(lenders) == 1 and (reads or not text) else None
        place = self._lent_place(given[sure]) if sure is not None else None
        out = NONE
        for i, roots in enumerate(lent):
            out = _union(out, tuple(
                e if i == sure and (e.root is not place or self._owns_any(e.root.root_ty, targets))
                else e._replace(maybe=True) for e in roots))
        return out

    def _lent_place(self, arg: rast.Expr) -> Optional[_Binding]:
        """The local a call's argument or receiver `arg` is a place in."""
        if isinstance(arg, rast.UnaryOp) and arg.op in ('@', '@&', '&', '&mut'):
            arg = arg.operand
        return None if self._through_pointer(arg) else self._place_root(arg)

    def _call(self, expr: rast.Call) -> Roots:
        if isinstance(expr.func, rast.Ident) and expr.func.name == 'sizeof':
            return NONE
        self._expr(expr.func)
        if self._builds_variant(expr.func):
            return self._elements_of(expr.args)
        params = (self.mc.fn_params.get(expr.func.name)
                  if isinstance(expr.func, rast.Ident) else None)
        result = self._type(expr)
        return self._lends(expr.args, self._call_args(expr.args, params, result), result)

    def _method_params(self, ty: Optional[rast.Type], method: str) -> Optional[List[rast.Param]]:
        """The params of `ty`'s one method `method`, or None."""
        while self._is_ref(ty):
            ty = self.types.resolve(ty.inner)
        if not isinstance(ty, rast.NamedType):
            return None
        cands = self.mc.type_methods.get((ty.name, method)) or []
        return list(cands[0].params) if len(cands) == 1 else None

    def _method_call(self, expr: rast.MethodCall) -> Roots:
        result = self._type(expr)
        recv = expr.expr
        if isinstance(recv, rast.Ident) and self.scope.lookup(recv.name) is None:
            # `Type.f(..)` or a global's method: every argument is an argument.
            static = self.types.resolve(rast.NamedType(recv.span, recv.name, []))
            variant = isinstance(static, rast.NamedType) and static.name in self.types.enums
            if variant:
                return self._elements_of(expr.args)
            params = self._method_params(static, expr.method)
            return self._lends(expr.args, self._call_args(expr.args, params, result), result)
        recv_ty = self._type(recv)
        params = self._method_params(recv_ty, expr.method)
        has_self = bool(params) and params[0].name == 'self'
        lends = has_self and _is_lending_param(params[0])
        targets = self._targets(result)
        if (self._is_ref(recv_ty) or not lends or self._lent_payload(recv)
                or not self._can_hold(recv_ty, targets)):
            got = self._settle(self._expr(recv))
        else:
            got = self._lent(recv, targets)
        more = self._call_args(expr.args, params[1:] if has_self else None, result)
        res = self.types.resolve(result)
        reads = (has_self and not self._writes(params[0])
                 and isinstance(res, rast.NamedType) and res.name in ('StrView', 'Span'))
        return self._lends([recv] + expr.args, [self._narrow(got, result)] + more, result, reads)

    @staticmethod
    def _writes(param: rast.Param) -> bool:
        return (getattr(param, 'borrow', None) == rast.Borrow.MUTABLE
                or (isinstance(param.type, rast.RefType) and param.type.mutable)
                or isinstance(param.type, rast.PtrType))

    def _field(self, expr: rast.Field) -> Roots:
        roots = self._expr(expr.expr)
        ty = self._type(expr)
        return self._narrow(roots, ty) if self._may_view(ty) else NONE

    def _index(self, expr: rast.Index) -> Roots:
        if isinstance(expr.index, rast.Range):
            self._settle(self._expr(expr.index))
            return self._sliced(expr)
        roots = self._expr(expr.expr)
        self._settle(self._expr(expr.index))
        return self._narrow(roots, self._type(expr))

    def _slice(self, expr: rast.SliceExpr) -> Roots:
        self._settle(self._expr(expr.start))
        self._settle(self._expr(expr.end))
        return self._sliced(expr)

    def _sliced(self, expr) -> Roots:
        """`base[a..b]`, whose bounds were walked: a view's slice views what it
        does, any other's (a Vec of views included) views the base, and one
        that is no view is a copy."""
        base, ty = self._type(expr.expr), self._type(expr)
        targets = self._targets(ty)
        if self._is_view(base) and (self._is_ref(base) or not self._lends_own(base, targets)):
            return self._narrow(self._settle(self._expr(expr.expr)), ty)
        if self._is_view(ty):
            return self._lent(expr.expr, targets)
        self._settle(self._expr(expr.expr))
        return NONE

    def _struct_lit(self, expr: rast.StructLit) -> Roots:
        return _union(*[self._expr(v) for _n, v in expr.fields])

    def _elements(self, expr) -> Roots:
        return self._elements_of(expr.elements)

    def _elements_of(self, held) -> Roots:
        """A value that holds these whole: their moves land with it."""
        return _union(*[self._expr(e) for e in held])

    def _grouped(self, expr) -> Roots:
        return self._expr(expr.expr)

    def _cast(self, expr: rast.Cast) -> Roots:
        roots = self._expr(expr.expr)
        return NONE if isinstance(self.types.resolve(expr.target), rast.PtrType) else roots

    def _binop(self, expr: rast.BinOp) -> Roots:
        if not expr.shares_left:
            self._settle(self._expr(expr.left))
        self._settle(self._expr(expr.right))
        return NONE

    def _assign_expr(self, expr: rast.AssignExpr) -> Roots:
        self._assign(expr.target, expr.value)
        return NONE

    def _leaves(self, expr) -> Roots:
        if getattr(expr, 'value', None) is not None:
            self._settle(self._expr(expr.value))
        if isinstance(expr, rast.BreakExpr):
            self._leave('breaks')
        elif isinstance(expr, rast.ContinueExpr):
            self._leave('continues')
        else:
            self.state = None
        return NONE

    def _if(self, expr: rast.If) -> Roots:
        self._settle(self._expr(expr.cond))
        before = self._copy()
        then = self._scoped_block(expr.then_block, "end of block")
        after_then = self.state
        self.state = before
        other = NONE
        if expr.else_block is not None:
            other = self._scoped_block(expr.else_block, "end of block")
        self.state = self._join([after_then, self.state])
        return _union(then, other)

    def _match(self, expr: rast.Match) -> Roots:
        scrut = self._settle(self._expr(expr.expr))
        # A payload bound by value is the arm's own: name the scrutinee in the
        # hint. One reached through a reference is lent, as `match @x`'s is.
        lent = (self._is_ref(self._type(expr.expr)) or self._through_pointer(expr.expr)
                or self._through_span(expr.expr)
                or self._lent_payload(self._root_ident(expr.expr))
                or (isinstance(expr.expr, rast.UnaryOp) and expr.expr.op in ('@', '@&')))
        hint = expr.expr.name if isinstance(expr.expr, rast.Ident) and not lent else ""
        before = self._copy()
        outs: List[Optional[State]] = []
        value = NONE
        for arm in expr.arms:
            self.state = dict(before) if before is not None else None
            last = self._last_span(arm.body) if isinstance(arm.body, rast.Block) else arm.body.span
            self._push(last, "end of match arm")
            for name in self._pattern_names(arm.pattern):
                b = self._define(name, None, scrut)
                b.scrutinee, b.lent = hint, lent
                b.matched = Matched(arm, expr.expr)
            if isinstance(arm.body, rast.Block):
                tail = self._block(arm.body)
            else:
                tail = self._expr(arm.body)
            value = _union(value, self._pop(tail))
            outs.append(self.state)
        self.state = self._join(outs) if outs else before
        return value

    def _pattern_names(self, pattern) -> List[str]:
        if isinstance(pattern, rast.IdentPattern):
            return [pattern.name]
        if isinstance(pattern, rast.VariantPattern):
            return [n for p in pattern.fields for n in self._pattern_names(p)]
        if isinstance(pattern, rast.StructPattern):
            return [n for _f, p in pattern.fields for n in self._pattern_names(p)]
        if isinstance(pattern, rast.OrPattern):
            return self._pattern_names(pattern.alternatives[0]) if pattern.alternatives else []
        return []

    def _block_expr(self, expr: rast.Block) -> Roots:
        return self._scoped_block(expr, "end of block")

    EXPRS = {
        rast.Ident: _ident,
        rast.UnaryOp: _unary,
        rast.Call: _call,
        rast.MethodCall: _method_call,
        rast.Field: _field,
        rast.Index: _index,
        rast.SliceExpr: _slice,
        rast.StructLit: _struct_lit,
        rast.TupleLit: _elements,
        rast.ArrayLit: _elements,
        rast.Grouped: _grouped,
        rast.TryOp: _field,
        rast.Cast: _cast,
        rast.BinOp: _binop,
        rast.AssignExpr: _assign_expr,
        rast.ReturnExpr: _leaves,
        rast.BreakExpr: _leaves,
        rast.ContinueExpr: _leaves,
        rast.If: _if,
        rast.Match: _match,
        rast.Block: _block_expr,
    }
