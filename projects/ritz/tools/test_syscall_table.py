"""ritzlib/harland/syscall_table.ritz has one row per `Syscall`, by its name.

Ritz can neither list an enum's variants nor read one's name, so the table
spells them again. This holds it to the enum in ritzlib/harland/abi.ritz;
ritzlib/tests/test_syscall_table.ritz checks the lookups and arguments.
"""

import re
from pathlib import Path

import pytest

HARLAND = Path(__file__).resolve().parent.parent / "ritzlib" / "harland"
ENUM = re.compile(r"^pub enum Syscall: u64\n((?:    .*\n|\n)+)", re.M)
VARIANT = re.compile(r"^    (\w+) = 0x[0-9A-F]+$", re.M)
ROW = re.compile(r"^    SyscallRow \{ call: (\w+), name: \"(\w*)\"", re.M)


def variants(abi):
    """The names `enum Syscall` declares, in order."""
    return VARIANT.findall(ENUM.search(abi).group(1))


def mismatch(abi, table):
    """What is wrong with the table's rows, or None."""
    declared, rows = variants(abi), ROW.findall(table)
    calls = [call for call, _ in rows]
    if missing := [v for v in declared if v not in calls]:
        return f"no row for {missing}"
    if calls != declared:
        return "a row twice, or out of the enum's order"
    if misnamed := [row for row in rows if row[0] != row[1]]:
        return f"not the variant's name: {misnamed}"
    return None


@pytest.mark.unit
def test_every_syscall_has_one_row_with_its_name():
    abi = (HARLAND / "abi.ritz").read_text(encoding="utf-8")
    table = (HARLAND / "syscall_table.ritz").read_text(encoding="utf-8")
    # Every variant and every row is in the form read here, so none is skipped.
    body = ENUM.search(abi).group(1)
    assert len(variants(abi)) == len(re.findall(r"^    \w", body, re.M)) > 100
    assert len(ROW.findall(table)) == table.count("SyscallRow { call:")
    assert mismatch(abi, table) is None


ABI = "pub enum Syscall: u64\n    # File.\n    Read = 0x101\n    Open = 0x103\n\n# Next.\n"
READ = '    SyscallRow { call: Read, name: "Read", args: [Fd] },\n'
OPEN = '    SyscallRow { call: Open, name: "Open", args: [Path] },\n'


@pytest.mark.unit
@pytest.mark.parametrize("table, wrong", [
    (READ + OPEN, None),
    (READ, "no row for"),
    (READ + OPEN + OPEN, "a row twice"),
    (READ + OPEN.replace('"Open"', '"Opne"'), "not the variant's name"),
])
def test_mismatch_names_the_fault(table, wrong):
    found = mismatch(ABI, table)
    assert found is None if wrong is None else found.startswith(wrong)
