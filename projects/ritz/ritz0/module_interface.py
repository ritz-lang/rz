"""Module interfaces for separate compilation (G9, AGAST #1810).

Compiling one module used to lex and parse its whole transitive import
closure. An imported module only contributes *declarations* to the
importer's IR, though: `emitter_llvmlite._should_emit_body` emits bodies for
the current file only. The exceptions are bodies the importer instantiates
itself -- generic fns and methods of generic impls (monomorphised locally,
each object's own `internal` copy, AGAST #4609) and async fns (state-machine transform runs on the merged
module).

So an imported module is loaded as its *interface*: the parsed module with
every other fn body replaced by an empty block. Everything else is kept
verbatim -- structs, enums, consts, type aliases, traits (default method
bodies), module vars, externs, static asserts and the module's own imports
(re-exports, aliases) -- so `ImportResolver` processes an interface exactly
as it processed the full module.

Storage
-------
Interfaces live in the G7 artifact store (`cas.py`, $RITZ_CACHE_DIR):

    objects/<k[:2]>/<k>.rzi    pickled (interface_hash, stripped Module)
    objects/<k[:2]>/<k>.rzih   interface hash, hex text
    objects/<t[:2]>/<t>.rzi.ritz  interface text (ritz1 reads it), t = text_key
    objects/<t[:2]>/<t>.rzih   interface hash under text_key (AGAST #5282)

`k = sha256(schema, parser fingerprint, cas.module_identity, source sha256)`.
The identity is repo-relative (a file outside the repo: `ext/<name>`), as in
object keys, so every worktree and every test scratch copy of a module
shares one entry (AGAST #1916; the key held the absolute path before, and a
second worktree re-parsed every interface). Spans do carry the absolute path
(diagnostics, assert messages and debug info of kept bodies), so the pickle
stores the module's own path as a persistent id and the loader binds it to
the path it is loading (`_Pickler` / `_Unpickler`). The parser fingerprint
hashes the files that produce the AST (tokens, lexer, parser, ritz_ast, this
file), so a parser change can never return an interface from the old one.

Hits and misses are counted in `cas.STATS.iface_hits` / `iface_misses`,
apart from the compiled-object `hits` / `misses`.

Pickle is ritz0-private: the store is the user's own cache directory, and the
fingerprint pins the exact class definitions. Next to it goes the interface
as Ritz source, `<t>.rzi.ritz`, under a key of the source bytes alone (see
"Interface text" below, AGAST #1901): ritz1 parses that instead of the import
when it is stored. Either way ritz1 strips each import in memory by the rule
of `body_needed` (ritz1/src/main.ritz strip_to_interface, AGAST #1899), which
is why `build.cas_module_key` may key ritz1 objects on these interface hashes
too. Keep `body_needed` and strip_to_interface in step: ritz1 must strip at
least what this keeps out.

Interface hash
--------------
What an importer's artifact key depends on (`build.cas_module_key`). A
canonical walk of the interface that omits source positions *outside* kept
bodies: positions of declarations never reach the importer's IR (DWARF
subprograms are emitted only for defined functions), so a body-only edit --
even one that shifts every later line -- keeps the hash. Positions inside
kept bodies do reach it (debug locations of the local instantiation) and are
hashed, without the file name (the importer's key carries the module
identity separately, worktree-independent).

Instrumentation
---------------
`PARSED` lists every source this process parsed; `RITZ0_PARSE_LOG=<file>`
appends each path to a file, across processes. `RITZ0_NO_INTERFACES=1` turns
interfaces off (full parse of every import, the pre-G9 behaviour).
"""

from __future__ import annotations

import copy
import dataclasses
import enum
import hashlib
import io
import os
import pickle
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import ritz_ast as rast
from lexer import Lexer
from parser import Parser
from tokens import Span

_RITZ_DIR = Path(__file__).resolve().parent.parent
if str(_RITZ_DIR) not in sys.path:
    sys.path.append(str(_RITZ_DIR))
