# Generate zloc's language tables from cloc 2.12.
#
#   python3 tools/gen_catalog.py CLOC_PL LANGS_TSV
#
# Writes data/show-lang.txt (the script's --show-lang, verbatim) and the
# const tables in lib/langs.ritz, lib/exts.ritz and lib/scripts.ritz.
# An extension listed for several languages keeps one: the language whose
# name casefolds first, then the raw bytes. Run this only when the oracle
# changes.

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

JS = {"JavaScript", "TypeScript", "JSX", "TSX"}
SHELL = {
    "Bourne Shell",
    "Bourne Again Shell",
    "C Shell",
    "Korn Shell",
    "zsh",
    "make",
    "BitBake",
}


# A decoded comment marker. `gap` means the text must be followed by
# whitespace or the end of the line (`\s` in the cloc regex).
class Mark:
    def __init__(self, place, text, close="", gap=False):
        self.place = place
        self.text = text
        self.close = close
        self.gap = gap


def perl_unescape(text):
    # Literal filter fields, not regex. Octal `\47` is a quote.
    out = []
    i = 0
    while i < len(text):
        if text[i] != "\\" or i + 1 >= len(text):
            out.append(text[i])
            i += 1
            continue
        nxt = text[i + 1]
        if nxt in "01234567":
            j = i + 1
            octs = ""
            while j < len(text) and len(octs) < 3 and text[j] in "01234567":
                octs += text[j]
                j += 1
            out.append(chr(int(octs, 8)))
            i = j
            continue
        out.append({"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}.get(nxt, nxt))
        i += 2
    return "".join(out)


def _escape(text, i, end):
    if i + 1 >= end:
        return None, i, "bad"
    nxt = text[i + 1]
    if nxt == "s":
        if i + 2 < end and text[i + 2] == "*":
            return None, i + 3, "opt"
        if i + 2 < end and text[i + 2] == "+":
            return None, i + 3, "gap"
        return None, i + 2, "gap"
    if nxt in "01234567":
        j = i + 1
        octs = ""
        while j < end and len(octs) < 3 and text[j] in "01234567":
            octs += text[j]
            j += 1
        ch = chr(int(octs, 8))
        if ord(ch) == 0:
            return None, j, "bad"
        return ch, j, "lit"
    named = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}
    return named.get(nxt, nxt), i + 2, "lit"


def _class(text, i, end):
    if i + 1 < end and text[i + 1] == "^":
        return None, i, False
    j = i + 1
    chars = []
    if j < end and text[j] == "]":
        chars.append("]")
        j += 1
    while j < end and text[j] != "]":
        if text[j] == "\\":
            tok, j, kind = _escape(text, j, end)
            if kind != "lit":
                return None, j, False
            chars.append(tok)
            continue
        if text[j] == "-" and chars and j + 1 < end and text[j + 1] != "]":
            start = chars[-1]
            j += 1
            if text[j] == "\\":
                tok, j, kind = _escape(text, j, end)
                if kind != "lit":
                    return None, j, False
                endch = tok
            else:
                endch = text[j]
                j += 1
            lo, hi = ord(start), ord(endch)
            if lo > hi or hi - lo > 8:
                return None, j, False
            for code in range(lo + 1, hi + 1):
                chars.append(chr(code))
            continue
        chars.append(text[j])
        j += 1
    if j >= end or text[j] != "]" or not chars or len(chars) > 8:
        return None, j, False
    return chars, j + 1, True


def _quant(text, i, end):
    j = i + 1
    num = ""
    while j < end and text[j].isdigit():
        num += text[j]
        j += 1
    if num == "" or j >= end:
        return None, j, False
    if text[j] == ",":
        j += 1
        while j < end and text[j].isdigit():
            j += 1
    if j >= end or text[j] != "}":
        return None, j, False
    n = int(num)
    if n < 1 or n > 8:
        return None, j, False
    return n, j + 1, True


def _seq(text, i, end):
    pieces = []
    gap = False
    while i < end:
        if gap:
            return None, False, i, False
        ch = text[i]
        if ch == "\\":
            tok, i, kind = _escape(text, i, end)
            if kind == "bad":
                return None, False, i, False
            if kind == "gap":
                gap = True
                continue
            if kind == "opt":
                continue
            pieces.append([tok])
        elif ch == "[":
            opts, i, ok = _class(text, i, end)
            if not ok:
                return None, False, i, False
            pieces.append(opts)
        elif ch == "(":
            opts, i, ok = _group(text, i, end)
            if not ok:
                return None, False, i, False
            pieces.append(opts)
        elif ch == "{":
            if not pieces:
                return None, False, i, False
            n, i, ok = _quant(text, i, end)
            if not ok:
                return None, False, i, False
            last = pieces[-1]
            if any(len(item) != 1 for item in last):
                return None, False, i, False
            pieces[-1] = [item * n for item in last]
        elif ch in ".*?+^$|)":
            return None, False, i, False
        else:
            pieces.append([ch])
            i += 1
    prod = [""]
    for opts in pieces:
        nxt = []
        for prefix in prod:
            for opt in opts:
                nxt.append(prefix + opt)
                if len(nxt) > 12:
                    return None, False, i, False
        prod = nxt
    return prod, gap, i, True


def _group(text, i, end):
    if i + 1 < end and text[i + 1] == "?":
        return None, i, False
    j = i + 1
    depth = 1
    buf = []
    parts = []
    while j < end and depth > 0:
        if text[j] == "\\":
            buf.append(text[j])
            if j + 1 >= end:
                return None, j, False
            buf.append(text[j + 1])
            j += 2
            continue
        if text[j] == "(":
            depth += 1
            buf.append(text[j])
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                parts.append("".join(buf))
                j += 1
                break
            buf.append(text[j])
        elif text[j] == "|" and depth == 1:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(text[j])
        j += 1
    else:
        return None, j, False
    opts = []
    for part in parts:
        alts, gap, _, ok = _seq(part, 0, len(part))
        if not ok or gap or not alts:
            return None, j, False
        opts.extend(alts)
    if not opts:
        return None, j, False
    return opts, j, True


def expand_body(text):
    # Every literal this regex matches, plus whether whitespace must follow.
    if text == "":
        return None
    alts, gap, i, ok = _seq(text, 0, len(text))
    if not ok or i != len(text) or not alts:
        return None
    out = []
    for alt in alts:
        if alt == "":
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in alt):
            continue
        out.append((alt, gap))
    return out or None


