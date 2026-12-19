#!/usr/bin/env python3
"""Tier 0 of /ritz-review: what a script can say about a diff.

    triage.py [-C REPO] [RANGE] [--json]

RANGE is a git range (`a..b`) or one commit (reviewed as `c^..c`). With no
range: the working tree and index against HEAD, untracked files included; on
a clean tree, `HEAD^..HEAD`.

It reads the diff and prints, for the reviewer that follows:

  * the changed files, by kind;
  * leads: added lines that match a REVIEW.md signal, each with its item.
    A lead is a place to look, never a finding: a regex counts, it doesn't
    judge;
  * the new sites `tools/standard_report.py` counts in the changed files,
    head against base (the STANDARD.md "Report:" rules);
  * functions and files past the LARB review thresholds that the diff
    touches (`projects/larb/tools/ritz-metrics/ritz_metrics.py`);
  * what the diff does to pins, exemptions and known failures;
  * the `c"` literals added and removed;
  * the rule-book pages the review should load, and no others.

It changes nothing and always exits 0 when it could read the diff (2 when it
could not). The same module gives the review bot its diff parser.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STANDARD_REPORT = ROOT / "projects/ritz/tools/standard_report.py"
# The ticket-reference census `./rz test` pins.
_spec = importlib.util.spec_from_file_location("ticket_refs", ROOT / "projects/ritz/tools/ticket_refs.py")
ticket_refs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ticket_refs)
_dup_spec = importlib.util.spec_from_file_location("check_duplicates", ROOT / "projects/ritz/tools/check_duplicates.py")
check_duplicates = importlib.util.module_from_spec(_dup_spec)
_dup_spec.loader.exec_module(check_duplicates)
RITZ_METRICS = ROOT / "projects/larb/tools/ritz-metrics/ritz_metrics.py"

BOOK = ".claude/skills/ritz/"
PAGES = {
    "syntax": BOOK + "syntax.md",
    "text": BOOK + "text.md",
    "errors": BOOK + "errors.md",
    "ownership": BOOK + "ownership.md",
    "types": BOOK + "types.md",
    "numbers": BOOK + "numbers.md",
    "design": BOOK + "design.md",
    "performance": BOOK + "performance.md",
    "safety": BOOK + "safety.md",
    "async": BOOK + "async.md",
    "tests": ".claude/rules/ritz-tests.md",
    "ritzlib": ".claude/rules/ritzlib.md",
    "kernel": ".claude/rules/ritz-freestanding.md",
}

# LARB review v4 (projects/larb/review/INSTRUCTIONS_v4.md) and S-ORG-3.
FN_SLOC, FN_COMPLEXITY, FN_DEPTH = 150, 30, 6
FILE_SPLIT, FILE_MAJOR = 500, 1500
LINE_MAX = 100
MAX_LEADS_PER_ITEM = 8

# standard_report.py key -> (REVIEW.md item, rule-book page)
REPORT_ITEMS = {
    "bool-return": ("A7", "errors"),
    "sentinel-return": ("A5", "errors"),
    "status-return": ("A5", "errors"),
    "out-param": ("A6", "errors"),
    "null-return": ("A8", "errors"),
    "raw-ptr-param": ("A4", "ownership"),
    "ptr-len-param": ("A4", "text"),
    "ptr-return": ("A4", "ownership"),
    "raw-alloc": ("A9", "ownership"),
    "free-fn-method": ("D6", "types"),
    "raw-receiver": ("D6", "ownership"),
    "lib-exit": ("D4", "errors"),
    "exempt-malformed": ("B2", "design"),
}


# --------------------------------------------------------------------------
# The diff
# --------------------------------------------------------------------------

@dataclass
class FileDiff:
    path: str                       # the new path ("" for a deleted file)
    old_path: str = ""
    status: str = "M"               # A, M, D or R
    added: list = field(default_factory=list)      # (new line number, text)
    removed: list = field(default_factory=list)    # (old line number, text)
    new_lines: set = field(default_factory=set)    # every new-side line the diff shows

    @property
    def is_ritz(self) -> bool:
        return self.path.endswith(".ritz")


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> list:
    """The files of a unified diff (`git diff`, or a forge's `.diff`)."""
    files: list = []
    cur = None
    old_no = new_no = 0
    in_hunk = False
    for line in text.splitlines():
        if line.startswith("diff --git "):
            cur = FileDiff(path="")
            files.append(cur)
            in_hunk = False
            m = re.match(r"diff --git a/(.*) b/(.*)$", line)
            if m:
                cur.old_path, cur.path = m.group(1), m.group(2)
            continue
        if cur is None:
            continue
        if not in_hunk:
            if line.startswith("new file mode"):
                cur.status = "A"
            elif line.startswith("deleted file mode"):
                cur.status = "D"
            elif line.startswith("rename from "):
                cur.status, cur.old_path = "R", line[len("rename from "):]
            elif line.startswith("rename to "):
                cur.path = line[len("rename to "):]
            elif line.startswith("--- "):
                if line[4:] != "/dev/null":
                    cur.old_path = line[4:].removeprefix("a/")
            elif line.startswith("+++ "):
                cur.path = "" if line[4:] == "/dev/null" else line[4:].removeprefix("b/")
        m = _HUNK.match(line)
        if m:
            old_no, new_no, in_hunk = int(m.group(1)), int(m.group(3)), True
            continue
        if not in_hunk:
            continue
        if line.startswith("+"):
            cur.added.append((new_no, line[1:]))
            cur.new_lines.add(new_no)
            new_no += 1
        elif line.startswith("-"):
            cur.removed.append((old_no, line[1:]))
            old_no += 1
        elif line.startswith(" ") or line == "":
            cur.new_lines.add(new_no)
            old_no += 1
            new_no += 1
        # "\ No newline at end of file" moves neither side
    for f in files:
        if f.status == "D":
            f.path = ""
    return files


# --------------------------------------------------------------------------
# Lines
# --------------------------------------------------------------------------

_STR = re.compile(r'(?:c?"(?:[^"\\]|\\.)*")|(?:\'(?:[^\'\\]|\\.)*\')')


def split_line(line: str) -> tuple:
    """(code with literals blanked, comment text or "")."""
    blanked = _STR.sub('""', line)
    at = blanked.find("#")
    if at < 0:
        return blanked, ""
    return blanked[:at], blanked[at + 1:].strip()


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return "test" in parts or "tests" in parts or parts[-1].startswith("test_")


def is_ritzlib(path: str) -> bool:
    return path.startswith("projects/ritz/ritzlib/")


def is_kernel(path: str) -> bool:
    return path.startswith(("projects/harland/", "projects/indium/"))


# (item, page, what to tell the reviewer, regex on the blanked code, where it applies)
def _everywhere(path): return True
def _not_tests(path): return not is_test_path(path)
def _app_code(path): return not is_ritzlib(path)


CODE_SIGNALS = [
    ("A2", "text", "a `*_cstr` helper: use the StrView form",
     re.compile(r"\b\w+_cstr\s*\("), _everywhere),
    ("A3", "text", "a C string or memory routine: use StrView/Span/Vec methods",
     re.compile(r"\b(strlen|strcmp|strncmp|strcpy|strcat|memcmp|memcpy|memset|atoi)\s*\("), _app_code),
    ("A4", "ownership", "a raw pointer parameter: StrView, [T], @T or @&T",
     re.compile(r"\bfn\b[^#]*\(.*:\s*\*+(?:mut\s+)?\w"), _everywhere),
    ("A5", "errors", "a negative integer returned as a status: Result<T, E>",
     re.compile(r"\breturn\s+-\s*(?:\d|[A-Z_]{2,})|=>\s*-\d"), _not_tests),
    ("A7", "errors", "a predicate returning an integer: bool",
     re.compile(r"\bfn\s+(?:is|has|can|should)_\w+\s*\(.*\)\s*->\s*[iu](?:8|16|32|64)\b"), _everywhere),
    ("A8", "errors", "`null` for absence: Option<T>",
     re.compile(r"\breturn\s+null\b|[!=]=\s*null\b"), _app_code),
    ("A9", "ownership", "raw allocation: an owning type (String, Vec, Box, Arena) or Drop",
     re.compile(r"\b(malloc|calloc|realloc|free|heap_alloc|heap_free|heap_realloc|sys_mmap|sys_munmap)\s*\("), _app_code),
    ("A10", "errors", "a raw syscall in app code: the ritzlib wrapper",
     re.compile(r"\bsys_[a-z0-9_]+\s*\("), _app_code),
    ("A12", "syntax", "a span built by hand over an array: an array literal, `[]T` or `[T]` (S-PTR-8)",
     re.compile(r"\bspan_from_ptr\s*(?:<[^>()]*>)?\s*\(\s*@&?\s*\w+\s*\[\s*0\s*\]"), _everywhere),
    ("C1", "syntax", "`&&` / `||` / `!`: and / or / not",
     re.compile(r"&&|\|\||(?<![=!<>])!(?=[\w(])"), _everywhere),
    ("C2", "numbers", "a bool compared with true/false: use the bool",
     re.compile(r"[!=]=\s*(?:true|false)\b|\bthen\s+true\s+else\s+false\b"), _everywhere),
    ("C4", "numbers", "an index `while`: `for i in 0..n` or `for x in xs`?",
     re.compile(r"^\s*while\s+\w+\s*<\s*[\w.()]+\s*$"), _everywhere),
    ("C5", "errors", "an arm that only re-raises: `?`",
     re.compile(r"\bErr\((\w+)\)\s*=>\s*(?:return\s+)?Err\(\1\)\s*$"), _everywhere),
    ("C6", "errors", "is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?",
     re.compile(r"\.is_(?:some|none|ok|err)\(\)"), _not_tests),
    ("C7", "errors", "`.unwrap()` outside a test ends the program with no message",
     re.compile(r"\.unwrap\(\)"), _not_tests),
    ("C8", "ownership", "`(*p).f`, `x:= T` or `*(s.ptr + i)`: p.f, x: T, s.get(i)",
     re.compile(r"\(\*\w+\)\.|\w\s*:=\s*[A-Z@*\[]|\*\(\s*\w+\.ptr\s*\+"), _everywhere),
    ("C12", "text", "`find*(..) < 0` is never true: it returns the length when absent",
     re.compile(r"\.r?find(?:_byte)?\([^)]*\)\s*(?:<\s*0|==\s*-1|>=\s*0)"), _everywhere),
    ("F2", "safety", "wrapping arithmetic: is wrapping the meaning (a hash), or a dodged check?",
     re.compile(r"[+\-*]%"), _not_tests),
    ("F5", "safety", "unsafe machinery: is it behind a safe signature, with its reason?",
     re.compile(r"\b(ptr_read|volatile_load|volatile_store|atomic_\w+|fence)\s*[(<]|^\s*asm\s+\w+|^\s*(?:pub\s+)?extern\s+(?:fn|var)\b|\[\[naked\]\]"),
     _app_code),
    ("P1", "performance", "an allocation or copy: is it per item, or only to pass a value along?",
     re.compile(r"\b(string_from|string_from_strview)\s*\(|\.clone\(\)|\.slice\("), _not_tests),
    ("async", "async", "", re.compile(r"\basync\s+fn\b|\bawait\b"), _everywhere),
]

_C_LITERAL = re.compile(r'(?<![A-Za-z0-9_])c"')
# `_ => "add"` or `_ => 7`: a catch-all that gives a real output. `_ => ""`,
# `false`, `None` and `pass` mean "none of these" and are fine (S-MATCH-3).
_CATCH_ALL_OUTPUT = re.compile(r'^\s*_\s*=>\s*(?:c?"[^"]|-?\d)')
# A field, a variant or a constant: a few words beside one are welcome.
_DECLARATION = re.compile(
    r"^\s*(?:pub\s+)?(?:const\s+)?[A-Za-z_]\w*(?:\([^()]*\))?(?:\s*:\s*[^=]+?)?(?:\s*=\s*[-\w.\"\[\], ]+)?\s*$")
_TODO = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
_TICKET = re.compile(r"\bAGAST\b|(?<![\w&])#\d{3,6}\b|\bticket\b|\bLARB R\d+", re.I)
_DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b")
_HISTORY = re.compile(
    r"\b(previously|formerly|used to|no longer|until (?:now|recently|#)|"
    r"(?:was|were|got|been) (?:changed|renamed|moved|removed|replaced|added|fixed)|"
    r"now (?:returns|takes|uses|calls|lives|is)|we now|as of|fix(?:ed|es)? (?:for|in)|"
    r"regress(?:ed|ion)|workaround|before this|after this change|originally|legacy)\b", re.I)
# Commented-out code: a declaration, or a short line that is a call or an
# assignment. Prose that starts with "if", "for" or "return" is not code.
_DEAD_CODE = re.compile(
    r"^(?:let|var)\s+\w+\s*[:=]|^(?:pub\s+)?fn\s+\w+\s*[(<]|^import\s+[\w.]+\s*(?:\{.*)?$|"
    r"^\w[\w.]*\([^)]*\)\s*$|^\w[\w.\[\]]*\s*[+\-*/]?=(?!=)\s*\S")


def looks_like_dead_code(comment: str) -> bool:
    return len(comment.split()) <= 6 and bool(_DEAD_CODE.match(comment))


def scan_ritz(f: FileDiff) -> tuple:
    """(leads, comment stats) for one .ritz file's added lines."""
    leads = []
    code_lines = comment_lines = trailing = on_statements = 0
    run = longest = 0
    tickets = history = dead = 0
    for no, raw in f.added:
        code, comment = split_line(raw)
        has_code = bool(code.strip())
        if has_code:
            code_lines += 1
        if comment:
            if has_code:
                trailing += 1
                if not _DECLARATION.match(code):
                    on_statements += 1
                run = 0
            else:
                comment_lines += 1
                run += 1
                longest = max(longest, run)
            reasons = []
            if ticket_refs.cites_ticket("# " + comment) or (
                    _TICKET.search(comment) and not ticket_refs.OPEN_MARKER.match("# " + comment)) or _DATE.search(comment):
                tickets += 1
                reasons.append("a ticket or a date")
            if _HISTORY.search(comment):
                history += 1
                reasons.append("the change's story")
            if not has_code and looks_like_dead_code(comment) and "standard-exempt" not in comment:
                dead += 1
                reasons.append("commented-out code?")
            if reasons and "standard-exempt" not in comment:
                leads.append(("B5", f.path, no, "comment carries " + ", ".join(reasons) + ": the commit message has it", raw.strip()))
            if _TODO.search(comment):
                leads.append(("E9", f.path, no, "a TODO left in: fix it now or track it in AGAST", raw.strip()))
        elif not raw.strip():
            pass                        # a blank line does not end a comment block
        else:
            run = 0
        if _C_LITERAL.search(_strip_comment(raw)):
            leads.append(("A1", f.path, no, 'a `c"` literal: which callee needs the NUL?', raw.strip()))
        if _CATCH_ALL_OUTPUT.match(_strip_comment(raw)) and not is_test_path(f.path):
            leads.append(("A11", f.path, no, "a catch-all arm that gives a real output: list the variants", raw.strip()))
        if has_code:
            for item, _page, note, rx, applies in CODE_SIGNALS:
                if not applies(f.path):
                    continue
                if rx.search(code):
                    leads.append((item, f.path, no, note, raw.strip()))
        if len(raw) > LINE_MAX:
            leads.append(("C13", f.path, no, f"a line of {len(raw)} characters (S-FMT-3: 100)", raw.strip()[:60] + "..."))
        if raw.startswith("\t") or re.match(r"^ *\t", raw):
            leads.append(("C13", f.path, no, "a tab in the indentation (S-FMT-1)", ""))
    stats = {
        "code": code_lines, "comment": comment_lines, "trailing": trailing, "on_statements": on_statements,
        "longest_block": longest, "tickets": tickets, "history": history, "dead": dead,
    }
    return leads, stats


def _strip_comment(raw: str) -> str:
    """`raw` up to its `#` comment, string literals kept (a `#` inside one is not a comment)."""
    out, i, n = [], 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch == "#":
            break
        if ch in "\"'":
            j = i + 1
            while j < n and raw[j] != ch:
                j += 2 if raw[j] == "\\" else 1
            out.append(raw[i:j + 1])
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def comment_verdict(path: str, stats: dict, new_file: bool) -> str:
    """One line when a file's added comments look like more than the code needs, else ""."""
    notes = []
    wordy = stats["comment"] + stats["on_statements"]
    if stats["code"] >= 10 and wordy > stats["code"] * 0.6:
        notes.append("more comment than the code can need")
    if stats["on_statements"] >= 5:
        notes.append(f"a trailing remark on {stats['on_statements']} statements")
    block_limit = 40 if new_file else 12      # a new module's header may be long
    if stats["longest_block"] > block_limit:
        notes.append(f"a comment block of {stats['longest_block']} lines")
    if stats["tickets"] >= 3:
        notes.append(f"{stats['tickets']} comments citing a ticket or a date")
    if stats["history"] >= 2:
        notes.append(f"{stats['history']} comments telling the change's story")
    if not notes:
        return ""
    return (f"{path}: {stats['comment']} comment lines and {stats['trailing']} trailing remarks for "
            f"{stats['code']} lines of code: " + "; ".join(notes))


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------

def git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


@dataclass
class Change:
    label: str
    base: str                       # a rev
    head: str                       # a rev, or "" for the working tree
    diff: str


def resolve(repo: Path, rng: str) -> Change:
    flags = ["--no-color", "--no-ext-diff", "-M", "-U3"]
    if rng:
        base, head = rng.split("..", 1) if ".." in rng else (rng + "^", rng)
        head = head or "HEAD"
        return Change(f"{base}..{head}", base, head, git(repo, "diff", *flags, f"{base}..{head}"))
    diff = git(repo, "diff", *flags, "HEAD")
    for path in git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        r = subprocess.run(["git", "-C", str(repo), "diff", *flags, "--no-index", "--", "/dev/null", path],
                           capture_output=True, text=True)
        diff += r.stdout
    if diff.strip():
        return Change("the working tree against HEAD", "HEAD", "", diff)
    return Change("HEAD^..HEAD", "HEAD^", "HEAD", git(repo, "diff", *flags, "HEAD^..HEAD"))


def content(repo: Path, rev: str, path: str):
    """The file at `rev` ("" is the working tree), or None when it isn't there."""
    if not rev:
        p = repo / path
        try:
            return p.read_text(errors="replace") if p.is_file() else None
        except OSError:
            return None
    r = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"], capture_output=True)
    return r.stdout.decode(errors="replace") if r.returncode == 0 else None


# --------------------------------------------------------------------------
# The tools that count: standard_report.py and ritz_metrics.py
# --------------------------------------------------------------------------

def _materialise(repo: Path, change: Change, files: list, where: Path) -> None:
    for side, rev in (("base", change.base), ("head", change.head)):
        for f in files:
            path = f.path if side == "head" else (f.old_path or f.path)
            if not path or (side == "base" and f.status == "A") or (side == "head" and f.status == "D"):
                continue
            text = content(repo, rev, path)
            if text is None:
                continue
            out = where / side / (f.path or path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text)


def _report_sites(tree: Path, key: str) -> set:
    if not tree.is_dir():
        return set()
    r = subprocess.run([sys.executable, str(STANDARD_REPORT), "--list", key, str(tree)],
                       capture_output=True, text=True)
    sites = set()
    for line in r.stdout.splitlines():
        m = re.match(r"(.+?):(\d+): (.*)$", line)
        if m:
            rel = str(Path(m.group(1)).resolve().relative_to(tree.resolve()))
            sites.add((rel, int(m.group(2)), m.group(3)))
    return sites


def report_delta(tmp: Path) -> list:
    """New standard_report sites in head: (key, path, line, detail)."""
    if not STANDARD_REPORT.is_file():
        return []
    new = []
    for key in REPORT_ITEMS:
        base = {(p, d.split(":")[0]) for p, _l, d in _report_sites(tmp / "base", key)}
        for path, line, detail in sorted(_report_sites(tmp / "head", key)):
            if (path, detail.split(":")[0]) not in base:
                new.append((key, path, line, detail))
    return new


def metrics(tmp: Path, files: list) -> list:
    """(item, path, line, note) for touched functions and grown files past the thresholds."""
    head = tmp / "head"
    if not RITZ_METRICS.is_file() or not head.is_dir():
        return []
    out_json = tmp / "metrics.json"
    r = subprocess.run([sys.executable, str(RITZ_METRICS), str(head), "--json", str(out_json), "--top", "1"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not out_json.is_file():
        return []
    data = json.loads(out_json.read_text())
    touched = {f.path: {no for no, _ in f.added} for f in files if f.path}
    grew = {f.path: len(f.added) - len(f.removed) for f in files if f.path}
    found = []
    for fn in data.get("functions", []):
        rel = str(Path(fn["file"]).resolve().relative_to(head.resolve()))
        lines = range(fn["line"], fn["line"] + fn.get("length", 0) + 1)
        if not any(no in lines for no in touched.get(rel, ())):
            continue
        over = []
        if fn.get("sloc", 0) > FN_SLOC:
            over.append(f"{fn['sloc']} lines")
        if fn.get("complexity", 0) > FN_COMPLEXITY:
            over.append(f"complexity {fn['complexity']}")
        if fn.get("max_depth", 0) >= FN_DEPTH:
            over.append(f"nesting {fn['max_depth']} deep")
        if over:
            found.append(("D5", rel, fn["line"], f"`{fn['name']}`: {', '.join(over)}: name the split"))
    for fl in data.get("files", []):
        rel = str(Path(fl["file"]).resolve().relative_to(head.resolve()))
        sloc = fl.get("sloc", 0)
        if is_test_path(rel) or grew.get(rel, 0) <= 0:
            continue
        if sloc > FILE_MAJOR:
            found.append(("E8", rel, 0, f"{sloc} lines and growing: a finding by default past {FILE_MAJOR}"))
        elif sloc > FILE_SPLIT:
            found.append(("E8", rel, 0, f"{sloc} lines and growing: split before {FILE_SPLIT} when the parts can be named (S-ORG-3)"))
    return found


# --------------------------------------------------------------------------
# The change as a whole
# --------------------------------------------------------------------------

_PUB_FN = re.compile(r"^\s*pub\s+(?:async\s+)?fn\s+([A-Za-z_]\w*)")
_INT = re.compile(r"\d+")


def untested_pub_fns(repo: Path, change: Change, files: list) -> list:
    """B1 leads: a new `pub fn` whose name no test file mentions."""
    leads = []
    names = []
    for f in files:
        if not f.is_ritz or is_test_path(f.path):
            continue
        for no, raw in f.added:
            m = _PUB_FN.match(raw)
            if m and m.group(1) != "main":
                names.append((f.path, no, m.group(1)))
    for path, no, name in names[:40]:
        args = ["grep", "-l", "-w", "-e", name]
        args += ["--untracked"] if not change.head else [change.head]
        args += ["--", "*/test/*", "*/tests/*", "*test_*.ritz"]
        if not git(repo, *args, check=False).strip():
            leads.append(("B1", path, no, f"`pub fn {name}`: no test file names it", ""))
    return leads


def duplicate_leads(repo: Path, change: Change, files: list) -> list:
    """E4 leads: a fn of the diff that ritzlib already has, or a raw syscall or asm
    block outside the places that may hold one. Only the lines the diff shows."""
    leads, library = [], None
    for f in files:
        if not f.is_ritz or is_test_path(f.path) or is_ritzlib(f.path):
            continue
        text = content(repo, change.head, f.path)
        if text is None:
            continue
        library = library or check_duplicates.library_sources(repo)
        shown = {no for no, _t in f.added}
        for no, kind, what in check_duplicates.file_findings(f.path, text, library):
            if no in shown:
                leads.append(("E4", f.path, no, f"{kind}: `{what}` is already in ritzlib or must go through it", ""))
    return leads


def process_checks(files: list) -> list:
    """B2/B3 leads from exemptions, known failures and pins."""
    out = []
    for f in files:
        path = f.path or f.old_path
        if path.startswith("known-failures/") and f.added:
            out.append(("B2", path, f.added[0][0], "a known-failures entry: does it cite its ticket, and is the reason true?", ""))
        for no, raw in f.added:
            if path.endswith(".ritz") and re.match(r"\s*#\s*standard-exempt", raw):
                reason = raw.split(":", 2)[-1].strip() if raw.count(":") >= 2 else ""
                note = "a new exemption: is the boundary raw by nature?" if len(reason) >= 12 else "a new exemption with no real reason"
                out.append(("B2", path, no, note, raw.strip()))
        if not path.endswith((".ritz", ".md")):
            for no, raw in f.added:
                if any(ticket_refs.cites_ticket(c) for _n, c in ticket_refs.comments(path, raw)):
                    note = ("a ticket in a comment: the commit message has it; "
                            "an open bug behind an oddity is `# open #N: <why>`")
                    out.append(("B5", path, no, note, raw.strip()))
        if "test_standard_pins/" in path or path.endswith(
                ("test_standard_callers.py", "_ratchet.py", "ticket_ref_pins.toml")):
            old = {re.sub(r"\d+", "N", t.strip()): t for _n, t in f.removed}
            for no, raw in f.added:
                was = old.get(re.sub(r"\d+", "N", raw.strip()))
                if was is None:
                    continue
                a, b = _INT.findall(was), _INT.findall(raw)
                if len(a) == len(b) and any(int(y) > int(x) for x, y in zip(a, b)):
                    out.append(("B3", path, no, "a pin raised: pins only go down", raw.strip()))
    return out


# --------------------------------------------------------------------------
# Triage
# --------------------------------------------------------------------------

def triage(repo: Path, change: Change) -> dict:
    files = parse_diff(change.diff)
    ritz = [f for f in files if f.is_ritz]
    leads, comment_notes = [], []
    c_added = c_removed = 0
    for f in ritz:
        got, stats = scan_ritz(f)
        leads += got
        note = comment_verdict(f.path, stats, f.status == "A")
        if note:
            comment_notes.append(note)
    for f in files:
        if (f.path or f.old_path).endswith(".ritz"):
            c_added += sum(len(_C_LITERAL.findall(_strip_comment(t))) for _n, t in f.added)
            c_removed += sum(len(_C_LITERAL.findall(_strip_comment(t))) for _n, t in f.removed)
    leads += process_checks(files)
    leads += duplicate_leads(repo, change, files)
    leads += untested_pub_fns(repo, change, files)

    report, measured = [], []
    countable = [f for f in ritz if not is_test_path(f.path)]
    if countable:
        with tempfile.TemporaryDirectory(prefix="ritz-triage-") as d:
            tmp = Path(d)
            _materialise(repo, change, countable, tmp)
            report = report_delta(tmp)
            measured = metrics(tmp, countable)
    for key, path, line, detail in report:
        item = REPORT_ITEMS[key][0]
        leads.append((item, path, line, f"standard_report counts a new `{key}` site", detail))
    for item, path, line, note in measured:
        leads.append((item, path, line, note, ""))

    pages = set()
    signal_pages = {item: page for item, page, *_ in CODE_SIGNALS}
    signal_pages.update({"A1": "text", "A11": "types", "B5": "design", "C13": "syntax", "B1": "tests", "B2": "design",
                         "B3": "design", "E4": "design", "D5": "design", "E8": "design", "E9": "design"})
    signal_pages.update({item: page for item, page in REPORT_ITEMS.values()})
    for item, *_ in leads:
        if item in signal_pages:
            pages.add(signal_pages[item])
    new_ritz = [f for f in ritz if f.status == "A" and not is_test_path(f.path)]
    added_total = sum(len(f.added) for f in ritz)
    if new_ritz or added_total > 150 or any(_PUB_FN.match(t) for f in ritz for _n, t in f.added):
        pages.add("design")
    if any(re.search(r"\b(enum|struct|trait|impl|match)\b", split_line(t)[0]) for f in ritz for _n, t in f.added):
        pages.add("types")
    if any(is_test_path(f.path) for f in ritz):
        pages.add("tests")
    if any(is_ritzlib(f.path) for f in ritz):
        pages.add("ritzlib")
    if any(is_kernel(f.path) for f in ritz):
        pages.update(("kernel", "safety"))
    if comment_notes:
        pages.add("design")

    leads = [lead for lead in leads if lead[0] != "async"]
    leads.sort(key=lambda lead: (lead[1], lead[2], lead[0]))
    order = ["design", "types", "errors", "ownership", "text", "numbers", "safety", "performance",
             "async", "syntax", "tests", "ritzlib", "kernel"]
    return {
        "range": change.label,
        "files": [{"path": f.path or f.old_path, "status": f.status, "added": len(f.added),
                   "removed": len(f.removed)} for f in files],
        "c_literals": {"added": c_added, "removed": c_removed},
        "comments": comment_notes,
        "leads": [{"item": i, "file": p, "line": n, "note": note, "text": text} for i, p, n, note, text in leads],
        "load": [PAGES[p] for p in order if p in pages],
    }


def render(t: dict) -> str:
    files = t["files"]
    ritz = [f for f in files if f["path"].endswith(".ritz")]
    out = [f"# ritz-review triage: {t['range']}", ""]
    out.append(f"{len(files)} files changed, {len(ritz)} of them `.ritz` "
               f"(+{sum(f['added'] for f in ritz)} -{sum(f['removed'] for f in ritz)} lines of Ritz).")
    for f in files[:60]:
        out.append(f"  {f['status']} {f['path']} (+{f['added']} -{f['removed']})")
    if len(files) > 60:
        out.append(f"  ... and {len(files) - 60} more")
    c = t["c_literals"]
    out += ["", f"`c\"` literals: {c['added']} added, {c['removed']} removed."]
    if t["comments"]:
        out += ["", "Comments (REVIEW.md B5, C11): read these files' comments as a whole."]
        out += [f"  {note}" for note in t["comments"]]
    out += ["", "## Leads", "",
            "Places to look, not findings: confirm each by reading the code, and read past them."]
    if not t["leads"]:
        out.append("  none")
    seen: dict = {}
    for lead in t["leads"]:
        key = (lead["item"], lead["file"])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > MAX_LEADS_PER_ITEM:
            continue
        where = f"{lead['file']}:{lead['line']}" if lead["line"] else lead["file"]
        text = f"  |  {lead['text'][:90]}" if lead["text"] else ""
        out.append(f"  {lead['item']:<4} {where}: {lead['note']}{text}")
    for (item, path), n in sorted(seen.items()):
        if n > MAX_LEADS_PER_ITEM:
            out.append(f"  {item:<4} {path}: {n - MAX_LEADS_PER_ITEM} more like these")
    out += ["", "## Load", "",
            "`projects/ritz/docs/REVIEW.md`, `.claude/rules/ritz.md`, and of the rule book only:"]
    out += [f"  {page}" for page in t["load"]] or ["  nothing more"]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("range", nargs="?", default="")
    ap.add_argument("-C", dest="repo", type=Path, default=Path.cwd())
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        change = resolve(args.repo, args.range)
        result = triage(args.repo, change)
    except RuntimeError as e:
        print(f"triage: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2) if args.json else render(result), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