import cas  # noqa: E402  (projects/ritz/cas.py, the G7 store)

SCHEMA = "ritz0-iface-v1"
DISABLE_ENV = "RITZ0_NO_INTERFACES"
PARSE_LOG_ENV = "RITZ0_PARSE_LOG"
IFACE_EXT = "rzi"
HASH_EXT = "rzih"

# Paths of every source parsed by this process, in order.
PARSED: List[str] = []
# (abs path, size, mtime_ns) -> interface hash, for this process.
_HASH_MEMO: Dict[tuple, str] = {}
_FINGERPRINT: Optional[str] = None

# The files whose code determines the parsed AST and its stripping.
_FINGERPRINT_FILES = ("tokens.py", "lexer.py", "parser.py", "ritz_ast.py",
                      "decl_names.py", "module_interface.py")


def symbol_file_key(path: str) -> str:
    """What a private fn's symbol hashes for its defining file (AGAST #4626).

    cas.file_anchor's key: `pkg/<name>/<path>` below the nearest directory
    holding a `ritz-package.toml` (an installed package, AGAST #4863), the
    path below the nearest one holding a `.git` (a checkout or a worktree)
    or `rz.toml` (a workspace root, which the builder image's `git archive`
    has and a checkout's `.git` stands for), whichever is nearer, else the
    resolved absolute path.  Two worktrees, two installs of a package, or
    the builder image and a checkout therefore name a file's private fns
    alike, so
    the artifact store, which keys such a module by the same name, may serve
    one's object to the other, and a package's prebuilt archive defines the
    symbols an importer's generic instances call.  A file outside both keeps
    its absolute path, and the store adds it to the key
    (build_pipeline._cas_key), unless a RITZ_PATH entry holds it: then the
    path below that entry (cas.search_entry_key), so ritzlib installed at
    two roots, the Harland image's `/share` and the host's copy of the image,
    agrees.  ritz1's diag_symbol_file_key computes the same key.
    """
    real = os.path.realpath(path)
    kind, key = cas.file_anchor(real)
    if kind is None:
        return search_path_key(real) or key
    return key


def search_path_key(real: str) -> Optional[str]:
    """The resolved path `real` below the RITZ_PATH entry holding it
    (cas.search_entry_key), else None."""
    return cas.search_entry_key(real, os.environ.get("RITZ_PATH", "").split(":"))


def enabled() -> bool:
    return os.environ.get(DISABLE_ENV, "") in ("", "0")


def parser_fingerprint() -> str:
    global _FINGERPRINT
    if _FINGERPRINT is None:
        h = hashlib.sha256(SCHEMA.encode())
        h.update(f"py{sys.version_info[0]}.{sys.version_info[1]}".encode())
        here = Path(__file__).resolve().parent
        for name in _FINGERPRINT_FILES:
            h.update(name.encode())
            h.update((here / name).read_bytes())
        _FINGERPRINT = h.hexdigest()
    return _FINGERPRINT


# ============================================================================
# Parsing (instrumented)
# ============================================================================

def _parse_with_tokens(source: str, path: str) -> Tuple[list, rast.Module]:
    PARSED.append(path)
    log = os.environ.get(PARSE_LOG_ENV)
    if log:
        try:
            with open(log, "a") as f:
                f.write(path + "\n")
        except OSError:
            pass
    tokens = Lexer(source, path).tokenize()
    try:
        parser = Parser(list(tokens), source=source)
    except TypeError:
        parser = Parser(list(tokens))
    return tokens, parser.parse_module()


def parse_source(source: str, path: str) -> rast.Module:
    """Lex and parse one module. Every compiler-path parse goes through here."""
    return _parse_with_tokens(source, path)[1]


def parse_source_tokens(source: str, path: str) -> Tuple[list, rast.Module]:
    """`parse_source`, plus the lexer's tokens: the parser gets a copy of the
    list (it splits `>>`/`>=` in place), so these are unsplit and can be
    hashed by the fn cache without lexing the source again (AGAST #2807)."""
    return _parse_with_tokens(source, path)


