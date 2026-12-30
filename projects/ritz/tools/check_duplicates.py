#!/usr/bin/env python3
"""Duplicate checker: a top-level fn that is already in ritzlib, or in another project.

A project that writes its own `hex_digit`, `is_space` or `clamp` has not found
the ritzlib one, and every copy is one more place to fix a bug (Q6 of the
quality census). This tool finds four kinds of copy in tracked `.ritz` files and
pins each project's count per kind in `duplicate_pins.toml`. A pin is the exact
count: more is a new copy, and fewer means the pin falls with it.

    name-family   a top-level fn outside ritzlib that takes the name of a public
                  ritzlib fn, with the module prefix dropped (`ascii_is_digit`
                  and `is_digit`) and the same parameter types
    body-match    a fn whose normalised body equals a public ritzlib fn's
    cross-project a fn whose normalised body is in two or more projects
    raw-syscall   a `syscallN(` call or an `asm` block outside ritzlib, the
                  kernel, the compiler and the documented allowlist
                  (raw_allowlist.py, which H2's raw-syscall check reads too);
                  an allowlist entry with nothing raw left is reported stale

A body is normalised by dropping comments and blank lines, collapsing
whitespace and renaming the parameters to p0, p1, ...: two fns that differ in
their names, comments and layout hash alike. Bodies under MIN_BODY characters
(`return 0`) say nothing and are not compared, and neither is a file whose
header says it is generated: its generator is.

duplicate_exemptions.py lists the matches that are not copies to remove, each
with its reason; an entry that matches nothing any more is reported stale.

    check_duplicates.py --check          every pin is exact, no entry stale; exit 1 if not
    check_duplicates.py --report         per-project counts and pins
    check_duplicates.py FILE...          each finding in the files, as path:line: kind: text
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_no_s_strings import strip_string_content
from duplicate_exemptions import EXEMPT
from raw_allowlist import ASM_ALLOWED, allowed

REPO = Path(__file__).resolve().parents[3]
PINS = Path(__file__).with_name("duplicate_pins.toml")
KINDS = ("name-family", "body-match", "cross-project", "raw-syscall")

MIN_BODY = 20
# Paths that may hold raw syscalls and asm, and that are not compared: the
# library itself, the kernel, the compiler and frozen snapshots.
LIBRARY = "projects/ritz/ritzlib/"
RAW_OK = (LIBRARY, "projects/harland/kernel/", "projects/ritz/ritz0/", "projects/ritz/ritz1/")
SKIPPED = ("/archive/", "/build/")
# Names no one should be told to take from the library.
IGNORED_NAMES = {"main"}
# `ritz_platform_*` outside ritzlib are link-time overrides of ritzlib's hosted
# definitions (a kernel's page_map, random_key, fatal): not copies, so not name-family.
PLATFORM_HOOK = "ritz_platform_"

# The header line ritzgen writes, and how many lines down it may be.
GENERATED = "# This is auto-generated code. Do not edit."
GENERATED_WITHIN = 10

FN_RE = re.compile(r"^(pub[ \t]+)?fn[ \t]+([A-Za-z_]\w*)[ \t]*(?:<[^>]*>)?[ \t]*\(([^)]*)\)")
SYSCALL_RE = re.compile(r"(?<![\w.])syscall[0-6]\(")
ASM_RE = re.compile(r"^[ \t]*asm\b")
IDENT_RE = re.compile(r"[A-Za-z_]\w*")


class Fn:
    __slots__ = ("path", "line", "name", "public", "sig", "digest", "size")

    def __init__(self, path, line, name, public, sig, digest, size):
        self.path, self.line, self.name, self.public = path, line, name, public
        self.sig, self.digest, self.size = sig, digest, size


def project_of(path: str) -> str:
    parts = path.split("/")
    if parts[0] == "projects" and len(parts) > 2:
        return parts[1]
    return parts[0] if len(parts) > 1 else "."


def strip_code(line: str) -> str:
    """`line` without its `#` comment; a `#` inside a string or char stays."""
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ch == "#":
            return line[:i]
        if ch in "\"'":
            j = i + 1
            while j < n and line[j] != ch:
                j += 2 if line[j] == "\\" else 1
            i = j + 1
            continue
        i += 1
    return line


def params_of(text: str, types: bool = False) -> list:
    """The parameter names of a signature's parameter text (their types when `types`)."""
    names = []
    depth, cur = 0, ""
    for ch in text + ",":
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        if ch == "," and depth == 0:
            name = cur.split(":", 1)[1 if types else 0].strip() if ":" in cur else cur.strip()
            if name:
                names.append(name)
            cur = ""
        else:
            cur += ch
    return names


