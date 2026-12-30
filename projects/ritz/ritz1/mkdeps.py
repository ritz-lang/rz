#!/usr/bin/env python3
"""Print a Make dependency rule for a ritz module's transitive imports.

    mkdeps.py <source.ritz> <target>...

Writes `<target>... : <every .ritz the source imports, transitively>` plus an
empty rule per dependency (like gcc -MP), so a deleted/renamed module does not
wedge the build with "No rule to make target".

Why transitive: a module's IR bakes in field offsets for every struct it
touches, including structs reached through an import's own imports (AGAST
#1659).  Over-approximating costs a few extra ritz0 runs; under-approximating
links a silently miscompiled ritz1.

Resolution mirrors ritz0/import_resolver.py `_resolve_import_path`: relative
to the importing file (a/b.ritz, then a.b.ritz), then each RITZ_PATH entry.
Imports that resolve nowhere are skipped; ritz0 will report them.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

IMPORT_RE = re.compile(r"^[ \t]*(?:pub[ \t]+)?import[ \t]+([A-Za-z_][\w.]*)", re.M)

# The same lines as IMPORT_RE, found faster: a pattern that starts with a
# literal lets the regex engine skip to each `import` instead of trying a
# match at every line start, and the line's prefix is checked afterwards.
# Make runs this script once per module of a build, so its cost is paid
# hundreds of times over.
_IMPORT_WORD_RE = re.compile(r"import[ \t]+([A-Za-z_][\w.]*)")
_PREFIX_RE = re.compile(r"[ \t]*(?:pub[ \t]+)?")


def imports(text: str) -> list[str]:
    """The module names of `text`'s import lines, as IMPORT_RE.findall gives them."""
    names = []
    for m in _IMPORT_WORD_RE.finditer(text):
        start = text.rfind("\n", 0, m.start()) + 1
        if _PREFIX_RE.fullmatch(text, start, m.start()):
            names.append(m.group(1))
    return names


def _resolve(name: str, from_dir: str, search: tuple[str, ...]) -> str | None:
    """`resolve` on strings, the canonical path of the module or None."""
    parts = name.split(".")
    nested = os.path.join(*parts[:-1], parts[-1] + ".ritz")
    flat = name + ".ritz"
    for base in (from_dir, *search):
        for rel in (nested, flat):
            cand = os.path.join(base, rel)
            if os.path.isfile(cand):
                return os.path.realpath(cand)
    return None


def resolve(parts: list[str], from_file: Path, search: list[Path]) -> Path | None:
    found = _resolve(".".join(parts), str(from_file.parent), tuple(map(str, search)))
    return Path(found) if found is not None else None


def closure(source: Path, search: list[Path]) -> list[Path]:
    search_s = tuple(map(str, search))
    # Modules of one directory import the same names, so each (directory,
    # name) is resolved once: the stat and realpath calls were most of a run.
    resolved: dict[tuple[str, str], str | None] = {}
    root = os.path.realpath(source)
    seen: set[str] = set()
    todo = [root]
    while todo:
        cur = todo.pop()
        cur_dir = os.path.dirname(cur)
        with open(cur, encoding="utf-8", errors="replace") as f:
            text = f.read()
        for name in imports(text):
            key = (cur_dir, name)
            if key not in resolved:
                resolved[key] = _resolve(name, cur_dir, search_s)
            dep = resolved[key]
            if dep is not None and dep not in seen:
                seen.add(dep)
                todo.append(dep)
    seen.discard(root)
    return sorted(map(Path, seen))


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    source, targets = Path(argv[1]), argv[2:]
    search = [Path(p) for p in os.environ.get("RITZ_PATH", "").split(":") if p]
    # Relative to make's cwd, so prerequisites name the same files the rules
    # do (src/ast.ritz, ../ritzlib/sys.ritz) and a moved tree stays valid.
    deps = [os.path.relpath(d) for d in closure(source, search)]
    out = [" ".join(targets) + ": " + " \\\n  ".join(deps), ""]
    out += [f"{d}:" for d in deps]
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
