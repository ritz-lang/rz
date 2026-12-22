"""Which value `@c` lends, for a payload of a match on a place (LANGUAGE_SPEC
§8.2).

The payload is a copy, and `@c` is the payload in the place, until the arm
writes the place: assigns it, or anything that holds it, or takes `@&` of it.
Where such a write can have run first, `@c` is the binding's own copy, the
value the arm matched.

Read from the source alone, so the type checker, the view-lifetime check and
the emitter get one answer. A write the arm makes through a call
(`self.reset()`) isn't one. ritz1's twin is match_place.ritz.
"""

from dataclasses import dataclass, fields
from enum import IntEnum
from typing import NamedTuple, Optional, Tuple

import ritz_ast as rast


class Matched(NamedTuple):
    """The match a binding is from: its arm, and the place it matched."""
    arm: rast.MatchArm
    scrutinee: rast.Expr


class Place(NamedTuple):
    """`root.f.g`: a dereference or an index is no step, so `a[i]` is `a`."""
    root: str
    fields: Tuple[str, ...]

    def holds(self, other: 'Place') -> bool:
        """`other` is this place or a part of it."""
        return self.root == other.root and other.fields[:len(self.fields)] == self.fields


class Reach(IntEnum):
    """What can have run before a point of the arm. Paths join at the max."""
    DEAD = 0      # nothing: no path gets here
    CLEAN = 1     # no write
    WRITTEN = 2   # a write, on some path


def place_of(expr: rast.Expr) -> Optional[Place]:
    """The place `expr` names, `@place` included; None for a value."""
    steps = []
    while not isinstance(expr, rast.Ident):
        if isinstance(expr, rast.Field):
            steps.append(expr.field)
            expr = expr.expr
        elif isinstance(expr, (rast.Index, rast.Grouped)):
            expr = expr.expr
        elif isinstance(expr, rast.UnaryOp) and expr.op in ('*', '@', '&'):
            expr = expr.operand
        else:
            return None
    return Place(expr.name, tuple(reversed(steps)))


def write_reaches(matched: Matched, use: rast.Expr) -> bool:
    """A write of the place can have run before `use`, a node of the arm."""
    place = place_of(matched.scrutinee)
    if place is None:
        return False
    walk = _ArmWalk(place, use)
    walk.node(matched.arm.body)
    return walk.reached if walk.met else walk.writes


@dataclass
class _ArmWalk:
    place: Place
    use: rast.Expr
    now: Reach = Reach.CLEAN
    met: bool = False       # the walk passed `use`
    reached: bool = False   # ... after a write
    writes: bool = False    # the arm writes the place somewhere
    # The paths out of the innermost loop.
    breaks: Reach = Reach.DEAD
    continues: Reach = Reach.DEAD

    def write(self) -> None:
        self.writes = True
        if self.now is not Reach.DEAD:
            self.now = Reach.WRITTEN

    def node(self, node) -> None:
        if isinstance(node, (list, tuple)):
            for item in node:
                self.node(item)
            return
        if not isinstance(node, rast.Node) or isinstance(node, rast.Type):
            return
        if node is self.use:
            self.met = True
            self.reached = self.reached or self.now is Reach.WRITTEN
        if isinstance(node, (rast.AssignStmt, rast.AssignExpr)):
            self.node(node.target)
            self.node(node.value)
            target = place_of(node.target)
            if target is not None and target.holds(self.place):
                self.write()
        elif isinstance(node, rast.UnaryOp) and node.op in ('@&', '&mut'):
            self.node(node.operand)
            if place_of(node.operand) == self.place:
                self.write()
        elif isinstance(node, rast.If):
            self.node(node.cond)
            self.branches([node.then_block, node.else_block])
        elif isinstance(node, rast.Match):
            self.node(node.expr)
            self.branches([arm.body for arm in node.arms])
        elif isinstance(node, rast.BinOp) and node.op in ('and', 'or', '&&', '||'):
            self.node(node.left)
            self.branches([node.right, None])
        elif isinstance(node, rast.WhileStmt):
            self.loop(node.cond, node.body)
        elif isinstance(node, rast.ForStmt):
            self.node(node.iter)
            self.loop(None, node.body)
        elif isinstance(node, rast.DeferStmt):
            self.deferred(node.body)
        else:
            for f in fields(node):
                self.node(getattr(node, f.name))
            self.leave(node)

    def leave(self, node: rast.Node) -> None:
        if isinstance(node, (rast.BreakStmt, rast.BreakExpr)):
            self.breaks = max(self.breaks, self.now)
        elif isinstance(node, (rast.ContinueStmt, rast.ContinueExpr)):
            self.continues = max(self.continues, self.now)
        elif not isinstance(node, (rast.ReturnStmt, rast.ReturnExpr)):
            return
        self.now = Reach.DEAD

    def branches(self, bodies) -> None:
        """One of `bodies` runs; None is a path that runs nothing."""
        before, after = self.now, Reach.DEAD
        for body in bodies:
            self.now = before
            self.node(body)
            after = max(after, self.now)
        self.now = after

    def loop(self, cond: Optional[rast.Expr], body: rast.Block) -> None:
        outer = self.breaks, self.continues
        head = self.now
        for _ in range(2):   # the second pass starts after a write in the first
            self.now, self.breaks, self.continues = head, Reach.DEAD, Reach.DEAD
            self.node(cond)
            done = self.now
            self.node(body)
            head = max(head, self.now, self.continues)
        self.now = max(done, head, self.breaks)
        self.breaks, self.continues = outer

    def deferred(self, body: rast.Block) -> None:
        """`body` runs when its block ends, after any write that follows."""
        before = self.now
        self.node(body)
        after = max(before, self.now)
        self.now = Reach.WRITTEN
        self.node(body)
        self.now = after
