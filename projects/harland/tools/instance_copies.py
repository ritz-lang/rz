#!/usr/bin/env python3
"""Fail if a kernel ELF holds many copies of one generic instance.

ritz1 names an instance by its code (`log_apply$...__<16 hex digits>`,
LANGUAGE_SPEC 11.4), so the linker keeps one copy however many objects use it.
Two symbols that differ in the digest alone are copies that differ: two types of
one name, or one body that says something of the object it is in, such as its
file. A few of the first are expected; the second would put a copy of every
such instance in each object, so more than LIMIT_PERCENT of the code fails.

ritz0's instances carry no digest, and each object has its own: they are
counted, and never fail.

Usage: instance_copies.py KERNEL.ELF
"""

import re
import struct
import sys
from collections import defaultdict

LIMIT_PERCENT = 3.0
SHT_SYMTAB = 2
STT_FUNC = 2
EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
SHDR = struct.Struct("<IIQQQQIIQQ")
SYM = struct.Struct("<IBBHQQ")
DIGEST = re.compile(r"__[0-9a-f]{16}$")


def _text(data: bytes, at: int) -> str:
    return data[at:data.index(b"\0", at)].decode()


def read(path: str) -> tuple[int, dict[str, dict[int, tuple[str, int]]]]:
    """The size of the ELF's .text, and for each instance's written name its
    copies: address to (symbol, size)."""
    with open(path, "rb") as f:
        data = f.read()
    ehdr = EHDR.unpack_from(data)
    shoff, shentsize, shnum, shstrndx = ehdr[6], ehdr[11], ehdr[12], ehdr[13]
    sections = [SHDR.unpack_from(data, shoff + i * shentsize) for i in range(shnum)]
    section_names = sections[shstrndx][4]
    code = sum(s[5] for s in sections if _text(data, section_names + s[0]) == ".text")
    copies: dict[str, dict[int, tuple[str, int]]] = defaultdict(dict)
    for s in sections:
        if s[1] != SHT_SYMTAB:
            continue
        names = sections[s[6]][4]
        for at in range(s[4], s[4] + s[5], SYM.size):
            name_at, info, _, _, value, size = SYM.unpack_from(data, at)
            if info & 15 != STT_FUNC:
                continue
            symbol = _text(data, names + name_at)
            if "$" in symbol:
                copies[DIGEST.sub("", symbol)][value] = (symbol, size)
    return code, copies


def spare(copies: dict[int, tuple[str, int]]) -> int:
    """The bytes of an instance's copies after its largest."""
    sizes = [size for _, size in copies.values()]
    return sum(sizes) - max(sizes)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    code, copies = read(argv[1])
    total = sum(spare(c) for c in copies.values())
    percent = 100 * total / code if code else 0.0
    print(f"kernel .text: {code:,} B, {total:,} B ({percent:.2f}%) in "
          f"second and later copies of {len(copies):,} generic instances")
    digested = any(DIGEST.search(symbol) for c in copies.values() for symbol, _ in c.values())
    if not digested or percent <= LIMIT_PERCENT:
        return 0
    print(f"instance_copies: over {LIMIT_PERCENT}%; the largest:", file=sys.stderr)
    for name in sorted(copies, key=lambda n: -spare(copies[n]))[:10]:
        print(f"  {spare(copies[name]):8,} B in {len(copies[name])} copies  {name}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