# ============================================================================
# Stripping
# ============================================================================

def body_needed(fn: rast.FnDef, impl: Optional[rast.ImplBlock] = None) -> bool:
    """Does an importer need this fn's body? See the module docstring."""
    if fn.type_params or getattr(fn, "is_async", False):
        return True
    # A generated `E.from` (§10.4): each object that uses it defines its own
    # internal copy, so the importer needs its body.
    if getattr(fn, "generated", False):
        return True
    if impl is None and inline_kept(fn):
        return True
    return bool(impl is not None and impl.type_params)


# ============================================================================
# Imported inline fns
# ============================================================================
#
# build.py compiles each module on its own, so an importer only declares an
# imported fn, and -O2 has no body to inline: `syscallN` (ritzlib.sys,
# `[[inline]]` asm) would be a call in every other module.  An
# importer now *defines* an eligible imported fn `available_externally`
# (emitter_llvmlite._inline_import; ritz1/src/emitter.ritz emit_fn): -O2 may
# inline it, and no symbol is emitted for it, the defining module's stays.
#
# Eligible: a free `pub` fn marked `[[inline]]` or `[[always_inline]]`, not
# generic, async, naked, a declaration or a [[test]], whose body names only
# its params and its own locals.  Inlined, any other name -- a fn called, a
# module var, a const -- might be one private (internal) to the defining
# module, which the importer cannot link to; so a body holding one, or any
# construct outside the short list below, stays a `declare`.  ritz1's
# fn_inline_import (ritz1/src/ast_helpers.ritz) is the same rule; it also
# refuses an if-*expression* (`let x = if ..`), which only costs ritz1 the
# inlining.
#
# The interface keeps the body of a wider set, inline_kept: every free `pub`
# fn marked `[[inline]]` or `[[always_inline]]`, eligible or not
# (body_needed).  That rule reads off the tokens, so ritz1's writer
# (ritz1/src/iface_text.ritz) produces the same text without a parsed
# module; an ineligible fn's body is only parsed, the importer declares it.
# TEXT_SCHEMA names this rule.


def inline_kept(fn: rast.FnDef) -> bool:
    """Does the interface keep free fn `fn`'s body for inlining? (AGAST #3585)"""
    return bool(fn.is_pub and (fn.has_attr("inline") or fn.has_attr("always_inline")))

_INLINE_EXPRS = (rast.Ident, rast.IntLit, rast.FloatLit, rast.CharLit, rast.BoolLit,
                 rast.NullLit, rast.Grouped, rast.BinOp, rast.UnaryOp, rast.Cast,
                 rast.Index, rast.Field, rast.If, rast.Block)
_INLINE_STMTS = (rast.LetStmt, rast.VarStmt, rast.ExprStmt, rast.AssignStmt,
                 rast.ReturnStmt, rast.WhileStmt, rast.BreakStmt, rast.ContinueStmt,
                 rast.AsmStmt)


def inline_import_eligible(fn: rast.FnDef) -> bool:
    """May an importer define `fn` available_externally? (AGAST #3585)"""
    if not (fn.has_attr("inline") or fn.has_attr("always_inline")):
        return False
    if (not fn.is_pub or fn.type_params or fn.is_async or fn.is_extern
            or getattr(fn, "is_decl", False) or getattr(fn, "generated", False)
            or fn.has_attr("naked") or fn.has_attr("test")):
        return False
    body = fn.body
    if body is None or not (body.stmts or body.expr is not None):
        return False   # a stripped or metadata-only fn has no body to give
    names = {p.name for p in fn.params}
    for node in _walk(body):
        if isinstance(node, (rast.LetStmt, rast.VarStmt)):
            names.add(node.name)
    for node in _walk(body):
        if not isinstance(node, _INLINE_EXPRS + _INLINE_STMTS):
            return False
        if isinstance(node, rast.Ident) and node.name not in names:
            return False
        if isinstance(node, rast.AsmStmt) and any(o.name not in names for o in node.operands):
            return False
    return True