def bol_bodies(pat):
    if pat.startswith("^\\s*"):
        rest = pat[4:]
    elif pat.startswith("^"):
        rest = pat[1:]
    else:
        return None
    if rest.endswith(".*$"):
        rest = rest[:-3]
    elif rest.endswith("$"):
        rest = rest[:-1]
    if rest == "" or rest == "$":
        return None
    return expand_body(rest)


def line_bodies(pat):
    if not pat.endswith(".*$"):
        return None
    return expand_body(pat[:-3])


def block_bodies(pat):
    found = expand_body(pat)
    if found is None or len(found) != 1 or found[0][1]:
        return None
    return found[0][0]


def ritz_str(text):
    # A literal is UTF-8 text. Non-ASCII is the character itself; a hex
    # escape is only an ASCII control, and only two digits.
    out = ['"']
    for ch in text:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\0":
            out.append("\\0")
        elif o < 32 or o == 127:
            out.append("\\x%02x" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


# cloc's Regexp::Common comment shapes, the ones its filters name.
REGEXP = {
    "C": [Mark("Block", "/*", "*/")],
    "C++": [Mark("Line", "//"), Mark("Block", "/*", "*/")],
    "HTML": [Mark("Block", "<!--", "-->")],
    "Pascal": [Mark("Line", "//"), Mark("Block", "{", "}"), Mark("Block", "(*", "*)")],
    "Smalltalk": [Mark("Block", '"', '"')],
}


class Spec:
    def __init__(self):
        self.marks = []
        self.quotes = False
        self.c_like = ""
        self.docstring = False
        self.haskell = False
        self.cobol = False

    def add(self, mark):
        if mark.text == "" or len(mark.text) > 32 or len(mark.close) > 32:
            return
        self.marks.append(mark)

    def add_bodies(self, place, bodies):
        if bodies is None:
            return
        for text, gap in bodies:
            self.add(Mark(place, text, gap=gap))

    def add_block(self, open_, close):
        self.add(Mark("Block", open_, close))


def parse_show_lang(text):
    rows = []
    for line in text.splitlines():
        cut = line.rfind(" (")
        if cut < 0:
            continue
        name = line[:cut].strip()
        body = line[cut + 2 :].strip()
        if body.endswith(")"):
            body = body[:-1]
        exts = []
        seen = set()
        for tok in body.split(","):
            tok = tok.strip()
            if tok and tok not in seen:
                seen.add(tok)
                exts.append(tok)
        if name:
            rows.append((name, exts))
    return rows


def parse_filters(blob):
    specs = {}
    files = []
    prefixes = []
    scripts = []
    for rec in blob.split(b"\n"):
        if not rec:
            continue
        kind, _, rest = rec.partition(b"\t")
        name_b, _, body = rest.partition(b"\t")
        name = name_b.decode("utf-8", "replace")
        if kind == b"FILE":
            files.append((name, body.decode("utf-8", "replace")))
        elif kind == b"PREFIX":
            prefixes.append((name, body.decode("utf-8", "replace")))
        elif kind == b"SCRIPT":
            scripts.append((name, body.decode("utf-8", "replace")))
        elif kind == b"FILTER":
            spec = Spec()
            for action in body.split(b"\0"):
                if not action:
                    continue
                fields = [f.decode("utf-8", "replace") for f in action.split(b"\x1f")]
                op = fields[0]
                if op == "remove_inline" and len(fields) > 1:
                    spec.add_bodies("Line", line_bodies(fields[1]))
                elif op == "remove_matches" and len(fields) > 1:
                    spec.add_bodies("Lead", bol_bodies(fields[1]))
                elif op == "remove_between_general" and len(fields) > 2:
                    spec.add_block(perl_unescape(fields[1]), perl_unescape(fields[2]))
                elif op == "remove_between_regex" and len(fields) > 2:
                    opened = block_bodies(fields[1])
                    closed = block_bodies(fields[2])
                    if opened and closed:
                        spec.add_block(opened, closed)
                elif op == "rm_comments_in_strings" and len(fields) > 3:
                    spec.quotes = True
                    opened = perl_unescape(fields[2])
                    closed = perl_unescape(fields[3])
                    if closed == "":
                        spec.add(Mark("Line", opened))
                    else:
                        spec.add_block(opened, closed)
                elif op == "call_regexp_common" and len(fields) > 1:
                    if fields[1] in ("C", "C++") and spec.c_like != "C++":
                        spec.c_like = fields[1]
                    for mark in REGEXP.get(fields[1], []):
                        spec.add(mark)
                elif op == "remove_haskell_comments":
                    spec.haskell = True
                elif op == "remove_cobol_comments":
                    spec.cobol = True
                elif op in ("docstring_to_C", "elixir_doc_to_C"):
                    spec.docstring = True
                elif op == "remove_html_comments":
                    spec.add_block("<!--", "-->")
            specs[name] = spec
    return specs, files, prefixes, scripts


def finish_marks(spec):
    if spec.haskell:
        spec.add(Mark("Line", "--"))
        spec.add(Mark("Block", "{-", "-}"))
    if spec.docstring:
        spec.marks = [
            m for m in spec.marks if not (m.place == "Block" and m.text == "/*" and m.close == "*/")
        ]
    elif spec.c_like == "C++":
        spec.add(Mark("Line", "//"))
        spec.add(Mark("Block", "/*", "*/"))
    elif spec.c_like == "C":
        spec.add(Mark("Block", "/*", "*/"))
    lined = {(m.text, m.gap) for m in spec.marks if m.place == "Line"}
    out = []
    seen = set()
    for mark in spec.marks:
        if mark.place == "Lead" and (mark.text, mark.gap) in lined:
            continue
        key = (mark.place, mark.text, mark.close, mark.gap)
        if key in seen or mark.text == "":
            continue
        seen.add(key)
        out.append(mark)
    out.sort(key=lambda m: (-len(m.text), m.place, m.text, m.close))
    return out


def slots(marks):
    # The single-slot fields stay for a hand-built Lang. Gap markers live
    # only in the mark table, because a space in the text is not "any space".
    lines = [m.text for m in marks if m.place == "Line" and not m.gap]
    leads = [m.text for m in marks if m.place == "Lead" and not m.gap]
    blocks = [(m.text, m.close) for m in marks if m.place == "Block"]
    line_a = lines[0] if lines else ""
    line_b = lines[1] if len(lines) > 1 else ""
    bol = leads[0] if leads else ""
    if blocks:
        open_, close = min(blocks, key=lambda bc: (len(bc[0]), len(bc[1]), bc[0]))
    else:
        open_, close = "", ""
    return line_a, line_b, bol, open_, close


def rule_of(name, spec):
    if name == "Ritz":
        return "Hash"
    if name == "TOML":
        return "Toml"
    if name == "Rust":
        return "Rust"
    if name in JS:
        return "Js"
    if name in SHELL:
        return "Shell"
    if name == "Python" or spec.docstring:
        return "Python"
    if spec.cobol:
        return "Cobol"
    if spec.quotes or spec.c_like:
        return "Quotes"
    return "Plain"


def winner(names):
    return min(names, key=lambda n: (n.casefold(), n))


def search_fn(title, table, field, fn_name):
    return f"""
# The index of `{field}` in {title}, or -1.
fn {fn_name}(key: StrView) -> i64
    var lo: i64 = 0
    var hi: i64 = {table}.len
    while lo < hi
        let mid: i64 = lo + (hi - lo) / 2
        match key.cmp({table}[mid].{field})
            Ordering.Less => hi = mid
            Ordering.Greater => lo = mid + 1
            Ordering.Equal => return mid
    -1
"""


def main():
    pl = Path(sys.argv[1])
    tsv = Path(sys.argv[2])
    shown = subprocess.check_output(["perl", str(pl), "--show-lang"], text=True)
    rows = parse_show_lang(shown)
    if len(rows) != 404:
        sys.exit(f"show-lang rows: {len(rows)}, want 404")
    if rows[0][0] != "ABAP" or rows[-1][0] != "zsh":
        sys.exit(f"unexpected ends: {rows[0][0]} .. {rows[-1][0]}")
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "show-lang.txt").write_text(shown)
    specs, files, prefixes, scripts = parse_filters(tsv.read_bytes())
    empty = Spec()
    langs = []
    for name, exts in rows:
        spec = specs.get(name, empty)
        langs.append((name, exts, finish_marks(spec), rule_of(name, spec)))
    langs.append(("Ritz", ["ritz"], [Mark("Line", "#")], "Hash"))
    langs.sort(key=lambda row: row[0].encode("utf-8"))
    index = {name: i for i, (name, *_) in enumerate(langs)}

    owned = {}
    for name, exts, *_ in langs:
        for tok in exts:
            owned.setdefault(tok, set()).add(name)
    for token, lang_name in files:
        if lang_name not in index:
            print(f"skip file {token!r} -> {lang_name!r}", file=sys.stderr)
            continue
        if token not in owned:
            owned[token] = {lang_name}
    chosen = []
    for tok in owned:
        names = owned[tok]
        pick = winner(names) if len(names) > 1 else next(iter(names))
        chosen.append((tok, index[pick]))
    chosen.sort(key=lambda pair: pair[0].encode("utf-8"))

    script_rows = []
    for prog, lang_name in scripts:
        if lang_name not in index:
            print(f"skip script {prog!r} -> {lang_name!r}", file=sys.stderr)
            continue
        script_rows.append((prog, index[lang_name]))
    script_rows.sort(key=lambda pair: pair[0].encode("utf-8"))

    prefix_rows = []
    for token, lang_name in prefixes:
        if lang_name not in index:
            sys.exit(f"prefix {token} -> missing {lang_name}")
        prefix_rows.append((token, index[lang_name]))

    def has_mark(name, place, text, gap=False, close=""):
        marks = by_name[name][2]
        return any(
            m.place == place and m.text == text and m.gap == gap and m.close == close for m in marks
        )

    by_name = {row[0]: row for row in langs}
    expect = [
        ("C", "Quotes", has_mark("C", "Line", "//") and has_mark("C", "Block", "/*", close="*/")),
        ("C++", "Quotes", has_mark("C++", "Line", "//") and has_mark("C++", "Block", "/*", close="*/")),
        ("C/C++ Header", "Quotes", has_mark("C/C++ Header", "Line", "//") and has_mark("C/C++ Header", "Block", "/*", close="*/")),
        ("Java", "Quotes", has_mark("Java", "Line", "//") and has_mark("Java", "Block", "/*", close="*/")),
        ("JavaScript", "Js", has_mark("JavaScript", "Line", "//") and has_mark("JavaScript", "Block", "/*", close="*/")),
        ("Rust", "Rust", has_mark("Rust", "Line", "//") and has_mark("Rust", "Block", "/*", close="*/")),
        ("Python", "Python", has_mark("Python", "Line", "#")),
        ("TOML", "Toml", has_mark("TOML", "Line", "#")),
        ("JSON", "Plain", len(by_name["JSON"][2]) == 0),
        ("Bourne Shell", "Shell", has_mark("Bourne Shell", "Line", "#")),
        ("make", "Shell", has_mark("make", "Line", "#")),
        ("Ritz", "Hash", has_mark("Ritz", "Line", "#")),
        ("Visual Basic", "Plain", has_mark("Visual Basic", "Lead", "'")),
        ("ASP", "Plain", has_mark("ASP", "Lead", "'")),
        ("Clojure", "Plain", has_mark("Clojure", "Lead", ";") and has_mark("Clojure", "Lead", "#_")),
        ("m4", "Plain", has_mark("m4", "Lead", "dnl", gap=True)),
        ("Hoon", "Plain", has_mark("Hoon", "Line", "::") and has_mark("Hoon", "Line", ":>") and has_mark("Hoon", "Line", ":<")),
        ("Imba", "Plain", has_mark("Imba", "Line", "#", gap=True) and has_mark("Imba", "Block", "###", close="###")),
        ("Smalltalk", "Plain", has_mark("Smalltalk", "Block", '"', close='"')),
        ("Modula3", "Plain", has_mark("Modula3", "Block", "(*", close="*)") and has_mark("Modula3", "Block", "{", close="}")),
        ("COBOL", "Cobol", True),
    ]
    for name, rule, ok in expect:
        got = by_name[name][3]
        if got != rule or not ok:
            shown_marks = [(m.place, m.text, m.close, m.gap) for m in by_name[name][2]]
            sys.exit(f"{name}: rule {got}, marks {shown_marks}")

    write_langs(langs)
    write_exts(chosen, prefix_rows)
    write_scripts(script_rows)
    print(f"langs {len(langs)} exts {len(chosen)} scripts {len(script_rows)}")
    amb = {tok: sorted(names) for tok, names in owned.items() if len(names) > 1}
    for tok in sorted(amb, key=lambda s: s.casefold()):
        print(f"  amb {tok!r} -> {winner(amb[tok])}")


