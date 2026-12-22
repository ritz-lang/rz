#!/usr/bin/env python3
"""Check the syscall thunks of built DLLs against the shared table.

    check_thunks.py syscalls.tsv PE_DIR

Disassembles PE_DIR's ntdll.dll and win32u.dll with objdump and requires that
every call the table marks `native` has a thunk that is Windows 10's,
instruction for instruction, with the table's number, in the DLL its number's
service belongs to, and that no other symbol holds a `syscall`.
"""

import re
import subprocess
import sys
from pathlib import Path

OBJDUMP = "x86_64-w64-mingw32-objdump"
WIN32K_BASE = 0x1000
DLL_OF_SERVICE = {0: "ntdll.dll", 1: "win32u.dll"}

# KUSER_SHARED_DATA.SystemCall: bit 0 asks for the interrupt instead.
THUNK = re.compile(
    r"mov %rcx,%r10\n"
    r"mov \$0x(?P<number>[0-9a-f]+),%eax\n"
    r"testb \$0x1,0x7ffe0308\n"
    r"jne [0-9a-f]+ <(?P<self>\w+)\+0x15>\n"
    r"syscall\n"
    r"ret\n"
    r"int \$0x2e\n"
    r"ret\n"
)
LABEL = re.compile(r"^[0-9a-f]+ <([^>]+)>:$")
INSN = re.compile(r"^\s*[0-9a-f]+:\s+(.*\S)\s*$")
PADDING = re.compile(r"^(nop|xchg %ax,%ax|data16|cs nopw|int3)")


def read_table(text):
    """{DLL name: {call name: number}} for the calls Wine's 64-bit DLLs make."""
    wanted = {dll: {} for dll in DLL_OF_SERVICE.values()}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        number, name, thunk = line.split("\t")
        if thunk == "native":
            wanted[DLL_OF_SERVICE[int(number, 16) // WIN32K_BASE]][name] = int(number, 16)
    return wanted


def functions(disassembly):
    """{symbol: its instructions, one a line, without the padding after them}."""
    bodies = {}
    body = None
    for line in disassembly.splitlines():
        if label := LABEL.match(line):
            body = bodies.setdefault(label[1], [])
        elif body is not None and (insn := INSN.match(line)):
            body.append(re.sub(r"\s+", " ", insn[1]))
    for body in bodies.values():
        while body and PADDING.match(body[-1]):
            body.pop()
    return {name: "".join(f"{insn}\n" for insn in body) for name, body in bodies.items()}


def problems(dll, wanted, disassembly):
    """What is wrong with `dll`'s thunks, one message each."""
    found = functions(disassembly)
    for name, number in sorted(wanted.items(), key=lambda item: item[1]):
        body = found.get(name)
        if body is None:
            yield f"{dll}: {name} is missing"
            continue
        thunk = THUNK.fullmatch(body)
        if thunk is None or thunk["self"] != name:
            yield f"{dll}: {name} is not a Windows syscall thunk:\n{body}"
        elif int(thunk["number"], 16) != number:
            yield f"{dll}: {name} calls 0x{thunk['number']}, the table says 0x{number:x}"
    for name, body in sorted(found.items()):
        if name not in wanted and re.search(r"^syscall$", body, re.MULTILINE):
            yield f"{dll}: {name} makes a syscall the table does not list"


def disassemble(path):
    return subprocess.run(
        [OBJDUMP, "-d", "--no-show-raw-insn", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    wanted = read_table(Path(argv[1]).read_text())
    wrong = []
    for dll, calls in wanted.items():
        wrong += problems(dll, calls, disassemble(Path(argv[2]) / dll))
    for problem in wrong:
        print(problem, file=sys.stderr)
    if wrong:
        return 1
    print("syscall thunks match the table: "
          + ", ".join(f"{dll} {len(calls)}" for dll, calls in wanted.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
