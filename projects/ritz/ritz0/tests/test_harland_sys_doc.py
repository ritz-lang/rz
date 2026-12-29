"""`/sys`'s documentation is generated from, or checked against, its table.

AGAST #5096 makes `kernel/src/fs/sys.ritz`'s `SYS_TABLE` the one place that
names every file under `/sys`: its path, kind, format and one-line
description. `docs/SYS.md` repeats them for readers. These tests diff the
two, so a file added to the table without its documentation (or a page row
that names a file the kernel does not serve) fails the unit gate instead of
drifting silently.

The behaviour — that each file's value and every directory's live listing
are what the table says — is tested on the host by
`projects/harland/test/test_sys.ritz` and on a real boot by indium's
`/test/sys_test` (tools/test_tier1_boot.sh's sys_ok).
"""

import re
from pathlib import Path

RITZ_ROOT = Path(__file__).resolve().parents[2]
SYS_MODULE = RITZ_ROOT.parent / "harland" / "kernel" / "src" / "fs" / "sys.ritz"
SYS_DOC = RITZ_ROOT.parent / "harland" / "docs" / "SYS.md"

# One `SysEntry { path: "...", kind: SysKind.X, format: SysFormat.Y, doc: "..." }`
ENTRY_RE = re.compile(
    r'SysEntry \{ path: "([^"]+)", kind: SysKind\.(\w+), '
    r'format: SysFormat\.(\w+), doc: "([^"]*)" \}'
)
# One `| \`/sys/...\` | Dir | Dir | the description |` row.
ROW_RE = re.compile(r"^\| `([^`]+)` \| (\w+) \| (\w+) \| (.+) \|$", re.MULTILINE)
DECL_RE = re.compile(r"pub const SYS_TABLE: \[SYS_TABLE_LEN\]SysEntry")
LEN_RE = re.compile(r"pub const SYS_TABLE_LEN: i64 = (\d+)")


def table_rows(path: Path) -> list[tuple[str, str, str, str]]:
    """The module's table rows: (path, kind, format, doc), in order."""
    return ENTRY_RE.findall(path.read_text())


def doc_rows(path: Path) -> list[tuple[str, str, str, str]]:
    """The documentation table's rows: (path, kind, format, doc), in order."""
    return [tuple(m.groups()) for m in ROW_RE.finditer(path.read_text())]


def test_module_table_is_the_whole_spec():
    """The table is declared SYS_TABLE_LEN long, and has that many rows."""
    text = SYS_MODULE.read_text()
    assert DECL_RE.search(text), "SYS_TABLE's length is SYS_TABLE_LEN"
    length = int(LEN_RE.search(text).group(1))
    rows = table_rows(SYS_MODULE)
    assert len(rows) == length
    assert len({r[0] for r in rows}) == len(rows), "a path is listed twice"


def test_docs_table_matches_the_module_table():
    """docs/SYS.md names exactly the module's rows, in order, byte for byte."""
    assert doc_rows(SYS_DOC) == table_rows(SYS_MODULE)


def test_every_row_is_under_sys_and_well_formed():
    for path, kind, fmt, doc in table_rows(SYS_MODULE):
        assert path.startswith("/sys"), path
        assert kind in ("Dir", "File"), (path, kind)
        assert fmt.isidentifier(), (path, fmt)
        assert doc, path
        # A directory's format is Dir; a file's is not.
        assert (fmt == "Dir") == (kind == "Dir"), (path, kind, fmt)


def test_the_ticket_s_objects_are_present():
    """proc, cpu, mem, pci (with a bound driver), irq and klog are all there."""
    paths = {r[0] for r in table_rows(SYS_MODULE)}
    for required in (
        "/sys/klog",
        "/sys/proc/<pid>/name",
        "/sys/proc/<pid>/cwd",
        "/sys/proc/<pid>/cpu",
        "/sys/cpu/count",
        "/sys/mem/free_pages",
        "/sys/pci/<addr>/driver",
        "/sys/pci/<addr>/irq",
        "/sys/irq/nic_vector",
        "/sys/irq/<n>/count",
    ):
        assert required in paths, required


def test_doc_diff_is_not_vacuous(tmp_path):
    """A drifted documentation row shows: the check is not comparing [] to []."""
    drifted = tmp_path / "SYS.md"
    drifted.write_text(SYS_DOC.read_text().replace(
        "| `/sys/klog` | File | Klog |", "| `/sys/klog` | File | ProcName |"))
    assert doc_rows(drifted) != table_rows(SYS_MODULE)
