"""
What a local holds at each point of a fn body, for two rules: a view must not
outlive the value it borrows from (LANGUAGE_SPEC §13.5's second rule), and a
local must be written before it's read (§13.6, init_parts.py).

A **view type** is `StrView`, `Span<T>`, `@T` or `@&T`, or a struct, enum,
tuple, array or generic argument holding one. A raw `*T` isn't one. A
`BoxFuture<T>` is one: its call's future keeps what the call was lent, and
nothing in its type says what that was.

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
`StrView` out of it doesn't: what a value keeps of its borrows goes by its type
(`_narrow`).

A root goes when its block, match arm or loop body ends, when it's moved (the
move checker's `moves_binding`), or when it's assigned. A read of a binding
that borrows from a gone root, on any path, is an error at the read naming
both. The walk is flow-sensitive: branches join, a path that leaves (`return`,
`break`, `continue`) joins nothing after it, and a loop body runs until what
reaches its head stops changing, so a view read at the top of an iteration
sees the last iteration's root. A fn's value that borrows from any local root,
by-value parameters included, is an error where the root was lent: every one
goes as the fn returns.

Not checked: a view stored through a reference or pointer, in a global, or by
a callee (`v.push(s.as_view())`); a part of a root moved out (`h.s`); `defer`
bodies. ritz1's twin is view_life.ritz; test_view_outlives_root.py and
test_unwritten_drop_parts.py hold all three compilers to the same words.
"""

from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Set, Tuple

import init_parts
import ritz_ast as rast
from match_place import Matched, write_reaches
from move_state import OwnershipError, _is_lending_param, _subst, _type_key
from future_rules import FUTURE
from ref_rules import view_escapes, view_outlives
from boxed_future import BOX_TYPE, BOXED_SUFFIX
from unreachable_call import is_unreachable_call


@dataclass(eq=False)
class _Binding:
    name: str
    ty: Optional[rast.Type]
    # A match payload bound by value: the scrutinee to name in the hint.
    scrutinee: str = ""
    # A payload of `match @x`: a reference into x, whatever its type reads.
    lent: bool = False
    # The match that bound it, for a payload.
    matched: Optional[Matched] = None
    # Its type where it was lent: `ty`, or a payload's as the typing pass has it.
    lent_as: Optional[rast.Type] = None
    # A parameter; `name:& T` holds the caller's place, not one of its own.
    is_param: bool = False
    is_borrow: bool = False
    # A `var` with no initialiser: the parts it's written by (init_parts.py),
    # and the bit of the first in State.unwritten.
    parts: List[init_parts.Part] = field(default_factory=list)
    first_part: int = 0


@dataclass(frozen=True)
class _Gone:
    """Where a root went: `how` is view_outlives's ("dropped at F:L:C (end
    of block)"), `scrutinee` the match it was bound by value from."""
    how: str
    scrutinee: str = ""
    # A move still in flight: where the value lands decides (`_settle`,
    # `_reroot`), so it isn't gone yet.
    pending: bool = False


@dataclass(frozen=True)
class _Root:
    """A borrow of `binding`: `gone` is None while it lives. `at` is where it
    was first lent, `place_ty` the type of the place lent there if that is or
    holds a view, and `sure` is whether the value can only be that borrow: a
    call's result may be something else its fn could reach. Two borrows that
    differ only in those are one."""
    binding: _Binding
    gone: Optional[_Gone]
    at: rast.Span = field(compare=False)
    sure: bool = field(default=True, compare=False)
    place_ty: Optional[rast.Type] = field(default=None, compare=False)

    @property
    def pending(self) -> bool:
        return self.gone is not None and self.gone.pending


# What a value borrows from, in the order the roots were met, so reports are
# stable.
Roots = Tuple[_Root, ...]

NONE: Roots = ()

# What a `BoxFuture` views: whatever its call was lent, which its type can't
# say (boxed_future.py).  Any place can hold it.
ANYTHING = rast.NamedType(None, 'unknown', [])


def _is_box(ty: Optional[rast.Type]) -> bool:
    return isinstance(ty, rast.NamedType) and ty.name.split('$', 1)[0] == BOX_TYPE


def _boxes(name: str) -> bool:
    """Whether the fn or method `name` is an async fn's `$boxed`."""
    return name.split('$', 1)[-1].split('$', 1)[0] == BOXED_SUFFIX[1:]


@dataclass
class State:
    """What each binding borrows from, and the parts no path here has surely
    written: a bit each (_Binding.first_part)."""
    borrows: Dict[_Binding, Roots] = field(default_factory=dict)
    unwritten: int = 0

    def copy(self) -> 'State':
        return State(dict(self.borrows), self.unwritten)


def _union(*sets: Roots) -> Roots:
    out: List[_Root] = []
    for s in sets:
        for entry in s:
            if entry not in out:
                out.append(entry)
            elif entry.sure:
                i = out.index(entry)
                if not out[i].sure:
                    out[i] = entry
    return tuple(out)