# `body_is_self_contained`'s node set: inline_import_eligible's, plus the
# `for` loop and its `..` range.
_SELF_CONTAINED_TYPES = (_INLINE_EXPRS + _INLINE_STMTS
                         + (rast.ForStmt, rast.Range))


def body_is_self_contained(fn: rast.FnDef) -> bool:
    """Does `fn`'s body name nothing its own module's object must provide?

    True when every name in it is a parameter, a `let`/`var`/`for` binding
    or a literal/operator: it calls no other fn and reads no module var or
    const.  An importer may then define the body too without asking the
    linker for a symbol, which is how a generic's instance emitted in the
    consumer's object reaches a helper its defining module imports:
    `memcpy`'s byte loop is such a body, a vector method's `malloc` is not.
    The same walk as `inline_import_eligible`, but a body need not be marked
    `[[inline]]` and a `for` loop is allowed.
    """
    body = fn.body
    if body is None or not (body.stmts or body.expr is not None):
        return False
    names = {p.name for p in fn.params}
    for node in _walk(body):
        if isinstance(node, (rast.LetStmt, rast.VarStmt)):
            names.add(node.name)
        elif isinstance(node, rast.ForStmt):
            names.add(node.var)
    for node in _walk(body):
        if not isinstance(node, _SELF_CONTAINED_TYPES):
            return False
        if isinstance(node, rast.Ident) and node.name not in names:
            return False
        if isinstance(node, rast.AsmStmt) and any(o.name not in names for o in node.operands):
            return False
    return True


def _walk(node):
    """`node` and every Expr / Stmt under it (types are not walked)."""
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        for f in dataclasses.fields(n):
            v = getattr(n, f.name)
            for c in (v if isinstance(v, list) else [v]):
                if isinstance(c, (rast.Expr, rast.Stmt)):
                    stack.append(c)
                elif isinstance(c, rast.Node) and not isinstance(c, rast.Type):
                    stack.append(c)   # a pattern, an arm: never eligible


def _stripped(fn: rast.FnDef) -> rast.FnDef:
    new = copy.copy(fn)
    new.body = rast.Block(fn.body.span, [], None)
    return new


def strip_module(module: rast.Module) -> rast.Module:
    """The interface of `module`: a new Module; `module` is not modified."""
    items = []
    for item in module.items:
        if isinstance(item, rast.FnDef) and not body_needed(item):
            item = _stripped(item)
        elif isinstance(item, rast.ImplBlock) and any(
                not body_needed(m, item) for m in item.methods):
            impl = copy.copy(item)
            impl.methods = [m if body_needed(m, item) else _stripped(m)
                            for m in item.methods]
            item = impl
        items.append(item)
    return rast.Module(module.span, items)


# ============================================================================
# Interface text (G9c)
# ============================================================================
#
# The interface as Ritz source, which ritz1 reads (ritz1/src/main.ritz
# import_text) instead of parsing the import itself. It is the source with
# every fn `strip_module` strips turned into a declaration-only fn
# (LANGUAGE_SPEC §5.3):
#
#   - the header is kept verbatim up to its last token (a trailing comment
#     goes), and ` = extern` is appended;
#   - every line of the body is emptied: the lines after the header up to the
#     last line, before the next code line indented no deeper than the fn's
#     own line, that is indented deeper. Blank and comment-only lines don't
#     end a body (the lexer emits no INDENT/DEDENT for them either);
#   - everything else is byte-for-byte the source.
#
# Line numbers and columns of everything kept are therefore the source's, so
# the interface parses to the stripped module with the source's spans, and
# the reader names the import's real path in diagnostics: the text holds no
# path. Kept as written, besides what body_needed keeps: [[test]] and
# [[bench]] fns, which can't be declaration-only (ritz1 strips them after
# parsing anyway, and ritz0's importers never read them).
#
# The text is a function of the source bytes alone, so it is stored under a
# key both compilers compute without knowing anything of the writer:
#
#   objects/<k[:2]>/<k>.rzi.ritz
#   k = sha256_hex(TEXT_SCHEMA + "\n" + sha256_hex(source bytes))
#
# TEXT_SCHEMA changes whenever the stripping rule does. ritz1 must use
# the same constant (ritz1/src/main.ritz IFACE_TEXT_SCHEMA).

