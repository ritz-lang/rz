"""
Constant Expression Evaluator for Ritz

Evaluates compile-time constant expressions for use in:
- Array size declarations: [SIZE]u8, [1 << 9]u32
- static_assert conditions (future)
- const fn evaluation (future)
"""

import dataclasses
import functools
from typing import Callable, Dict, Iterable, Optional
import ritz_ast as rast


# The longest array either compiler lays out: LLVM's array count is 32-bit.
MAX_ARRAY_LEN = 2147483647


class ConstEvalError(Exception):
    """Raised when a constant expression cannot be evaluated."""
    pass


# What an expression that never has a constant value is, as ritz1's
# const_fault.ritz says it.
_NOT_FOLDABLE = {
    rast.NullLit: "`null` is not a number",
    rast.StringLit: "a string is not a number",
    rast.CStringLit: "a string is not a number",
    rast.InterpString: "a string is not a number",
    rast.FloatLit: "a float is not an integer",
    rast.BoolLit: "a bool is not a number",
    rast.Call: "a call is not a constant",
    rast.MethodCall: "a call is not a constant",
    rast.Field: "a field is not a constant",
    rast.Index: "an indexed value is not a constant",
    rast.SliceExpr: "an indexed value is not a constant",
    rast.StructLit: "a struct or tuple literal is not a number",
    rast.TupleLit: "a struct or tuple literal is not a number",
    rast.ArrayLit: "an array is not a number",
    rast.ArrayFill: "an array is not a number",
    rast.Range: "a range is not a number",
    rast.If: "an `if` is not a constant",
    rast.Match: "a `match` is not a constant",
    rast.TryOp: "a `?` is not a constant",
    rast.Await: "an `await` is not a constant",
}


def _not_foldable(expr: rast.Expr) -> ConstEvalError:
    return ConstEvalError(_NOT_FOLDABLE.get(type(expr), "this expression is not a constant"))


def is_sizeof(expr: rast.Expr) -> bool:
    return (isinstance(expr, rast.Call) and isinstance(expr.func, rast.Ident)
            and expr.func.name == 'sizeof')


def initializer_has_sizeof(expr: Optional[rast.Expr]) -> bool:
    """Is a `sizeof` part of a constant initializer's value: through the
    operators and casts a fold takes, and an array or struct literal's parts?
    ritz1's initializer_sizeofs."""
    if isinstance(expr, (rast.Grouped, rast.Cast)):
        return initializer_has_sizeof(expr.expr)
    if isinstance(expr, rast.UnaryOp):
        return initializer_has_sizeof(expr.operand)
    if isinstance(expr, rast.BinOp):
        return initializer_has_sizeof(expr.left) or initializer_has_sizeof(expr.right)
    if isinstance(expr, rast.ArrayLit):
        return any(initializer_has_sizeof(e) for e in expr.elements)
    if isinstance(expr, rast.ArrayFill):
        return initializer_has_sizeof(expr.value)
    if isinstance(expr, rast.StructLit):
        return any(initializer_has_sizeof(value) for _, value in expr.fields)
    return is_sizeof(expr)


# The operators with two spellings, as errors name them.
_CANONICAL_OP = {'!': 'not', '&&': 'and', '||': 'or'}


def _op_spelling(expr) -> str:
    """The operator of BinOp or UnaryOp `expr`: `+%` for a wrapping `+`."""
    op = _CANONICAL_OP.get(expr.op, expr.op)
    return f"{op}%" if getattr(expr, 'wrapping', False) else op


