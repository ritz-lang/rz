#!/usr/bin/env python3
"""Generate the rythoz AST fixture builders and their CPython golden tables.

The fixtures are ordinary Python sources under test/ast/fixtures. For each:

  * `gen_ast_data.py` parses it with the pinned CPython and emits a Ritz
    function in test/support/ast_fixtures.ritz that rebuilds the same tree
    through lib.ast's public API; and
  * it asks CPython's own `symtable` for the block/binding table and writes it
    to test/ast/goldens/<stem>.symtable in the canonical form lib.symtable's
    `render` prints.

test/test_symtable.ritz then builds each fixture with lib.ast, analyses it
with lib.symtable and compares the result with the golden byte for byte. So
the expected table is CPython's, not this repository's opinion of it.

The compiler's fixtures under test/compile/fixtures get builders only, in
test/support/compile_fixtures.ritz: their disassembly is Rythoz's own
wordcode, so test/test_compile.ritz holds it in reviewed snapshots.

The output must be generated with the pinned interpreter. The tool re-execs
itself under `$RITZ_REF_CPYTHON` or the cache's built python3 for the pin; if
neither exists it says how to build one and exits.

    python3 tools/gen_ast_data.py            # regenerate everything
    python3 tools/gen_ast_data.py --check    # fail instead of writing drift

Unsupported Python syntax (annotations, match, yield, ...) is refused with a
named error rather than emitted half-right: the fixture set is the YM1 subset,
and a parser card will widen the AST where a later milestone needs it.
"""

from __future__ import annotations

import argparse
import ast
import os
import pathlib
import subprocess
import symtable
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PIN_FILE = ROOT / "vendor" / "cpython" / "PIN"
FIXTURES = ROOT / "test" / "ast" / "fixtures"
GOLDENS = ROOT / "test" / "ast" / "goldens"
SUPPORT = ROOT / "test" / "support" / "ast_fixtures.ritz"
COMPILE_FIXTURES = ROOT / "test" / "compile" / "fixtures"
COMPILE_SUPPORT = ROOT / "test" / "support" / "compile_fixtures.ritz"

FLAGS = [
    ("local", "is_local"),
    ("global", "is_global"),
    ("nonlocal", "is_nonlocal"),
    ("free", "is_free"),
    ("cell", "is_cell"),
    ("imported", "is_imported"),
    ("parameter", "is_parameter"),
    ("assigned", "is_assigned"),
    ("referenced", "is_referenced"),
    ("namespace", "is_namespace"),
    ("comp_iter", "is_comp_iter"),
    ("comp_cell", "is_comp_cell"),
    ("free_class", "is_free_class"),
]


class Unsupported(Exception):
    """A fixture uses syntax the YM1 AST does not model."""


def pin_version() -> str:
    for line in PIN_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("version"):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit(f"{PIN_FILE}: no version")


def is_pinned() -> bool:
    return "%d.%d.%d" % sys.version_info[:3] == pin_version()