TEXT_SCHEMA = "ritz-iface-text-v3"   # v3: keeps [[bench]] bodies
TEXT_EXT = "rzi.ritz"


def text_key(source_bytes: bytes) -> str:
    """Store key of the interface text of a module with these bytes."""
    inner = hashlib.sha256(source_bytes).hexdigest()
    return hashlib.sha256(f"{TEXT_SCHEMA}\n{inner}".encode()).hexdigest()


def _code_end(line: str) -> int:
    """Index where `line`'s trailing comment (if any) starts, right-trimmed."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            break
        i += 1
    return len(line[:i].rstrip())


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _fns_to_declare(module: rast.Module) -> List[rast.FnDef]:
    def wanted(fn, impl=None):
        # A generated fn (`E.from`, LANGUAGE_SPEC §10.4) has no text to
        # strip: parsing the interface text regenerates it from the enum.
        return (not body_needed(fn, impl) and not getattr(fn, "is_decl", False)
                and not getattr(fn, "generated", False)
                and not any(a.name == "test" for a in fn.attrs)
                and not any(a.name == "bench" for a in fn.attrs))
    out = []
    for item in module.items:
        if isinstance(item, rast.FnDef) and wanted(item):
            out.append(item)
        elif isinstance(item, rast.ImplBlock):
            out.extend(m for m in item.methods if wanted(m, item))
    return out


def interface_text(source: str, tokens: list, module: rast.Module) -> str:
    """The interface text of `source`, given its tokens and parsed module."""
    from tokens import TokenType
    opens = (TokenType.LPAREN, TokenType.LBRACKET)
    closes = (TokenType.RPAREN, TokenType.RBRACKET)
    layout = (TokenType.NEWLINE, TokenType.INDENT, TokenType.DEDENT, TokenType.EOF)
    at = {(t.span.line, t.span.column): i for i, t in enumerate(tokens)
          if t.type in (TokenType.FN, TokenType.PUB, TokenType.ASYNC)}
    lines = source.split("\n")
    for fn in _fns_to_declare(module):
        # A fn's span starts at its `pub`/`async`; the header at `fn`.
        i = at[(fn.span.line, fn.span.column)]
        while tokens[i].type != TokenType.FN:
            i += 1
        # The header: from `fn` to the first NEWLINE outside brackets.
        depth, last = 0, tokens[i]
        for t in tokens[i:]:
            if t.type in opens:
                depth += 1
            elif t.type in closes:
                depth -= 1
            elif t.type == TokenType.NEWLINE and depth == 0:
                break
            if t.type not in layout:
                last = t
        head = last.span.line  # 1-based
        base = _indent(lines[fn.span.line - 1])
        end = head
        for n in range(head + 1, len(lines) + 1):
            s = lines[n - 1]
            code = s.lstrip(" ")
            if code == "" or code.startswith("#"):
                continue
            if _indent(s) <= base:
                break
            end = n
        if end == head:
            raise ValueError(f"{fn.span}: fn '{fn.name}' has no body lines")
        h = lines[head - 1]
        lines[head - 1] = h[:_code_end(h)] + " = extern"
        for n in range(head + 1, end + 1):
            lines[n - 1] = ""
    return "\n".join(lines)


# ============================================================================
# Interface hash
# ============================================================================

def _canon(obj, out: list, keep_spans: bool) -> None:
    """Deterministic token stream of an AST value (no hash-seed ordering)."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        # A type key that holds the file's: the text's, whichever copy is read.
        out.append(repr(getattr(obj, "text_key", obj)))
    elif isinstance(obj, Span):
        out.append(f"@{obj.line}:{obj.column}:{obj.length}" if keep_spans else "@")
    elif isinstance(obj, enum.Enum):
        out.append(f"{type(obj).__name__}.{obj.name}")
    elif isinstance(obj, (list, tuple)):
        out.append("[")
        for x in obj:
            _canon(x, out, keep_spans)
        out.append("]")
    elif isinstance(obj, dict):
        out.append("{")
        for k in sorted(obj, key=repr):
            out.append(repr(k))
            _canon(obj[k], out, keep_spans)
        out.append("}")
    elif isinstance(obj, (set, frozenset)):
        out.append("<")
        for x in sorted(obj, key=repr):
            _canon(x, out, keep_spans)
        out.append(">")
    elif hasattr(obj, "__dict__"):
        if isinstance(obj, rast.FnDef) and (obj.body.stmts or obj.body.expr is not None):
            keep_spans = True  # a kept body: its positions reach the importer
        elif isinstance(obj, rast.TraitDef):
            keep_spans = True  # default methods are instantiated by importers
        out.append(type(obj).__name__ + "(")
        for k in sorted(vars(obj)):
            if k == "source_file":
                continue
            out.append(k + "=")
            _canon(getattr(obj, k), out, keep_spans)
        out.append(")")
    else:
        out.append(f"{type(obj).__name__}:{obj!r}")


