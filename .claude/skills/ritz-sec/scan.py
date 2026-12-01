#!/usr/bin/env python3
"""Step 0 of /ritz-sec: the scope gate, and what a script can say about a package.

    scan.py [-C REPO] TARGET [--json] [--class CLASS] [--all]

TARGET is a Ritz package of this workspace: a project name (`dns`), or a path
to a package or to a directory or file inside one (`projects/http/lib/h2`).

It does two things, in this order:

  * the scope gate. /ritz-sec reads and tests the Ritz code of this workspace
    and nothing else. A URL, a host, a path outside the workspace or a
    directory that is not inside a Ritz package is refused with exit 2, and
    the cycle stops there;
  * the scan. It prints where outside bytes enter the package (entries), the
    lines that match a primitive's signal (leads, by class), what is already
    pinned (fuzz targets, `test_sec_*` files) and the files to read first.

A lead is a place to look. It is not a primitive until the code has been read
and the input traced to it: a regex counts, it doesn't judge, and the
primitives that matter most (a length trusted two functions away, a check on
the wrong side of a conversion) are never in its list.

It changes nothing. Exit 0 when the target is in scope, 2 when it is not.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude/skills/ritz-review"))
from triage import _strip_comment, is_test_path, split_line  # noqa: E402

BOOK = ".claude/skills/ritz-sec/"
SHOWN_PER_FILE = 4
READ_FIRST = 12
SKIPPED_DIRS = {"build", "fuzz", "bench", "snapshots", "testdata", "archive", ".git"}


class OutOfScope(Exception):
    """The target is not Ritz code of this workspace."""


# --------------------------------------------------------------------------
# The scope gate
# --------------------------------------------------------------------------

@dataclass
class Target:
    package: Path           # the directory holding ritz.toml, relative to the workspace
    path: Path              # what to scan, relative to the workspace: the package or a part of it


def resolve_target(root: Path, name: str) -> Target:
    """The package `name` means, or OutOfScope with the reason."""
    root = root.resolve()
    if not name or name.startswith("-"):
        raise OutOfScope("no target given: name a Ritz package of this workspace")
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", name) or re.match(r"^[\w.-]+@[\w.-]+", name) \
            or re.match(r"^[\w.-]+:\d+$", name):
        raise OutOfScope(f"`{name}` is an address, not a package: /ritz-sec tests Ritz code in this workspace, never an endpoint")
    given = Path(name)
    if given.is_absolute():
        candidates = [given]
    elif len(given.parts) == 1 and given.name not in ("", ".", ".."):
        candidates = [root / "projects" / given, root / given]      # `rz` is the package, not the ./rz script
    else:
        candidates = [root / given, root / "projects" / given]
    found = next((c for c in candidates if c.exists()), None)
    if found is None:
        raise OutOfScope(f"`{name}` is not a package or a path of this workspace")
    real = found.resolve()
    if real != root and root not in real.parents:
        raise OutOfScope(f"`{name}` resolves outside the workspace ({real})")
    package = real if real.is_dir() else real.parent
    while package != root and not (package / "ritz.toml").is_file():
        package = package.parent
    if not (package / "ritz.toml").is_file():
        raise OutOfScope(f"`{name}` is not inside a Ritz package (no ritz.toml between it and the workspace root)")
    if real.is_file() and real.suffix != ".ritz":
        raise OutOfScope(f"`{name}` is not a Ritz source")
    target = Target(package.relative_to(root), real.relative_to(root))
    if not ritz_sources(root, target):
        raise OutOfScope(f"`{name}` holds no Ritz sources")
    return target


def ritz_sources(root: Path, target: Target) -> list:
    """Every non-test .ritz file under the target, workspace-relative, sorted."""
    base = root / target.path
    files = [base] if base.is_file() else sorted(base.rglob("*.ritz"))
    out = []
    for f in files:
        rel = f.relative_to(root)
        if SKIPPED_DIRS & set(rel.parts) or is_test_path(rel.as_posix()):
            continue
        out.append(rel)
    return out


# --------------------------------------------------------------------------
# Signals
# --------------------------------------------------------------------------

_SIZE = r"(?:len|length|size|count|cap|capacity|off|offset|pos|idx|index|num|depth|width|height|\bn\b)"
# Names that hold a secret. Bare `token`, `key` and `tag` are left out: a lexer
# has tokens, a map has keys and a variant has a tag, and none of them is one.
_SECRET = (r"(?:secret|passw|hmac|\bmac\b|_mac\b|auth_tag|digest|signature|\bsig\b|nonce|cookie|credential|"
           r"session_id|(?:private|secret|api|session|master|shared)_key|"
           r"(?:auth|access|api|csrf|bearer|refresh|session)_?token)")

# (class, REVIEW.md item, what to ask of the line, regex on the code with literals blanked)
CODE_SIGNALS = [
    ("IDX", "F1", "an index or a slice computed from a value: where is it compared with the length?",
     re.compile(r"\w\[[^\]\n]*(?:[+\-*]|\.\w|\()[^\]\n]*\]|\.(?:get|get_ptr|pop|set)\s*\(\s*(?!\d+\s*[,)])[^)]|\.pop\(\)")),
    ("IDX", "F1", "a view cut at a computed place: can the place be negative or past the end?",
     re.compile(r"\.(?:skip|take|slice|from|to|drop_front|advance)\s*\([^)]*[+\-*][^)]*\)")),
    ("IDX", "F1", "a count walks a fixed array: cap the count at the array length first",
     re.compile(r"while\s+\w+\s*<\s*\w+\.\w*count\b")),
    ("LEN", "F2", "a sum compared with a length: can the sum overflow? compare with what is left",
     re.compile(r"\w+\s*\+\s*[\w.()]+\s*(?:>=?|<=?)\s*[\w.]*" + _SIZE, re.I)),
    ("LEN", "F2", "a size narrowed with `as`: what does the sender's value become?",
     re.compile(r"(?i:" + _SIZE + r")[\w.()\[\] ]*\bas\s+(?:u8|u16|u32|i8|i16|i32)\b")),
    ("LEN", "F2", "a parsed value stored in a length: compare it with the bytes left before it is used",
     re.compile(r"(?i:" + _SIZE + r")\w*\s*=\s*[\w.]+\.value\b")),
    ("LEN", "F2", "wrapping arithmetic on a size: a wrapped size passes the next check",
     re.compile(r"(?i:" + _SIZE + r")[\w.()\[\] ]*[+\-*]%|[+\-*]%=?[\w.()\[\] ]*(?i:" + _SIZE + r")")),
    ("CAP", "F3", "memory sized by a value: which named MAX_* is checked first?",
     re.compile(r"\b(?:\w*with_cap\w*|vec_zeroed|vec_filled|\w*reserve\w*|heap_alloc|heap_realloc|arena_alloc|malloc|calloc|realloc)\s*(?:<[^>()]*>)?\(\s*(?![A-Z_][A-Z0-9_]*\s*[,)]|\d+\s*[,)])[^)]")),
    ("CAP", "F3", "an open loop: what ends it on input that never makes progress?",
     re.compile(r"^\s*(?:while\s+true|loop)\s*$")),
    ("STOP", "F2", "`.unwrap()`: can input make this None or Err? it ends the program",
     re.compile(r"\.unwrap\(\)")),
    ("STOP", "F2", "a divisor, a shift or a table key that is a value: zero, too wide or missing ends the program",
     re.compile(r"[\w)\]]\s*(?:/|%)\s*(?![\d(]|[A-Z_][A-Z0-9_]*\b)[a-z_]\w*|<<\s*(?![\d(]|[A-Z_][A-Z0-9_]*\b)[a-z_]\w*")),
    ("STOP", "F2", "a sum of two values: + ends the program when the sum does not fit",
     re.compile(r"(?i:(?:delta|ric)\w*\s*\+\s*[A-Za-z_*][\w.]*|[A-Za-z_*][\w.]*\s*\+\s*\w*(?:delta|ric)\w*)")),
    ("STOP", "F2", "a parsed version plus one: the add ends the program when the version does not fit",
     re.compile(r"\(\s*version\s*\+\s*1\s*\)\s*as\b")),
    ("SHAPE", "F7", "a base-128 shift of a value: do high bits fall off before the range check?",
     re.compile(r"<<\s*7\s*\)\s*\|")),
    ("STOP", "F2", "a library that ends the program: return the failure",
     re.compile(r"\b(?:sys_exit|exit|panic|abort)\s*\(")),
    ("SECRET", "F4", "a secret compared in time that depends on the data: `ct_eq`",
     re.compile(r"(?i:" + _SECRET + r")[^#\n]*(?:==|!=|\.eq\(|\.cmp\(|buf_eq\(|memcmp\()|(?:==|!=|\.eq\(|\.cmp\(|buf_eq\(|memcmp\()[^#\n]*(?i:" + _SECRET + r")")),
    ("SECRET", "F4", "a secret printed, logged or formatted into a message?",
     re.compile(r"\b(?:e?print(?:ln|s)?|log\w*|format_into)\s*\([^#\n]*(?i:" + _SECRET + r")")),
    ("RAW", "F5", "unsafe machinery: which length bounds this pointer, and who keeps the memory alive?",
     re.compile(r"\b(?:ptr_read|ptr_write|ptr_add|volatile_load|volatile_store|memcpy|memmove|memset)\s*[(<]|\*\(\s*[\w.]+\s*[+\-]|\bas\s+\*|^\s*asm\s+\w+|^\s*(?:pub\s+)?extern\s+(?:fn|var)\b|\[\[naked\]\]")),
    ("OPEN", "F6", "a failure or an unknown value that grants: refuse by default",
     re.compile(r"\bErr\(\w+\)\s*=>\s*(?:pass|true|Ok\b|Some\b|0\s*$|return\s+(?:true|0|Ok|Some)\b)|^\s*_\s*=>\s*(?:true|Ok\b|return\s+(?:true|Ok)\b)|\.unwrap_or\(\s*true\s*\)")),
    ("OPEN", "F6", "a check whose answer is not looked at?",
     re.compile(r"^\s*(?:\w+\.)*\w*(?:verify|validate|authenticate|authorize|check_\w+)\w*\([^#\n]*\)\s*$")),
    ("SHAPE", "F7", "a path from a value: resolved and confined (`ritzlib.confined`) before the file call?",
     re.compile(r"\b(?:read_file|write_file|file_open|open_read|open_write|fs_\w+|path_join|unlink|mkdir|rmdir|rename|chmod|sys_open\w*|sys_unlink\w*)\s*\(\s*(?!\")[^)]")),
    ("SHAPE", "F7", "a command line built from values: can a value add an argument or a command?",
     re.compile(r"\b(?:spawn\w*|exec\w*|command_new|run_command|system)\s*\(")),
    ("SHAPE", "F7", "a NUL-terminated string: who guarantees the terminator?",
     re.compile(r"\b(?:strlen|strcmp|strcpy|strcat|atoi)\s*\(|\b\w+_cstr\s*\(")),
    ("RACE", "F8", "a check of a path before a use of it: one operation must do both",
     re.compile(r"\b(?:exists|path_exists|file_exists|is_file|is_dir|access|stat)\s*\(")),
    ("RACE", "F8", "shared state: read and written atomically or under a lock?",
     re.compile(r"\b(?:atomic_\w+|volatile_\w+)\s*[(<]")),
]

# Text that goes out with a value inside it: the literal is what matters, so
# these run on the line with its literals kept.
RAW_SIGNALS = [
    ("SECRET", "F4", "a secret printed, logged or formatted into a message?",
     re.compile(r"\b(?:e?print(?:ln|s)?|log\w*|format_into)\s*\([^#\n]*\{[^}\n]*(?i:" + _SECRET + r")[^}\n]*\}")),
    ("SHAPE", "F7", "a value put into markup, a header or a query: escaped for that context?",
     re.compile(r"\"[^\"\n]*(?:<\w+[^\"\n]*\{[a-z_][^}\n]*\}|\{[a-z_][^}\n]*\}[^\"\n]*(?:\\r\\n|</\w+>)|(?:href|src|action|Location|Set-Cookie)[=:][^\"\n]*\{[a-z_][^}\n]*\})[^\"\n]*\"")),
]

_MODULE_VAR = re.compile(r"^var\s+\w+")
_FN = re.compile(r"^(\s*)(?:pub\s+)?(?:async\s+)?fn\s+(\w+)\s*(?:<[^>]*>)?\s*\((.*)$")
_ENTRY_NAME = re.compile(r"(?:^|_)(?:parse|decode|read|unpack|inflate|decompress|deserialize|deserialise|from_bytes|"
                         r"from_wire|handle|accept|recv|receive|request|load|verify|scan|lex|tokenize|feed|open|"
                         r"unmarshal|import|ingest|dispatch|route|serve|process)(?:_|$)")
_ENTRY_PARAM = re.compile(r":\s*(?:\[u8\]|Span<u8>|StrView|@?String|@?Vec<u8>|Span<StrView>)")
_SOURCE = re.compile(r"\b(?:endian_read_\w+|read_u(?:8|16|24|32|64)\w*|parse_(?:i|u)(?:8|16|32|64)\w*|parse_int\w*|"
                     r"parse_hex\w*|sys_read|sys_recv\w*|recv\w*|accept\w*|read_file|read_line|read_all|env_get|"
                     r"getenv|args)\s*\(")
_FUZZ = re.compile(r"^\s*\[\[fuzz\]\]\s*$")

CLASSES = ["IDX", "LEN", "CAP", "STOP", "SECRET", "RAW", "OPEN", "SHAPE", "RACE"]
WEIGHT = {"IDX": 3, "LEN": 4, "CAP": 3, "STOP": 2, "SECRET": 4, "RAW": 2, "OPEN": 5, "SHAPE": 3, "RACE": 2}


@dataclass
class Lead:
    cls: str
    item: str
    ask: str
    file: str
    line: int
    text: str

    def as_dict(self) -> dict:
        return {"class": self.cls, "item": self.item, "file": self.file, "line": self.line,
                "ask": self.ask, "text": self.text}


def scan_source(path: str, text: str) -> tuple:
    """(leads, entries, sources) for one Ritz source. An entry is (line, signature)."""
    leads, entries = [], []
    sources = 0
    current, current_indent = "", 0
    for no, raw in enumerate(text.splitlines(), 1):
        code, _comment = split_line(raw)
        if not code.strip():
            continue
        fn = _FN.match(code)
        if fn:
            current_indent, current = len(fn.group(1)), fn.group(2)
            if code.lstrip().startswith("pub") and _ENTRY_PARAM.search(fn.group(3)) and _ENTRY_NAME.search(current):
                entries.append((no, raw.strip()))
            if current == "main":
                entries.append((no, raw.strip()))
        elif current and re.search(rf"(?<![\w.]){re.escape(current)}\s*\(", code) \
                and len(code) - len(code.lstrip()) > current_indent:
            leads.append(Lead("CAP", "F3", f"`{current}` calls itself: what bounds the depth on nested input?",
                              path, no, raw.strip()))
        if _MODULE_VAR.match(code):
            leads.append(Lead("RACE", "F8", "a module-level `var`: who else reads and writes it?", path, no, raw.strip()))
        if _SOURCE.search(code):
            sources += 1
        for cls, item, ask, rx in CODE_SIGNALS:
            if rx.search(code):
                leads.append(Lead(cls, item, ask, path, no, raw.strip()))
        kept = _strip_comment(raw)
        for cls, item, ask, rx in RAW_SIGNALS:
            if rx.search(kept):
                leads.append(Lead(cls, item, ask, path, no, raw.strip()))
    return leads, entries, sources


def pinned(root: Path, package: Path) -> dict:
    """What the package already holds a line on: fuzz targets and test_sec_* files.

    A nested package's fuzz targets may live in the package around it
    (ritzlib's are in projects/ritz/fuzz), so each enclosing package is read too."""
    fuzz = []
    homes = [package] + [a for a in package.parents if a != Path(".") and (root / a / "ritz.toml").is_file()]
    for f in sorted(f for home in homes for f in (root / home / "fuzz").glob("*.ritz")):
        lines = f.read_text(errors="replace").splitlines()
        for i, line in enumerate(lines[:-1]):
            if _FUZZ.match(line):
                m = _FN.match(lines[i + 1])
                if m:
                    fuzz.append(f"{f.relative_to(root).as_posix()}::{m.group(2)}")
    suite = [f.relative_to(root).as_posix() for d in ("test", "tests")
             for f in sorted((root / package / d).glob("test_sec_*.ritz"))]
    return {"fuzz": fuzz, "suite": suite}


def scan(root: Path, target: Target) -> dict:
    root = root.resolve()
    leads, entries, per_file = [], [], {}
    total_lines = 0
    files = ritz_sources(root, target)
    for rel in files:
        path = rel.as_posix()
        text = (root / rel).read_text(errors="replace")
        total_lines += text.count("\n")
        file_leads, file_entries, sources = scan_source(path, text)
        leads += file_leads
        entries += [{"file": path, "line": no, "text": sig} for no, sig in file_entries]
        score = 6 * len(file_entries) + 2 * sources + sum(WEIGHT[lead.cls] for lead in file_leads)
        per_file[path] = {"entries": len(file_entries), "sources": sources, "leads": len(file_leads), "score": score}
    ranked = sorted(per_file, key=lambda p: (-per_file[p]["score"], p))
    return {
        "package": target.package.as_posix(),
        "path": target.path.as_posix(),
        "files": len(files),
        "lines": total_lines,
        "entries": entries,
        "leads": [lead.as_dict() for lead in leads],
        "pinned": pinned(root, target.package),
        "read_first": [{"file": p, **per_file[p]} for p in ranked[:READ_FIRST] if per_file[p]["score"] > 0],
        "load": [BOOK + "primitives.md", BOOK + "chains.md", BOOK + "proofs.md", ".claude/skills/ritz/safety.md"],
    }


def render(result: dict, only: str = "", everything: bool = False) -> str:
    out = [f"ritz-sec scan: {result['path']} (package {result['package']}): "
           f"{result['files']} files, {result['lines']} lines of Ritz", ""]
    out.append(f"Entries: where outside bytes come in ({len(result['entries'])})")
    out += [f"  {e['file']}:{e['line']}: {e['text']}" for e in result["entries"]] or ["  none found by name: read the package's `pub` surface"]
    out.append("")
    out.append("Leads: places to look, not primitives")
    for cls in CLASSES:
        if only and cls != only:
            continue
        of_class = [lead for lead in result["leads"] if lead["class"] == cls]
        if not of_class:
            continue
        out.append(f"  {cls} ({len(of_class)})")
        by_ask: dict = {}
        for lead in of_class:
            by_ask.setdefault((lead["item"], lead["ask"]), []).append(lead)
        for (item, ask), group in by_ask.items():
            out.append(f"    {item} {ask} ({len(group)})")
            seen: dict = {}
            for lead in group:
                seen[lead["file"]] = seen.get(lead["file"], 0) + 1
                if everything or seen[lead["file"]] <= SHOWN_PER_FILE:
                    out.append(f"      {lead['file']}:{lead['line']}: {lead['text'][:110]}")
            hidden = sum(max(0, n - SHOWN_PER_FILE) for n in seen.values())
            if hidden and not everything:
                out.append(f"      ... and {hidden} more in the same files (--all, or --class {cls})")
    out.append("")
    out.append("Pinned already")
    out += [f"  fuzz: {t}" for t in result["pinned"]["fuzz"]] or ["  no fuzz target"]
    out += [f"  suite: {t}" for t in result["pinned"]["suite"]] or ["  no test_sec_* file"]
    out.append("")
    out.append("Read first")
    out += [f"  {r['file']}: {r['entries']} entries, {r['sources']} input reads, {r['leads']} leads"
            for r in result["read_first"]] or ["  nothing stands out: read the entries"]
    out.append("")
    out.append("Load")
    out += [f"  {page}" for page in result["load"]]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("target")
    ap.add_argument("-C", dest="repo", type=Path, default=ROOT)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--class", dest="only", default="", choices=["", *CLASSES])
    ap.add_argument("--all", action="store_true", help="every lead, not the first few per file")
    args = ap.parse_args(argv)
    try:
        target = resolve_target(args.repo, args.target)
    except OutOfScope as e:
        print(f"ritz-sec: out of scope: {e}", file=sys.stderr)
        return 2
    result = scan(args.repo, target)
    print(json.dumps(result, indent=2) if args.json else render(result, args.only, args.all), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
