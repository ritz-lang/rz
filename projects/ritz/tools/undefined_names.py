"""Find names a Python file reads but never binds: ruff's F821, from the stdlib.

A harness tool that calls a function another commit removed runs until it
reaches the call, then dies on a NameError.  In a boot harness that is
minutes in, and the step times out rather than failing.  This finds the
name statically: `symtable` resolves every scope, and a name it calls
global must be bound at module level (assigned, imported, a def or class, or
declared `global` and assigned in a function) or be a builtin.  `ast` gives
the line and column of each read for the report.

ruff is not in the pinned venv (requirements.lock), so this needs nothing
beyond the interpreter.  A file with `from m import *` binds names this
cannot see and is skipped.

    python3 tools/undefined_names.py FILE...   # one line per read, exit 1
"""

from __future__ import annotations

import ast
import builtins
import pathlib
import subprocess
import symtable
import sys
from dataclasses import dataclass

# Bound in every module by the import system, not by its source.
_MODULE_DUNDERS = frozenset(
    {"__name__", "__file__", "__doc__", "__package__", "__spec__",
     "__loader__", "__builtins__", "__path__", "__cached__",
     "__annotations__"})

_BUILTINS = frozenset(dir(builtins)) | _MODULE_DUNDERS


@dataclass(frozen=True)
class UndefinedName:
    """One read of a name nothing binds."""

    path: str
    line: int
    column: int
    name: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}:{self.column}: undefined name {self.name!r}"


def _scopes(table: symtable.SymbolTable):
    yield table
    for child in table.get_children():
        yield from _scopes(child)


def _module_bindings(top: symtable.SymbolTable) -> set[str]:
    """Every name the module binds at top level, from any scope.

    symtable counts a def or a class statement as an assignment.
    """
    bound = set()
    for scope in _scopes(top):
        for sym in scope.get_symbols():
            binds = sym.is_assigned() or sym.is_imported()
            if binds and (scope is top or sym.is_declared_global()):
                bound.add(sym.get_name())
    return bound


def _global_names(top: symtable.SymbolTable) -> set[str]:
    """Names some scope resolves to the module's globals.

    Every symbol of the module scope itself counts as global.
    """
    return {sym.get_name() for scope in _scopes(top)
            for sym in scope.get_symbols() if sym.is_global()}


def _star_imports(tree: ast.Module) -> bool:
    return any(isinstance(node, ast.ImportFrom)
               and any(alias.name == "*" for alias in node.names)
               for node in ast.walk(tree))


def check_source(source: str, path: str) -> list[UndefinedName]:
    """The undefined names `source` reads, one entry per read, in source order.

    A file that does not parse raises SyntaxError: that is a worse fault
    than an undefined name, and the caller should see it.
    """
    tree = ast.parse(source, filename=path)
    if _star_imports(tree):
        return []
    top = symtable.symtable(source, path, "exec")
    missing = _global_names(top) - _module_bindings(top) - _BUILTINS
    if not missing:
        return []
    found = [
        UndefinedName(path, node.lineno, node.col_offset + 1, node.id)
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id in missing
        and isinstance(node.ctx, (ast.Load, ast.Del))
    ]
    return sorted(found, key=lambda u: (u.line, u.column))


def check_file(path: pathlib.Path, shown: str | None = None) -> list[UndefinedName]:
    """check_source over one file; `shown` is the path printed in reports."""
    return check_source(path.read_text(encoding="utf-8"), shown or str(path))


def tracked_tools(repo: pathlib.Path) -> list[str]:
    """The tracked `projects/*/tools/*.py` files, repo-relative."""
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z", "--", "projects/*/tools/*.py"],
        check=True, capture_output=True, text=True).stdout
    return sorted(p for p in out.split("\0")
                  if p and p.count("/") == 3)


def main(argv: list[str]) -> int:
    failures = []
    for arg in argv:
        failures.extend(check_file(pathlib.Path(arg)))
    for failure in failures:
        print(failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
