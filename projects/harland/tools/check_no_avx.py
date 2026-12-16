#!/usr/bin/env python3
"""Fail if a kernel-side binary holds a VEX or EVEX instruction.

Harland's kernel and loaders run with AVX off and must boot on any
x86-64-v2 CPU (TCG's qemu64 has no AVX): a VEX instruction there is #UD.
This reads the encodings, not the mnemonics. In 64-bit mode an opcode that
starts with C4/C5 is VEX and one that starts with 62 is EVEX, after any
legacy prefix. That catches AVX and AVX-512, the %k mask ops and the
VEX-encoded integer ops of BMI1/BMI2 (andn, shlx, ...), and passes VMX/SVM's
`vm*` instructions, which are not VEX. indium/tools/build_os.sh runs it on
every image it stages.

    check_no_avx.py BINARY...    exit 0 clean, 1 VEX/EVEX found, 2 error
"""

import re
import subprocess
import sys
from typing import Dict, List

_FN = re.compile(r"^[0-9a-f]+ <(.+)>:$")
# `  addr:\tbytes \tmnemonic operands`, one line per instruction (-w).
_INSN = re.compile(r"^\s*[0-9a-f]+:\t((?:[0-9a-f]{2} )+)\s*\t(.+)$")
# Operand-size, address-size, REP/REPNE, LOCK and segment overrides.
_LEGACY_PREFIXES = frozenset((0x66, 0x67, 0xF2, 0xF3, 0xF0, 0x2E, 0x36, 0x3E, 0x26, 0x64, 0x65))
_VEX_EVEX_ESCAPES = frozenset((0xC4, 0xC5, 0x62))


def disassemble(path: str) -> str:
    """`objdump -d -w` of `path`. Raises OSError or CalledProcessError."""
    return subprocess.run(["objdump", "-d", "-w", path],
                          capture_output=True, text=True, check=True).stdout


def is_vex_or_evex(encoding: List[int]) -> bool:
    """True when the instruction's bytes, past its legacy prefixes, open
    with a VEX or EVEX escape."""
    i = 0
    while i < len(encoding) and encoding[i] in _LEGACY_PREFIXES:
        i += 1
    return i < len(encoding) and encoding[i] in _VEX_EVEX_ESCAPES


def vex_functions(disassembly: str) -> Dict[str, List[str]]:
    """{function: its VEX/EVEX instructions}, from `objdump -d -w` output."""
    found: Dict[str, List[str]] = {}
    fn = "?"
    for line in disassembly.splitlines():
        m = _FN.match(line)
        if m:
            fn = m.group(1)
            continue
        m = _INSN.match(line)
        if m and is_vex_or_evex([int(b, 16) for b in m.group(1).split()]):
            found.setdefault(fn, []).append(" ".join(m.group(2).split()))
    return found


def check(path: str) -> int:
    try:
        dis = disassemble(path)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"check_no_avx: objdump failed on {path}: {e}", file=sys.stderr)
        return 2
    found = vex_functions(dis)
    if not found:
        print(f"check_no_avx: {path}: no VEX/EVEX instruction")
        return 0
    n = sum(len(v) for v in found.values())
    print(f"FAIL: {path} holds {n} VEX/EVEX instruction(s) in {len(found)} function(s); "
          "it must run on an x86-64-v2 CPU with AVX off")
    for fn, insns in sorted(found.items())[:20]:
        print(f"  {fn}: {insns[0]}" + (f" (+{len(insns) - 1})" if len(insns) > 1 else ""))
    if len(found) > 20:
        print(f"  ... and {len(found) - 20} more")
    return 1


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    return max(check(path) for path in argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