def hash_interface(iface: rast.Module) -> str:
    out: list = [SCHEMA]
    for item in iface.items:
        _canon(item, out, keep_spans=False)
    return hashlib.sha256("\x00".join(out).encode()).hexdigest()


# ============================================================================
# Store
# ============================================================================

def _store_key(abs_path: str, source_bytes: bytes) -> str:
    # The module's identity, not its absolute path: the path
    # is put back into the spans on load (_Pickler / _Unpickler), so every
    # worktree and every scratch copy of a module shares one entry.
    h = hashlib.sha256()
    for part in (SCHEMA, parser_fingerprint(), cas.module_identity(Path(abs_path)),
                 hashlib.sha256(source_bytes).hexdigest()):
        h.update(part.encode())
        h.update(b"\x00")
    return h.hexdigest()


# The persistent id the module's own path is pickled as. Every span the lexer
# makes for a module carries the path it was given (`Span.file`), and it is
# the only place the path itself reaches the interface; the pickle stores this
# placeholder instead and the loader binds it to the path being loaded. A type
# that is its file's own carries a key made from the path (parser.FileKey):
# the pickle stores its text's key, and the loader makes the key again.
_PATH_PID = "path"


class _Pickler(pickle.Pickler):
    def __init__(self, f, abs_path: str) -> None:
        from parser import FileKey
        super().__init__(f, pickle.HIGHEST_PROTOCOL)
        self._abs_path = abs_path
        self._file_key = FileKey

    def persistent_id(self, obj):
        if type(obj) is str and obj == self._abs_path:
            return _PATH_PID
        if type(obj) is self._file_key:
            return obj.text_key
        return None


class _Unpickler(pickle.Unpickler):
    def __init__(self, f, abs_path: str) -> None:
        super().__init__(f)
        self._abs_path = abs_path

    def persistent_load(self, pid):
        if type(pid) is int:
            from parser import FileKey
            return FileKey.of(pid, self._abs_path)
        if pid != _PATH_PID:
            raise pickle.UnpicklingError(f"unknown persistent id {pid!r}")
        return self._abs_path


def _get(store: cas.ArtifactStore, key: str, ext: str) -> Optional[Path]:
    """Like `ArtifactStore.get`, but counted as an interface (`iface_hits`),
    not in `hits`/`misses`: those count compiled modules (the gate's
    "compiled more than once" report)."""
    p = store.path(key, ext)
    if not p.is_file():
        return None
    try:
        os.utime(p)  # least-recently-used order for `cas gc`
    except OSError:
        pass
    return p


