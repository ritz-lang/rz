"""
The move checker's walk over statements and expressions (LANGUAGE_SPEC §13).

MoveWalk is MoveChecker's walk, one method per AST node kind, reached through
two dispatch tables keyed on the node's class: STMT_CHECKS and EXPR_CHECKS
(LARB review/5 ritz0 N2, AGAST #3449; they were one if/elif chain each,
`_check_one_stmt` and a 220-line `_check_expr`).  A kind with no entry has no
ownership effect: literals, `sizeof`'s operand, a lambda's body.  Every listed
kind is a direct subclass of rast.Expr or rast.Stmt, so `type(node)` finds
exactly the entry the isinstance chain used to (test_pass_structure.py).

The state it walks over (scopes, loans, the types) and the questions it asks
(`_check_borrow`, `_through_reference`, ...) are MoveChecker's, in
move_checker.py.  Blocks, `defer`s and loops are here too: they are the walk.
"""

from typing import Dict, List, Optional, Set, Tuple

import copy

import array_rules
import deref_rules
import uninit_rules
import ritz_ast as rast
from move_state import OwnershipError, Scope, VarInfo, VarState, _is_lending_param

# One binding's state in a snapshot: (binding, state, move span, moved fields).
Snapshot = Dict[int, Tuple[VarInfo, VarState, Optional[rast.Span], Dict[str, rast.Span]]]