class ConstEvaluator:
    """Evaluates constant expressions at compile time.

    Supports:
    - Integer literals
    - Named constants
    - Binary operations: +, -, *, /, %, <<, >>, &, |, ^
      (`+%`, `-%`, `*%` are the same operators with `BinOp.wrapping`, and
      wrap at the inferred type: i64, or u64 for a `_is_u64` expression)
    - Unary operations: -, ~, ! (logical: 0 -> 1, nonzero -> 0)
    - Char and bool literals, `as` casts (the value is kept; the target's
      own type governs its use), parenthesized expressions
    - `sizeof(..)`, given a `size_of` to measure it with

    `/` and `%` truncate toward zero, as the generated sdiv/srem do; they and
    the ordering compares are unsigned over a u64 operand (`_is_u64`).

    `evaluate_float` folds a float const's initializer at f64 instead.
    """

    def __init__(self, constants: Optional[Dict[str, int]] = None,
                 u64_names: Iterable[str] = (),
                 float_constants: Optional[Dict[str, float]] = None,
                 size_of: Optional[Callable[[rast.Call], int]] = None):
        """Initialize with known constants.

        Args:
            constants: Dict mapping constant names to their values
            u64_names: The names among them declared `u64`
            float_constants: The float consts, by name, for `evaluate_float`
            size_of: The value of a `sizeof(..)` call.  None before types are
                laid out, when a `sizeof` is no constant yet
        """
        self.constants: Dict[str, int] = constants or {}
        self.u64_names = frozenset(u64_names)
        self.float_constants: Dict[str, float] = float_constants or {}
        self.size_of = size_of

    def add_constant(self, name: str, value: int) -> None:
        """Register a constant for use in expressions."""
        self.constants[name] = value

    def _is_u64(self, expr: rast.Expr) -> bool:
        """Is `expr` a u64? The emitter's _int_shape, for the width a fold can
        lose: a literal only a u64 can hold, a u64 const, `as u64`, and any
        operator over those. A shift's count does not count (#2356)."""
        if isinstance(expr, rast.IntLit):
            return expr.value >= 1 << 63
        if isinstance(expr, rast.Ident):
            return expr.name in self.u64_names
        if isinstance(expr, rast.Cast):
            return getattr(expr.target, 'name', None) == 'u64'
        if isinstance(expr, rast.UnaryOp):
            return self._is_u64(expr.operand)
        if isinstance(expr, rast.BinOp):
            if expr.op in ('<<', '>>'):
                return self._is_u64(expr.left)
            return self._is_u64(expr.left) or self._is_u64(expr.right)
        return False

    def _wrap_if_requested(self, expr: rast.BinOp, value: int) -> int:
        """`+%`/`-%`/`*%` wrap at the inferred type; a plain operator's
        overflow is a compile error (LARB R63, #3488).

        The width is the one the operator runs at: i64 by default, u64 when
        `_is_u64(expr)` is true.  `+%`/`-%`/`*%` wrap the value there.  A
        plain `+`, `-` or `*` has no defined result outside it, so "overflow
        in a constant expression is a compile error" rather than a fold to a
        value no run could produce.
        """
        if self._is_u64(expr):
            lo, hi = 0, (1 << 64) - 1
        else:
            lo, hi = -(1 << 63), (1 << 63) - 1
        if not expr.wrapping:
            if not lo <= value <= hi:
                raise ConstEvalError(
                    f"integer overflow in `{expr.op}` in constant expression")
            return value
        if self._is_u64(expr):
            return value & ((1 << 64) - 1)
        # Two's complement at 64 bits, kept in the signed form the emitter
        # uses: ((v + 2**63) mod 2**64) - 2**63.
        return ((value + (1 << 63)) & ((1 << 64) - 1)) - (1 << 63)

    def evaluate(self, expr: rast.Expr) -> int:
        """Evaluate a constant expression to an integer.

        Args:
            expr: The AST expression to evaluate

        Returns:
            The computed integer value

        Raises:
            ConstEvalError: If the expression cannot be evaluated at compile time
        """
        if isinstance(expr, (rast.IntLit, rast.CharLit)):
            return expr.value

        elif isinstance(expr, rast.BoolLit):
            return 1 if expr.value else 0

        elif isinstance(expr, rast.Cast):
            # The value is kept through an integer cast; one to a float makes
            # the expression a float one (evaluate_float's).
            if getattr(expr.target, 'name', None) in ('f32', 'f64'):
                raise ConstEvalError(
                    "Cast to a float type in an integer constant expression")
            return self.evaluate(expr.expr)

        elif isinstance(expr, rast.Ident):
            name = expr.name
            if name not in self.constants:
                raise ConstEvalError(
                    f"Unknown constant '{name}' in constant expression"
                )
            # A folded u64 const is held in the emitter's signed form: read
            # it back as the u64 it is, or `C + 1` past 2^63 is an overflow.
            if name in self.u64_names:
                return self.constants[name] & ((1 << 64) - 1)
            return self.constants[name]

        elif isinstance(expr, rast.UnaryOp):
            operand = self.evaluate(expr.operand)
            if expr.op == '-':
                return -operand
            elif expr.op == '~':
                return ~operand
            elif expr.op in ('!', 'not'):
                return 1 if operand == 0 else 0
            else:
                raise ConstEvalError(
                    f"Unsupported operator '{_op_spelling(expr)}' in constant expression"
                )

        elif isinstance(expr, rast.BinOp):
            left = self.evaluate(expr.left)
            right = self.evaluate(expr.right)

            op = expr.op
            # `/`, `%` and the ordering compares are unsigned when an operand
            # is a u64, which a fold may hold in its signed form.
            if op in ('/', '%', '<', '<=', '>', '>=') and (
                    self._is_u64(expr.left) or self._is_u64(expr.right)):
                left &= (1 << 64) - 1
                right &= (1 << 64) - 1
            if op == '+':
                return self._wrap_if_requested(expr, left + right)
            elif op == '-':
                return self._wrap_if_requested(expr, left - right)
            elif op == '*':
                return self._wrap_if_requested(expr, left * right)
            elif op == '/':
                if right == 0:
                    raise ConstEvalError("Division by zero in constant expression")
                # LARB R63: the signed minimum by -1 overflows its type.
                if (not self._is_u64(expr)
                        and left == -(1 << 63) and right == -1):
                    raise ConstEvalError(
                        "integer overflow in `/` in constant expression")
                quotient = abs(left) // abs(right)
                return quotient if (left < 0) == (right < 0) else -quotient
            elif op == '%':
                if right == 0:
                    raise ConstEvalError("Modulo by zero in constant expression")
                if (not self._is_u64(expr)
                        and left == -(1 << 63) and right == -1):
                    raise ConstEvalError(
                        "integer overflow in `%` in constant expression")
                remainder = abs(left) % abs(right)
                return -remainder if left < 0 else remainder
            elif op == '<<':
                # A count outside 0..63 stops the program (LARB R63, §7.4);
                # in a constant expression that is this error.  Bits shifted
                # out are fine: `<<` does not trap for them.
                if not 0 <= right < 64:
                    raise ConstEvalError(
                        "shift count out of range in constant expression")
                return left << right
            elif op == '>>':
                if not 0 <= right < 64:
                    raise ConstEvalError(
                        "shift count out of range in constant expression")
                # A folded u64 is kept in its signed form.
                if self._is_u64(expr.left):
                    left &= (1 << 64) - 1
                return left >> right
            elif op == '&':
                return left & right
            elif op == '|':
                return left | right
            elif op == '^':
                return left ^ right
            # Comparison operators (return 1 for true, 0 for false)
            elif op == '==':
                return 1 if left == right else 0
            elif op == '!=':
                return 1 if left != right else 0
            elif op == '<':
                return 1 if left < right else 0
            elif op == '<=':
                return 1 if left <= right else 0
            elif op == '>':
                return 1 if left > right else 0
            elif op == '>=':
                return 1 if left >= right else 0
            # Logical operators
            elif op in ('&&', 'and'):
                return 1 if (left != 0 and right != 0) else 0
            elif op in ('||', 'or'):
                return 1 if (left != 0 or right != 0) else 0
            else:
                raise ConstEvalError(
                    f"Unsupported operator '{_op_spelling(expr)}' in constant expression"
                )

        elif isinstance(expr, rast.Grouped):
            return self.evaluate(expr.expr)

        elif self.size_of is not None and is_sizeof(expr):
            return self.size_of(expr)

        else:
            raise _not_foldable(expr)

    def evaluate_float(self, expr: rast.Expr) -> float:
        """Evaluate a float const's initializer at f64.

        `const PX_PER_PT: f64 = 96.0 / 72.0`: float and integer literals,
        float and integer consts, unary `-`, `+ - * /`, grouping and `as`
        casts, computed in IEEE double as the emitted `fadd`/`fdiv` would.
        An integer operand converts to the float, as `const F: f64 = 2` does.
        A zero divisor is refused rather than folded to an infinity or NaN,
        and so is every other operator: no `%`, bitwise or compare on floats.

        Raises:
            ConstEvalError: If the expression cannot be evaluated at compile time
        """
        if isinstance(expr, (rast.FloatLit, rast.IntLit, rast.CharLit)):
            return float(expr.value)
        if isinstance(expr, (rast.Grouped, rast.Cast)):
            return self.evaluate_float(expr.expr)
        if isinstance(expr, rast.Ident):
            if expr.name in self.float_constants:
                return float(self.float_constants[expr.name])
            if expr.name in self.constants:
                return float(self.constants[expr.name])
            raise ConstEvalError(
                f"Unknown constant '{expr.name}' in constant expression")
        if isinstance(expr, rast.UnaryOp) and expr.op == '-':
            return -self.evaluate_float(expr.operand)
        if (isinstance(expr, rast.BinOp) and not expr.wrapping
                and expr.op in ('+', '-', '*', '/')):
            left = self.evaluate_float(expr.left)
            right = self.evaluate_float(expr.right)
            if expr.op == '+':
                return left + right
            if expr.op == '-':
                return left - right
            if expr.op == '*':
                return left * right
            if right == 0.0:
                raise ConstEvalError("Division by zero in constant expression")
            return left / right
        if self.size_of is not None and is_sizeof(expr):
            return float(self.size_of(expr))
        if isinstance(expr, (rast.UnaryOp, rast.BinOp)):
            raise ConstEvalError(
                f"Unsupported operator '{_op_spelling(expr)}' in float constant expression")
        raise _not_foldable(expr)

    def try_evaluate(self, expr: rast.Expr) -> Optional[int]:
        """Try to evaluate an expression, returning None on failure."""
        try:
            return self.evaluate(expr)
        except ConstEvalError:
            return None