def normalise(body: list, params: list) -> str:
    rename = {p: f"p{i}" for i, p in enumerate(params)}
    out = []
    for line in body:
        code = strip_code(line).strip()
        if code:
            out.append(" ".join(IDENT_RE.sub(lambda m: rename.get(m.group(), m.group()), code).split()))
    return "\n".join(out)


# --check reads the tree's fns three times over (the findings, and the
# exemption-free findings stale_exemptions holds the exemptions to), so each
# file is parsed once.  No caller changes the list or its Fns.
@functools.cache
def top_level_fns(path: str, text: str) -> list:
    """Every top-level `fn` of `text`: its body runs to the next unindented line."""
    lines = text.splitlines()
    found = []
    i = 0
    while i < len(lines):
        m = FN_RE.match(lines[i])
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t"):
            j += 1
        body = normalise(lines[i + 1:j], params_of(m.group(3)))
        digest = hashlib.sha1(body.encode()).hexdigest()
        found.append(Fn(path, i + 1, m.group(2), bool(m.group(1)), "(" + ",".join(params_of(m.group(3), True)) + ")",
                        digest, len(body)))
        i = j
    return found


def families(lib_fns: list) -> dict:
    """{name: parameter-type signatures} for each public ritzlib fn, by its name and by its name
    without the `<module>_` prefix."""
    out: dict = {}
    for fn in lib_fns:
        if not fn.public:
            continue
        stem = Path(fn.path).stem
        for key in {fn.name, fn.name.removeprefix(stem + "_")}:
            out.setdefault(key, set()).add(fn.sig)
    return out


def raw_findings(path: str, text: str, documented: bool = True) -> list:
    """The raw syscalls and asm blocks in `text`; none where they are allowed, and
    none on the documented allowlist unless `documented` is False."""
    if path.startswith(RAW_OK) or (documented and allowed(path)):
        return []
    # strip_string_content only blanks characters in place (or drops a
    # comment), so either pattern matches the stripped line only where its
    # word is in the line already: a line with neither word needs no strip.
    return [(no, "raw-syscall", line.strip()) for no, line in enumerate(text.splitlines(), 1)
            if ("syscall" in line or "asm" in line)
            and (code := strip_string_content(line)) and (SYSCALL_RE.search(code) or ASM_RE.match(code))]


def generated(text: str) -> bool:
    return GENERATED in text.split("\n", GENERATED_WITHIN)[:GENERATED_WITHIN]


def covers(entry: str, path: str, name: str) -> bool:
    """True when the exemption `entry` (`path:fn`, or a directory) names this fn."""
    return path.startswith(entry) if entry.endswith("/") else entry == f"{path}:{name}"


def findings(files: dict, exempt: dict = EXEMPT) -> dict:
    """{path: [(line, kind, text)]} over {path: source text}, less the `exempt`
    entries ({kind: entries})."""
    def exempted(kind, fn):
        return any(covers(e, fn.path, fn.name) for e in exempt.get(kind, ()))

    fns = {p: [] if generated(t) and not p.startswith(LIBRARY) else top_level_fns(p, t)
           for p, t in files.items()}
    lib = [f for p, l in fns.items() if p.startswith(LIBRARY) for f in l]
    names = families(lib)
    lib_bodies = {f.digest for f in lib if f.public and f.size >= MIN_BODY}
    by_body: dict = {}
    for p, l in fns.items():
        if p.startswith(LIBRARY):
            continue
        for f in l:
            if (f.size >= MIN_BODY and f.name not in IGNORED_NAMES and not f.name.startswith("test_")
                    and not exempted("cross-project", f)):
                by_body.setdefault(f.digest, set()).add(project_of(p))
    out: dict = {}
    for p, l in fns.items():
        if p.startswith(LIBRARY) or any(s in "/" + p for s in SKIPPED):
            continue
        found = []
        for f in l:
            if f.name in IGNORED_NAMES or f.name.startswith("test_"):
                continue
            if f.sig in names.get(f.name, ()) and not f.name.startswith(PLATFORM_HOOK) \
                    and not exempted("name-family", f):
                found.append((f.line, "name-family", f.name))
            if f.size >= MIN_BODY and f.digest in lib_bodies and not exempted("body-match", f):
                found.append((f.line, "body-match", f.name))
            if f.size >= MIN_BODY and len(by_body.get(f.digest, ())) > 1 and not exempted("cross-project", f):
                found.append((f.line, "cross-project", f.name))
        found += raw_findings(p, files[p])
        if found:
            out[p] = sorted(found)
    return out