def reexec_under_pin(argv: list[str]) -> None:
    if is_pinned():
        return
    version = pin_version()
    candidates = []
    override = os.environ.get("RITZ_REF_CPYTHON")
    if override:
        candidates.append(pathlib.Path(override))
    candidates.append(
        pathlib.Path.home() / ".cache" / "rythoz" / "cpython"
        / f"cpython-{version}" / "bin" / "python3")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            got = subprocess.run(
                [str(candidate), "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                capture_output=True, text=True, timeout=20, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if got == version:
            os.execv(str(candidate), [str(candidate), str(pathlib.Path(__file__).resolve()), *argv])
    raise SystemExit(
        f"need CPython {version}; this is {sys.version.split()[0]}.\n"
        f"Build the pinned interpreter with:\n"
        f"  python3 tools/vendor_python.py build\n"
        f"or point RITZ_REF_CPYTHON at one.")


def dump_scope(table, depth: int, out: list[str]) -> None:
    kind = table.get_type()
    if kind not in ("module", "function", "class"):
        # Annotation and type-parameter blocks are outside the YM1 AST.
        return
    pad = "  " * depth
    if kind == "module":
        out.append(pad + "module")
    else:
        out.append(pad + kind + " " + table.get_name())
    for name in sorted(table.get_identifiers()):
        symbol = table.lookup(name)
        facts = " ".join(f"{label}={int(getattr(symbol, method)())}" for label, method in FLAGS)
        out.append("  " * (depth + 1) + f"{name} {facts}")
    for child in table.get_children():
        dump_scope(child, depth + 1, out)


def golden_for(path: pathlib.Path) -> str:
    source = path.read_bytes()
    table = symtable.symtable(source, str(path), "exec")
    out: list[str] = []
    dump_scope(table, 0, out)
    return "\n".join(out) + "\n"


def ritz_str(text: str) -> str:
    pieces = ['"']
    for ch in text:
        if ch == "\\":
            pieces.append("\\\\")
        elif ch == '"':
            pieces.append('\\"')
        elif ch == "\n":
            pieces.append("\\n")
        elif ch == "\t":
            pieces.append("\\t")
        elif ch == "\r":
            pieces.append("\\r")
        elif " " <= ch <= "~":
            pieces.append(ch)
        else:
            raise Unsupported(f"cannot write the character {ch!r} as a Ritz literal")
    pieces.append('"')
    return "".join(pieces)


CTX = {"Load": "ExprCtx.Load", "Store": "ExprCtx.Store", "Del": "ExprCtx.Del"}

UNARY = {"Invert": "UnaryOp.Invert", "Not": "UnaryOp.Not",
         "UAdd": "UnaryOp.UAdd", "USub": "UnaryOp.USub"}

BINARY = {"Add": "BinaryOp.Add", "Sub": "BinaryOp.Sub", "Mult": "BinaryOp.Mult",
          "MatMult": "BinaryOp.MatMult", "Div": "BinaryOp.Div", "Mod": "BinaryOp.Mod",
          "Pow": "BinaryOp.Pow", "LShift": "BinaryOp.LShift", "RShift": "BinaryOp.RShift",
          "BitOr": "BinaryOp.BitOr", "BitXor": "BinaryOp.BitXor",
          "BitAnd": "BinaryOp.BitAnd", "FloorDiv": "BinaryOp.FloorDiv"}

BOOL = {"And": "BoolOp.And", "Or": "BoolOp.Or"}

# CPython stores a replacement field's conversion as -1 or a character code.
CONVERSION = {-1: "Conversion.Plain", 115: "Conversion.Str",
              114: "Conversion.Repr", 97: "Conversion.Ascii"}

COMPARE = {"Eq": "CompareOp.Eq", "NotEq": "CompareOp.NotEq", "Lt": "CompareOp.Lt",
           "LtE": "CompareOp.LtE", "Gt": "CompareOp.Gt", "GtE": "CompareOp.GtE",
           "In": "CompareOp.In", "NotIn": "CompareOp.NotIn", "Is": "CompareOp.Is",
           "IsNot": "CompareOp.IsNot"}


class Emitter:
    def __init__(self, name: str):
        self.name = name
        self.lines: list[str] = []
        self.counters: dict[str, int] = {}
        self.texts: dict[str, str] = {}

    def var(self, prefix: str) -> str:
        at = self.counters.get(prefix, 0)
        self.counters[prefix] = at + 1
        return f"{prefix}{at}"

    def line(self, text: str) -> None:
        self.lines.append("    " + text)

    def text(self, value: str) -> str:
        if value not in self.texts:
            var = self.var("t")
            self.line(f"let {var}: TextId = ast.intern({ritz_str(value)})")
            self.texts[value] = var
        return self.texts[value]

    def seq(self, items: list[str], prefix: str = "sq") -> str:
        vec = self.var("s")
        out = self.var("q")
        self.line(f"var {vec}: Vec<NodeId> = vec_new<NodeId>()")
        for item in items:
            self.line(f"{vec}.push({item})")
        self.line(f"let {out} = ast.seq(@{vec})")
        return out

    def text_seq(self, values: list[str]) -> str:
        ids = [self.text(value) for value in values]
        vec = self.var("ts")
        out = self.var("tq")
        self.line(f"var {vec}: Vec<TextId> = vec_new<TextId>()")
        for ident in ids:
            self.line(f"{vec}.push({ident})")
        self.line(f"let {out} = ast.text_seq(@{vec})")
        return out

    def op_seq(self, ops: list[str]) -> str:
        vec = self.var("op")
        out = self.var("oq")
        self.line(f"var {vec}: Vec<CompareOp> = vec_new<CompareOp>()")
        for op in ops:
            self.line(f"{vec}.push({op})")
        self.line(f"let {out} = ast.op_seq(@{vec})")
        return out

    def node(self, expression: str) -> str:
        var = self.var("v")
        temp = self.var("n")
        # add_in reads the local. add() would copy the 120-byte node here,
        # and a builder that does that hundreds of times does not finish
        # under clang -O2.
        inline = f"let {temp}: Node = {expression}"
        if len(inline) + 4 <= 100 or " { " not in expression:
            self.line(inline)
        else:
            head, body = expression.split(" { ", 1)
            fields = body[:-2].split(", ")
            self.line(f"let {temp}: Node = {head} {{")
            for index, field in enumerate(fields):
                comma = "," if index + 1 < len(fields) else ""
                self.line(f"    {field}{comma}")
            self.line("}")
        self.line(f"let {var}: NodeId = ast.add_in(@{temp})")
        return var

    def maybe_seq(self, expression: str | None) -> str:
        return self.seq([] if expression is None else [expression])

    def maybe_text_seq(self, value: str | None) -> str:
        return self.text_seq([] if value is None else [value])

    def function(self) -> str:
        body = "\n".join(self.lines)
        return (f"pub fn build_{self.name}(ast: @&Ast) -> NodeId\n{body}\n    last\n")

    # ---- statements -----------------------------------------------------

    def emit(self, node: ast.AST) -> str:
        handler = getattr(self, "emit_" + type(node).__name__, None)
        if handler is None:
            raise Unsupported(f"{type(node).__name__} at line {getattr(node, 'lineno', '?')}")
        return handler(node)

    def emit_Module(self, node: ast.Module) -> str:
        return self.node(f"Node.Module({self.seq([self.emit(s) for s in node.body])})")

    def emit_Expr(self, node: ast.Expr) -> str:
        return self.node(f"Node.ExprStmt({self.emit(node.value)})")

    def emit_Assign(self, node: ast.Assign) -> str:
        targets = self.seq([self.emit(t) for t in node.targets])
        value = self.emit(node.value)
        return self.node(f"Node.Assign {{ targets: {targets}, value: {value} }}")

    def emit_AugAssign(self, node: ast.AugAssign) -> str:
        target = self.emit(node.target)
        op = BINARY[type(node.op).__name__]
        value = self.emit(node.value)
        return self.node(f"Node.AugAssign {{ target: {target}, op: {op}, value: {value} }}")

    def emit_If(self, node: ast.If) -> str:
        test = self.emit(node.test)
        body = self.seq([self.emit(s) for s in node.body])
        orelse = self.seq([self.emit(s) for s in node.orelse])
        return self.node(f"Node.If {{ test: {test}, body: {body}, orelse: {orelse} }}")

    def emit_While(self, node: ast.While) -> str:
        test = self.emit(node.test)
        body = self.seq([self.emit(s) for s in node.body])
        orelse = self.seq([self.emit(s) for s in node.orelse])
        return self.node(f"Node.While {{ test: {test}, body: {body}, orelse: {orelse} }}")

    def emit_For(self, node: ast.For) -> str:
        target = self.emit(node.target)
        iterable = self.emit(node.iter)
        body = self.seq([self.emit(s) for s in node.body])
        orelse = self.seq([self.emit(s) for s in node.orelse])
        return self.node(
            f"Node.For {{ target: {target}, iter: {iterable}, body: {body}, orelse: {orelse}, is_async: false }}")

    def emit_With(self, node: ast.With) -> str:
        items = self.seq([self.emit(item) for item in node.items])
        body = self.seq([self.emit(s) for s in node.body])
        return self.node(f"Node.With {{ items: {items}, body: {body}, is_async: false }}")

    def emit_Try(self, node: ast.Try) -> str:
        body = self.seq([self.emit(s) for s in node.body])
        handlers = self.seq([self.emit(h) for h in node.handlers])
        orelse = self.seq([self.emit(s) for s in node.orelse])
        finalbody = self.seq([self.emit(s) for s in node.finalbody])
        return self.node(
            f"Node.Try {{ body: {body}, handlers: {handlers}, orelse: {orelse}, finalbody: {finalbody}, is_star: false }}")

    def check_plain_arguments(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if node.returns is not None:
            raise Unsupported(f"return annotation at line {node.lineno}")
        if getattr(node, "type_params", []):
            raise Unsupported(f"type parameters at line {node.lineno}")
        for arg in all_args(node.args):
            if arg.annotation is not None:
                raise Unsupported(f"parameter annotation at line {node.lineno}")

    def emit_FunctionDef(self, node: ast.FunctionDef) -> str:
        self.check_plain_arguments(node)
        name = self.text(node.name)
        args = self.emit(node.args)
        body = self.seq([self.emit(s) for s in node.body])
        decorators = self.seq([self.emit(d) for d in node.decorator_list])
        returns = self.maybe_seq(None if node.returns is None else self.emit(node.returns))
        return self.node(
            f"Node.FunctionDef {{ name: {name}, args: {args}, body: {body}, decorators: {decorators}, is_async: false, returns: {returns} }}")

    def emit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> str:
        self.check_plain_arguments(node)
        name = self.text(node.name)
        args = self.emit(node.args)
        body = self.seq([self.emit(s) for s in node.body])
        decorators = self.seq([self.emit(d) for d in node.decorator_list])
        returns = self.maybe_seq(None if node.returns is None else self.emit(node.returns))
        return self.node(
            f"Node.FunctionDef {{ name: {name}, args: {args}, body: {body}, decorators: {decorators}, is_async: true, returns: {returns} }}")

    def emit_ClassDef(self, node: ast.ClassDef) -> str:
        if getattr(node, "type_params", []):
            raise Unsupported(f"type parameters at line {node.lineno}")
        name = self.text(node.name)
        bases = self.seq([self.emit(b) for b in node.bases])
        keywords = self.seq([self.emit(k) for k in node.keywords])
        body = self.seq([self.emit(s) for s in node.body])
        decorators = self.seq([self.emit(d) for d in node.decorator_list])
        return self.node(
            f"Node.ClassDef {{ name: {name}, bases: {bases}, keywords: {keywords}, body: {body}, decorators: {decorators} }}")

    def emit_Return(self, node: ast.Return) -> str:
        value = self.maybe_seq(None if node.value is None else self.emit(node.value))
        return self.node(f"Node.Return {{ value: {value} }}")

    def emit_Raise(self, node: ast.Raise) -> str:
        exc = self.maybe_seq(None if node.exc is None else self.emit(node.exc))
        cause = self.maybe_seq(None if node.cause is None else self.emit(node.cause))
        return self.node(f"Node.Raise {{ exc: {exc}, cause: {cause} }}")

    def emit_Import(self, node: ast.Import) -> str:
        names = self.seq([self.emit(a) for a in node.names])
        return self.node(f"Node.Import {{ names: {names} }}")

    def emit_ImportFrom(self, node: ast.ImportFrom) -> str:
        module = self.maybe_text_seq(node.module)
        names = self.seq([self.emit(a) for a in node.names])
        return self.node(f"Node.ImportFrom {{ module: {module}, names: {names}, level: {node.level} }}")

    def emit_Global(self, node: ast.Global) -> str:
        return self.node(f"Node.Global {{ names: {self.text_seq(node.names)} }}")

    def emit_Nonlocal(self, node: ast.Nonlocal) -> str:
        return self.node(f"Node.Nonlocal {{ names: {self.text_seq(node.names)} }}")

    def emit_Pass(self, node: ast.Pass) -> str:
        return self.node("Node.Pass")

    def emit_Break(self, node: ast.Break) -> str:
        return self.node("Node.Break")

    def emit_Continue(self, node: ast.Continue) -> str:
        return self.node("Node.Continue")

    def emit_Delete(self, node: ast.Delete) -> str:
        targets = self.seq([self.emit(t) for t in node.targets])
        return self.node(f"Node.Delete {{ targets: {targets} }}")

    def emit_ExceptHandler(self, node: ast.ExceptHandler) -> str:
        exc_type = self.maybe_seq(None if node.type is None else self.emit(node.type))
        name = self.maybe_text_seq(node.name)
        body = self.seq([self.emit(s) for s in node.body])
        return self.node(f"Node.ExceptHandler {{ exc_type: {exc_type}, name: {name}, body: {body} }}")

    def emit_withitem(self, node: ast.withitem) -> str:
        context = self.emit(node.context_expr)
        optional = self.maybe_seq(None if node.optional_vars is None else self.emit(node.optional_vars))
        return self.node(f"Node.WithItem {{ context_expr: {context}, optional_vars: {optional} }}")

    # ---- expressions ----------------------------------------------------

    def emit_Constant(self, node: ast.Constant) -> str:
        value = node.value
        if value is None:
            return self.node("Node.Constant(Literal.NoneLit)")
        if value is True or value is False:
            return self.node(f"Node.Constant(Literal.Bool({'true' if value else 'false'}))")
        if value is Ellipsis:
            return self.node("Node.Constant(Literal.Ellipsis)")
        if isinstance(value, int):
            return self.node(f"Node.Constant(Literal.Int({self.text(str(value))}))")
        if isinstance(value, float):
            return self.node(f"Node.Constant(Literal.Float({self.text(repr(value))}))")
        if isinstance(value, complex):
            return self.node(f"Node.Constant(Literal.Imag({self.text(repr(value))}))")
        if isinstance(value, str):
            return self.node(f"Node.Constant(Literal.Str({self.text(value)}))")
        if isinstance(value, bytes):
            return self.node(f"Node.Constant(Literal.Bytes({self.text(value.decode('latin-1'))}))")
        raise Unsupported(f"constant {value!r} at line {node.lineno}")

    def emit_JoinedStr(self, node: ast.JoinedStr) -> str:
        values = self.seq([self.emit(v) for v in node.values])
        return self.node(f"Node.JoinedStr {{ values: {values} }}")

    def emit_FormattedValue(self, node: ast.FormattedValue) -> str:
        value = self.emit(node.value)
        spec = self.maybe_seq(None if node.format_spec is None else self.emit(node.format_spec))
        conversion = CONVERSION[node.conversion]
        return self.node(
            f"Node.FormattedValue {{ value: {value}, conversion: {conversion}, format_spec: {spec} }}")

    def emit_Name(self, node: ast.Name) -> str:
        return self.node(f"Node.Name {{ id: {self.text(node.id)}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_UnaryOp(self, node: ast.UnaryOp) -> str:
        return self.node(f"Node.Unary {{ op: {UNARY[type(node.op).__name__]}, operand: {self.emit(node.operand)} }}")

    def emit_BinOp(self, node: ast.BinOp) -> str:
        left = self.emit(node.left)
        right = self.emit(node.right)
        return self.node(f"Node.Binary {{ op: {BINARY[type(node.op).__name__]}, left: {left}, right: {right} }}")

    def emit_BoolOp(self, node: ast.BoolOp) -> str:
        values = self.seq([self.emit(v) for v in node.values])
        return self.node(f"Node.Bool {{ op: {BOOL[type(node.op).__name__]}, values: {values} }}")

    def emit_Compare(self, node: ast.Compare) -> str:
        left = self.emit(node.left)
        ops = self.op_seq([COMPARE[type(op).__name__] for op in node.ops])
        comparators = self.seq([self.emit(c) for c in node.comparators])
        return self.node(
            f"Node.Compare {{ left: {left}, ops: {ops}, comparators: {comparators} }}")

    def emit_Call(self, node: ast.Call) -> str:
        func = self.emit(node.func)
        args = self.seq([self.emit(a) for a in node.args])
        keywords = self.seq([self.emit(k) for k in node.keywords])
        return self.node(f"Node.Call {{ func: {func}, args: {args}, keywords: {keywords} }}")

    def emit_keyword(self, node: ast.keyword) -> str:
        arg = self.maybe_text_seq(node.arg)
        value = self.emit(node.value)
        return self.node(f"Node.Keyword {{ arg: {arg}, value: {value} }}")

    def emit_Attribute(self, node: ast.Attribute) -> str:
        return self.node(
            f"Node.Attribute {{ value: {self.emit(node.value)}, attr: {self.text(node.attr)}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_Subscript(self, node: ast.Subscript) -> str:
        value = self.emit(node.value)
        sliced = self.emit(node.slice)
        return self.node(
            f"Node.Subscript {{ value: {value}, slice: {sliced}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_Slice(self, node: ast.Slice) -> str:
        lower = self.maybe_seq(None if node.lower is None else self.emit(node.lower))
        upper = self.maybe_seq(None if node.upper is None else self.emit(node.upper))
        step = self.maybe_seq(None if node.step is None else self.emit(node.step))
        return self.node(f"Node.Slice {{ lower: {lower}, upper: {upper}, step: {step} }}")

    def emit_Starred(self, node: ast.Starred) -> str:
        return self.node(
            f"Node.Starred {{ value: {self.emit(node.value)}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_List(self, node: ast.List) -> str:
        return self.node(
            f"Node.List {{ elts: {self.seq([self.emit(e) for e in node.elts])}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_Tuple(self, node: ast.Tuple) -> str:
        return self.node(
            f"Node.Tuple {{ elts: {self.seq([self.emit(e) for e in node.elts])}, ctx: {CTX[type(node.ctx).__name__]} }}")

    def emit_Set(self, node: ast.Set) -> str:
        return self.node(f"Node.Set {{ elts: {self.seq([self.emit(e) for e in node.elts])} }}")

    def emit_Dict(self, node: ast.Dict) -> str:
        entries = []
        for key, value in zip(node.keys, node.values):
            key_text = self.maybe_seq(None if key is None else self.emit(key))
            entries.append(self.node(f"Node.DictEntry {{ key: {key_text}, value: {self.emit(value)} }}"))
        return self.node(f"Node.Dict {{ items: {self.seq(entries)} }}")

    def emit_IfExp(self, node: ast.IfExp) -> str:
        test = self.emit(node.test)
        body = self.emit(node.body)
        orelse = self.emit(node.orelse)
        return self.node(f"Node.IfExp {{ test: {test}, body: {body}, orelse: {orelse} }}")

    def emit_comprehension(self, node: ast.comprehension) -> str:
        target = self.emit(node.target)
        iterable = self.emit(node.iter)
        ifs = self.seq([self.emit(i) for i in node.ifs])
        async_text = "true" if node.is_async else "false"
        return self.node(
            f"Node.Generator {{ target: {target}, iter: {iterable}, ifs: {ifs}, is_async: {async_text} }}")

    def emit_ListComp(self, node: ast.ListComp) -> str:
        elt = self.emit(node.elt)
        generators = self.seq([self.emit(g) for g in node.generators])
        return self.node(f"Node.ListComp {{ elt: {elt}, generators: {generators} }}")

    def emit_SetComp(self, node: ast.SetComp) -> str:
        elt = self.emit(node.elt)
        generators = self.seq([self.emit(g) for g in node.generators])
        return self.node(f"Node.SetComp {{ elt: {elt}, generators: {generators} }}")

    def emit_DictComp(self, node: ast.DictComp) -> str:
        key = self.emit(node.key)
        value = self.emit(node.value)
        generators = self.seq([self.emit(g) for g in node.generators])
        return self.node(f"Node.DictComp {{ key: {key}, value: {value}, generators: {generators} }}")

    def emit_GeneratorExp(self, node: ast.GeneratorExp) -> str:
        elt = self.emit(node.elt)
        generators = self.seq([self.emit(g) for g in node.generators])
        return self.node(f"Node.GeneratorExp {{ elt: {elt}, generators: {generators} }}")

    def emit_Lambda(self, node: ast.Lambda) -> str:
        if node.args.vararg is not None or node.args.kwarg is not None:
            pass
        for arg in all_args(node.args):
            if arg.annotation is not None:
                raise Unsupported(f"lambda annotation at line {node.lineno}")
        args = self.emit(node.args)
        return self.node(f"Node.Lambda {{ args: {args}, body: {self.emit(node.body)} }}")

    def emit_NamedExpr(self, node: ast.NamedExpr) -> str:
        target = self.emit(node.target)
        value = self.emit(node.value)
        return self.node(f"Node.NamedExpr {{ target: {target}, value: {value} }}")

    def default_slot(self, expression: str | None) -> str:
        """A keyword-only parameter's default: one expression, or none."""
        return self.node(f"Node.Default {{ value: {self.maybe_seq(expression)} }}")

    def emit_arguments(self, node: ast.arguments) -> str:
        posonly = self.seq([self.emit(a) for a in node.posonlyargs])
        plain = self.seq([self.emit(a) for a in node.args])
        kwonly = self.seq([self.emit(a) for a in node.kwonlyargs])
        defaults = self.seq([self.emit(d) for d in node.defaults])
        kw_defaults = self.seq(
            [self.default_slot(None if d is None else self.emit(d)) for d in node.kw_defaults])
        vararg = self.maybe_seq(None if node.vararg is None else self.emit(node.vararg))
        kwarg = self.maybe_seq(None if node.kwarg is None else self.emit(node.kwarg))
        return self.node(
            f"Node.Arguments {{ posonlyargs: {posonly}, args: {plain}, vararg: {vararg}, kwonlyargs: {kwonly}, kw_defaults: {kw_defaults}, kwarg: {kwarg}, defaults: {defaults} }}")

    def emit_arg(self, node: ast.arg) -> str:
        annotation = self.maybe_seq(None if node.annotation is None else self.emit(node.annotation))
        return self.node(f"Node.Arg {{ name: {self.text(node.arg)}, annotation: {annotation} }}")

    def emit_alias(self, node: ast.alias) -> str:
        asname = self.maybe_text_seq(node.asname)
        return self.node(f"Node.Alias {{ name: {self.text(node.name)}, asname: {asname} }}")


def all_args(args: ast.arguments):
    if args.posonlyargs:
        yield from args.posonlyargs
    if args.args:
        yield from args.args
    if args.vararg is not None:
        yield args.vararg
    if args.kwonlyargs:
        yield from args.kwonlyargs
    if args.kwarg is not None:
        yield args.kwarg


IMPORTS = """
import ritzlib.gvec { Vec, vec_new }
import ritzlib.strview { StrView }

import lib.ast { Ast, BinaryOp, BoolOp, CompareOp, Conversion, ExprCtx, Literal,
                 Node, NodeId, TextId, UnaryOp }
"""

HEADER = """# test/support/ast_fixtures.ritz - AST builders generated from Python sources.
#
# Generated by tools/gen_ast_data.py from test/ast/fixtures/*.py using the
# pinned CPython 3.15.2. Each builder rebuilds the fixture's `ast` through
# lib.ast's public API, so test/test_symtable.ritz checks the tree shape and
# the symbol table against CPython at once. Do not edit by hand.
""" + IMPORTS

COMPILE_HEADER = """# test/support/compile_fixtures.ritz - AST builders for the compiler's goldens.
#
# Generated by tools/gen_ast_data.py from test/compile/fixtures/*.py using the
# pinned CPython 3.15.2. test/test_compile.ritz analyses and compiles each
# tree and compares its disassembly with the snapshot. Do not edit by hand.
""" + IMPORTS


def support_module(fixtures: pathlib.Path, header: str) -> tuple[str, list[pathlib.Path]]:
    """The builder module for every fixture under `fixtures`, and their paths."""
    stems = sorted(p.stem for p in fixtures.glob("*.py"))
    builders = []
    for stem in stems:
        path = fixtures / f"{stem}.py"
        module = ast.parse(path.read_bytes(), filename=str(path))
        emitter = Emitter(stem)
        root = emitter.emit(module)
        builders.append(emitter.function().replace("\n    last\n", f"\n    {root}\n"))

    entries = ",\n    ".join(f'"{stem}"' for stem in stems)
    dispatcher = [f"pub const FIXTURE_COUNT: i64 = {len(stems)}",
                  f"pub const FIXTURES: [{len(stems)}]StrView = [",
                  f"    {entries}",
                  "]", "",
                  "pub fn fixture_count() -> i64", "    FIXTURE_COUNT", "",
                  "pub fn fixture_name(at: i64) -> StrView", "    FIXTURES[at]", "",
                  "pub fn build(ast: @&Ast, at: i64) -> NodeId"]
    for index, stem in enumerate(stems):
        dispatcher.append(f"    if at == {index}")
        dispatcher.append(f"        return build_{stem}(ast)")
    dispatcher.append("    let skipped: Node = Node.Pass")
    dispatcher.append("    ast.add_in(@skipped)")
    text = header + "\n" + "\n".join(builders) + "\n" + "\n".join(dispatcher) + "\n"
    return text, [fixtures / f"{stem}.py" for stem in stems]


def generate() -> dict[pathlib.Path, str]:
    outputs: dict[pathlib.Path, str] = {}
    text, sources = support_module(FIXTURES, HEADER)
    outputs[SUPPORT] = text
    for path in sources:
        outputs[GOLDENS / f"{path.stem}.symtable"] = golden_for(path)
    outputs[COMPILE_SUPPORT], _ = support_module(COMPILE_FIXTURES, COMPILE_HEADER)
    return outputs



def main(argv: list[str]) -> int:
    reexec_under_pin(argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="report drift and exit 1 instead of writing")
    args = parser.parse_args(argv)
    try:
        outputs = generate()
    except Unsupported as error:
        print(f"gen_ast_data.py: unsupported fixture syntax: {error}", file=sys.stderr)
        return 2
    for stale in sorted(GOLDENS.glob("*.symtable")):
        if stale not in outputs:
            drift_stale = stale
            if args.check:
                print(f"stale: {stale.relative_to(ROOT)}", file=sys.stderr)
            else:
                stale.unlink()
                print(f"removed {stale.relative_to(ROOT)}")
    drift = []
    for path, text in sorted(outputs.items()):
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old == text:
            continue
        drift.append(path)
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if args.check:
        for path in drift:
            print(f"drift: {path.relative_to(ROOT)}", file=sys.stderr)
        return 1 if drift else 0
    for path in drift:
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
