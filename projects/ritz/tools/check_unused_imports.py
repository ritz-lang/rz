#!/usr/bin/env python3
"""Report brace-import names a Ritz file never uses.

LARB review/5 harland F4 (AGAST #3458): after kernel main.ritz was split
into postinit/process/apic, main.ritz still imported 300 names, 210 of
which its body never mentioned. Nothing failed, so nothing noticed, and
the import list overstated main's coupling to the scheduler. This is the
mechanism that fails.

A name `n` in `import mod { a, n, b }` (or `n` from `x as n`) is *used*
when it appears as an identifier token anywhere in the file outside the
import statements, comments and string literals. Asm blocks count: their
`{operand}` and `call sym` text names Ritz symbols.

A trait imported only so its methods resolve (`s.as_strview()` on a
Span<u8> needs `import ritzlib.span { Bytes }`) is used when the file calls
one of the trait's methods, `.method(`. The trait's methods are read from
the imported module's source, found the way imports resolve: under the
file's ancestor directories (and their src/ and lib/), then projects/ritz
for ritzlib.

Bare `import mod` is not checked (it names no symbols).

Usage:
    python3 tools/check_unused_imports.py PATH [PATH...]

PATH is a .ritz file or a directory (searched recursively). Exits 0 when
clean, 1 on an unused name, 2 on a bad path. There is no allowlist: one
existed to ratchet the kernel's pre-existing offenders down (#3458), and
#4174 burned it to zero and deleted it.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_no_s_strings import strip_string_content

# `import a.b.c { x, y as z, ... }` at the start of a line; the brace list
# may span lines. Comments inside the braces are stripped before this runs.
BRACE_IMPORT_RE = re.compile(
    r"^[ \t]*import[ \t]+([\w.]+)[ \t]*\{([^}]*)\}", re.MULTILINE
)
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
METHOD_CALL_RE = re.compile(r"\.[ \t]*([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(")
TRAIT_FN_RE = re.compile(r"^[ \t]+(?:pub[ \t]+)?fn[ \t]+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
RITZ_PROJECT = Path(__file__).resolve().parents[1]

# (module, name) -> the method names of trait `name` in `module`, or an
# empty set when `name` is not a trait there or the module is not found.
MethodsOf = Callable[[str, str], "set[str]"]


def _trait_methods(source: str, name: str) -> set[str]:
    """The `fn` names declared in `trait <name>`'s indented body, and in each
    inherent `impl[<..>] <name>[<..>]` body, in source. A type imported only
    so its own methods resolve (`k.secure_zero()` on a `[u8]`, which is Span
    sugar) is used the same way a trait is."""
    headers = re.finditer(
        rf"^(?:(?:pub[ \t]+)?trait[ \t]+{re.escape(name)}\b"
        rf"|impl(?:<[^>\n]*>)?[ \t]+{re.escape(name)}(?:<[^>\n]*>)?[ \t]*$)[^\n]*\n",
        source,
        re.MULTILINE,
    )
    methods: set[str] = set()
    for m in headers:
        body = []
        for line in source[m.end() :].split("\n"):
            if line.strip() and not line[0].isspace():
                break
            body.append(line)
        methods |= set(TRAIT_FN_RE.findall("\n".join(body)))
    return methods


def trait_methods_near(path: Path) -> MethodsOf:
    """A MethodsOf that finds `a.b.c` as a/b/c.ritz the way an import from
    `path` resolves it."""
    roots = [*Path(path).resolve().parents, RITZ_PROJECT]

    def methods_of(module: str, name: str) -> set[str]:
        rel = Path(*module.split(".")).with_suffix(".ritz")
        for root in roots:
            for base in (root, root / "src", root / "lib"):
                candidate = base / rel
                if candidate.is_file():
                    return _trait_methods(
                        candidate.read_text(encoding="utf-8", errors="replace"), name
                    )
        return set()

    return methods_of


def _strip(text: str) -> str:
    """Blank comments and string contents, keeping line structure."""
    return "\n".join(strip_string_content(line) for line in text.split("\n"))


def unused_imports(
    text: str, methods_of: MethodsOf | None = None
) -> list[tuple[int, str, str]]:
    """Return (lineno, module, name) for every brace-imported name the
    file's body never mentions, in source order. With `methods_of`, a trait
    whose method the body calls is used too."""
    code = _strip(text)
    imports: list[tuple[int, str, str]] = []
    body = code
    for m in BRACE_IMPORT_RE.finditer(code):
        start_line = code.count("\n", 0, m.start()) + 1
        for raw in m.group(2).split(","):
            parts = raw.split()
            if not parts:
                continue
            # `x as y` binds y; plain `x` binds x.
            name = parts[-1]
            imports.append((start_line, m.group(1), name))
        # Blank the whole import statement out of the body.
        span = code[m.start() : m.end()]
        body = body[: m.start()] + re.sub(r"[^\n]", " ", span) + body[m.end() :]
    used = set(IDENT_RE.findall(body))
    called = set(METHOD_CALL_RE.findall(body))
    return [
        (ln, mod, name)
        for (ln, mod, name) in imports
        if name not in used
        and not (methods_of is not None and methods_of(mod, name) & called)
    ]


def collect(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.rglob("*.ritz")))
        else:
            files.append(p)
    return files


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: check_unused_imports.py PATH [PATH...]", file=sys.stderr)
        return 2
    paths = [Path(a) for a in argv]
    for p in paths:
        if not p.exists():
            print(f"check_unused_imports.py: {p} does not exist", file=sys.stderr)
            return 2
    total = 0
    for f in collect(paths):
        for ln, mod, name in unused_imports(
            f.read_text(encoding="utf-8", errors="replace"), trait_methods_near(f)
        ):
            print(f"{f}:{ln}: unused import `{name}` from {mod}")
            total += 1
    if total:
        print(f"{total} unused-import problem(s).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