def _build(abs_path: str, source_bytes: bytes, key: str,
           store: cas.ArtifactStore) -> Tuple[str, rast.Module]:
    cas.STATS.iface_misses += 1
    source = source_bytes.decode()
    tokens, module = _parse_with_tokens(source, abs_path)
    iface = strip_module(module)
    digest = hash_interface(iface)
    try:
        # The text first: a pickle hit means the text is there too (_text_ok).
        text = interface_text(source, tokens, module)
        cas._atomic_write(store.path(text_key(source_bytes), TEXT_EXT),
                          text.encode())
        buf = io.BytesIO()
        _Pickler(buf, abs_path).dump((digest, iface))
        cas._atomic_write(store.path(key, IFACE_EXT), buf.getvalue())
        cas._atomic_write(store.path(key, HASH_EXT), digest.encode())
    except (OSError, pickle.PicklingError, RecursionError, KeyError, ValueError) as e:
        print(f"Warning: module interface not stored for {abs_path}: {e}",
              file=sys.stderr)
    return digest, iface


def _text_ok(store: cas.ArtifactStore, source_bytes: bytes) -> bool:
    """Is the interface text stored? Stores from before #1901 have only the
    pickle and hash: those entries are rebuilt once, to add it."""
    return store.path(text_key(source_bytes), TEXT_EXT).is_file()


def _record_digest(store: cas.ArtifactStore, source_bytes: bytes,
                   digest: str) -> None:
    """Record `digest` where a front end without this parser finds it.

    The key is the interface text's (`text_key`: the source bytes alone), which
    every compiler computes, so native rz can key an import by its interface
    without running ritz0 (AGAST #5282); lib/iface_hash.ritz reads it.
    """
    p = store.path(text_key(source_bytes), HASH_EXT)
    try:
        if p.is_file() and p.read_text().strip() == digest:
            return
        cas._atomic_write(p, digest.encode())
    except OSError as e:
        print(f"Warning: interface hash not recorded for {p.name}: {e}",
              file=sys.stderr)


def _load(path: str) -> Tuple[str, rast.Module]:
    abs_path = str(Path(path).resolve())
    source_bytes = Path(abs_path).read_bytes()
    key = _store_key(abs_path, source_bytes)
    store = cas.ArtifactStore()
    hit = _get(store, key, IFACE_EXT)
    if hit is not None and _text_ok(store, source_bytes):
        try:
            with open(hit, "rb") as f:
                digest, iface = _Unpickler(f, abs_path).load()
            cas.STATS.iface_hits += 1
            return digest, iface
        except Exception:
            pass  # torn/foreign entry: rebuild over it
    return _build(abs_path, source_bytes, key, store)


def load_interface(path: str) -> rast.Module:
    """The interface of the module at `path`, parsing it only on a store miss.

    Lexer/parse errors propagate exactly as from a direct parse.
    """
    return _load(path)[1]


def interface_hash(path: str) -> str:
    """Interface hash of the module at `path` (memoised per file state)."""
    p = Path(path).resolve()
    st = p.stat()
    memo = (str(p), st.st_size, st.st_mtime_ns)
    digest = _HASH_MEMO.get(memo)
    if digest is None:
        source_bytes = p.read_bytes()
        key = _store_key(str(p), source_bytes)
        store = cas.ArtifactStore()
        hit = _get(store, key, HASH_EXT)
        if hit is not None and _text_ok(store, source_bytes):
            digest = hit.read_text().strip()
            if digest:
                cas.STATS.iface_hits += 1
        if not digest:
            digest = _build(str(p), source_bytes, key, store)[0]
        _record_digest(store, source_bytes, digest)
        _HASH_MEMO[memo] = digest
    return digest