def write_langs(langs):
    lines = [
        "# langs: one row per cloc --show-lang language, plus Ritz.",
        "#",
        "# Generated by tools/gen_catalog.py. The bytes are sorted so a name",
        "# is found by binary search.",
        "import ritzlib.cmp { Ordering }",
        "import ritzlib.option { Option }",
        "import ritzlib.strview { StrView }",
        "",
        "# How strings and block comments of this language behave.",
        "pub enum Rule",
        "    Plain",
        "    Quotes",
        "    Python",
        "    Toml",
        "    Rust",
        "    Js",
        "    Shell",
        "    Hash",
        "    Cobol",
        "",
        "# Where a marker is recognised.",
        "pub enum Place",
        "    Line",
        "    Lead",
        "    Block",
        "",
        "# One comment marker. `gap` requires whitespace or end of line after `text`.",
        "# A block's closer is `close`. Views are literals.",
        "pub struct Mark",
        "    place: Place",
        "    text: StrView",
        "    close: StrView",
        "    gap: bool",
        "",
        "# Delimiters of one language. Empty text means that slot is absent.",
        "# `line_a` and `line_b` start anywhere outside a string. `bol` starts",
        "# only at the first non-whitespace byte. `marks` is a run of every",
        "# marker, including the ones that do not fit in those slots.",
        "pub struct Lang",
        "    name: StrView",
        "    line_a: StrView",
        "    line_b: StrView",
        "    bol: StrView",
        "    open: StrView",
        "    close: StrView",
        "    rule: Rule",
        "    marks: i64",
        "    mark_n: i64",
        "",
    ]
    flat = []
    rows = []
    for name, _, marks, rule in langs:
        line_a, line_b, bol, open_, close = slots(marks)
        rows.append((name, line_a, line_b, bol, open_, close, rule, len(flat), len(marks)))
        flat.extend(marks)
    lines.append(f"const MARKS: [{len(flat)}]Mark = [")
    for mark in flat:
        gap = "true" if mark.gap else "false"
        lines.append(
            "    Mark { place: Place."
            + mark.place
            + ", text: "
            + ritz_str(mark.text)
            + ", close: "
            + ritz_str(mark.close)
            + f", gap: {gap} }},"
        )
    lines.append("]")
    lines.append("")
    lines.append(f"const LANGS: [{len(rows)}]Lang = [")
    for name, line_a, line_b, bol, open_, close, rule, at, n in rows:
        lines.append(
            "    Lang { name: "
            + ritz_str(name)
            + ", line_a: "
            + ritz_str(line_a)
            + ", line_b: "
            + ritz_str(line_b)
            + ", bol: "
            + ritz_str(bol)
            + ", open: "
            + ritz_str(open_)
            + ", close: "
            + ritz_str(close)
            + f", rule: Rule.{rule}, marks: {at}, mark_n: {n} }},"
        )
    lines.append("]")
    lines.append(search_fn("LANGS", "LANGS", "name", "index_of"))
    lines.append(
        """
# How many languages the catalog holds, including Ritz.
pub fn lang_count() -> i64
    LANGS.len

# The language at `index`. The index comes from lang_by_name or extension_lang.
pub fn lang_at(index: i64) -> Lang
    if index < 0 or index >= LANGS.len
        unreachable("language index")
    LANGS[index]

# The marker at `index`. The index comes from a language's marks run.
pub fn mark_at(index: i64) -> Mark
    if index < 0 or index >= MARKS.len
        unreachable("marker index")
    MARKS[index]

# The catalog index of `name`, or None when cloc has no such language.
pub fn lang_by_name(name: StrView) -> Option<i64>
    let found: i64 = index_of(name)
    if found < 0
        return None
    Some(found)
"""
    )
    (ROOT / "lib" / "langs.ritz").write_text("\n".join(lines) + "\n")