@dataclass(frozen=True)
class _Viewed:
    """What a view points at: a `ty`, or a `run` of them (StrView, Span<T>)."""
    ty: rast.Type
    run: bool


@dataclass(frozen=True)
class _Lender:
    """An argument or receiver of a call: `ty` is its place's type when it's
    lent (`owns`), else its value's. A `held` one the fn could keep for
    itself: a place lent mutably (`s.into_view()` hands out the buffer), or
    a view passed as an argument (`keep(s.as_view())` may copy it). `sliced`:
    the place is lent to a StrView or Span<T> param, so a text it returns may
    be such a copy too, or a literal (`verdict(@bytes)`)."""
    roots: Roots
    ty: Optional[rast.Type]
    owns: bool
    held: bool
    sliced: bool = False


def _strip(roots: Roots) -> Roots:
    """`roots` less the moves in flight."""
    return tuple(r for r in roots if not r.pending)


def _at(span) -> str:
    return f"{span.file}:{span.line}:{span.column}"


class _Scope:
    def __init__(self, parent: Optional['_Scope']):
        self.parent = parent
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
        self.escapes: List[OwnershipError] = []
        self.state: Optional[State] = State()
        self.scope = _Scope(None)
        self._fn: Optional[rast.FnDef] = None
        # A type parameter in scope -> the methods its bounds give it.
        self._bound_methods: Dict[Tuple[str, str], List[rast.Param]] = {}
        self._traits: Dict[str, rast.TraitDef] = {}
        self._reported: Set[Tuple[int, _Gone]] = set()
        self._escaped: Set[_Binding] = set()
        self._read_unwritten: Set[int] = set()
        self._part_count = 0
        self._decl_parts: Dict[int, Tuple[int, List[init_parts.Part]]] = {}
        # Per open loop: the states at its `break`s and `continue`s.
        self._loops: List[Dict[str, List[State]]] = []

    def check(self, module: rast.Module) -> List[OwnershipError]:
        self._traits = {i.name: i for i in module.items if isinstance(i, rast.TraitDef)}
        for item in module.items:
            if isinstance(item, rast.FnDef):
                self._check_fn(item)
            elif isinstance(item, rast.ImplBlock):
                for m in item.methods:
                    self._check_fn(m)
        # §13.5's return rule on a bare reference is the typing pass's.
        if not self.mc.typed or not self.mc.typed.errors:
            self.errors += self.escapes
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
        if ty.name in ('StrView', 'Span') or _is_box(ty):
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
        return None if self.state is None else self.state.copy()

    @staticmethod
    def _join(states) -> Optional[State]:
        live = [s for s in states if s is not None]
        if not live:
            return None
        out = State()
        for s in live:
            out.unwritten |= s.unwritten
            for b, roots in s.borrows.items():
                out.borrows[b] = _union(out.borrows.get(b, NONE), roots)
        return out

    def _kill(self, root: _Binding, gone: _Gone, *pending: Roots) -> List[Roots]:
        """`root` is gone: so is every borrow of it, in the state and in
        `pending` (values in flight, an arm's tail); those come back."""
        def kill(roots: Roots) -> Roots:
            return tuple(replace(r, gone=gone) if r.binding is root and r.gone is None else r
                         for r in roots)
        if self.state is not None:
            for b, roots in self.state.borrows.items():
                self.state.borrows[b] = kill(roots)
        return [kill(p) for p in pending]

    def _settle(self, roots: Roots) -> Roots:
        """A value that leaves the fn's locals (a call's argument, a return):
        a root moved in it is gone for every view of it."""
        for r in roots:
            if r.pending:
                self._kill(r.binding, _Gone(r.gone.how))
        return _strip(roots)

    def _reroot(self, roots: Roots, owner: _Binding) -> Roots:
        """A value stored in local `owner`: a root moved in it now lives as
        long as `owner` does, and so do the views of it (the heap a `String`
        or `Vec` owns moves with it)."""
        moved = [r.binding for r in roots if r.pending]
        def move(rs: Roots) -> Roots:
            return _union(tuple(replace(r, binding=owner) if r.binding in moved and r.gone is None else r
                                for r in rs))
        if moved and self.state is not None:
            for b, held in self.state.borrows.items():
                self.state.borrows[b] = move(held)
        return move(_strip(roots))

    def _use(self, b: _Binding, expr: rast.Ident) -> None:
        if self.state is None or not self.state.borrows.get(b):
            return
        for r in self._narrow(self.state.borrows[b], self._type(expr)):
            if r.gone is None or r.pending:
                continue
            key = (id(b), r.gone)
            if key not in self._reported:
                self._reported.add(key)
                self.errors.append(OwnershipError(
                    view_outlives(b.name, r.binding.name, r.gone.how, r.gone.scrutinee), expr.span))
            return

    def _escape(self, roots: Roots) -> Roots:
        """`roots`, borrowed by the fn's value: a local one is an error. One
        that moved out with the value lives on; one read after it went was
        reported there."""
        fn_type = self._fn.ret_type
        if self.state is None or fn_type is None or not self._is_view(fn_type):
            return roots
        moved = [r.binding for r in roots if r.pending]
        told = [gone for _b, gone in self._reported]
        viewed = self._targets(fn_type)
        for r in roots:
            b = r.binding
            if not r.sure or b in moved or b.is_borrow or b in self._escaped or r.gone in told:
                continue
            if not self._owns(b.lent_as, viewed):
                continue
            self._escaped.add(b)
            self.escapes.append(OwnershipError(view_escapes(b.name, b.is_param), r.at))
        return roots

    # ---- definite initialisation (init_parts.py) -------------------------------

    def _start_unwritten(self, b: _Binding, decl: rast.Stmt, ty: Optional[rast.Type]) -> None:
        """`decl` is `var b: ty` with no initialiser. A loop body's keeps its
        parts from one walk to the next."""
        if id(decl) not in self._decl_parts:
            self._decl_parts[id(decl)] = (self._part_count, init_parts.parts_of(self.types, ty))
            self._part_count += len(self._decl_parts[id(decl)][1])
        b.first_part, b.parts = self._decl_parts[id(decl)]
        if self.state is not None:
            self.state.unwritten |= ((1 << len(b.parts)) - 1) << b.first_part

    def _parts_at(self, place: rast.Expr) -> Optional[init_parts.Place]:
        """The parts of an uninitialised `var` that `place` covers or is in."""
        steps: List[rast.Expr] = []
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped)):
            if not isinstance(place, rast.Grouped):
                steps.append(place)
            place = place.expr
        if not isinstance(place, rast.Ident):
            return None
        b = self.scope.lookup(place.name)
        if b is None or not b.parts:
            return None
        return init_parts.Place(b, place.span, steps[::-1])

    def _read_parts(self, place: rast.Expr) -> None:
        """`place` is read: each part it covers must be written by now."""
        at = self._parts_at(place)
        if at is None or self.state is None or at.binding.first_part in self._read_unwritten or at.is_array_len():
            return
        part = at.first_unwritten(self.state.unwritten)
        if part is not None:
            self._read_unwritten.add(at.binding.first_part)
            self.errors.append(OwnershipError(init_parts.read_before_write(at.binding.name, part), at.span))

    def _write_parts(self, place: rast.Expr) -> None:
        """`place` is written, or handed over to be."""
        at = self._parts_at(place)
        if at is not None and self.state is not None:
            self.state.unwritten &= ~at.mask()

    def _write_named(self, name: str) -> None:
        b = self.scope.lookup(name)
        if b is not None and b.parts and self.state is not None:
            self.state.unwritten &= ~init_parts.Place(b, None, []).mask()

    # ---- scopes --------------------------------------------------------------

    def _define(self, name: str, ty: Optional[rast.Type], roots: Roots) -> _Binding:
        b = _Binding(name, ty)
        self.scope.names[name] = b
        if self.state is not None:
            self.state.borrows[b] = roots
        return b

    def _push(self) -> None:
        self.scope = _Scope(self.scope)

    def _pop(self, span, why: str, tail: Roots = NONE) -> Roots:
        """Leave a scope whose last line is at `span`: its bindings are
        dropped, for every borrow of them, `tail` included."""
        scope = self.scope
        self.scope = scope.parent
        for b in scope.names.values():
            if any(r.binding is b and r.pending for r in tail):
                continue      # moved out as the scope's value
            gone = _Gone(f"dropped at {_at(span)} ({why})", b.scrutinee)
            tail = self._kill(b, gone, tail)[0]
            if self.state is not None:
                self.state.borrows.pop(b, None)
                self.state.unwritten &= ~init_parts.Place(b, None, []).mask()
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
        self._bound_methods = {
            (param, sig.name): sig.params
            for owner in (impl, fn) if owner is not None
            for param, bounds in owner.type_param_bounds.items()
            for trait in bounds if trait in self._traits
            for sig in self._traits[trait].methods}
        self._fn = fn
        self.state = State()
        self.scope = _Scope(None)
        self._part_count = 0
        self._decl_parts = {}
        self._read_unwritten = set()
        try:
            for p in fn.params:
                b = self._define(p.name, p.type, NONE)
                b.is_param = True
                b.is_borrow = p.borrow == rast.Borrow.MUTABLE
            self._settle(self._escape(self._block(fn.body)))
        finally:
            self.types.set_params(())
            self._fn = None

    def _block(self, block: rast.Block) -> Roots:
        """The statements of `block`, in the current scope; its tail's roots."""
        tail = NONE
        for stmt in block.stmts:
            self._settle(tail)
            # An `unsafe` block's bindings are the enclosing block's.
            tail = self._block(stmt.body) if isinstance(stmt, rast.UnsafeBlock) else self._stmt(stmt)
        if block.expr is not None:
            self._settle(tail)
            return self._expr(block.expr)
        return tail

    def _scoped_block(self, block: rast.Block, why: str) -> Roots:
        self._push()
        tail = self._block(block)
        return self._pop(self._last_span(block), why, tail)

    def _stmt(self, stmt: rast.Stmt) -> Roots:
        if isinstance(stmt, (rast.LetStmt, rast.VarStmt)):
            roots = self._expr(stmt.value) if stmt.value is not None else NONE
            ty = stmt.type or (self._type(stmt.value) if stmt.value is not None else None)
            b = self._define(stmt.name, ty, NONE)
            if stmt.value is None:
                self._start_unwritten(b, stmt, ty)
            roots = self._reroot(roots, b)
            if self.state is not None and self._may_view(self.types.resolve(ty)):
                self.state.borrows[b] = roots
        elif isinstance(stmt, rast.LetTupleStmt):
            roots = self._settle(self._expr(stmt.value))
            for name in stmt.names:
                self._define(name, None, roots)
        elif isinstance(stmt, rast.ExprStmt):
            self._settle(self._expr(stmt.expr))
        elif isinstance(stmt, rast.AssertStmt):
            self._settle(self._expr(stmt.condition))
        elif isinstance(stmt, rast.ReturnStmt):
            self._settle(self._escape(self._expr(stmt.value)))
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
        elif isinstance(stmt, rast.AsmStmt):
            for operand in stmt.operands:
                if operand.direction != 'out':
                    self._read_parts(rast.Ident(operand.span, operand.name))
            for operand in stmt.operands:
                self._write_named(operand.name)
        # `defer`: not checked (module docstring).
        return NONE

    def _leave(self, kind: str) -> None:
        if self._loops and self.state is not None:
            self._loops[-1][kind].append(self.state.copy())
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
                self.state.borrows[b] = roots if self._may_view(self.types.resolve(b.ty)) else NONE
            self._write_parts(target)
            return
        # A store into a part of a local adds to what it borrows.
        self._walk_place(target)
        b = self._place_root(target)
        if b is None or b.lent or self._is_ref(self.types.resolve(b.ty)) or self._through_pointer(target):
            self._settle(roots)
            return
        roots = self._reroot(roots, b)
        if self.state is not None and self._may_view(self._type(target)):
            self.state.borrows[b] = _union(self.state.borrows.get(b, NONE), roots)

    def _walk_place(self, target: rast.Expr) -> None:
        """The reads in a store's target, `a[i].f`: its index and the base
        behind a reference, not the root it writes into."""
        if self._through_pointer(target):
            self._read_parts(target)
        elif not self._stores_element(target):
            self._write_parts(target)
        while isinstance(target, (rast.Field, rast.Index, rast.Grouped)):
            if isinstance(target, rast.Index):
                self._expr(target.index)
            target = target.expr
        if not isinstance(target, rast.Ident):
            self._expr(target)

    def _loop(self, body: rast.Block, cond: Optional[rast.Expr] = None,
              var: Optional[str] = None, var_roots: Roots = NONE) -> None:
        """A loop: its body runs until the state at its head stops growing."""
        if isinstance(cond, rast.BoolLit) and cond.value:
            cond = None      # `loop`
        head = self._copy()
        exits: List[Optional[State]] = []
        for _ in range(8):
            self.state = head.copy() if head is not None else None
            frame: Dict[str, List[State]] = {'breaks': [], 'continues': []}
            self._loops.append(frame)
            try:
                if cond is not None:
                    self._expr(cond)
                exits = [self._copy()] if cond is not None else []
                self._push()
                if var is not None:
                    self._define(var, None, var_roots)
                self._block(body)
                self._pop(self._last_span(body), "end of loop body")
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
        if walk is not None:
            return walk(self, expr)
        self._children(expr)
        return NONE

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
        roots = self.state.borrows.get(b, NONE) if self.state is not None else NONE
        if roots:
            roots = self._taken(roots, self._type(expr))
        if getattr(expr, 'moves_binding', False):
            gone = _Gone(f"moved at {_at(expr.span)}", pending=True)
            roots = _union(roots, (_Root(b, gone, expr.span),))
        return roots

    def _read_ident(self, expr: rast.Ident) -> Roots:
        self._read_parts(expr)
        return self._ident(expr)

    def _base(self, place: rast.Expr) -> Roots:
        """The place under a field or index step: only the part the whole
        place names is read, which its caller has judged."""
        if isinstance(place, rast.Ident):
            return self._ident(place)
        if isinstance(place, rast.Grouped):
            return self._base(place.expr)
        if isinstance(place, rast.Field):
            return self._field_of(place)
        if isinstance(place, rast.Index):
            return self._index_of(place)
        return self._expr(place)

    def _place_root(self, place: rast.Expr) -> Optional[_Binding]:
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            place = place.expr
        if isinstance(place, rast.Ident):
            return self.scope.lookup(place.name)
        return None

    def _lent(self, place: rast.Expr, reads: bool = False, owns: bool = True) -> Roots:
        """What `@place` borrows from: its root, or what a reference root
        refers to. Walks the place, `reads` being a loan nothing can write
        through; any other hands it over to be written. `owns` is whether the
        borrower can view the place itself, and not just what it views."""
        roots = self._base(place)
        if reads or self._through_pointer(place):
            self._read_parts(place)
        else:
            self._write_parts(place)
        root = place
        while isinstance(root, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            root = root.expr
        b = self.scope.lookup(root.name) if isinstance(root, rast.Ident) else None
        if b is None:
            return roots
        root_ty = self.types.resolve(b.ty) if b.ty is not None else self._type(root)
        if not reads and self._is_ref(root_ty) and self.state is not None and not self._through_pointer(place):
            # The borrower may point the reference somewhere else.
            self.state.borrows[b] = tuple(replace(r, sure=False) for r in self.state.borrows.get(b, NONE))
        if not owns:
            return roots
        b.lent_as = root_ty
        if (b.lent and not self._reads_copy(b, place)) or self._is_ref(root_ty) or self._through_pointer(place):
            return roots
        place_ty = self._type(place)
        return _union(roots, (_Root(b, None, root.span, place_ty=place_ty if self._is_view(place_ty) else None),))

    def _reads_copy(self, b: Optional[_Binding], use: rast.Expr) -> bool:
        """`@b` at `use` is lent payload `b`'s own copy: its place, or the
        place that is in, may have been written by then."""
        while b is not None and b.lent:
            if write_reaches(b.matched, use):
                return True
            root = self._root_ident(b.matched.scrutinee)
            b = self.scope.lookup(root.name) if isinstance(root, rast.Ident) else None
        return False

    def _through_pointer(self, place: rast.Expr) -> bool:
        """A step of `place` reads through a reference or pointer, or an
        element of a view."""
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped, rast.SliceExpr)):
            base = self._type(place.expr)
            if self._is_ref(base):
                return True
            if isinstance(place, rast.Index) and isinstance(base, rast.NamedType) and base.name in ('Span', 'StrView'):
                return True
            place = place.expr
        return isinstance(place, rast.UnaryOp) and place.op == '*'

    @staticmethod
    def _stores_element(place: rast.Expr) -> bool:
        """A store to `place` writes inside an array."""
        while isinstance(place, (rast.Field, rast.Index, rast.Grouped)):
            if isinstance(place, rast.Index):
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

    def _arg(self, arg: rast.Expr, param: Optional[rast.Param], targets) -> _Lender:
        """What argument `arg` of a call whose result views `targets` can lend
        it: a place lent to a `:&` param or as `@place`, if that place can
        hold what the result views, else what the argument's value borrows."""
        place = None
        if isinstance(arg, rast.UnaryOp) and arg.op in ('@', '@&', '&', '&mut'):
            place = arg.operand
        elif param is not None and getattr(param, 'borrow', None) == rast.Borrow.MUTABLE \
                and not self._is_ref(self._type(arg)):
            place = arg
        if place is None:
            return _Lender(self._expr(arg), self._value_type(arg), owns=False, held=True)
        roots = self._lent(place, reads=self._only_reads(param), owns=self._can_lend(place, targets))
        slot = self.types.resolve(param.type) if param is not None else None
        return _Lender(roots, self._type(place), owns=True, held=place is arg or arg.op in ('@&', '&mut'),
                       sliced=isinstance(slot, rast.NamedType) and slot.name in ('StrView', 'Span'))

    def _sure(self, lenders: List[_Lender], result: Optional[rast.Type]) -> Roots:
        """What `lenders` lend a call's `result`, each marked `sure` when the
        result views something the lender has and nothing that outlives the fn
        could have lent: an owned string can only come from `@local`, but
        `find(table, @key)` may view the table. What only a `Result`'s error
        views counts for nothing: errors carry literals. Neither does what a
        lender keeps in an enum, whose text is often its variant's name."""
        if isinstance(result, rast.NamedType) and result.name == 'Result' and result.args:
            result = result.args[0]
        targets = self._targets(result) or []
        out: List[_Root] = []
        for lender in lenders:
            rest = [other for other in lenders if other is not lender]
            sure = any(self._has(lender, t) and not any(self._outlives_fn(other, t) for other in rest)
                       for t in targets)
            out += [r if sure else replace(r, sure=False) for r in lender.roots]
        return _union(tuple(out))

    def _has(self, lender: _Lender, target: _Viewed) -> bool:
        if target.ty is ANYTHING or lender.held or lender.sliced and target.run and self._key(target.ty) == 'u8':
            return False
        if lender.owns:
            return self._owns(lender.ty, [target], in_enum=False) and not self._views(lender.ty, target)
        return self._views(lender.ty, target)

    def _views(self, ty: Optional[rast.Type], target: _Viewed) -> bool:
        if target.ty is ANYTHING:
            return False
        return any(v.run == target.run and self._key(v.ty) == self._key(target.ty)
                   for v in self._targets(ty) or [])

    def _owns_alone(self, ty: Optional[rast.Type], target: _Viewed) -> bool:
        """`ty` holds a `target` of its own and no view of one, which it could
        pass on instead."""
        return self._owns(ty, [target]) and not self._views(ty, target)

    def _key(self, ty: Optional[rast.Type]) -> str:
        return _type_key(self.types.resolve(ty))

    def _outlives_fn(self, lender: _Lender, target: _Viewed) -> bool:
        """`lender` may lend a `target` that isn't one of this fn's locals'."""
        if lender.roots and not any(r.binding.is_borrow for r in lender.roots):
            return False
        if lender.owns:
            return self._can_hold(lender.ty, [target])
        if isinstance(lender.ty, rast.PtrType):
            return self._can_hold(lender.ty.inner, [target])
        # A view's own place isn't lent: only what it views is.
        viewed = self._targets(lender.ty) if self._is_view(lender.ty) else []
        return viewed is None or any(self._can_hold(v.ty, [target]) for v in viewed)

    def _value_type(self, arg: rast.Expr) -> Optional[rast.Type]:
        """`arg`'s type. The typing pass leaves a slice to its slot: one of a
        view (`text[a..b]`) is a view like it."""
        ty = self._type(arg)
        sliced = isinstance(arg, rast.SliceExpr) or isinstance(arg, rast.Index) and isinstance(arg.index, rast.Range)
        if ty is not None or not sliced:
            return ty
        base = self._type(arg.expr)
        while self._is_ref(base):
            base = self.types.resolve(base.inner)
        return base if isinstance(base, rast.NamedType) and base.name in ('Span', 'StrView') else None

    def _only_reads(self, param: Optional[rast.Param]) -> bool:
        """`param` is an `@T`, which its fn can't write through."""
        ty = self.types.resolve(param.type) if param is not None else None
        return isinstance(ty, rast.RefType) and not ty.mutable \
            and param.borrow != rast.Borrow.MUTABLE

    # ---- what a view views ---------------------------------------------------
    #
    # The call rule goes by type, as §13.5's return rule does: `@x` lends a
    # view-typed result only if x's type can hold what that result views. A
    # `StrView` views `u8`s, a `Span<T>` and an `@T` view `T`s.

    def _targets(self, ty: Optional[rast.Type], seen: Optional[Set[str]] = None):
        """What a value of `ty` views (_Viewed), or None when that isn't known."""
        ty = self.types.resolve(ty)
        if ty is None:
            return None
        if isinstance(ty, rast.RefType):
            return [_Viewed(ty.inner, run=False)]
        if isinstance(ty, rast.ArrayType):
            return self._targets(ty.inner, seen)
        if isinstance(ty, rast.TupleType):
            return self._merge_targets([self._targets(t, seen) for t in ty.elements])
        if not isinstance(ty, rast.NamedType) or self.types._is_param(ty):
            return []
        if ty.name == 'StrView':
            return [_Viewed(rast.NamedType(ty.span, 'u8', []), run=True)]
        if ty.name == 'Span':
            return [_Viewed(ty.args[0], run=True)] if ty.args else None
        if _is_box(ty):
            return [_Viewed(ANYTHING, run=False)]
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

    def _can_lend(self, place: rast.Expr, targets) -> bool:
        """Can a view of `targets` view into `place` itself, and not just what
        `place` views?"""
        ty = self._type(place)
        if not self._is_view(ty):
            return self._can_hold(ty, targets)
        return any(self._owns_alone(ty, t) for t in targets or [])

    def _owns(self, ty: Optional[rast.Type], targets, in_enum: bool = True) -> bool:
        """Does a value of `ty` surely hold one of `targets` as its own? What
        it reaches through a reference, or through a raw pointer no `drop` of
        its type frees, is someone else's; a type that isn't known holds
        none. `in_enum`: a variant's payload counts."""
        return targets is not None and any(self._owns_one(ty, t, set(), in_enum) for t in targets)

    def _owns_one(self, ty: Optional[rast.Type], target: _Viewed, seen: Set[str], in_enum: bool) -> bool:
        if target.ty is ANYTHING:
            return True
        ty = self.types.resolve(ty)
        if ty is None:
            return False
        key = self._key(target.ty)
        if _is_box(ty) and key == FUTURE:
            return True
        if not target.run and _type_key(ty) == key:
            return True
        if isinstance(ty, rast.ArrayType):
            return ty.size != 0 and (self._key(ty.inner) == key
                                     or self._owns_one(ty.inner, target, seen, in_enum))
        if isinstance(ty, rast.TupleType):
            return any(self._owns_one(t, target, seen, in_enum) for t in ty.elements)
        if not isinstance(ty, rast.NamedType) or self.types._is_param(ty) or _type_key(ty) in seen:
            return False
        seen.add(_type_key(ty))
        if ty.name in self.types.enums:
            if not in_enum:
                return False
            ed = self.types.enums[ty.name]
            subst = dict(zip(ed.type_params or [], ty.args))
            parts = [_subst(t, subst) for v in ed.variants for t in v.fields]
        else:
            parts = [t for _n, t in self.types.struct_fields(ty)]
        if self.types.has_own_drop(ty):
            # What a type frees, it owns: a run of it, as a Vec's buffer is.
            parts = [rast.ArrayType(t.span, 1, t.inner) if isinstance(t, rast.PtrType) else t for t in parts]
        return any(self._owns_one(t, target, seen, in_enum) for t in parts)

    def _narrow(self, roots: Roots, ty: Optional[rast.Type]) -> Roots:
        """`roots` for a value of type `ty` taken out of what borrowed them: a
        place that holds views stays only if a view like `ty` is of its own
        storage."""
        if all(r.place_ty is None for r in roots):
            return roots
        targets = self._targets(ty) or []
        return tuple(r for r in roots if r.pending or r.place_ty is None
                     or any(self._owns_alone(r.place_ty, t) for t in targets))

    def _taken(self, roots: Roots, ty: Optional[rast.Type]) -> Roots:
        """_narrow, and one that is no view keeps only the moves in flight."""
        if self._may_view(ty):
            return self._narrow(roots, ty)
        return tuple(r for r in roots if r.pending)

    def _can_hold(self, ty: Optional[rast.Type], targets) -> bool:
        """Can a place of type `ty` hold one of `targets`? Unknown: yes."""
        if targets is None or ty is None:
            return True
        return any(self._holds(ty, t.ty, set()) for t in targets)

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

    @staticmethod
    def _builds_variant(func: rast.Expr) -> bool:
        """`Some(x)`, `Ok(x)`, `Err(x)`: the value holds what it's given."""
        return isinstance(func, rast.Ident) and func.name in ('Some', 'Ok', 'Err')

    def _lenders(self, args, params, result: Optional[rast.Type]) -> List[_Lender]:
        """A call's arguments, walked: what each lends its `result`."""
        targets = self._targets(result)
        out: List[_Lender] = []
        for i, arg in enumerate(args):
            param = params[i] if params is not None and i < len(params) else None
            got = self._arg(arg, param, targets)
            out.append(replace(got, roots=self._settle(got.roots)))
        return out

    def _lent_result(self, lenders: List[_Lender], result: Optional[rast.Type], called: str = '') -> Roots:
        """What the call of `called` gives, borrowed from `lenders`.  A future
        keeps everything it was lent, and so does its box."""
        if _boxes(called):
            return _union(*[lender.roots for lender in lenders])
        return self._narrow(self._sure(lenders, result), result) if self._may_view(result) else NONE

    def _held(self, args) -> Roots:
        """What a variant built of `args` borrows: it holds the arguments
        themselves, so their moves land with it."""
        return _union(*[self._arg(arg, None, None).roots for arg in args])

    def _call(self, expr: rast.Call, gives: Optional[rast.Type] = None) -> Roots:
        """What the call's value borrows; `gives`, the type it is read as when
        that isn't the call's own (an awaited call's result, not its future)."""
        if isinstance(expr.func, rast.Ident) and expr.func.name == 'sizeof':
            return NONE
        if is_unreachable_call(expr):
            self.state = None
            return NONE
        self._expr(expr.func)
        params = (self.mc.fn_params.get(expr.func.name)
                  if isinstance(expr.func, rast.Ident) else None)
        if self._builds_variant(expr.func):
            return self._held(expr.args)
        result = gives if gives is not None else self._type(expr)
        called = expr.func.name if isinstance(expr.func, rast.Ident) else ''
        return self._lent_result(self._lenders(expr.args, params, result), result, called)

    def _method_params(self, ty: Optional[rast.Type], method: str) -> Optional[List[rast.Param]]:
        """The params of `ty`'s one method `method`, or None."""
        while self._is_ref(ty):
            ty = self.types.resolve(ty.inner)
        if not isinstance(ty, rast.NamedType):
            return None
        if self.types._is_param(ty):
            return self._bound_methods.get((ty.name, method))
        cands = self.mc.type_methods.get((ty.name, method)) or []
        return list(cands[0].params) if len(cands) == 1 else None

    def _method_call(self, expr: rast.MethodCall, gives: Optional[rast.Type] = None) -> Roots:
        """As `_call`, the receiver one of the lenders."""
        result = gives if gives is not None else self._type(expr)
        recv = expr.expr
        if isinstance(recv, rast.Ident) and self.scope.lookup(recv.name) is None:
            # `Type.f(..)` or a global's method: every argument is an argument.
            static = self.types.resolve(rast.NamedType(recv.span, recv.name, []))
            ed = self.types.enums.get(static.name) if isinstance(static, rast.NamedType) else None
            if ed is not None and any(v.name == expr.method for v in ed.variants):
                return self._held(expr.args)
            params = self._method_params(static, expr.method)
            return self._lent_result(self._lenders(expr.args, params, result), result, expr.method)
        recv_ty = self._type(recv)
        params = self._method_params(recv_ty, expr.method)
        has_self = bool(params) and params[0].name == 'self'
        lends = has_self and _is_lending_param(params[0])
        by_place = lends and not self._is_ref(recv_ty)
        if by_place:
            owns = not self._lent_payload(recv) and self._can_lend(recv, self._targets(result))
            got = self._lent(recv, reads=self._only_reads(params[0]), owns=owns)
        else:
            got = self._expr(recv)
        held = lends and not self._only_reads(params[0])
        receiver = _Lender(self._settle(got), recv_ty, by_place, held)
        rest = self._lenders(expr.args, params[1:] if has_self else None, result)
        return self._lent_result([receiver] + rest, result, expr.method)

    def _field(self, expr: rast.Field) -> Roots:
        self._read_parts(expr)
        return self._field_of(expr)

    def _field_of(self, expr: rast.Field) -> Roots:
        return self._taken(self._base(expr.expr), self._type(expr))

    def _index(self, expr: rast.Index) -> Roots:
        if not isinstance(expr.index, rast.Range):
            self._read_parts(expr)
        return self._index_of(expr)

    def _index_of(self, expr: rast.Index) -> Roots:
        if isinstance(expr.index, rast.Range):
            return self._sliced(expr.expr, expr.index)
        roots = self._base(expr.expr)
        self._settle(self._expr(expr.index))
        return self._taken(roots, self._type(expr))

    def _slice(self, expr: rast.SliceExpr) -> Roots:
        return self._sliced(expr.expr, expr)

    def _sliced(self, base: rast.Expr, bounds) -> Roots:
        """`base[a..b]`: a view's slice borrows what the view does, any
        other's the base."""
        self._settle(self._expr(bounds.start))
        self._settle(self._expr(bounds.end))
        ty = self._type(base)
        if isinstance(ty, rast.NamedType) and ty.name in ('Span', 'StrView') or self._is_ref(ty):
            return self._settle(self._expr(base))
        return self._lent(base)

    def _struct_lit(self, expr: rast.StructLit) -> Roots:
        return _union(*[self._expr(v) for _n, v in expr.fields])

    def _elements(self, expr) -> Roots:
        return _union(*[self._expr(e) for e in expr.elements])

    def _try(self, expr: rast.TryOp) -> Roots:
        return self._taken(self._expr(expr.expr), self._type(expr))

    def _awaited(self, expr: rast.Await) -> Optional[rast.Type]:
        """What `await` gives: an async fn's or method's declared result, or a
        poll source's `T`, as the typing pass found it; None where it didn't."""
        ty = self.mc.typed.awaited(expr, within=self._fn) if self.mc.typed else None
        return self.types.resolve(ty) if ty is not None else None

    def _await(self, expr: rast.Await) -> Roots:
        """`await e` is the value e gives once Ready (§16.2): an async call's
        result, lent what that call was lent as a sync call's would be, or a
        poll source's payload."""
        operand = expr.expr
        while isinstance(operand, rast.Grouped):
            operand = operand.expr
        gives = self._awaited(expr)
        if isinstance(operand, rast.Call):
            return self._call(operand, gives)
        if isinstance(operand, rast.MethodCall):
            return self._method_call(operand, gives)
        return self._taken(self._expr(operand), gives)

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
            self._settle(self._escape(self._expr(expr.value)))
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
                or self._lent_payload(self._root_ident(expr.expr))
                or (isinstance(expr.expr, rast.UnaryOp) and expr.expr.op in ('@', '@&')))
        hint = expr.expr.name if isinstance(expr.expr, rast.Ident) and not lent else ""
        before = self._copy()
        outs: List[Optional[State]] = []
        value = NONE
        for arm in expr.arms:
            self.state = before.copy() if before is not None else None
            self._push()
            held = scrut
            if isinstance(arm.pattern, rast.VariantPattern) and arm.pattern.name == 'Err':
                held = tuple(replace(r, sure=False) for r in scrut)      # as _sure has it
            for name in self._pattern_names(arm.pattern):
                b = self._define(name, None, held)
                b.scrutinee, b.lent = hint, lent
                b.matched = Matched(arm, expr.expr)
            if isinstance(arm.body, rast.Block):
                tail = self._block(arm.body)
                last = self._last_span(arm.body)
            else:
                tail = self._expr(arm.body)
                last = arm.body.span
            value = _union(value, self._pop(last, "end of match arm", tail))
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
        rast.Ident: _read_ident,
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
        rast.TryOp: _try,
        rast.Await: _await,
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