_I64_MIN, _I64_MAX = -(1 << 63), (1 << 63) - 1
_FOLD_BINOPS = frozenset(('+', '-', '*', '/', '%', '<<', '>>', '&', '|', '^'))


def _wrap_i64(value: int) -> int:
    """`value` in two's complement at 64 bits, in the signed form folds use."""
    return ((value + (1 << 63)) & ((1 << 64) - 1)) - (1 << 63)


def fold_literal_i64(expr: rast.Expr) -> Optional[int]:
    """The value of an ALL-LITERAL integer operator expression, or None.

    AGAST #4082. `0 - 1`, `~63` and `1 << 26` have no typed operand, so LARB
    R21 had no sibling to type them from; folded, each is one untyped literal
    of its value. Only an operator over untyped integer literals (recursively,
    through parentheses) folds: a bare `5` / `-5` is already a literal and
    returns None, as do names, chars, casts and compares.

    The fold is the i64 computation the emitter would have done, which is why
    it is exact and refuses rather than wraps: any step outside i64 (a u64-only
    literal, `(1 << 63) >> 60`, an overflowing `+`), a zero divisor or a shift
    count outside 0..63 returns None and the expression is emitted as before.
    A `+%`/`-%`/`*%` step (LARB R63, #4050) is the exception: the writer asked
    it to wrap, so the fold wraps that step at i64 and it folds. Inside i64,
    `>>` is arithmetic and `/`, `%` truncate toward zero, as ashr / sdiv /
    srem. Folding at a narrower width instead would change a `>>`, `/` or `%`
    (#1396): `(1 << 40) >> 38` is 4, not 0.
    """
    if not isinstance(expr, (rast.BinOp, rast.UnaryOp, rast.Grouped)):
        return None
    if isinstance(expr, rast.UnaryOp) and isinstance(expr.operand, rast.IntLit):
        if expr.op == '-':
            return None          # `-5` is a literal already
    return _fold_i64(expr)


