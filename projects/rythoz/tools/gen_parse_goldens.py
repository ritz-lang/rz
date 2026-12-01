#!/usr/bin/env python3
"""Regenerate the parser corpus goldens from CPython's `ast`.

The reference is the pinned CPython (vendor/cpython/PIN, docs/DESIGN.md
section 1). Unlike the tokenizer goldens, `ast.dump`'s shape changes between
releases (3.15 omits `ctx=Load()`), so this script refuses any interpreter
that is not the pin. `tools/vendor_python.py interpreter` finds or builds one.

Each `test/parse/corpus/NAME.py` becomes `NAME.ast`: a `#` reference line,
then either

    A<TAB><ast.dump of the module>

or, when CPython refuses the source,

    E<TAB><line><TAB><0-based column><TAB><message>

    python3 tools/vendor_python.py interpreter    # prints the pinned python3
    <that python3> tools/gen_parse_goldens.py

Run it from anywhere; paths are relative to the package. The test that
consumes the results is test/test_parse.ritz.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "test" / "parse" / "corpus"
PIN_FILE = ROOT / "vendor" / "cpython" / "PIN"


def pinned_version() -> str:
    """The `version = "X.Y.Z"` line of vendor/cpython/PIN."""
    for line in PIN_FILE.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "version":
            return value.strip().strip('"')
    raise SystemExit(f"{PIN_FILE}: no version line")


def golden(raw: bytes, version: str) -> str:
    """The golden text for one corpus source."""
    header = f"# reference: CPython {version} ast.dump"
    try:
        tree = ast.parse(raw)
    except SyntaxError as e:
        column = (e.offset or 1) - 1
        message = (e.msg or "").replace("\t", " ").replace("\n", " ")
        return f"{header}\nE\t{e.lineno}\t{column}\t{message}\n"
    return f"{header}\nA\t{ast.dump(tree)}\n"


def main() -> int:
    version = pinned_version()
    running = sys.version.split()[0]
    if running != version:
        print(f"gen_parse_goldens: running CPython {running}, the pin is {version}; "
              "run it with `tools/vendor_python.py interpreter`", file=sys.stderr)
        return 2
    sources = sorted(CORPUS.glob("*.py"))
    if not sources:
        print(f"gen_parse_goldens: no sources in {CORPUS}", file=sys.stderr)
        return 1
    for source in sources:
        source.with_suffix(".ast").write_text(golden(source.read_bytes(), version))
    print(f"wrote {len(sources)} goldens to {CORPUS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
