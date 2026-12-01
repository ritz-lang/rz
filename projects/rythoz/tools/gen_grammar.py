#!/usr/bin/env python3
"""Derive grammars/python.grammar, the YM1 PEG grammar, from CPython's own.

docs/DESIGN.md section 2.1: the parser is generated from a grammar that
stays as written in CPython's Grammar/python.gram. Until the Ritz generator
(#5180) has its PEG mode, lib/parse.ritz is a recursive-descent parser of
the same shape; this file is the grammar it follows, so the switch is a swap.

The subset is computed, not edited, from the pinned source (vendor/cpython/
PIN, fetched by tools/vendor_python.py):

  * C action blocks `{ ... }`, rule return types and item labels (`a=`) are
    dropped: actions belong to the generator's target, not the grammar;
  * `invalid_*` rules are dropped: they are CPython's second-pass error
    productions, and lib/parse.ritz words those errors itself;
  * constructs YM1 refuses by name are dropped (EXCLUDED_RULES and
    EXCLUDED_KEYWORDS below), with every alternative that needs them;
  * whatever `file` no longer reaches is dropped.

    python3 tools/gen_grammar.py            # rewrite grammars/python.grammar
    python3 tools/gen_grammar.py --check    # fail if the file has drifted
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "grammars" / "python.grammar"
START_MARKER = "# ========================= START OF THE GRAMMAR ========================="
START_RULE = "file"

# Rules for syntax lib/parse.ritz refuses with a named SyntaxError.
EXCLUDED_RULES = {
    "match_stmt",        # match statements (YM2+)
    "type_alias",        # `type X = ...`
    "type_params",       # PEP 695 parameter lists
    "tstring",           # t-strings (PEP 750)
}

# Keywords whose alternatives YM1 refuses: `await` is YM2 (DESIGN.md, YM2),
# `lazy` imports are 3.15's PEP 810.
EXCLUDED_KEYWORDS = {"'await'", '"lazy"'}

RULE_HEADER = re.compile(r"^([a-z_][a-z0-9_]*)(\[[^\]]*\])?\s*(\([a-z_]+\))?\s*:(.*)$")
LABEL = re.compile(r"(?<![\w'\"])[a-z_][a-z0-9_]*(\[[^\]]*\])?=(?!=)")
NAME = re.compile(r"(?<![\w'\"])[a-z_][a-z0-9_]*(?![\w'\"])")


def pin_field(field: str) -> str:
    """One `key = "value"` field of vendor/cpython/PIN."""
    for line in (ROOT / "vendor" / "cpython" / "PIN").read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == field:
            return value.strip().strip('"')
    raise SystemExit(f"gen_grammar: vendor/cpython/PIN has no {field}")


def pinned_gram() -> str:
    """Grammar/python.gram from the pinned tarball, which `fetch` verifies."""
    tool = ROOT / "tools" / "vendor_python.py"
    lib = subprocess.run([sys.executable, "-I", str(tool), "fetch"],
                         capture_output=True, text=True, check=True).stdout.split()[-1]
    version = pin_field("version")
    tarball = Path(lib).parents[1] / f"Python-{version}.tgz"
    member = f"{pin_field('source_dir')}/Grammar/python.gram"
    with tarfile.open(tarball) as archive:
        handle = archive.extractfile(member)
        if handle is None:
            raise SystemExit(f"gen_grammar: {tarball} has no {member}")
        return handle.read().decode("utf-8")


def strip_actions(text: str) -> str:
    """`text` without `{ ... }` action blocks, quotes respected."""
    out = []
    depth = 0
    quote = ""
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if depth == 0:
                out.append(c)
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
            if depth == 0:
                out.append(c)
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0:
            out.append(c)
        i += 1
    return "".join(out)


def split_top(text: str, sep: str) -> list[str]:
    """`text` split on `sep` outside quotes and brackets."""
    parts, depth, quote, start = [], 0, "", 0
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def strip_comment(line: str) -> str:
    """`line` without a trailing `# ...` comment outside quotes."""
    quote = ""
    for i, c in enumerate(line):
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "#":
            return line[:i]
    return line


def drop_optional(alt: str, item: str) -> str:
    """`alt` without `item` where the grammar makes it optional: `[item]`,
    `item?`, or one choice of a parenthesised group."""
    escaped = re.escape(item)
    alt = re.sub(r"\[\s*" + escaped + r"\s*\]", "", alt)
    alt = re.sub(r"(?<![\w'\"])" + escaped + r"\?", "", alt)
    alt = re.sub(r"\s*\|\s*" + escaped + r"(?=\s*\))", "", alt)
    alt = re.sub(r"(?<=\()\s*" + escaped + r"\s*\|\s*", "", alt)
    return " ".join(alt.split())


def unquoted(text: str) -> str:
    """`text` with every quoted literal blanked, for name scanning."""
    return re.sub(r"'[^']*'|\"[^\"]*\"", "''", text)


def read_rules(source: str) -> dict[str, list[str]]:
    """Every rule of the grammar, in order: name to its alternatives."""
    body = source.split(START_MARKER, 1)[1]
    rules: dict[str, list[str]] = {}
    current = None
    chunks: dict[str, list[str]] = {}
    for line in body.splitlines():
        if line.startswith("#") or not line.strip():
            current = None if not line.strip() else current
            continue
        header = RULE_HEADER.match(line)
        if header and not line[0].isspace():
            current = header.group(1)
            chunks[current] = [strip_comment(header.group(4))]
        elif current is not None:
            chunks[current].append(strip_comment(line))
    for name, lines in chunks.items():
        text = strip_actions(" ".join(lines))
        alts = [" ".join(alt.split()) for alt in split_top(text, "|")]
        rules[name] = [LABEL.sub("", alt).replace("  ", " ").strip() for alt in alts if alt.strip()]
    return rules


def references(alt: str) -> set[str]:
    return set(NAME.findall(unquoted(alt)))


def subset(rules: dict[str, list[str]]) -> dict[str, list[str]]:
    """The YM1 rules: exclusions applied to a fixpoint, then reachability."""
    live = {name: list(alts) for name, alts in rules.items()
            if not name.startswith("invalid_") and name not in EXCLUDED_RULES}
    for name, alts in live.items():
        for item in sorted(EXCLUDED_RULES | EXCLUDED_KEYWORDS):
            alts[:] = [drop_optional(alt, item) for alt in alts]
    changed = True
    while changed:
        changed = False
        for name in list(live):
            kept = [alt for alt in live[name]
                    if not any(k in alt for k in EXCLUDED_KEYWORDS)
                    and all(ref in live or ref not in rules for ref in references(alt))]
            if kept != live[name]:
                changed = True
                if kept:
                    live[name] = kept
                else:
                    del live[name]
    reached, todo = set(), [START_RULE]
    while todo:
        name = todo.pop()
        if name in reached or name not in live:
            continue
        reached.add(name)
        for alt in live[name]:
            todo.extend(ref for ref in references(alt) if ref in live)
    return {name: alts for name, alts in live.items() if name in reached}


def render(rules: dict[str, list[str]], version: str) -> str:
    out = [
        "# grammars/python.grammar - the YM1 subset of CPython's PEG grammar.",
        "#",
        f"# Generated by tools/gen_grammar.py from CPython {version}'s",
        "# Grammar/python.gram (PSF License; vendor/cpython/PIN). Rules keep",
        "# CPython's names and alternatives, in CPython's order; actions, return",
        "# types, labels and the invalid_* error rules are dropped. lib/parse.ritz",
        "# follows this grammar until ritzgen's PEG mode generates the parser.",
        "# Do not edit by hand.",
        "",
    ]
    for name, alts in rules.items():
        out.append(f"{name}:")
        out.extend(f"    | {alt}" for alt in alts)
        out.append("")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail instead of writing drift")
    args = parser.parse_args()
    text = render(subset(read_rules(pinned_gram())), pin_field("version"))
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_text() != text:
            print(f"gen_grammar: {OUTPUT} is out of date; run tools/gen_grammar.py",
                  file=sys.stderr)
            return 1
        return 0
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(text)
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