def _fold_i64(expr: rast.Expr) -> Optional[int]:
    """fold_literal_i64's recursion: also accepts a bare literal."""
    if isinstance(expr, rast.IntLit):
        value = expr.value
    elif isinstance(expr, rast.Grouped):
        return _fold_i64(expr.expr)
    elif isinstance(expr, rast.UnaryOp) and expr.op in ('-', '~'):
        operand = _fold_i64(expr.operand)
        if operand is None:
            return None
        value = -operand if expr.op == '-' else ~operand
    elif isinstance(expr, rast.BinOp) and expr.op in _FOLD_BINOPS:
        left = _fold_i64(expr.left)
        right = _fold_i64(expr.right) if left is not None else None
        if right is None:
            return None
        op = expr.op
        if op in ('/', '%'):
            if right == 0:
                return None
            quotient = abs(left) // abs(right)
            quotient = quotient if (left < 0) == (right < 0) else -quotient
            value = quotient if op == '/' else left - quotient * right
        elif op in ('<<', '>>'):
            if not 0 <= right < 64:
                return None
            value = left << right if op == '<<' else left >> right
        else:
            value = {'+': left + right, '-': left - right, '*': left * right,
                     '&': left & right, '|': left | right,
                     '^': left ^ right}[op]
            # `+%` `-%` `*%` wrap at i64 on request (LARB R63); a plain
            # `+`/`-`/`*` leaves `value` exact, so an i64 overflow refuses
            # below instead of wrapping silently.
            if expr.wrapping and op in ('+', '-', '*'):
                value = _wrap_i64(value)
    else:
        return None
    return value if _I64_MIN <= value <= _I64_MAX else None


