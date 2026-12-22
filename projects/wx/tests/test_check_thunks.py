"""wine/check_thunks.py on objdump text: the right thunk passes, each wrong one is named."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wine"))
import check_thunks

TABLE = "# comment\n0x000f\tNtClose\tnative\n0x0010\tNtOld\t-\n0x0801\tNtWow\twow64\n0x1008\tNtGdiBitBlt\tnative\n"

THUNK = """\
0000000170001000 <NtClose>:
   170001000:\tmov    %rcx,%r10
   170001003:\tmov    $0xf,%eax
   170001008:\ttestb  $0x1,0x7ffe0308
   170001010:\tjne    170001015 <NtClose+0x15>
   170001012:\tsyscall
   170001014:\tret
   170001015:\tint    $0x2e
   170001017:\tret
   170001018:\tnopl   0x0(%rax,%rax,1)
"""

# Upstream Wine's: the same but for where bit 0 of 0x7ffe0308 sends it.
UPSTREAM = THUNK.replace(
    "   170001015:\tint    $0x2e\n   170001017:\tret\n",
    "   170001015:\tjmp    170001018 <NtClose+0x18>\n   170001017:\tret\n"
    "   170001018:\tcall   *0x7ffe1000\n   17000101f:\tret\n",
)


def wrong(disassembly):
    return list(check_thunks.problems("ntdll.dll", {"NtClose": 0xF}, disassembly))


def test_each_dll_is_wanted_the_native_calls_of_its_service():
    assert check_thunks.read_table(TABLE) == {
        "ntdll.dll": {"NtClose": 0xF},
        "win32u.dll": {"NtGdiBitBlt": 0x1008},
    }


def test_windows_thunk_with_the_tables_number_passes():
    assert wrong(THUNK) == []


def test_another_number_is_named():
    assert wrong(THUNK.replace("$0xf,", "$0x10,")) == [
        "ntdll.dll: NtClose calls 0x10, the table says 0xf"
    ]


def test_wines_dispatcher_thunk_is_refused():
    assert ["is not a Windows syscall thunk" in p for p in wrong(UPSTREAM)] == [True]


def test_a_missing_thunk_is_named():
    assert wrong("") == ["ntdll.dll: NtClose is missing"]


def test_a_syscall_the_table_does_not_list_is_named():
    extra = THUNK.replace("NtClose", "NtSecret")
    assert wrong(THUNK + extra) == ["ntdll.dll: NtSecret makes a syscall the table does not list"]
