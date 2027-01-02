#!/usr/bin/env python3
"""Parse .ritz files with ritz0's lexer and parser alone:

    parse_corpus.py RITZ0_DIR RECORD < paths

Prints {"bad": [[path, message], ...], "parsed": N}.

RECORD remembers the files that parsed clean, by the sha256 of their text, and
the sources of the parser that said so: a file is parsed again only when it or
one of those changes. One that fails is never remembered.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path


def loaded_sources(tree: Path) -> list[str]:
    """Every module this process has loaded from `tree`, relative to it."""
    files = {Path(f).resolve() for m in list(sys.modules.values())
             if (f := getattr(m, "__file__", None))}
    return sorted(str(f.relative_to(tree)) for f in files if f.is_relative_to(tree))


def fingerprint(tree: Path, sources: list[str]) -> str:
    """Python's version and the text of `sources`. One that is gone raises OSError."""
    h = hashlib.sha256(sys.version.encode())
    for rel in sources:
        h.update(f"{rel}\0".encode() + hashlib.sha256((tree / rel).read_bytes()).digest())
    return h.hexdigest()


def remembered(record: Path, tree: Path) -> set[str]:
    """The texts `record` holds, or none if the parser isn't the one it names."""
    try:
        saved = json.loads(record.read_text())
        if saved["parser"] == fingerprint(tree, saved["sources"]):
            return set(saved["clean"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return set()


def remember(record: Path, tree: Path, clean: set[str]) -> None:
    """Replace `record` whole. A store that can't be written only costs time."""
    sources = loaded_sources(tree)
    saved = {"parser": fingerprint(tree, sources), "sources": sources, "clean": sorted(clean)}
    tmp = record.with_name(f".{record.name}.{os.getpid()}")
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(saved))
        tmp.replace(record)
    except OSError as e:
        print(f"parse_corpus: {record} not written: {e}", file=sys.stderr)


def main(argv: list[str]) -> int:
    ritz0, record = Path(argv[1]).resolve(), Path(argv[2])
    sys.path.insert(0, str(ritz0))
    from parser import parse

    tree = ritz0.parent  # the parser takes modules from beside ritz0/ too
    known = remembered(record, tree)
    clean: set[str] = set()
    bad, parsed = [], 0
    for path in sys.stdin.read().split():
        data = Path(path).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest not in known:
            parsed += 1
            try:
                # Newlines as a text-mode read gives them.
                parse(data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"), path)
            except Exception as e:  # LexerError, ParseError, or a parser crash
                bad.append([path, f"{type(e).__name__}: {e}"])
                continue
        clean.add(digest)
    if parsed:
        remember(record, tree, clean)
    print(json.dumps({"bad": bad, "parsed": parsed}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