def evaluate_const_expr(expr: rast.Expr, constants: Dict[str, int] = None) -> int:
    """Convenience function to evaluate a constant expression.

    Args:
        expr: The expression to evaluate
        constants: Optional dict of known constants

    Returns:
        The computed integer value
    """
    evaluator = ConstEvaluator(constants)
    return evaluator.evaluate(expr)


class ConstEvalPass:
    """AST pass that evaluates constant expressions in array sizes and static_assert.

    This pass should run after name resolution and before emission.
    It transforms ArrayType nodes with expression sizes to have integer sizes,
    and evaluates static_assert conditions.
    """

    def __init__(self):
        self.evaluator = ConstEvaluator()
        self.errors: list = []

    def process_module(self, module: rast.Module) -> list:
        """Process a module, evaluating all constant expressions.

        Returns a list of ConstEvalError instances for any failures.
        """
        self.errors = []

        # First pass: collect all constant values
        self._collect_constants(module)

        # Second pass: evaluate static_assert conditions
        for item in module.items:
            if isinstance(item, rast.StaticAssert):
                self._evaluate_static_assert(item)

        # Third pass: evaluate array sizes in types, wherever they appear
        self._walk(module.items)

        return self.errors

    def _collect_constants(self, module: rast.Module) -> None:
        """Collect constant definitions, in any order.

        Module items have no order, and a merged module puts an imported
        module's (private, renamed) consts wherever its import lands: a const
        may name one that comes after it.  So fold in passes until one adds
        nothing.  What never folds (a float, a struct, a cycle, a name that
        is no const) is left for whoever reads it to report."""
        pending = [item for item in module.items
                   if isinstance(item, rast.ConstDef) and item.value]
        while pending:
            left = []
            for item in pending:
                try:
                    self.evaluator.add_constant(item.name, self.evaluator.evaluate(item.value))
                except ConstEvalError:
                    left.append(item)
            if len(left) == len(pending):
                return
            pending = left

    def _evaluate_static_assert(self, item: rast.StaticAssert) -> None:
        """Evaluate a static_assert condition."""
        try:
            result = self.evaluator.evaluate(item.condition)
            if result == 0:
                # Assertion failed
                if item.message:
                    self.errors.append(ConstEvalError(
                        f"static_assert failed: {item.message}"
                    ))
                else:
                    self.errors.append(ConstEvalError(
                        "static_assert failed"
                    ))
        except ConstEvalError as e:
            self.errors.append(ConstEvalError(
                f"Cannot evaluate static_assert condition: {e}"
            ))

    def _walk(self, node) -> None:
        """Fold every array size reachable from `node`, through all AST fields.

        A per-kind walker visited a Call's args but not its type_args, and
        skipped struct literals, method calls, grouping, `sizeof`, lambdas,
        tuple types and enum payloads, so `first<*[N]i8>(@x)` kept
        `size = Ident('N')` and crashed the emitter (AGAST #2857).  Walking
        every field means a new node kind can't hide an array type from this
        pass, and the emitter can take every size as an int.
        """
        if node is None:
            return
        if isinstance(node, list) or isinstance(node, tuple):
            for item in node:
                self._walk(item)
            return
        if not isinstance(node, rast.Node):
            return
        if isinstance(node, rast.ArrayType):
            self._fold_size(node)
        elif isinstance(node, rast.ArrayFill):
            self._fold_fill_count(node)
        for name in _child_fields(type(node)):
            self._walk(getattr(node, name))

    def _fold_size(self, type_node: rast.ArrayType) -> None:
        """Replace an array type's size expression with its int value."""
        if isinstance(type_node.size, int):
            return
        try:
            size = self.evaluator.evaluate(type_node.size)
        except ConstEvalError as e:
            self.errors.append(e)
            type_node.size = 0  # Use 0 to allow compilation to continue
            return
        if size < 0 or size > MAX_ARRAY_LEN:
            self.errors.append(ConstEvalError(
                f"{type_node.span}: error: array length is out of range (it must be 0 to {MAX_ARRAY_LEN})"))
            size = 0
        type_node.size = size


    def _fold_fill_count(self, fill: rast.ArrayFill) -> None:
        """Replace a fill's count expression with its int value. Refused at
        the count, in ritz1's words, when it is no constant or out of range."""
        if isinstance(fill.count, int):
            return
        where = fill.count.span
        try:
            count = self.evaluator.evaluate(fill.count)
        except ConstEvalError:
            self.errors.append(ConstEvalError(
                f"{where}: error: array length is not a constant integer expression"))
            fill.count = 0
            return
        if count < 0 or count > MAX_ARRAY_LEN:
            self.errors.append(ConstEvalError(
                f"{where}: error: array length is out of range (it must be 0 to {MAX_ARRAY_LEN})"))
            count = 0
        fill.count = count


@functools.cache
def _child_fields(cls) -> tuple:
    """The dataclass fields of an AST node class that can hold child nodes."""
    return tuple(f.name for f in dataclasses.fields(cls) if f.name != "span")


def evaluate_array_sizes(module: rast.Module) -> list:
    """Evaluate all constant expressions in array sizes.

    Args:
        module: The AST module to process

    Returns:
        List of ConstEvalError instances for any failures
    """
    pass_instance = ConstEvalPass()
    return pass_instance.process_module(module)