def stale_allowed(files: dict) -> list:
    """The ASM_ALLOWED entries under which no file of `files` holds anything raw."""
    live = {e for p, t in files.items() for e in ASM_ALLOWED
            if (p == e or (e.endswith("/") and p.startswith(e))) and raw_findings(p, t, documented=False)}
    return sorted(set(ASM_ALLOWED) - live)


def stale_exemptions(files: dict, exempt: dict = EXEMPT) -> list:
    """The (kind, entry) exemptions that no finding of `files` needs."""
    found = [(kind, p, name) for p, items in findings(files, {}).items() for _no, kind, name in items]
    return [(kind, e) for kind in KINDS for e in exempt.get(kind, ())
            if not any(k == kind and covers(e, p, name) for k, p, name in found)]


def library_sources(root: Path = REPO) -> dict:
    """{path: text} of the ritzlib sources: what a single file is compared with."""
    return {p: t for p, t in read_tree(root).items() if p.startswith(LIBRARY)}


def file_findings(path: str, text: str, library: dict) -> list:
    """The findings of one file against ritzlib alone, as (line, kind, text): the
    kinds a reviewer can act on without the whole tree (not `cross-project`)."""
    got = findings({**library, path: text}).get(path, [])
    return [f for f in got if f[1] != "cross-project"]


def counts(found: dict) -> dict:
    """{kind: {project: n}}"""
    out = {k: {} for k in KINDS}
    for path, items in found.items():
        for _no, kind, _text in items:
            proj = out[kind]
            proj[project_of(path)] = proj.get(project_of(path), 0) + 1
    return out


def tracked(root: Path) -> list:
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "*.ritz"], check=True,
                         capture_output=True).stdout.decode()
    return [p for p in out.split("\0") if p and not any(s in "/" + p for s in SKIPPED)]


def read_tree(root: Path) -> dict:
    files = {}
    for p in tracked(root):
        try:
            files[p] = (root / p).read_text(encoding="utf-8", errors="replace")
        except (FileNotFoundError, IsADirectoryError):
            pass
    return files


def load_pins(path: Path = PINS) -> dict:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return {k: dict(data.get(k, {})) for k in KINDS}


def breaches(have: dict, pins: dict) -> list:
    return [f"{p}: {n} {kind} finding(s), pinned at {pins.get(kind, {}).get(p, 0)}"
            for kind in KINDS for p, n in sorted(have.get(kind, {}).items())
            if n > pins.get(kind, {}).get(p, 0)]


def slack(have: dict, pins: dict) -> list:
    return [f"{kind} {p}: pin {pin} can fall to {have.get(kind, {}).get(p, 0)}"
            for kind in KINDS for p, pin in sorted(pins.get(kind, {}).items())
            if have.get(kind, {}).get(p, 0) < pin]


def check(have: dict, pins: dict) -> bool:
    bad = breaches(have, pins)
    for line in bad:
        print(f"check_duplicates: {line}", file=sys.stderr)
    if bad:
        print("check_duplicates: import the ritzlib fn (or the one other project's lib "
              "exports) instead of writing another; list them: "
              "projects/ritz/tools/check_duplicates.py <file>", file=sys.stderr)
    loose = slack(have, pins)
    for line in loose:
        print(f"check_duplicates: {line}: lower it in projects/ritz/tools/duplicate_pins.toml", file=sys.stderr)
    return not bad and not loose


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--report", action="store_true")
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)
    if args.check or args.report:
        tree = read_tree(REPO)
        have = counts(findings(tree))
        pins = load_pins()
        stale = stale_allowed(tree)
        for entry in stale:
            print(f"check_duplicates: {entry} holds no raw syscall or asm any more: "
                  "take it out of projects/ritz/tools/raw_allowlist.py", file=sys.stderr)
        unused = stale_exemptions(tree)
        for kind, entry in unused:
            print(f"check_duplicates: {entry} has no {kind} finding any more: "
                  "take it out of projects/ritz/tools/duplicate_exemptions.py", file=sys.stderr)
        if args.check:
            return 0 if check(have, pins) and not stale and not unused else 1
        for kind in KINDS:
            print(kind)
            for p in sorted(set(have[kind]) | set(pins[kind])):
                print(f"  {p:<24} {have[kind].get(p, 0):>6} {pins[kind].get(p, 0):>6}")
        return 0
    files = read_tree(REPO)
    for f in args.files:
        files[f] = Path(f).read_text(encoding="utf-8", errors="replace")
    shown = 0
    for f in args.files:
        for no, kind, text in findings(files).get(f, []):
            print(f"{f}:{no}: {kind}: {text}")
            shown += 1
    return 1 if shown else 0


if __name__ == "__main__":
    sys.exit(main())
