#!/usr/bin/env python3
"""Regenerate the tokenizer corpus goldens from CPython's `tokenize`.

The reference is the pinned CPython (docs/DESIGN.md section 1); this script
refuses an interpreter older than 3.12, whose tokenizer has no FSTRING
tokens. Each `test/tokenize/corpus/NAME.py` becomes `NAME.tokens`: one `T`
line per token (kind, start/end line and column, escaped text) and, when the
stream fails, one `E` line for the exception CPython raised.

    python3 tools/gen_tokenize_goldens.py

Run it from anywhere; paths are relative to the package. The test that
consumes the results is test/test_tokenize_corpus.ritz.
"""

import io
import sys
import tokenize
from pathlib import Path

PIN = "3.15.2"
ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "test" / "tokenize" / "corpus"


def escape(text: str) -> str:
    """The golden file's byte escaping: printable ASCII stays, the rest is \\xNN."""
    out = []
    for b in text.encode("utf-8"):
        if b == 0x5C:
            out.append("\\\\")
        elif b == 0x0A:
            out.append("\\n")
        elif b == 0x0D:
            out.append("\\r")
        elif b == 0x09:
            out.append("\\t")
        elif 0x20 <= b <= 0x7E:
            out.append(chr(b))
        else:
            out.append("\\x%02x" % b)
    return "".join(out)


def golden(raw: bytes) -> str:
    lines = [
        "# reference: CPython %s tokenize.tokenize (pin %s)"
        % (sys.version.split()[0], PIN)
    ]
    try:
        for tok in tokenize.tokenize(io.BytesIO(raw).readline):
            lines.append(
                "T\t%s\t%d\t%d\t%d\t%d\t%s"
                % (
                    tokenize.tok_name[tok.type],
                    tok.start[0],
                    tok.start[1],
                    tok.end[0],
                    tok.end[1],
                    escape(tok.string),
                )
            )
    except tokenize.TokenError as exc:
        message, (line, column) = exc.args
        lines.append("E\tTokenError\t%d\t%d\t%s" % (line, column, escape(message)))
    except SyntaxError as exc:
        line = exc.lineno or 0
        column = (exc.offset - 1) if exc.offset else 0
        lines.append(
            "E\t%s\t%d\t%d\t%s"
            % (type(exc).__name__, line, column, escape(exc.msg))
        )
    except LookupError as exc:
        lines.append("E\tLookupError\t0\t0\t%s" % escape(str(exc)))
    return "\n".join(lines) + "\n"


def main() -> int:
    if sys.version_info < (3, 12):
        print("needs CPython 3.12+ (FSTRING tokens)", file=sys.stderr)
        return 1
    if sys.version_info[:3] != tuple(int(p) for p in PIN.split(".")):
        print(
            "note: generating with CPython %s, the pin is %s"
            % (sys.version.split()[0], PIN),
            file=sys.stderr,
        )
    count = 0
    for source in sorted(CORPUS.glob("*.py")):
        source.with_suffix(".tokens").write_text(
            golden(source.read_bytes()), encoding="utf-8", newline="\n"
        )
        count += 1
    print("wrote %d golden files" % count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
