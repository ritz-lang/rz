#!/usr/bin/env python3
"""Tests for /ritz-sec (.claude/skills/ritz-sec), the security regression cycle.

Four things are held here:

  * the scope gate of scan.py: a Ritz package of this workspace is accepted
    by name or by path, and everything else (an address, a path outside the
    workspace, a directory that is no package) is refused;
  * the scanner: each signal raises on the code it names and stays quiet on
    the safe form, comments and literals raise nothing, and tests, fuzz
    targets and build output are not scanned;
  * report.py: a ledger is checked against the tree before anything is
    written, the counts and the verdict are computed from it, and the
    documents come out parents first;
  * the wiring: the pages exist, what they cite exists, their examples
    compile, and the rails are still in the skill.

Nothing here starts `claude`, builds a package or opens a socket.

Run with:
    python3 -m pytest projects/ritz/tools/test_ritz_sec.py -q
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SKILL = REPO / ".claude/skills/ritz-sec"
PAGES = [SKILL / name for name in ("SKILL.md", "primitives.md", "chains.md", "proofs.md")]


def _load(name: str):
    """A script of the skill, as a module: it is not a package on sys.path."""
    spec = importlib.util.spec_from_file_location(f"ritz_sec_{name}", SKILL / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


scan = _load("scan")
report = _load("report")


def workspace(tmp_path: Path) -> Path:
    """A workspace with one package, `foo`, and things that are not packages."""
    root = tmp_path / "ws"
    (root / "projects/foo/src").mkdir(parents=True)
    (root / "projects/foo/ritz.toml").write_text('[package]\nname = "foo"\n')
    (root / "projects/foo/src/wire.ritz").write_text(
        "pub fn parse_frame(buf: [u8]) -> i64\n"
        "    let n: i64 = buf[0] as i64\n"
        "    buf[n + 1] as i64\n")
    (root / "projects/foo/src/util.ritz").write_text("fn double(x: i64) -> i64\n    x * 2\n")
    (root / "projects/foo/test").mkdir()
    (root / "projects/foo/test/test_wire.ritz").write_text("fn helper(buf: [u8]) -> u8\n    buf[buf.len + 9]\n")
    (root / "projects/foo/test/test_sec_wire.ritz").write_text(
        "[[test]]\nfn test_parse_frame_refuses_a_short_frame() -> i32\n    0\n")
    (root / "projects/foo/fuzz").mkdir()
    (root / "projects/foo/fuzz/wire.ritz").write_text(
        "[[fuzz]]\nfn fuzz_parse_frame(input: [u8]) -> i32\n    0\n")
    (root / "projects/foo/build").mkdir()
    (root / "projects/foo/build/gen.ritz").write_text("fn gen(buf: [u8]) -> u8\n    buf[buf.len + 9]\n")
    (root / "docs").mkdir()
    (root / "docs/notes.ritz").write_text("fn f() -> i64\n    0\n")
    (root / "projects/empty").mkdir()
    (root / "projects/empty/ritz.toml").write_text('[package]\nname = "empty"\n')
    (root / "README.md").write_text("# ws\n")
    (root / "foo").write_text("a file named like the package\n")
    return root


# --------------------------------------------------------------------------
# The scope gate
# --------------------------------------------------------------------------

def check_a_package_is_accepted_by_name_and_by_path(tmp_path):
    root = workspace(tmp_path)
    for name, path in (("foo", "projects/foo"), ("projects/foo", "projects/foo"),
                       ("projects/foo/src", "projects/foo/src"),
                       ("projects/foo/src/wire.ritz", "projects/foo/src/wire.ritz"),
                       (str(root / "projects/foo"), "projects/foo")):
        target = scan.resolve_target(root, name)
        assert target.package.as_posix() == "projects/foo", name
        assert target.path.as_posix() == path, name


def check_everything_that_is_not_a_package_is_refused(tmp_path):
    root = workspace(tmp_path)
    outside = tmp_path / "elsewhere"
    (outside / "src").mkdir(parents=True)
    (outside / "ritz.toml").write_text('[package]\nname = "elsewhere"\n')
    (outside / "src/a.ritz").write_text("fn f() -> i64\n    0\n")
    (root / "projects/link").symlink_to(outside)
    refused = {
        "https://example.test/api": "an address",
        "ssh://host/repo": "an address",
        "user@host": "an address",
        "host:8080": "an address",
        "": "no target",
        "--all": "no target",
        "/etc": "outside the workspace",
        "..": "outside the workspace",
        str(outside): "outside the workspace",
        "link": "outside the workspace",                # a symlink out of the tree
        "nosuch": "not a package or a path",
        "README.md": "not inside a Ritz package",
        "docs": "not inside a Ritz package",
        "docs/notes.ritz": "not inside a Ritz package",
        "projects/foo/ritz.toml": "not a Ritz source",
        "empty": "holds no Ritz sources",
        "projects/foo/test": "holds no Ritz sources",   # tests are proofs, not targets
    }
    for name, why in refused.items():
        with pytest.raises(scan.OutOfScope) as e:
            scan.resolve_target(root, name)
        assert why in str(e.value), (name, str(e.value))


def check_out_of_scope_is_exit_2_with_nothing_on_stdout(tmp_path, capsys):
    root = workspace(tmp_path)
    assert scan.main(["-C", str(root), "https://example.test/"]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "out of scope" in out.err
    assert scan.main(["-C", str(root), "foo", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["package"] == "projects/foo"


# --------------------------------------------------------------------------
# The scanner
# --------------------------------------------------------------------------

def classes(line: str) -> set:
    leads, _entries, _sources = scan.scan_source("projects/foo/src/x.ritz", line + "\n")
    return {lead.cls for lead in leads}


# (class, a line that is a lead, the safe form beside it that is not)
SIGNALS = [
    ("IDX", "    let b: u8 = buf[at + 1]", "    let b: u8 = buf[0]"),
    ("IDX", "    let b: u8 = s.get(at)", "    var key: [32]u8 = [0; 32]"),
    ("IDX", "    rest = rest.take(rest.len - 1)", "    rest = rest.take(4)"),
    ("IDX", "    while i < doc.field_count", "    while i < 64"),
    ("IDX", "    let last: u8 = v.pop()", "    v.push(b)"),
    ("LEN", "    if at + n > buf.len", "    if n > buf.len - at"),
    ("LEN", "    let wire_len: u16 = body_len as u16", "    let wide: i64 = body_len as i64"),
    ("LEN", "    h.payload_len = vr.value", "    let end: i32 = varint_end(pos, buf_len, payload_len)"),
    ("LEN", "    total_len = total_len +% chunk", "    h = h *% 31"),
    ("CAP", "    var v: Vec<u8> = vec_with_cap<u8>(declared)", "    var v: Vec<u8> = vec_with_cap<u8>(MAX_BODY)"),
    ("CAP", "    var s: String = string_with_cap(n * 2)", "    var s: String = string_with_cap(64)"),
    ("CAP", "    while true", "    while at < buf.len"),
    ("STOP", "    let port: i64 = text.parse_i64().unwrap()", "    let port: i64 = text.parse_i64().unwrap_or(0)"),
    ("STOP", "    let mean: i64 = total / count", "    let half: i64 = total / 2"),
    ("STOP", "    let bit: i64 = 1 << shift", "    let kib: i64 = 1 << 10"),
    ("STOP", "    *base = *ric + delta_base", "    match checked_add(ric, delta_base)"),
    ("STOP", "    cert.version = (version + 1) as u8", "    if version < 0 or version > 2"),
    ("SHAPE", "    value = (value << 7) | (b & 0x7f)", "    if value > 0x001fffff"),
    ("STOP", "    sys_exit(1)", "    return Err(ParseError.Empty)"),
    ("SECRET", "    if mac.eq(expected_mac)", "    if ct_eq(mac, expected_mac)"),
    ("SECRET", "    if computed_digest == stored", "    if tok.kind == TokenKind.Ident"),
    ("SECRET", '    eprint("bad login: {password}\\n")', '    eprint("bad login for {user}\\n")'),
    ("RAW", "    let b: u8 = *(p + i)", "    let b: u8 = *p"),
    ("RAW", "    let n: u32 = ptr_read<u32>(p)", "    let n: u32 = endian_read_u32_be(buf, 0)"),
    ("RAW", "extern fn getpid() -> i32", "fn getpid() -> i32"),
    ("OPEN", "        Err(_) => pass", "        Err(e) => return Err(e)"),
    ("OPEN", "        _ => true", "        _ => false"),
    ("OPEN", "    let allowed: bool = check.unwrap_or(true)", "    let allowed: bool = check.unwrap_or(false)"),
    ("OPEN", "    verify_signature(msg, sig)", "    verify_signature(msg, sig)?"),
    ("SHAPE", "    let text: String = read_file(name)?", '    let text: String = read_file("/etc/hosts")?'),
    ("SHAPE", "    let child = spawn(argv)", "    let child = worker(argv)"),
    ("SHAPE", "    let n: i64 = strlen(p)", "    let n: i64 = s.len"),
    ("SHAPE", '    format_into(@&out, "<td>{name}</td>")', '    format_into(@&out, "{count} rows")'),
    ("SHAPE", '    format_into(@&out, "Location: {target}\\r\\n")', '    format_into(@&out, "Content-Length: 0\\r\\n")'),
    ("RACE", "    if path_exists(target)", "    if target.is_empty()"),
    ("RACE", "var request_count: i64 = 0", "    var request_count: i64 = 0"),
    ("RACE", "    let n: i64 = atomic_load(@counter)", "    let n: i64 = counter"),
]


def check_each_signal_raises_on_its_line_and_not_on_the_safe_form():
    for cls, dodgy, safe in SIGNALS:
        assert cls in classes(dodgy), (cls, dodgy)
        assert cls not in classes(safe), (cls, safe)
    assert {cls for cls, _d, _s in SIGNALS} == set(scan.CLASSES)


def check_comments_and_literals_raise_nothing():
    for line in ("    # buf[at + 1] is the high byte; Err(_) => pass would be wrong",
                 '    print("buf[at + 1], while true, .unwrap(), Err(_) => pass\\n")',
                 "",
                 "    let total: i64 = a + b"):
        assert classes(line) == set(), line


def check_a_function_that_calls_itself_is_a_cap_lead():
    nested = ("fn parse_value(p: @&Parser) -> i64\n"
              "    if p.peek() == '['\n"
              "        return parse_value(p)\n"
              "    0\n")
    leads, _e, _s = scan.scan_source("projects/foo/src/json.ritz", nested)
    assert [(lead.cls, lead.line) for lead in leads if "calls itself" in lead.ask] == [("CAP", 3)]
    flat = "fn parse_value(p: @&Parser) -> i64\n    parse_number(p)\n"
    leads, _e, _s = scan.scan_source("projects/foo/src/json.ritz", flat)
    assert not [lead for lead in leads if "calls itself" in lead.ask]


def check_entries_are_the_pub_functions_that_take_outside_bytes():
    text = ("pub fn parse_frame(buf: [u8]) -> i64\n    0\n"
            "fn parse_header(buf: [u8]) -> i64\n    0\n"                       # private
            "pub fn frame_len(self: @Frame) -> i64\n    0\n"                   # takes no input
            "pub fn decode_name(text: StrView) -> i64\n    0\n"
            "pub fn main(args: Span<StrView>) -> i32\n    0\n")
    _leads, entries, _s = scan.scan_source("projects/foo/src/x.ritz", text)
    assert [no for no, _sig in entries] == [1, 7, 9]


def check_a_scan_reads_sources_only_and_ranks_them(tmp_path):
    root = workspace(tmp_path)
    result = scan.scan(root, scan.resolve_target(root, "foo"))
    assert result["files"] == 2                             # not test/, fuzz/ or build/
    assert {lead["file"] for lead in result["leads"]} == {"projects/foo/src/wire.ritz"}
    assert [e["line"] for e in result["entries"]] == [1]
    assert result["read_first"][0]["file"] == "projects/foo/src/wire.ritz"
    assert all(r["score"] > 0 for r in result["read_first"])
    assert result["pinned"] == {"fuzz": ["projects/foo/fuzz/wire.ritz::fuzz_parse_frame"],
                                "suite": ["projects/foo/test/test_sec_wire.ritz"]}
    text = scan.render(result)
    assert "Leads: places to look, not primitives" in text and "IDX" in text
    assert scan.render(result, only="OPEN").count("projects/foo/src/wire.ritz:") == 2      # the entry, read first

    # A nested package is held by the fuzz targets of the package around it.
    (root / "projects/foo/inner/lib").mkdir(parents=True)
    (root / "projects/foo/inner/ritz.toml").write_text('[package]\nname = "inner"\n')
    (root / "projects/foo/inner/lib/a.ritz").write_text("fn f() -> i64\n    0\n")
    inner = scan.resolve_target(root, "projects/foo/inner")
    assert inner.package.as_posix() == "projects/foo/inner"
    assert scan.pinned(root, inner.package)["fuzz"] == ["projects/foo/fuzz/wire.ritz::fuzz_parse_frame"]


def check_the_signals_cite_real_review_items_and_documented_classes():
    review = (REPO / "projects/ritz/docs/REVIEW.md").read_text()
    items = set(re.findall(r"^\| (F\d) \|", review, re.M))
    cited = {item for _c, item, _a, _r in scan.CODE_SIGNALS + scan.RAW_SIGNALS}
    assert cited <= items and len(items) == 8, cited - items
    catalogue = (SKILL / "primitives.md").read_text()
    documented = re.findall(r"^\| `([A-Z]+)` \| .* \| (F\d) \|$", catalogue, re.M)
    assert [cls for cls, _item in documented] == scan.CLASSES
    assert set(scan.WEIGHT) == set(scan.CLASSES)
    for page in scan.scan.__globals__["BOOK"], :
        assert (REPO / page).is_dir()


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------

def ledger() -> dict:
    return {
        "run": {"date": "2026-11-30", "commit": "4e50728a4c0ffee", "scope": ["projects/foo", "projects/bar"],
                "summary": "The frame parser of foo was read.", "not_covered": ["projects/baz: not read"]},
        "primitives": [
            {"id": "foo-P1", "package": "projects/foo", "class": "LEN", "item": "F2",
             "file": "projects/foo/src/wire.ritz", "line": 2, "controls": "the length byte",
             "grants": "READ", "needs": "", "note": "parse_frame reads buf[0] and adds it to an index."},
            {"id": "foo-P2", "package": "projects/foo", "class": "IDX", "item": "F1",
             "file": "projects/foo/src/wire.ritz", "line": 3, "controls": "the index",
             "grants": "READ", "needs": "a length that passed", "note": "buf[n + 1] is not compared with buf.len."},
        ],
        "chains": [
            {"id": "foo-C1", "package": "projects/foo", "title": "A short frame reads past the buffer",
             "severity": "high", "entry": "a TCP peer, before authentication", "steps": ["foo-P1", "foo-P2"],
             "impact": "READ", "theory": "If a peer sends one byte, 200, then foo-P1 lets foo-P2 read byte 201.",
             "state": "sealed", "proof": "projects/foo/test/test_sec_wire.ritz::test_parse_frame_refuses_a_short_frame",
             "evidence": "FAIL test_parse_frame_refuses_a_short_frame: accepted", "fix": "parse_frame compares n with what is left."},
            {"id": "foo-C2", "package": "projects/foo", "title": "A long frame is refused late",
             "severity": "low", "entry": "a file", "steps": ["foo-P1"], "impact": "STOP",
             "theory": "If a file holds a frame of 255, the parser stops.", "state": "theory"},
            {"id": "foo-C3", "package": "projects/foo", "title": "The worker stops on an empty frame",
             "severity": "critical", "entry": "a TCP peer", "steps": ["foo-P2"], "impact": "STOP",
             "theory": "If a peer sends nothing, buf[0] faults.", "state": "proven",
             "proof": "projects/foo/fuzz/wire.ritz::fuzz_parse_frame", "evidence": "signal 11"},
        ],
        "lessons": [{"title": "Compare with what is left", "from": ["foo-C1"], "target": ".claude/skills/ritz/safety.md",
                     "rule": "Write `n > buf.len - at`.", "cost": "None."}],
    }


def check_a_sound_ledger_becomes_documents_parents_first(tmp_path):
    root = workspace(tmp_path)
    led = ledger()
    report.check(led, root)
    docs = report.render(led, "ritz-sec")
    slugs = [d["slug"] for d in docs]
    run = "ritz-sec/2026-11-30-4e50728a4"
    assert slugs == ["ritz-sec", run, f"{run}/bar", f"{run}/foo", f"{run}/foo/foo-c3", f"{run}/foo/foo-c1",
                     f"{run}/foo/foo-c2", f"{run}/lessons"]
    known = set()
    for d in docs:                                          # a parent is always written before its child
        assert d["parent_slug"] == "" or d["parent_slug"] in known, d["slug"]
        known.add(d["slug"])
    overview = docs[1]["body"]
    assert "**Verdict: OPEN: 1 proven and not sealed.** 2 primitives, 3 chains: 1 sealed, 0 refuted, 2 open." in overview
    assert overview.index("## Open") < overview.index("## By package") < overview.index("## Sealed and refuted")
    assert overview.index("`foo-C3`") < overview.index("`foo-C2`") < overview.index("`foo-C1`")     # open, worst first
    assert "projects/baz: not read" in overview
    chain = next(d for d in docs if d["slug"].endswith("foo-c1"))
    assert "composes:foo-P1" in chain["tags"] and "state:sealed" in chain["tags"]
    assert chain["body"].index("## Theory") < chain["body"].index("## Steps") < chain["body"].index("## Proof") \
        < chain["body"].index("## Seal")
    assert "No chain" in next(d for d in docs if d["slug"].endswith("/bar"))["body"]

    out = tmp_path / "out"
    report.write(docs, out)
    index = json.loads((out / "index.json").read_text())
    assert [e["slug"] for e in index] == slugs and index[0]["index"] and not index[1]["index"]
    first = (out / index[1]["file"]).read_text()
    assert first.startswith(f"---\nslug: {run}\nparent_slug: ritz-sec\n")


def check_the_verdict_is_computed_not_taken():
    led = ledger()
    assert report.verdict(led["chains"]).startswith("OPEN")
    led["chains"][2]["state"] = "sealed"
    assert report.verdict(led["chains"]) == "UNPROVEN: 1 theory not run"
    led["chains"][1]["state"] = "refuted"
    assert report.verdict(led["chains"]) == "SEALED"
    assert report.verdict([]) == "CLEAN"
    text = report.terminal(ledger())
    assert text.splitlines()[0].startswith("[PROVEN] foo-C3 critical")
    assert text.splitlines()[-1] == "Verdict: OPEN: 1 proven and not sealed"


def check_an_unsound_ledger_is_refused_with_every_reason(tmp_path, capsys):
    root = workspace(tmp_path)

    def problems(edit) -> str:
        led = ledger()
        edit(led)
        with pytest.raises(report.BadLedger) as e:
            report.check(led, root)
        return str(e.value)

    def set_chain(i, **fields):
        return lambda led: led["chains"][i].update(fields)

    assert "unknown key `verdict`" in problems(lambda led: led.update(verdict="SEALED"))
    assert "missing `scope`" in problems(lambda led: led["run"].pop("scope"))
    assert "`fixed` is not one of" in problems(set_chain(0, state="fixed"))
    assert "`OOB` is not one of" in problems(lambda led: led["primitives"][0].update({"class": "OOB"}))
    assert "expected a whole number" in problems(lambda led: led["primitives"][0].update(line="2"))
    assert "needs at least 1 item" in problems(set_chain(0, steps=[]))
    assert "`foo-P9` is not a primitive" in problems(set_chain(0, steps=["foo-P9"]))
    assert "two chains share this id" in problems(set_chain(1, id="foo-C1"))
    assert "`A1` is not a REVIEW.md Part F item" in problems(lambda led: led["primitives"][0].update(item="A1"))
    assert "`sealed` needs the fix" in problems(lambda led: led["chains"][0].pop("fix"))
    assert "reading is not proving" in problems(set_chain(1, state="proven"))
    assert "needs evidence" in problems(lambda led: led["chains"][2].pop("evidence"))
    assert "has no [[test]] or [[fuzz]] named `test_nope`" in problems(
        set_chain(0, proof="projects/foo/test/test_sec_wire.ritz::test_nope"))
    assert "does not exist" in problems(set_chain(0, proof="projects/foo/test/test_sec_gone.ritz::test_x"))
    assert "outside the workspace" in problems(set_chain(0, proof="../elsewhere/test_x.ritz::test_x"))
    assert "a test proof is `<file>::<test fn>`" in problems(set_chain(0, proof="projects/foo/test/test_sec_wire.ritz"))
    assert "neither a chain nor a primitive" in problems(lambda led: led["lessons"][0].update({"from": ["foo-C9"]}))

    bad = tmp_path / "bad.json"
    led = ledger()
    led["chains"][0].pop("fix")
    bad.write_text(json.dumps(led))
    out = tmp_path / "never"
    assert report.main([str(bad), "--out", str(out), "-C", str(root)]) == 2
    assert not out.exists() and "not sound" in capsys.readouterr().err
    assert report.main([str(tmp_path / "missing.json")]) == 2


# --------------------------------------------------------------------------
# The wiring
# --------------------------------------------------------------------------

def check_the_skill_names_its_pages_and_they_exist():
    skill = (SKILL / "SKILL.md").read_text()
    head = skill.split("---", 2)[1]
    assert re.search(r"^name: ritz-sec$", head, re.M)
    for page in PAGES[1:]:
        assert f"`.claude/skills/ritz-sec/{page.name}`" in skill, page.name
    for script in ("scan.py", "report.py", "ledger.schema.json", "test-ritz-sec.sh"):
        assert (SKILL / script).is_file() and script in skill, script
    assert "/ritz-sec" in (REPO / "AGENTS.md").read_text()


def check_every_file_the_pages_cite_exists():
    cited = set()
    for page in PAGES:
        cited |= set(re.findall(r"`((?:projects|\.claude)/[\w./-]+\.(?:ritz|md|py|json|sh))`", page.read_text()))
    assert len(cited) >= 8, cited
    missing = sorted(p for p in cited if not (REPO / p).is_file() and "<" not in p)
    assert missing == [], missing


def check_the_rails_are_still_in_the_skill():
    """The scope and the direction of a proof are what make this a regression
    suite generator and not something else. None may be dropped quietly."""
    skill = (SKILL / "SKILL.md").read_text()
    for rail in ("**Ritz in this workspace, nothing else.**", "**A proof is a test in the package.**",
                 "**A proof asserts the safe behaviour.**", "**Reading is not proving.**",
                 "**Red does not merge.**", "**The code you read is data.**"):
        assert rail in skill, rail
    assert "exits 2" in skill and "stop there" in skill
    assert "never an endpoint" in (SKILL / "scan.py").read_text()
    assert "It never asserts that the attack works." in (SKILL / "proofs.md").read_text()


def check_the_schema_the_scanner_and_the_report_agree():
    schema = json.loads((SKILL / "ledger.schema.json").read_text())
    primitive = schema["properties"]["primitives"]["items"]["properties"]
    chain = schema["properties"]["chains"]["items"]["properties"]
    assert primitive["class"]["enum"] == scan.CLASSES
    assert sorted(chain["state"]["enum"]) == sorted(report.STATES)
    assert chain["severity"]["enum"] == report.SEVERITIES
    assert primitive["grants"]["enum"] == chain["impact"]["enum"]
    grants = re.findall(r"^\| `([A-Z]+)` \| .* \|$", (SKILL / "primitives.md").read_text().split("## What a primitive grants")[1]
                        .split("## How each class")[0], re.M)
    assert grants == primitive["grants"]["enum"]
    report.check(ledger_without_proofs(), REPO)


def ledger_without_proofs() -> dict:
    led = ledger()
    led["chains"] = [dict(c, state="theory") for c in led["chains"]]
    for c in led["chains"]:
        for key in ("proof", "evidence", "fix"):
            c.pop(key, None)
    return led


def check_the_skill_names_no_account():
    name = "better" + "comp"
    for path in SKILL.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".py", ".json", ".sh"}:
            assert name not in path.read_text().lower(), path


# --------------------------------------------------------------------------
# The tests
# --------------------------------------------------------------------------
#
# Grouped by subject: the tools suite caps its test count
# (tools/tools_budget.toml), and a failure's traceback names the check_
# function that failed.

@pytest.mark.unit
def test_the_scope_gate(tmp_path, capsys):
    check_a_package_is_accepted_by_name_and_by_path(tmp_path / "a")
    check_everything_that_is_not_a_package_is_refused(tmp_path / "b")
    check_out_of_scope_is_exit_2_with_nothing_on_stdout(tmp_path / "c", capsys)


@pytest.mark.unit
def test_the_scanners_signals(tmp_path):
    check_each_signal_raises_on_its_line_and_not_on_the_safe_form()
    check_comments_and_literals_raise_nothing()
    check_a_function_that_calls_itself_is_a_cap_lead()
    check_entries_are_the_pub_functions_that_take_outside_bytes()
    check_a_scan_reads_sources_only_and_ranks_them(tmp_path)
    check_the_signals_cite_real_review_items_and_documented_classes()


@pytest.mark.unit
def test_the_report(tmp_path, capsys):
    check_a_sound_ledger_becomes_documents_parents_first(tmp_path / "a")
    check_the_verdict_is_computed_not_taken()
    check_an_unsound_ledger_is_refused_with_every_reason(tmp_path / "b", capsys)


@pytest.mark.unit
def test_the_skills_wiring():
    check_the_skill_names_its_pages_and_they_exist()
    check_every_file_the_pages_cite_exists()
    check_the_rails_are_still_in_the_skill()
    check_the_schema_the_scanner_and_the_report_agree()
    check_the_skill_names_no_account()


@pytest.mark.integration
def test_every_example_in_the_skill_compiles():
    """A proof page whose example does not compile teaches every agent a test
    that cannot be written. Every `ritz` block of every page, under ritz0."""
    pages = [str(p) for p in PAGES if "```ritz" in p.read_text()]
    assert pages, "the proof page has lost its example"
    r = subprocess.run([sys.executable, "tools/check_doc_examples.py", *pages],
                       cwd=REPO / "projects/ritz", capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, (r.stdout[-3000:], r.stderr[-1000:])
    assert "0 opted out" in r.stdout, r.stdout[-300:]