class MoveWalk:
    """The per-node-kind half of MoveChecker (see the module docstring)."""

    # ---- blocks and `defer` --------------------------------------------------

    def _check_block(self, block: rast.Block, value_used: bool = True) -> bool:
        """Check a block expression.

        `value_used` is False when nothing receives the block's value (a
        procedure body, an `if` arm in statement position): its tail is then
        a temporary, or a binding that stays owned, not a move (AGAST #2253).

        Returns True if block definitely returns (via ReturnStmt).
        """
        self._defers.append([])
        try:
            for stmt in block.stmts:
                returned = self._check_stmt(stmt)
                if returned:
                    # Rest of block is dead code - skip checking it
                    # This prevents false positives like "use after move" when the
                    # move is in a return and the "use" is after the return
                    return True
            if block.expr:
                # A block's value is a statement of its own for loans: an arm's
                # `@&c` doesn't meet the next arm's.
                mark = len(self._arg_loans)
                # A bare `t:& T` tail still reads the referent by value, used
                # or not, as on ritz1.
                lent = (isinstance(block.expr, rast.Ident)
                        and self._lent_param(block.expr) is not None)
                self._check_expr(block.expr, is_move_context=value_used or lent)
                self._release_arg_loans(mark)
            # Falling off the end, after the tail value.
            self._run_defers(len(self._defers) - 1)
            self._check_unwritten_drop(self.scope.parent, None)
            return False
        finally:
            self._defers.pop()

    def _run_defers(self, depth: int) -> None:
        """Check the deferred statements of the blocks from `depth` up, innermost
        first and LIFO, as if written here (an exit of those blocks). Each is
        checked in the scope it was written in. A name it uses that is moved
        here is an error at the `defer`; otherwise its own moves count, so a
        deferred move is the binding's last use (LANGUAGE_SPEC §13.7)."""
        for frame in reversed(self._defers[depth:]):
            for stmt, scope in reversed(frame):
                self._run_defer(stmt, scope)

    def _run_defer(self, stmt: rast.DeferStmt, scope: Scope) -> None:
        """One deferred statement, for _run_defers."""
        moved = self._moved_in_defer(stmt, scope)
        if moved is not None:
            if id(stmt) not in self._refused_defers:
                self._refused_defers.add(id(stmt))
                self.errors.append(OwnershipError(
                    f"`{moved}` may be moved before the deferred statement runs",
                    stmt.span))
            return
        saved = self.scope
        self.scope = scope
        try:
            self._push_scope()
            self._check_block(stmt.body)
            self._pop_scope()
        finally:
            self.scope = saved

    def _moved_in_defer(self, stmt: rast.DeferStmt, scope: Scope) -> Optional[str]:
        """The first name the deferred statement uses that is moved (or has a
        field moved out) now, or None."""
        found: List[str] = []

        def walk(node):
            if found:
                return
            if isinstance(node, rast.Ident):
                info = scope.lookup(node.name)
                if info is not None and (info.state == VarState.MOVED or info.moved_fields):
                    found.append(node.name)
                return
            if isinstance(node, list):
                for child in node:
                    walk(child)
            elif isinstance(node, rast.Node):
                for f in node.__dataclass_fields__:
                    child = getattr(node, f)
                    if isinstance(child, (list, rast.Node)):
                        walk(child)
        walk(stmt.body)
        return found[0] if found else None

    # ---- statements ----------------------------------------------------------

    def _check_stmt(self, stmt: rast.Stmt) -> bool:
        """Check a statement for ownership violations. The loans it makes
        that no binding holds end with it (AGAST #2438).

        Returns True if statement definitely returns (terminates control flow).
        """
        mark = len(self._arg_loans)
        try:
            return self._check_one_stmt(stmt)
        finally:
            self._release_arg_loans(mark)

    def _check_one_stmt(self, stmt: rast.Stmt) -> bool:
        """Dispatch on the statement's kind (STMT_CHECKS); True if it ends
        this control flow path."""
        check = self.STMT_CHECKS.get(type(stmt))
        return check(self, stmt) if check is not None else False

    def _binding_type(self, stmt) -> rast.Type:
        """What a `var` or `let` declares: its explicit type if present,
        otherwise inferred from its initializer."""
        if stmt.type:
            return stmt.type
        elif stmt.value:
            return self._infer_expr_type(stmt.value)
        return rast.NamedType(stmt.span, 'unknown', [])

    def _stmt_var(self, stmt: rast.VarStmt) -> bool:
        if stmt.value:
            self._check_expr(stmt.value, is_move_context=True)
        elif (isinstance(self.types.resolve(stmt.type), rast.ArrayType)
                and self.types.is_move_only(stmt.type)):
            # §3.3 (LARB R39): storing an element drops the old one, so
            # every element of a Drop array must hold a value.
            self.errors.append(OwnershipError(
                array_rules.uninitialised_drop_array(stmt.name),
                stmt.name_span or stmt.span))
        self.scope.define(stmt.name, self._binding_type(stmt), stmt.span)
        self._keeps_future(self.scope.vars[stmt.name], stmt.value)
        if stmt.value is None:
            self._start_unwritten(self.scope.vars[stmt.name], stmt)
        self._hold_loans(self.scope.vars[stmt.name], stmt.value, stmt.type)
        return False

    def _start_unwritten(self, info: VarInfo, stmt: rast.VarStmt) -> None:
        """`var x: T` with no initialiser, T with drop glue (§13.6, AGAST
        #4033): each part of T with drop glue starts unwritten, kept as a
        part moved out at the declaration (uninit_rules.py).  The emitter
        clears those parts' drop flags at the declaration
        (`stmt.unwritten_parts`), so neither a first write nor a drop
        touches what the stack held."""
        parts = uninit_rules.unwritten_parts(self.types, stmt.type)
        stmt.unwritten_parts = [p for p in parts if p]
        if not parts:
            return
        info.uninit_span = copy.copy(stmt.name_span or stmt.span)
        if parts == [""]:
            info.state = VarState.MOVED
            info.move_span = info.uninit_span
            return
        for path in parts:
            info.moved_fields[path] = info.uninit_span
            self._field_moves.add((stmt.name, path))

    def _moved_error(self, name: str, info: VarInfo, path: str,
                     moved_at: Optional[rast.Span], span, borrow: bool = False):
        """The error for using `name` (or its part `path`) while it, or a
        part overlapping the use, is moved: or, at the declaration's span,
        not written yet (§13.6, AGAST #4033)."""
        place = f"{name}.{path}" if path else name
        if info.unwritten(moved_at):
            msg = uninit_rules.unwritten_use(place, name)
            # One error per binding: its drop's would say the same again.
            self._unwritten_reported.add(id(info))
        elif borrow and path:
            msg = f"cannot borrow `{name}` - `{place}` has been moved"
        elif borrow:
            msg = f"cannot borrow `{name}` - value has been moved"
        else:
            msg = f"use of moved value: `{place}` (moved at {moved_at})"
        return OwnershipError(msg, span, after_move=True)

    def _raw_written(self, cast: rast.Cast) -> None:
        """`@x as *U` (§13.6, AGAST #4033): x's storage goes to code that
        writes it through a raw pointer (ritzlib's ptr_read memcpys into
        it).  What of x was unwritten counts as written from here, as a
        store through a `*T` is the code's to get right; the emitter sets
        those parts' drop flags (`cast.raw_written`).  Lending x into a `*T`
        parameter without the cast stays a use of it."""
        inner = cast.expr
        while isinstance(inner, rast.Grouped):
            inner = inner.expr
        if not (isinstance(self.types.resolve(cast.target), rast.PtrType)
                and isinstance(inner, rast.UnaryOp) and inner.op in ('@', '@&', '&', '&mut')
                and isinstance(inner.operand, rast.Ident)):
            return
        info = self.scope.lookup(inner.operand.name)
        if info is None or info.uninit_span is None:
            return
        parts = [p for p, at in info.moved_fields.items() if info.unwritten(at)]
        whole = info.state == VarState.MOVED and info.unwritten(info.move_span)
        if not parts and not whole:
            return
        for p in parts:
            del info.moved_fields[p]
        if whole:
            info.state = VarState.OWNED
            info.move_span = None
        cast.raw_written = (inner.operand.name, parts)

    def _check_unwritten_drop(self, stop: Optional[Scope], span) -> None:
        """An exit that drops the bindings of every scope from the current
        one up to `stop` (exclusive; None: the whole fn): a binding there
        still owning its value with a part with drop glue unwritten on some
        path is an error (§13.6, AGAST #4096).  `span` locates it; None puts
        it at the binding's declaration (the end of its block)."""
        scope = self.scope
        while scope is not None and scope is not stop:
            for info in scope.vars.values():
                self._unwritten_at_drop(info, span)
            scope = scope.parent

    def _unwritten_at_drop(self, info: VarInfo, span) -> None:
        """One binding an exit drops (_check_unwritten_drop)."""
        if (info.uninit_span is None or info.state == VarState.MOVED
                or id(info) in self._unwritten_reported):
            return
        path = next((p for p, at in info.moved_fields.items() if info.unwritten(at)), None)
        if path is None:
            return
        self.errors.append(OwnershipError(
            uninit_rules.unwritten_drop(f"{info.name}.{path}", info.name),
            span or info.uninit_span, after_move=True))
        self._unwritten_reported.add(id(info))

    def _stmt_let(self, stmt: rast.LetStmt) -> bool:
        if stmt.value:
            self._check_expr(stmt.value, is_move_context=True)
        self.scope.define(stmt.name, self._binding_type(stmt), stmt.span)
        self._keeps_future(self.scope.vars[stmt.name], stmt.value)
        self._hold_loans(self.scope.vars[stmt.name], stmt.value, stmt.type)
        return False

    def _stmt_let_tuple(self, stmt: rast.LetTupleStmt) -> bool:
        # `let (a, b) = v` (§13.6): v moves, as into a
        # `let`, and each name owns its element (a struct's field, by
        # declaration order), so the emitter drops the names, not v.
        self._check_expr(stmt.value, is_move_context=True)
        elems = self._destructured_types(stmt.value, len(stmt.names))
        for i, name in enumerate(stmt.names):
            span = stmt.name_spans[i] if i < len(stmt.name_spans) else stmt.span
            self.scope.define(name, elems[i], span)
        return False

    def _stmt_expr(self, stmt: rast.ExprStmt) -> bool:
        self._check_expr(stmt.expr, is_move_context=False)
        return False

    def _stmt_assert(self, stmt: rast.AssertStmt) -> bool:
        # Its condition is checked like any expression, as on ritz1: a
        # call's `@&s, @s` is the same conflict there.
        self._check_expr(stmt.condition, is_move_context=False)
        return False

    def _stmt_return(self, stmt: rast.ReturnStmt) -> bool:
        if stmt.value:
            self._check_expr(stmt.value, is_move_context=True)
        self._run_defers(0)
        self._check_unwritten_drop(None, stmt.span)
        # Return terminates this control flow path
        return True

    def _stmt_defer(self, stmt: rast.DeferStmt) -> bool:
        # Nothing runs here: it's checked at each exit (_run_defers).
        if self._defers:
            self._defers[-1].append((stmt, self.scope))
        return False

    def _check_assign(self, target: rast.Expr, value: rast.Expr) -> None:
        """The ownership of `target = value`, for the statement form and the
        expression form (`x = v` as a match arm or `if` body; AGAST #2159).

        The two share every rule, so they share this: an arm body that moves
        a payload binding into an outer binding must mark that binding moved,
        or the emitter drops it at the arm's end and again at its owner's.
        """
        # Check the value first - this is a move. `t = f(t)` reads the
        # old t before the assignment makes t an owner again.
        self._check_expr(value, is_move_context=True)
        # The target (lvalue) is not a move, and assigning to a bare
        # moved-from binding is not a use of it (§13.6). Nor is assigning
        # to a field moved out of a binding: that field is owned again.
        if self._reown_field(target):
            # The emitter sets the field's drop flags again.
            target.reowns_field = True
        elif not isinstance(target, rast.Ident):
            self._check_expr(target, is_move_context=False)
        # A write inside a borrowed place (R11a).
        self._check_mut_use(self._write_place(target), target.span, "assign")
        # After assignment, the target variable becomes owned again
        if isinstance(target, rast.Ident):
            var_info = self.scope.lookup(target.name)
            if var_info:
                var_info.state = VarState.OWNED
                var_info.move_span = None
                var_info.moved_fields = {}

    def _stmt_assign(self, stmt: rast.AssignStmt) -> bool:
        self._check_assign(stmt.target, stmt.value)
        return False

    def _expr_assign(self, expr: rast.AssignExpr, is_move_context: bool) -> None:
        # An assignment expression owns exactly as the statement does; the
        # value it yields is the assigned value, a copy of the target's.
        self._check_assign(expr.target, expr.value)

    def _stmt_asm(self, stmt: rast.AsmStmt) -> bool:
        # §18.6: an `out` or `inout` operand is an assignment of its
        # place for the borrow rules (§13.5); ritz1: ref_check_asm.
        for o in stmt.operands:
            if o.direction in ('out', 'inout'):
                target = rast.Ident(o.span, o.name)
                self._check_mut_use(self._loan_place(target), o.span, "assign")
        return False

    def _stmt_while(self, stmt: rast.WhileStmt) -> bool:
        def iteration():
            # The condition runs at the loop head, on every iteration.
            self._check_expr(stmt.cond, is_move_context=False)
            self._push_scope()
            # A loop body is never a value: its last line is discarded,
            # so an arm's call there is a temporary.
            done = self._check_block(stmt.body, value_used=False)
            self._pop_scope()
            return done
        self._check_loop(iteration)
        return False

    def _stmt_for(self, stmt: rast.ForStmt) -> bool:
        # A `for` walks its iterable in place (§6.3), so it moves nothing:
        # the owner, a temporary included, still drops every element, and a
        # move-only binding is lent (_for_element).
        self._check_expr(stmt.iter, is_move_context=False)
        held = self._for_loan(stmt.iter)
        if held is not None:
            held[0].borrows.append(held[1])

        element = self._for_element(stmt.iter)
        lent = element is not None and self.types.is_move_only(element)

        def iteration():
            self._push_scope()
            if lent:
                # A copy of an element the iterable still drops (§6.3): lent
                # like a payload of a match that owns nothing.
                self.scope.define(stmt.var, element, stmt.span, borrow=rast.Borrow.MUTABLE)
            else:
                self.scope.define(stmt.var, rast.NamedType(stmt.span, 'i64', []), stmt.span)
            # Discarded, as a `while` body's.
            done = self._check_block(stmt.body, value_used=False)
            self._pop_scope()
            return done
        self._check_loop(iteration)
        if held is not None:
            held[0].borrows = [b for b in held[0].borrows if b is not held[1]]
        return False

    def _for_element(self, iterable: rast.Expr) -> Optional[rast.Type]:
        """The type of the element `for x in iterable` binds: an array's, or a
        Vec's or Span's, held by value or behind a reference. None for a
        range or anything else."""
        while isinstance(iterable, rast.Grouped):
            iterable = iterable.expr
        if isinstance(iterable, rast.UnaryOp) and iterable.op in ('@', '@&'):
            iterable = iterable.operand
        if isinstance(iterable, rast.Range):
            return None
        held = self.types.resolve(self._place_type(iterable))
        while isinstance(held, (rast.PtrType, rast.RefType)):
            held = self.types.resolve(held.inner)
        if isinstance(held, rast.ArrayType):
            return self.types.resolve(held.inner)
        return self.types.element_of(held)

    def _stmt_break(self, stmt: rast.BreakStmt) -> bool:
        self._run_loop_defers()
        self._check_loop_exit_drop(stmt.span)
        self._note_loop_exit('breaks')
        return True

    def _stmt_continue(self, stmt: rast.ContinueStmt) -> bool:
        self._run_loop_defers()
        self._check_loop_exit_drop(stmt.span)
        self._note_loop_exit('continues')
        return True

    # ---- loops ------------------------------------------------
    #
    # A loop body runs again with whatever the previous iteration left, so a
    # binding declared outside the loop and moved inside it is moved at the
    # loop head unless every path back there assigned it again. The body is
    # checked once with the entry state and, while that grows the set of
    # moved bindings at the head, again with the merged head state. Paths
    # that `break` don't reach the head; they join the state after the loop.

    def _snapshot(self) -> Snapshot:
        """Every visible binding's state (and its moved-out fields), keyed by
        binding (not name, so a shadowing binding in an inner scope can't
        stand in for an outer one)."""
        out: Snapshot = {}
        scope = self.scope
        while scope:
            for info in scope.vars.values():
                out.setdefault(
                    id(info), (info, info.state, info.move_span, dict(info.moved_fields)))
            scope = scope.parent
        return out

    def _restore(self, snap) -> None:
        for info, state, span, fields in snap.values():
            info.state = state
            info.move_span = span
            info.moved_fields = dict(fields)

    @staticmethod
    def _join(paths) -> Snapshot:
        """Where `paths` meet: each binding of the first path, moved if it is
        moved on any of them, else in the first path's state; a field is
        moved out if it is on any of them."""
        out = dict(paths[0])
        for key, (info, state, span, fields) in paths[0].items():
            merged = dict(fields)
            for p in paths:
                got = p.get(key)
                if got is None:
                    continue
                for fname, fspan in got[3].items():
                    merged.setdefault(fname, fspan)
            for p in paths:
                got = p.get(key)
                if got is not None and got[1] == VarState.MOVED:
                    state, span = VarState.MOVED, got[2]
                    break
            out[key] = (info, state, span, merged)
        return out

    @staticmethod
    def _moved_keys(snap) -> Set:
        out: Set = {k for k, (_i, st, _s, _f) in snap.items() if st == VarState.MOVED}
        out |= {(k, f) for k, (_i, _st, _s, fields) in snap.items() for f in fields}
        return out

    def _check_loop_exit_drop(self, span) -> None:
        """break / continue drops the bindings declared inside the loop."""
        if self._loop_scopes:
            self._check_unwritten_drop(self._loop_scopes[-1], span)

    def _run_loop_defers(self) -> None:
        """break / continue: the defers of the blocks inside the loop."""
        if self._loop_defer_depth:
            self._run_defers(self._loop_defer_depth[-1])

    def _note_loop_exit(self, kind: str) -> None:
        if self._loops:
            self._loops[-1][kind].append(self._snapshot())

    def _check_loop(self, iteration) -> None:
        """Check a loop whose one iteration `iteration()` checks (returning
        True if the body never falls through to the loop head)."""
        head = self._snapshot()
        for _ in range(8):           # moves only grow; 8 passes is plenty
            self._restore(head)
            frame = {'breaks': [], 'continues': []}
            self._loops.append(frame)
            self._loop_defer_depth.append(len(self._defers))
            self._loop_scopes.append(self.scope)
            try:
                done = iteration()
            finally:
                self._loop_defer_depth.pop()
                self._loop_scopes.pop()
            self._loops.pop()
            back = list(frame['continues'])
            if not done:
                back.append(self._snapshot())
            new_head = self._join([head] + back)
            if self._moved_keys(new_head) == self._moved_keys(head):
                break
            head = new_head
        # Leaving: the condition failed at the head, or a `break`.
        self._restore(self._join([head] + frame['breaks']))

    # ---- expressions ---------------------------------------------------------

    def _check_expr(self, expr: rast.Expr, is_move_context: bool = False):
        """Check an expression for ownership violations, by its kind
        (EXPR_CHECKS).

        Args:
            expr: The expression to check
            is_move_context: True if this expression's value will be moved
        """
        check = self.EXPR_CHECKS.get(type(expr))
        if check is not None:
            check(self, expr, is_move_context)

    def _expr_ident(self, expr: rast.Ident, is_move_context: bool) -> None:
        var_info = self.scope.lookup(expr.name)
        if not var_info:
            if is_move_context:
                self._check_global_move_out(expr)
            return
        # Check if variable has been moved
        if var_info.state == VarState.MOVED:
            self.errors.append(self._moved_error(
                expr.name, var_info, "", var_info.move_span, expr.span))
            return
        # Used whole after a field was moved out.
        if var_info.moved_fields:
            fname, fspan = next(iter(var_info.moved_fields.items()))
            self.errors.append(self._moved_error(
                expr.name, var_info, fname, fspan, expr.span))
            return

        # If this is a move context and type is not Copy, mark as moved.
        # A by-value `name: T` parameter (Borrow.CONST) owns its value
        # (§13.2) and moves like any binding. A `name:& T`
        # parameter's value stays the caller's, so it can't move.
        if is_move_context and not self._is_copy_type(var_info.ritz_type):
            if var_info.borrow == rast.Borrow.MUTABLE:
                self._reject_move_out(expr.span)
                return
            # Not while a loan of it is live (LARB R57).
            if self._check_move_borrowed(expr.name, var_info, (), expr.span):
                return
            var_info.state = VarState.MOVED
            var_info.move_span = expr.span
            # The emitter clears the binding's drop flag here.
            expr.moves_binding = True

    def _expr_binop(self, expr: rast.BinOp, is_move_context: bool) -> None:
        # Binary ops don't move their operands (they borrow or copy)
        if not expr.shares_left:
            self._check_expr(expr.left, is_move_context=False)
        self._check_expr(expr.right, is_move_context=False)

    def _expr_unary(self, expr: rast.UnaryOp, is_move_context: bool) -> None:
        if expr.op in ('&', '@'):
            # Shared borrow - check the operand exists and isn't moved
            # Both legacy & and RERITZ @ are immutable borrows
            self._check_borrow(expr.operand, mutable=False, span=expr.span)
        elif expr.op in ('&mut', '@&'):
            # Mutable borrow - check no other borrows exist
            # Both legacy &mut and RERITZ @& are mutable borrows
            self._check_borrow(expr.operand, mutable=True, span=expr.span)
        elif expr.op == '*':
            # Dereference - check the pointer expression
            self._check_expr(expr.operand, is_move_context=False)
            if is_move_context and self._through_reference(expr) \
                    and self.types.is_move_only(self._place_type(expr)):
                self._reject_move_out(expr.span)
        else:
            self._check_expr(expr.operand, is_move_context=False)

    def _expr_call(self, expr: rast.Call, is_move_context: bool) -> None:
        if isinstance(expr.func, rast.Ident) and expr.func.name == 'sizeof':
            # sizeof's operand is never evaluated: it neither moves nor
            # uses its operand (`sizeof(key)` does not move key).
            return
        # Function arguments are moved (unless Copy)
        # Borrows created for arguments are released after the call completes
        # (unless the reference escapes, which we don't track yet)
        self._check_expr(expr.func, is_move_context=False)

        # Save borrow states before processing arguments
        borrow_states_before = self._save_borrow_states()

        params = (self.fn_params.get(expr.func.name)
                  if isinstance(expr.func, rast.Ident) else None)
        self._in_args += 1
        slots = [p.type for p in params] if params else self._payload_slots(expr)
        operands = []
        for i, arg in enumerate(expr.args):
            param = params[i] if params and i < len(params) else None
            operands.append(self._check_operand(
                arg, not _is_lending_param(param), slots[i] if i < len(slots) else None))
            self._check_place_borrow(arg, param)
        self._in_args -= 1
        self._hold_operands(expr, operands)

        # Release borrows that were created for this call
        # (borrows don't outlive the call unless stored somewhere)
        self._restore_borrow_states(borrow_states_before)
        self._mark_temporary(expr, is_move_context)

    def _expr_method_call(self, expr: rast.MethodCall, is_move_context: bool) -> None:
        # The receiver is borrowed (auto-ref) unless the method takes it
        # by value. An argument moves when every method of
        # that name takes it by value.
        unwraps = self._intrinsic_consumes_receiver(expr)
        by_value = (self._method_takes_self(expr) or self._takes_place_behind(expr)
                    or unwraps)
        operands = [self._check_operand(expr.expr, by_value)]
        self._check_ref_receiver(expr)
        # A receiver taken `self: @&T` or `self:& T` is a mutable borrow of
        # its place.
        if self._lends_self_mut(expr) and self._holds_by_value(expr.expr):
            self._check_mut_use(self._loan_place(expr.expr), expr.expr.span, "borrow")
        borrow_states_before = self._save_borrow_states()
        # `E.V(args)` builds a variant, which owns its payload.
        is_variant = self.types.variant_value_type(
            expr, lambda n: self.scope.lookup(n) is not None) is not None
        # `unwrap_or`'s default is the call's value, imported from ritzlib or not.
        lazy_default = expr.method == 'unwrap_or' and bool(self._carrier_fields(expr.expr))
        self._in_args += 1
        slots = self._payload_slots(expr) if is_variant else []
        for i, arg in enumerate(expr.args):
            param = self._method_param(expr, i)
            slot = slots[i] if i < len(slots) else param.type if param else None
            taken = is_variant or lazy_default or self._method_arg_moves(expr, i)
            operands.append(self._check_operand(arg, taken, slot))
            self._check_place_borrow(arg, param)
        self._in_args -= 1
        # The default runs once the carrier is spent, so nothing is left to hold.
        if not lazy_default:
            self._hold_operands(expr, operands)
        self._restore_borrow_states(borrow_states_before)
        self._mark_temporary(expr, is_move_context)

    def _receiver_is_borrowed(self, place: rast.Expr) -> bool:
        """Is `place` the referent of an `@T`/`@&T`/`*T`/`name:& T`?"""
        if self._through_reference(place):
            return True
        if not isinstance(place, rast.Ident):
            return False
        info = self.scope.lookup(place.name)
        if info is None:
            return False
        return isinstance(self.types.resolve(info.ritz_type),
                          (rast.PtrType, rast.RefType))

    def _intrinsic_consumes_receiver(self, call: rast.MethodCall) -> bool:
        """Does `call` move a move-only payload out of its receiver?

        `.unwrap()` is the emitter's intrinsic, not an impl method, and so is
        `.unwrap_or(d)` where no `ritzlib.option` / `ritzlib.result` declares
        it: it reads `Some`/`Ok`'s payload and hands it to the caller. For a
        move-only payload the carrier is therefore moved, not borrowed (AGAST #2159);
        borrowed, its scope-end drop and the payload's binding both free it.
        The payload's own type is all that matters here: a copy payload is
        read out of a borrowed receiver as any copy is, and one of unknown type
        counts as move-only.
        """
        if call.method not in ('unwrap', 'unwrap_or'):
            return False
        # `unwrap_or` takes its carrier whole: an error it doesn't give back
        # is dropped.
        fields = self._carrier_fields(call.expr)
        taken = fields[:1] if call.method == 'unwrap' else fields
        moves = any(self.types.is_move_only(f) for f in taken)
        unknown = call.method == 'unwrap' and not fields
        if (moves or unknown) and self._receiver_is_borrowed(call.expr):
            # The payload has an owner elsewhere: taking it out would leave
            # two, so this is the usual "cannot move out of a reference".
            self._reject_move_out(call.expr.span)
            return False
        return moves

    def _carrier_fields(self, receiver: rast.Expr) -> List[rast.Type]:
        """The payload types of the Option or Result `receiver` is or refers
        to, the `Some` / `Ok` one first; empty for any other type."""
        ty = self.types.resolve(self._receiver_type(receiver))
        if ty is None or isinstance(ty, rast.NamedType) and ty.name == 'unknown':
            ty = self.types.resolve(self._place_type(receiver))   # an element, `o[0]`
        while isinstance(ty, (rast.PtrType, rast.RefType)):
            ty = self.types.resolve(ty.inner)
        if not isinstance(ty, rast.NamedType):
            return []
        variants = {'Option': ('Some',), 'Result': ('Ok', 'Err')}.get(ty.name.split('$', 1)[0], ())
        return [f for v in variants for f in self._variant_fields(ty, v) or []]

    def _expr_grouped(self, expr: rast.Grouped, is_move_context: bool) -> None:
        self._check_expr(expr.expr, is_move_context=is_move_context)

    def _expr_field(self, expr: rast.Field, is_move_context: bool) -> None:
        if is_move_context and self._through_deref(expr) \
                and self.types.is_move_only(self._part_type(
                    self.types.resolve(self._loan_type(expr.expr)), expr.field)):
            # `deref` lends the T: its move-only field can't be taken (§7.7).
            self._check_expr(expr.expr, is_move_context=False)
            self._reject_move_out(expr.span)
        elif self._numbered_struct_field(expr) is not None:
            # `h.0` of a struct: no such field, in any position.
            # The one error: it's no use of `h`, so what moved out of `h`
            # doesn't add a second.
            self.errors.append(OwnershipError(
                deref_rules.no_field(self._numbered_struct_field(expr), expr.field),
                expr.name_span or expr.span))
        elif self._field_owner(expr) is not None:
            self._check_owned_field(expr, self._field_owner(expr), is_move_context)
        else:
            self._check_unowned_field(expr, is_move_context)

    def _check_unowned_field(self, expr: rast.Field, is_move_context: bool) -> None:
        """A field of something no binding owns here: a reference's referent,
        an element, a global or a temporary."""
        # Field access doesn't move the struct (unless the result is moved)
        self._check_expr(expr.expr, is_move_context=False)
        if not is_move_context:
            return
        if self._through_reference(expr):
            # `p[i].f`: _field_path_type doesn't type an element.
            if self.types.is_move_only(self._field_path_type(expr) or self._place_type(expr)):
                self._reject_move_out(expr.span)
        elif self._moves_out_of_element(expr):
            self.errors.append(OwnershipError(array_rules.MOVE_OUT_OF_ELEMENT, expr.span))
        elif self._check_global_move_out(expr):
            pass
        elif self.types.is_move_only(self._field_path_type(expr)):
            self._move_out_of_temporary(expr)

    def _move_out_of_temporary(self, moved: rast.Field) -> None:
        """`f().a.b` moves a move-only field out of a temporary: the
        temporary is still dropped at the end of its statement, all but the
        part moved out (`temp_moved`, its paths), as a binding's is (§13.6).
        A part of a type with its own `drop` is not taken apart: that drop
        would see a half-moved value, so the whole is left undropped."""
        fields: List[str] = []
        temp = moved
        while isinstance(temp, rast.Field):
            fields.append(temp.field)
            temp = temp.expr
        fields.reverse()
        while isinstance(temp, rast.Grouped):
            temp = temp.expr
        if getattr(temp, 'drop_temp', None) is None:
            return
        owner = self.types.resolve(temp.drop_temp)
        for name in fields:
            if owner is None or self.types.has_own_drop(owner):
                self._unmark_temporary(temp)
                return
            owner = self.types.resolve(self._part_type(owner, name))
        temp.temp_moved = getattr(temp, 'temp_moved', set()) | {'.'.join(fields)}
        moved.moves_field = True

    def _expr_index(self, expr: rast.Index, is_move_context: bool) -> None:
        self._check_expr(expr.expr, is_move_context=False)
        self._check_expr(expr.index, is_move_context=False)
        if is_move_context and self._through_reference(expr) \
                and self.types.is_move_only(self._place_type(expr)):
            self._reject_move_out(expr.span)
        elif is_move_context and self._moves_out_of_element(expr):
            self.errors.append(OwnershipError(array_rules.MOVE_OUT_OF_ELEMENT, expr.span))

    def _expr_range(self, expr: rast.Range, is_move_context: bool) -> None:
        """A `for`'s or a slice's bounds: each is read, not taken."""
        for bound in (expr.start, expr.end):
            if bound is not None:
                self._check_expr(bound, is_move_context=False)

    def _expr_struct_lit(self, expr: rast.StructLit, is_move_context: bool) -> None:
        slots = dict(self.types.struct_fields(self._infer_expr_type(expr)))
        operands = []
        for name, value in expr.fields:
            operands.append(self._check_operand(value, True, slots.get(name)))
        self._hold_operands(expr, operands)
        self._mark_temporary(expr, is_move_context)

    def _expr_elements(self, expr, is_move_context: bool) -> None:
        """An array or tuple literal owns its elements, wherever the literal
        itself goes (AGAST #2238)."""
        ty = self.types.resolve(self._infer_expr_type(expr))
        if isinstance(ty, rast.ArrayType):
            slots = [ty.inner] * len(expr.elements)
        elif isinstance(ty, rast.TupleType) and len(ty.elements) == len(expr.elements):
            slots = ty.elements
        else:
            slots = [None] * len(expr.elements)
        operands = []
        for element, slot in zip(expr.elements, slots):
            operands.append(self._check_operand(element, True, slot))
        self._hold_operands(expr, operands)
        self._mark_temporary(expr, is_move_context)

    def _expr_interp_string(self, expr: rast.InterpString, is_move_context: bool) -> None:
        """A placeholder's value is formatted, not taken: each is a read, so
        only a consuming call inside one (`{t.burn()}`) moves."""
        for part in expr.exprs:
            self._check_expr(part, is_move_context=False)

    def _expr_array_fill(self, expr: rast.ArrayFill, is_move_context: bool) -> None:
        # `[v; n]` owns its value like a literal owns its elements, so
        # `[t; 2]` with `t:& Res` moves out of the reference.
        self._check_expr(expr.value, is_move_context=True)
        # It copies that one value into each element: n > 1 of a
        # move-only one would drop it n times.
        if expr.count > 1 and self.types.is_move_only(self._fill_value_type(expr.value)):
            self.errors.append(OwnershipError(array_rules.FILL_MOVE_ONLY, expr.span))

    def _expr_match(self, expr: rast.Match, is_move_context: bool) -> None:
        # What a reference reaches stays its owner's, and an element its
        # array's: matching it only reads.
        reads = (self._through_reference(expr.expr)
                 or self._element_root(expr.expr) is not None)
        self._check_expr(expr.expr, is_move_context=not reads)
        # The match owns a scrutinee it moved.
        owned = self._owned_scrutinee_type(expr.expr)
        expr.owns_scrutinee = owned
        if owned is not None:
            self._unmark_temporary(self._lent_value(expr.expr))
        lent = None if owned is not None else self._lent_scrutinee_type(expr.expr)
        # Each arm starts from the state before the match. After it, a
        # binding is moved if an arm that falls through moved it; an arm
        # that leaves (`break`, `return`, ...) took its moves with it.
        before = self._snapshot()
        outs = []
        mark = len(self._arg_loans)
        for arm in expr.arms:
            self._restore(before)
            self._release_arg_loans(mark)
            if not self._check_arm(expr, arm, owned, lent, is_move_context):
                outs.append(self._snapshot())
        if outs:
            self._restore(self._join(outs))

    def _check_arm(self, match: rast.Match, arm: rast.MatchArm, owned, lent,
                   is_move_context: bool) -> bool:
        """One arm of `match`, in a scope of its own; True if it leaves."""
        self._push_scope()
        # Pattern bindings
        self._check_pattern(arm.pattern)
        if owned is not None:
            self._own_payload(arm, owned)
        elif lent is not None:
            self._lend_payload(arm, lent)
        if isinstance(arm.body, rast.Block):
            left = self._check_block(arm.body, value_used=is_move_context)
        else:
            self._check_expr(arm.body, is_move_context=is_move_context)
            left = isinstance(arm.body, (rast.BreakExpr, rast.ContinueExpr, rast.ReturnExpr))
        self._pop_scope()
        return left

    def _expr_break(self, expr: rast.BreakExpr, is_move_context: bool) -> None:
        self._run_loop_defers()
        self._check_loop_exit_drop(expr.span)
        self._note_loop_exit('breaks')

    def _expr_continue(self, expr: rast.ContinueExpr, is_move_context: bool) -> None:
        self._run_loop_defers()
        self._check_loop_exit_drop(expr.span)
        self._note_loop_exit('continues')

    def _expr_return(self, expr: rast.ReturnExpr, is_move_context: bool) -> None:
        if expr.value is not None:
            self._check_expr(expr.value, is_move_context=True)
        self._run_defers(0)
        self._check_unwritten_drop(None, expr.span)

    def _expr_try(self, expr: rast.TryOp, is_move_context: bool) -> None:
        # `e?` consumes `e` whichever way it goes: the Err payload moves into
        # the returned Err even when the expression's value is discarded, so
        # the carrier is moved, not dropped at its scope end.
        self._check_expr(expr.expr, is_move_context=True)
        self._tries += 1
        # The Err path returns through every block's defers; the Ok path
        # goes on, so their moves don't carry past the `?`.
        if self._defers and any(self._defers):
            snap = self._snapshot()
            self._run_defers(0)
            self._check_unwritten_drop(None, expr.span)
            self._restore(snap)
        else:
            self._check_unwritten_drop(None, expr.span)
        # The payload nobody takes is a temporary, as a call's value is.
        self._mark_temporary(expr, is_move_context)

    def _expr_await(self, expr: rast.Await, is_move_context: bool) -> None:
        """`await operand` (§16.2).  An async call's arguments move into its
        future as into any call, and the future, or a poll source's answer,
        is the await's to use up.  A future kept in a binding is read where
        it is; a move-only result leaves it, so it is awaited once.  What
        the await gives is a value nobody owns yet, as a call's is: a
        temporary unless something takes it."""
        operand = expr.expr
        while isinstance(operand, rast.Grouped):
            operand = operand.expr
        if isinstance(operand, rast.Ident):
            self._check_expr(operand, is_move_context=False)
            kept = self.scope.lookup(operand.name)
            if (kept is not None and kept.state == VarState.OWNED
                    and kept.future_gives is not None
                    and self.types.is_move_only(kept.future_gives)):
                kept.state = VarState.MOVED
                kept.move_span = operand.span
        else:
            self._check_expr(operand, is_move_context=True)
        if is_move_context:
            return
        ty = self._awaited_type(expr)
        if self.types.is_move_only(ty):
            expr.drop_temp = ty

    def _expr_cast(self, expr: rast.Cast, is_move_context: bool) -> None:
        # `v as T` hands its operand's value on: it moves wherever the
        # cast does (`t as Res` with `t:& Res` copied out).
        self._raw_written(expr)
        self._check_ref_cast(expr)
        self._check_expr(expr.expr, is_move_context=is_move_context)

    def _expr_if(self, expr: rast.If, is_move_context: bool) -> None:
        # If expression with proper control flow handling:
        # - Save state before branches
        # - If a branch returns, its moves don't affect code after the if
        # - If both branches return, code after if is dead
        # - For if/else where neither returns, each branch checks independently
        self._check_expr(expr.cond, is_move_context=False)

        # Save state before entering branches
        saved_states = self.scope.save_states()

        # Check then branch
        self._push_scope()
        then_returns = self._check_block(expr.then_block, value_used=is_move_context)
        self._pop_scope()

        # Save state after then branch (captures moves in then)
        states_after_then = self.scope.save_states()

        if not expr.else_block:
            # No else branch - if then returns, restore pre-if state
            # (the non-return path is when condition is false)
            if then_returns:
                self.scope.restore_states(saved_states)
            else:
                # The condition-false path keeps what was unwritten.
                self._keep_unwritten(saved_states)
            # If then doesn't return, merge: either then path moved or condition was false
            # Conservative: if moved in then, mark as potentially moved
            return

        # Always restore to pre-if state for else branch
        # (else branch doesn't see moves from then branch)
        self.scope.restore_states(saved_states)

        self._push_scope()
        else_returns = self._check_block(expr.else_block, value_used=is_move_context)
        self._pop_scope()

        # After if/else, merge states:
        # - If both return, code after is dead, state doesn't matter
        # - If only then returns, keep state from else (the current one)
        # - If only else returns, keep state from then (restore after_then)
        # - If neither returns, conservatively mark moved in EITHER branch as moved
        if then_returns:
            pass
        elif else_returns:
            self.scope.restore_states(states_after_then)
        else:
            self._merge_branches(states_after_then)

    def _keep_unwritten(self, other) -> None:
        """Join the current state with `other` (a save_states) for what
        is unwritten (§13.6, AGAST #4033): a part unwritten on either path
        may be unwritten here.  Moves keep their own (older) rule."""
        for name, (state, span, fields) in other.items():
            info = self.scope.lookup(name)
            if info is None or info.uninit_span is None:
                continue
            if state == VarState.MOVED and info.unwritten(span):
                info.state = VarState.MOVED
                info.move_span = span
            for fname, at in fields.items():
                if info.unwritten(at):
                    info.moved_fields.setdefault(fname, at)

    def _merge_branches(self, states_after_then) -> None:
        """Neither branch of an if/else returned: a binding moved in either
        is moved after it, and so is a field moved out in either (AGAST
        #2171).  The current state is the else branch's."""
        states_after_else = self.scope.save_states()
        for name, (then_state, then_move_span, then_fields) in states_after_then.items():
            else_info = states_after_else.get(name)
            if not else_info:
                continue
            else_state, else_move_span, else_fields = else_info
            var_info = self.scope.lookup(name)
            if not var_info:
                continue
            # If moved in either branch, mark as moved
            if then_state == VarState.MOVED or else_state == VarState.MOVED:
                var_info.state = VarState.MOVED
                var_info.move_span = then_move_span or else_move_span
            merged = dict(then_fields)
            for fname, fspan in else_fields.items():
                merged.setdefault(fname, fspan)
            var_info.moved_fields = merged

    def _expr_block(self, expr: rast.Block, is_move_context: bool) -> None:
        self._push_scope()
        self._check_block(expr)
        self._pop_scope()

    STMT_CHECKS = {
        rast.VarStmt: _stmt_var,
        rast.LetStmt: _stmt_let,
        rast.LetTupleStmt: _stmt_let_tuple,
        rast.ExprStmt: _stmt_expr,
        rast.AssertStmt: _stmt_assert,
        rast.ReturnStmt: _stmt_return,
        rast.DeferStmt: _stmt_defer,
        rast.AssignStmt: _stmt_assign,
        rast.AsmStmt: _stmt_asm,
        rast.WhileStmt: _stmt_while,
        rast.ForStmt: _stmt_for,
        rast.BreakStmt: _stmt_break,
        rast.ContinueStmt: _stmt_continue,
    }

    def _expr_heap(self, expr: rast.HeapExpr, is_move_context: bool) -> None:
        # `heap v` moves `v` into the allocation, which outlives the block.
        self._check_expr(expr.expr, is_move_context=True)

    EXPR_CHECKS = {
        rast.Ident: _expr_ident,
        rast.AssignExpr: _expr_assign,
        rast.BinOp: _expr_binop,
        rast.UnaryOp: _expr_unary,
        rast.Call: _expr_call,
        rast.MethodCall: _expr_method_call,
        rast.Grouped: _expr_grouped,
        rast.Field: _expr_field,
        rast.Index: _expr_index,
        rast.Range: _expr_range,
        rast.StructLit: _expr_struct_lit,
        rast.ArrayLit: _expr_elements,
        rast.TupleLit: _expr_elements,
        rast.ArrayFill: _expr_array_fill,
        rast.InterpString: _expr_interp_string,
        rast.Match: _expr_match,
        rast.BreakExpr: _expr_break,
        rast.ContinueExpr: _expr_continue,
        rast.ReturnExpr: _expr_return,
        rast.TryOp: _expr_try,
        rast.Cast: _expr_cast,
        rast.If: _expr_if,
        rast.Block: _expr_block,
        rast.HeapExpr: _expr_heap,
        rast.Await: _expr_await,
    }