def write_exts(chosen, prefixes):
    lines = [
        "# exts: filename suffixes and whole names, sorted for binary search.",
        "#",
        "# Generated by tools/gen_catalog.py. A token that cloc lists for more",
        "# than one language is stored once.",
        "import ritzlib.cmp { Ordering }",
        "import ritzlib.option { Option }",
        "import ritzlib.strview { StrView }",
        "",
        "struct Ext",
        "    token: StrView",
        "    lang: i64",
        "",
        f"const EXTS: [{len(chosen)}]Ext = [",
    ]
    for tok, lang in chosen:
        lines.append(f"    Ext {{ token: {ritz_str(tok)}, lang: {lang} }},")
    lines.append("]")
    lines.append(search_fn("EXTS", "EXTS", "token", "ext_index"))
    lines.append(
        """
# The language index of an extension or whole filename, or None.
pub fn extension_lang(token: StrView) -> Option<i64>
    let found: i64 = ext_index(token)
    if found < 0
        return None
    Some(EXTS[found].lang)
"""
    )
    lines.append("fn has_prefix(base: StrView, prefix: StrView) -> bool")
    lines.append("    if not base.starts_with(prefix)")
    lines.append("        return false")
    lines.append("    if base.len == prefix.len")
    lines.append("        return true")
    lines.append("    base.get(prefix.len) == '.'")
    lines.append("")
    lines.append("# Dockerfile and Containerfile, including Dockerfile.prod.")
    lines.append("pub fn prefix_lang(base: StrView) -> Option<i64>")
    first = True
    for token, lang in prefixes:
        arm = "if" if first else "else if"
        first = False
        lines.append(f"    {arm} has_prefix(base, {ritz_str(token)})")
        lines.append(f"        return Some({lang})")
    lines.append("    None")
    lines.append("")
    (ROOT / "lib" / "exts.ritz").write_text("\n".join(lines) + "\n")


def write_scripts(script_rows):
    lines = [
        "# scripts: a shebang interpreter's basename, sorted for binary search.",
        "#",
        "# Generated by tools/gen_catalog.py.",
        "import ritzlib.cmp { Ordering }",
        "import ritzlib.option { Option }",
        "import ritzlib.strview { StrView }",
        "",
        "struct Script",
        "    name: StrView",
        "    lang: i64",
        "",
        f"const SCRIPTS: [{len(script_rows)}]Script = [",
    ]
    for name, lang in script_rows:
        lines.append(f"    Script {{ name: {ritz_str(name)}, lang: {lang} }},")
    lines.append("]")
    lines.append(search_fn("SCRIPTS", "SCRIPTS", "name", "script_index"))
    lines.append(
        """
# The language a shebang interpreter names, or None.
pub fn script_lang(name: StrView) -> Option<i64>
    let found: i64 = script_index(name)
    if found < 0
        return None
    Some(SCRIPTS[found].lang)
"""
    )
    (ROOT / "lib" / "scripts.ritz").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
